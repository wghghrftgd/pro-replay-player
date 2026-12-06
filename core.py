"""PRO Replay Player - shared logic (no GUI): paths, replay files, engines, online API, labels."""
import base64
import gzip
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import zlib

IS_WIN = sys.platform.startswith('win')
APP_NAME = 'PRO Replay Player'
API = 'https://api.bar-rts.com'
DEMO_STORE = 'https://storage.uk.cloud.ovh.net/v1/AUTH_10286efc0d334efd917d476d7183232e/BAR/demos/'
FIND_URL = 'https://files-cdn.beyondallreason.dev/find'
REPO_MASTER = 'https://repos-cdn.beyondallreason.dev/repos.gz'
PROFILE_URL = 'https://server4.beyondallreason.info/profile/'
USER_AGENT = 'PRO-Replay-Player'
EXE = '.exe' if IS_WIN else ''
SPRING = 'spring' + EXE
PR_DOWNLOADER = 'pr-downloader' + EXE
ENGINE_CATEGORY = 'engine_windows64' if IS_WIN else 'engine_linux64'
NO_WINDOW = 0x08000000 if IS_WIN else 0   # CREATE_NO_WINDOW


# ---------------------------------------------------------------- app folder (caches, settings)
def _app_dir():
    if IS_WIN:
        base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
        return os.path.join(base, 'BAR-ReplayPlayer')
    base = os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share')
    return os.path.join(base, 'pro-replay-player')


APP_DIR = _app_dir()
os.makedirs(APP_DIR, exist_ok=True)
BAR_PATH_CFG = os.path.join(APP_DIR, 'bar-path.txt')
DETAIL_CACHE_DIR = os.path.join(APP_DIR, 'detailcache')
LOCAL_DETAIL_DIR = os.path.join(APP_DIR, 'localdetailcache')
LOCAL_PARSER_VERSION = 3      # raise when parse_local_replay changes, so cached results are made again
MAP_CACHE_DIR = os.path.join(APP_DIR, 'mapcache')
ICON_DIR = os.path.join(APP_DIR, 'icons')
USERS_CACHE = os.path.join(APP_DIR, 'players.txt')
MAPS_CACHE = os.path.join(APP_DIR, 'maps.txt')
MAP_POS_CACHE = os.path.join(APP_DIR, 'map_positions.json')
LOCAL_CACHE = os.path.join(APP_DIR, 'local_replays_cache.json')
SEEK_LAYOUT = os.path.join(APP_DIR, 'seek_layout.txt')
MYNAME_FILE = os.path.join(APP_DIR, 'myname.txt')                 # found automatically
MYNAME_MANUAL_FILE = os.path.join(APP_DIR, 'myname_manual.txt')   # chosen by the user
LOG_FILE = os.path.join(APP_DIR, 'error.log')


def resource_path(name):
    """File shipped next to the program (or inside the PyInstaller bundle)."""
    base = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


# ---------------------------------------------------------------- finding Beyond All Reason
def data_dir_of(path):
    """The BAR data folder (the one with 'engine' in it) for a chosen folder, or None."""
    if not path:
        return None
    path = path.strip().strip('"')
    for cand in (os.path.join(path, 'data'), path):
        if os.path.isdir(os.path.join(cand, 'engine')):
            return os.path.normpath(cand)
    return None


def _registry_candidates():
    out = []
    try:
        import winreg
    except ImportError:
        return out
    keys = [(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Uninstall'),
            (winreg.HKEY_LOCAL_MACHINE, r'Software\Microsoft\Windows\CurrentVersion\Uninstall'),
            (winreg.HKEY_LOCAL_MACHINE, r'Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall')]
    for hive, path in keys:
        try:
            root = winreg.OpenKey(hive, path)
        except OSError:
            continue
        for i in range(10000):
            try:
                sub = winreg.OpenKey(root, winreg.EnumKey(root, i))
            except OSError:
                break

            def val(n):
                try:
                    return str(winreg.QueryValueEx(sub, n)[0])
                except OSError:
                    return ''
            if re.search(r'Beyond[ -]All[ -]Reason', val('DisplayName')):
                if val('InstallLocation'):
                    out.append(val('InstallLocation').strip('"'))
                icon = re.sub(r',\d+$', '', val('DisplayIcon').replace('"', ''))
                if icon:
                    out.append(os.path.dirname(icon))
    return out


def find_data_dir():
    """Saved choice, the usual install places, then (Windows) the uninstall entries in the registry."""
    if os.path.isfile(BAR_PATH_CFG):
        try:
            d = data_dir_of(open(BAR_PATH_CFG, encoding='utf-8-sig').read())
            if d:
                return d
        except OSError:
            pass
    home = os.path.expanduser('~')
    if IS_WIN:
        cands = [os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Programs', 'Beyond-All-Reason'),
                 os.path.join(os.environ.get('ProgramFiles', r'C:\Program Files'), 'Beyond-All-Reason'),
                 r'C:\Beyond-All-Reason', r'D:\Beyond-All-Reason'] + _registry_candidates()
    else:
        state = os.environ.get('XDG_STATE_HOME') or os.path.join(home, '.local', 'state')
        cands = [os.path.join(state, 'Beyond All Reason'),
                 os.path.join(home, '.var', 'app', 'info.beyondallreason.bar', 'data', 'state', 'Beyond All Reason'),
                 os.path.join(home, 'Documents', 'Beyond All Reason'),
                 os.path.join(home, '.local', 'share', 'Beyond All Reason'),
                 os.path.join(home, 'Beyond-All-Reason'),
                 os.path.join(home, '.spring')]
    for c in cands:
        d = data_dir_of(c)
        if d:
            return d
    return None


def save_bar_path(path):
    with open(BAR_PATH_CFG, 'w', encoding='utf-8') as f:
        f.write(path)


class Paths:
    """Folders inside the BAR data folder (set once at start-up)."""
    data = None
    engine = None
    demos = None

    @classmethod
    def set(cls, data_dir):
        cls.data = data_dir
        cls.engine = os.path.join(data_dir, 'engine')
        cls.demos = os.path.join(data_dir, 'demos')

    @classmethod
    def bar_root(cls):
        """Install folder (Windows: the parent of 'data'), for the bundled 7-Zip and the BAR icon."""
        return os.path.dirname(cls.data) if cls.data else None


# ---------------------------------------------------------------- replay files (.sdfz = gzip)
def read_replay_bytes(path, count):
    with gzip.open(path, 'rb') as f:
        out = b''
        while len(out) < count:
            chunk = f.read(count - len(out))
            if not chunk:
                break
            out += chunk
        return out


def replay_engine_version(path):
    """Header: 16 byte magic, 4 byte version, 4 byte header size, 256 byte engine version string."""
    try:
        b = read_replay_bytes(path, 280)
        if len(b) >= 40 and b[:15] == b'spring demofile':
            ver = b[24:280].split(b'\0')[0].decode('ascii', 'replace').strip()
            if ver:
                return ver
    except (OSError, EOFError, gzip.BadGzipFile):
        pass
    m = re.search(r'_(\d{4}\.\d{2}\.\d{2}[^_]*)$', os.path.splitext(os.path.basename(path))[0])
    return m.group(1) if m else None


def replay_script_info(path):
    """Game version and map from the start script inside the replay."""
    game = mapname = None
    try:
        text = read_replay_bytes(path, 131072).decode('utf-8', 'replace')
        m = re.search(r'(?i)gametype\s*=\s*([^;\r\n]+);', text)
        if m:
            game = m.group(1).strip()
        m = re.search(r'(?i)mapname\s*=\s*([^;\r\n]+);', text)
        if m:
            mapname = m.group(1).strip()
    except (OSError, EOFError, gzip.BadGzipFile):
        pass
    return game, mapname


def replay_length_seconds(path):
    try:
        h = read_replay_bytes(path, 320)
        if len(h) >= 316:
            return max(0, struct.unpack_from('<i', h, 312)[0])
    except (OSError, EOFError, gzip.BadGzipFile):
        pass
    return 0


def replay_game_id(path):
    """The game ID stored in the file = the replay's ID in the online database (None if empty)."""
    try:
        b = read_replay_bytes(path, 300)
        if len(b) < 296:
            return None
        gid = b[280:296].hex()
        return None if re.fullmatch('0+', gid) else gid
    except (OSError, EOFError, gzip.BadGzipFile):
        return None


def replay_header_info(path):
    """Game ID and length in seconds from one read of the replay header."""
    gid, sec = None, 0
    try:
        b = read_replay_bytes(path, 320)
        if len(b) >= 296:
            raw = b[280:296].hex()
            if not re.fullmatch('0+', raw):
                gid = raw
        if len(b) >= 316:
            sec = max(0, struct.unpack_from('<i', b, 312)[0])
    except (OSError, EOFError, gzip.BadGzipFile):
        pass
    return gid, sec


def replay_file_info(path):
    """Date, map and engine version from the file name (date falls back to the file time)."""
    name = os.path.splitext(os.path.basename(path))[0]
    m = re.match(r'^(?:[0-9a-f]+_)?(\d{4})-(\d{2})-(\d{2})_(\d{2})-(\d{2})-\d{2}-\d+_(.+)_([^_]+)$', name)
    if m:
        return f'{m[1]}-{m[2]}-{m[3]} {m[4]}:{m[5]}', m[6], m[7]
    import datetime
    t = datetime.datetime.fromtimestamp(os.path.getmtime(path))
    return t.strftime('%Y-%m-%d %H:%M'), name, ''


# ---------------------------------------------------------------- engines
def engines():
    try:
        names = os.listdir(Paths.engine)
    except OSError:
        return []
    return [os.path.join(Paths.engine, n) for n in names
            if not n.startswith('_tmp_') and os.path.isfile(os.path.join(Paths.engine, n, SPRING))]


def find_engine(version):
    if not version:
        return None
    all_e = engines()
    v = version.strip()
    v_norec = re.sub(r'^recoil_', '', v)
    for e in all_e:
        n = os.path.basename(e)
        if n in (v, 'recoil_' + v, v_norec, 'recoil_' + v_norec):
            return e
    short = v_norec.split()[0]
    for e in all_e:
        if short in os.path.basename(e):
            return e
    return None


def launch_command(engine_dir, replay):
    return [os.path.join(engine_dir, SPRING), '--write-dir', Paths.data, '--isolation', replay]


# ---------------------------------------------------------------- HTTP
class HttpError(Exception):
    def __init__(self, msg, code=None):
        super().__init__(msg)
        self.code = code


def http_get(url, timeout=30):
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise HttpError(f'HTTP {e.code} for {url}', e.code) from None


def http_json(url, timeout=30):
    return json.loads(http_get(url, timeout).decode('utf-8'))


def download_file(url, target, progress=None):
    """progress(done_bytes, total_bytes) is called while downloading (total 0 = unknown)."""
    tmp = target + '.part'
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, 'wb') as f:
        total = int(r.headers.get('Content-Length') or 0)
        done = 0
        while True:
            chunk = r.read(1 << 18)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    os.replace(tmp, target)


def fmt_mb(done, total):
    def mb(n):
        n /= 1048576
        return f'{n:.1f}' if n < 10 else f'{n:.0f}'
    return f'{mb(done)} / {mb(total)} MB' if total else f'{mb(done)} MB'


class Progress:
    """Progress of preparing a replay, written by the worker thread and read by the window.
    pct None = no percentage known (the bar just moves)."""
    STEPS = 4      # replay, engine, map & game version, starting the game

    def __init__(self, text=''):
        self.state = {'text': text, 'pct': None, 'detail': '', 'step': 1}

    def __call__(self, text=None, pct=None, detail='', step=None):
        s = dict(self.state)
        if text is not None:
            s['text'] = text
        s['pct'], s['detail'] = pct, detail
        if step:
            s['step'] = step
        self.state = s      # one assignment: the window never sees half an update

    def bytes(self, text, step):
        def cb(done, total):
            self(text, int(done * 100 / total) if total else None, fmt_mb(done, total), step)
        return cb


def q(s):
    return urllib.parse.quote(s, safe='')


# ---------------------------------------------------------------- replay details from the API
def format_skill(player):
    m = re.search(r'[\d.]+', str(player.get('skill') or ''))
    if not m:
        return None
    try:
        return f'{float(m.group(0)):.1f}'
    except ValueError:
        return None


def players_of(team):
    return [p for p in (team.get('Players') or []) if p]


def ais_of(team):
    return [a for a in (team.get('AIs') or []) if a]


def team_data(r):
    """One list per team with name, OS and faction per player (AIs as '[name]')."""
    teams = []
    for t in r.get('AllyTeams') or []:
        e = [{'name': p.get('name'), 'os': format_skill(p),
              'faction': (p.get('faction') or '').lower() or None} for p in players_of(t)]
        e += [{'name': f"[{a.get('shortName')}]", 'os': None, 'faction': None} for a in ais_of(t)]
        e = [x for x in e if x['name']]
        if e:
            teams.append(e)
    return teams


def format_teams(r):
    out = []
    for t in r.get('AllyTeams') or []:
        names = []
        for p in players_of(t):
            os_ = format_skill(p)
            f = f" [{p['faction']}]" if p.get('faction') else ''
            names.append(f"{p.get('name')} ({os_}){f}" if os_ else f"{p.get('name')}{f}")
        names += [f"[{a.get('shortName')}]" for a in ais_of(t)]
        names = [n for n in names if n]
        if names:
            out.append(', '.join(names))
    return '  vs  '.join(out)


def won_list(r):
    out = []
    for t in r.get('AllyTeams') or []:
        has = any(p.get('name') for p in players_of(t)) or any(a.get('shortName') for a in ais_of(t))
        if has:
            out.append(t.get('winningTeam') is True)
    return out


def team_size(r):
    return max([len(players_of(t)) + len(ais_of(t)) for t in r.get('AllyTeams') or []] or [0])


def mode_label(r):
    sizes = [n for n in (len(players_of(t)) + len(ais_of(t)) for t in r.get('AllyTeams') or []) if n > 0]
    layout = 'v'.join(str(s) for s in sizes)
    ai_names = [str(a.get('shortName') or '') for t in r.get('AllyTeams') or [] for a in ais_of(t)]
    pve = 'Raptors' if any(n.startswith('Raptor') for n in ai_names) else \
        'Scavengers' if any(n.startswith('Scav') for n in ai_names) else None
    if pve:
        humans = sum(len(players_of(t)) for t in r.get('AllyTeams') or [])
        return f'PvE {pve} ({humans})'
    preset = r.get('preset')
    if preset == 'duel':
        label = f'Duel {layout}'
    elif preset == 'team':
        mx, mn = (max(sizes), min(sizes)) if sizes else (0, 0)
        if len(sizes) >= 2 and mx - mn >= 3 and mx >= 2 * mn:
            label = f'Custom {layout}'
        elif team_size(r) >= 6:
            label = f'Large {layout}'
        else:
            label = f'Small {layout}'
    elif preset == 'ffa':
        label = f'FFA {len(sizes)}-way' if all(s == 1 for s in sizes) else f'FFA {layout}'
    else:
        label = layout
    if ai_names:
        label += ' (AI)'
    return label


def fmt_duration(seconds):
    seconds = int(seconds)
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f'{h}:{m:02}:{s:02}'.lstrip('0:') or '0'


def fmt_start(iso):
    import datetime
    try:
        t = datetime.datetime.fromisoformat(iso.replace('Z', '+00:00'))
        return t.astimezone().strftime('%Y-%m-%d %H:%M')
    except (ValueError, AttributeError):
        return str(iso or '')


_MONTHS = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')


def fmt_human_date(ymd_hm):
    """Format 'YYYY-MM-DD HH:MM' as 'Today, 17:31', 'Yesterday, 14:05', '22 Nov, 17:31' or '22 Nov 2025, 17:31'."""
    import datetime
    if not ymd_hm:
        return ''
    try:
        dt = datetime.datetime.strptime(ymd_hm[:16], '%Y-%m-%d %H:%M')
    except ValueError:
        return ymd_hm
    today = datetime.date.today()
    d = dt.date()
    hm = f'{dt.hour:02d}:{dt.minute:02d}'
    if d == today:
        return f'Today, {hm}'
    if d == today - datetime.timedelta(days=1):
        return f'Yesterday, {hm}'
    mon = _MONTHS[dt.month - 1]
    if d.year == today.year:
        return f'{dt.day} {mon}, {hm}'
    return f'{dt.day} {mon} {dt.year}, {hm}'


# ---------------------------------------------------------------- numbered start positions
def _mirror_points(p, W, H):
    """Where position p lands under the usual map symmetries (point, left/right, top/bottom, diagonals)."""
    pts = [(W - p['x'], H - p['z']), (W - p['x'], p['z']), (p['x'], H - p['z'])]
    if abs(W - H) < 1:
        pts += [(p['z'], p['x']), (W - p['z'], H - p['x'])]
    return pts


def _is_mirror(a, b, W, H, tol):
    return any(abs(x - b['x']) < tol and abs(z - b['z']) < tol for x, z in _mirror_points(a, W, H))


def position_numbers(positions, W, H):
    """Numbers for a map's start positions (W, H in game units = map size * 512).
    Opposite spots of a two-sided map get the same number, like the numbers painted on many maps:
    positions listed as mirrored pairs (1/2, 3/4, ...) or as two mirrored halves.
    Other maps (FFA, uneven) are simply numbered 1, 2, 3, ..."""
    n = len(positions)
    plain = list(range(1, n + 1))
    if n < 2 or n % 2 or not (W > 0 and H > 0):
        return plain
    tol = max(W, H) * 0.06
    if all(_is_mirror(positions[i], positions[i + 1], W, H, tol) for i in range(0, n, 2)):
        return [i // 2 + 1 for i in range(n)]
    h = n // 2
    if all(_is_mirror(positions[i], positions[i + h], W, H, tol) for i in range(h)):
        return [i % h + 1 for i in range(n)]
    return plain


def assign_positions(players, positions, max_dist=450):
    """players: {key: (x, z)}. Gives each player the start position they stand on (closest first,
    one player per position). Players who started freely away from every position get none.
    Returns {key: index into positions}."""
    pairs = sorted(((px - s['x']) ** 2 + (pz - s['z']) ** 2, k, i)
                   for k, (px, pz) in players.items() for i, s in enumerate(positions))
    out, used = {}, set()
    for d2, k, i in pairs:
        if d2 > max_dist ** 2:
            break
        if k not in out and i not in used:
            out[k] = i
            used.add(i)
    return out


def map_base_name(name):
    """Map name without version number, so all versions of a map are found."""
    return re.sub(r'\s+v?\d+(\.\d+)*[a-z]?$', '', name).strip()


def player_key(pl):
    """How a player (or AI) is named on the map and in the team lists."""
    return str(pl['name']) if pl.get('name') else f"[{pl.get('shortName')}]"


def file_fresh(path, days):
    return os.path.isfile(path) and time.time() - os.path.getmtime(path) < days * 86400


def fetch_maps():
    """All maps from the BAR server: names -> MAPS_CACHE, start positions -> MAP_POS_CACHE."""
    rows = http_json(f'{API}/maps?limit=2000').get('data') or []
    os.makedirs(APP_DIR, exist_ok=True)
    names = sorted({x['scriptName'] for x in rows if x.get('scriptName')})
    with open(MAPS_CACHE, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(names) + '\n')
    pos = {}
    for x in rows:
        if not x.get('fileName'):
            continue
        ps = [{'x': p['x'], 'z': p['z']} for p in (x.get('startPositions') or [])
              if isinstance(p, dict) and isinstance(p.get('x'), (int, float)) and isinstance(p.get('z'), (int, float))]
        pos[x['fileName']] = {'name': x.get('scriptName') or '', 'w': (x.get('width') or 0) * 512,
                              'h': (x.get('height') or 0) * 512, 'pos': ps}
    tmp = MAP_POS_CACHE + '.part'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(pos, fh)
    os.replace(tmp, MAP_POS_CACHE)
    return pos


def load_map_positions():
    try:
        with open(MAP_POS_CACHE, encoding='utf-8') as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def map_spots(map_pos, mp):
    """(positions, numbers) of a replay's map (mp = the replay's 'Map'), or ([], []).
    A map version the server doesn't list uses another version of the same map."""
    e = map_pos.get(mp.get('fileName') or '')
    if not e or not e['pos']:
        base = map_base_name(mp.get('scriptName') or '')
        e = next((v for v in map_pos.values() if v['pos'] and base and map_base_name(v['name']) == base), None)
    meta = _map_meta_spots(mp.get('fileName') or '')
    if meta:
        return meta
    if not e or not e['pos']:
        return [], []
    pos, W, H = e['pos'], e['w'], e['h']
    if W > 0 and H > 0:     # some maps list a broken position outside the map
        pos = [p for p in pos if 0 <= p['x'] <= W and 0 <= p['z'] <= H]
    if len(pos) < 4:        # duel maps: two spots, numbers say nothing there
        return [], []
    nums = position_numbers(pos, W, H)
    # The server's list is out of date for some maps: where players really start wins.
    learned = learned_spots(mp.get('fileName') or '', pos, nums, W, H)
    return learned if learned else (pos, nums)


def replay_spots(detail, map_pos):
    """Who started on which numbered position: {player_key: index into positions}, positions, numbers."""
    pos, nums = map_spots(map_pos, detail.get('Map') or {})
    if not pos:
        return {}, pos, nums
    players, lobby = {}, 0
    for t in detail.get('AllyTeams') or []:
        for pl in players_of(t) + ais_of(t):
            lobby += 1
            sp = pl.get('startPos')
            if sp and sp.get('x') is not None and sp.get('z') is not None:
                players[player_key(pl)] = (sp['x'], sp['z'])
    meta = game_spots(detail)
    if meta:
        return assign_positions(players, meta[0]), meta[0], meta[1]
    got = assign_positions(players, pos)
    if lobby <= SMALL_GAME < len(pos):
        # A small lobby only uses some of the spots: show those, not the ones for 16 players.
        keep = set(got.values()) | _small_game_spots((detail.get('Map') or {}).get('fileName') or '', pos)
        if not _small_known(keep, got):
            keep |= {i for i in range(len(pos)) if nums[i] in {nums[j] for j in got.values()}}
        idx = sorted(keep)
        new = {old: k for k, old in enumerate(idx)}
        got = {k: new[i] for k, i in got.items()}
        pos, nums = [pos[i] for i in idx], [nums[i] for i in idx]
    return got, pos, nums


# ---------------------------------------------------------------- BAR's own start positions
# The lobby sends the start positions of the map to the game (option mapmetadata_startpos: zlib + base64
# JSON). For each lobby size (teams x players per team) it lists, per team, the spots in order; the game
# shows them numbered 1, 2, 3 ... per team. These are the numbers players know, so they are used first.
MAP_META_FILE = os.path.join(APP_DIR, 'map_startpos.json')
_map_meta = {}              # map file name -> that option, last seen
_meta_cache = {}            # option -> decoded JSON (or None)


def _decode_meta(raw):
    if not raw:
        return None
    if raw not in _meta_cache:
        try:
            b = raw.replace('-', '+').replace('_', '/')
            data = json.loads(zlib.decompress(base64.b64decode(b + '=' * (-len(b) % 4))).decode('utf-8'))
            ok = isinstance(data, dict) and isinstance(data.get('positions'), dict) and isinstance(data.get('team'), list)
        except (ValueError, zlib.error, UnicodeDecodeError):
            ok = False
        _meta_cache[raw] = data if ok else None
    return _meta_cache[raw]


def _meta_config_spots(data, cfg):
    """(positions, numbers) of one lobby-size entry of the option, or None."""
    pos, nums = [], []
    try:
        for side in cfg['sides']:
            for i, st in enumerate(side['starts'], 1):
                p = data['positions'][st['spawnPoint']]
                pos.append({'x': float(p['x']), 'z': float(p['y'])})
                nums.append(i)
    except (KeyError, TypeError, ValueError):
        return None
    return (pos, nums) if len(pos) >= 2 else None


def _meta_raw(detail):
    return str(((detail or {}).get('gameSettings') or {}).get('mapmetadata_startpos') or '')


def game_spots(detail):
    """The start positions BAR showed in this game (for its number of teams and players per team),
    or None (older games, or no list for this lobby size)."""
    data = _decode_meta(_meta_raw(detail))
    if not data:
        return None
    sizes = [len(players_of(t) + ais_of(t)) for t in detail.get('AllyTeams') or []]
    sizes = [n for n in sizes if n]
    if not sizes:
        return None
    for cfg in data['team']:
        if isinstance(cfg, dict) and cfg.get('teamCount') == len(sizes) and cfg.get('playersPerTeam') == max(sizes):
            return _meta_config_spots(data, cfg)
    return None


def _map_meta_spots(fn):
    """The map's start positions from BAR's list (biggest two-team lobby), if a game on it was seen."""
    data = _decode_meta(_map_meta.get(fn))
    if not data:
        return None
    cfgs = [c for c in data['team'] if isinstance(c, dict) and isinstance(c.get('playersPerTeam'), int)]
    cfgs.sort(key=lambda c: (c.get('teamCount') == 2, c['playersPerTeam']), reverse=True)
    for cfg in cfgs:
        r = _meta_config_spots(data, cfg)
        if r and len(r[0]) >= 4:
            return r
    return None


def _note_meta(detail):
    """Remember the map's start position option (newest game wins). True if it changed."""
    fn = ((detail or {}).get('Map') or {}).get('fileName')
    raw = _meta_raw(detail)
    if fn and raw and _map_meta.get(fn) != raw and _decode_meta(raw):
        _map_meta[fn] = raw
        return True
    return False


SMALL_GAME = 8      # lobbies with up to this many players show only the spots such lobbies use


def _small_game_spots(fn, pos):
    """Spots (indices into pos) that remembered games with at most SMALL_GAME players on this map used."""
    with _spot_lock:
        games = [g for g in ((_spot_points or {}).get(fn) or {}).values() if 2 <= len(g) <= SMALL_GAME]
    if len(games) < 2:
        return set()
    used = {}
    for g in games:
        for i in assign_positions({k: tuple(p) for k, p in enumerate(g)}, pos).values():
            used[i] = used.get(i, 0) + 1
    return {i for i, c in used.items() if c >= max(2, len(games) * 0.2)}


def _small_known(keep, got):
    """Whether the small-lobby spots were learned (more spots than the players stand on)."""
    return len(keep) > len(set(got.values()))


# ---------------------------------------------------------------- start spots learned from real games
# The start positions the server lists for a map are taken from the map file, and for some maps they are
# out of date (spots were moved in a later version). So the real start points of games seen before are
# kept per map (from the replay details this app loads anyway), grouped into spots, and used instead.
START_POINTS_FILE = os.path.join(APP_DIR, 'start_points.json')
SPOT_RADIUS = 350           # players placed within this distance of each other stand on the same spot
_spot_lock = threading.Lock()
_spot_points = None         # {map file name: {game id: [[x, z], ...]}} once loaded
_spot_dirty = False
_learned = {}               # map file name -> (games used, result or None)


def _starts_of(detail):
    pts = []
    for t in detail.get('AllyTeams') or []:
        for pl in players_of(t) + ais_of(t):
            sp = pl.get('startPos')
            if sp and isinstance(sp.get('x'), (int, float)) and isinstance(sp.get('z'), (int, float)):
                pts.append([round(sp['x']), round(sp['z'])])
    return pts


def _add_starts(store, gid, detail):
    fn = ((detail or {}).get('Map') or {}).get('fileName')
    if not fn or not gid:
        return False
    games = store.setdefault(fn, {})
    if gid in games:
        return False
    pts = _starts_of(detail)
    if not pts:
        return False
    games[gid] = pts
    while len(games) > 400:                 # keep the newest games
        games.pop(next(iter(games)))
    return True


def record_starts(gid, detail):
    """Remember where the players of a game started (called for every replay detail that is loaded)."""
    global _spot_dirty
    with _spot_lock:
        if _spot_points is not None and _add_starts(_spot_points, gid, detail):
            _spot_dirty = True
        if _spot_points is not None and _note_meta(detail):
            _spot_dirty = True


def load_start_points():
    """Load the remembered start points; the first time, they are collected from the replay details
    already on disk. Runs in the background."""
    global _spot_points, _spot_dirty
    store, found = {}, False
    try:
        with open(START_POINTS_FILE, encoding='utf-8') as fh:
            store = json.load(fh)
        found = isinstance(store, dict)
    except (OSError, ValueError):
        pass
    meta, meta_found = {}, False
    try:
        with open(MAP_META_FILE, encoding='utf-8') as fh:
            meta = json.load(fh)
        meta_found = isinstance(meta, dict)
    except (OSError, ValueError):
        pass
    if not meta_found:
        meta = {}
    if not found or not meta_found:
        if not found:
            store = {}
        try:
            names = os.listdir(DETAIL_CACHE_DIR)
        except OSError:
            names = []
        newest = {}
        for name in names:
            if name.endswith('.json'):
                try:
                    with open(os.path.join(DETAIL_CACHE_DIR, name), encoding='utf-8') as fh:
                        d = json.load(fh)
                    d = d.get('data', d) if isinstance(d, dict) else None
                    if not found:
                        _add_starts(store, name[:-5], d)
                    fn, raw = ((d or {}).get('Map') or {}).get('fileName'), _meta_raw(d)
                    if not meta_found and fn and raw and str(d.get('startTime')) >= newest.get(fn, ''):
                        newest[fn] = str(d.get('startTime'))
                        meta[fn] = raw
                except (OSError, ValueError, AttributeError):
                    pass
    with _spot_lock:
        if _spot_points:                    # games recorded meanwhile
            for fn, games in _spot_points.items():
                store.setdefault(fn, {}).update(games)
        _spot_points = store
        for fn, raw in meta.items():
            _map_meta.setdefault(fn, raw)          # games recorded meanwhile are newer
        _spot_dirty = not found or not meta_found
        _learned.clear()
    save_start_points()


def save_start_points():
    global _spot_dirty
    with _spot_lock:
        if not _spot_dirty or _spot_points is None:
            return
        data = json.dumps(_spot_points, separators=(',', ':'))
        meta = json.dumps(_map_meta, separators=(',', ':'))
        _spot_dirty = False
    try:
        os.makedirs(APP_DIR, exist_ok=True)
        for path, text in ((START_POINTS_FILE, data), (MAP_META_FILE, meta)):
            tmp = path + '.part'
            with open(tmp, 'w', encoding='utf-8') as fh:
                fh.write(text)
            os.replace(tmp, path)
    except OSError:
        pass


def _cluster(points, r):
    """Group points that lie close together. Returns [(x, z, count)], biggest groups first, and the
    number of points that belong to a group."""
    cell = {}
    for p in points:
        cell.setdefault((int(p[0] // r), int(p[1] // r)), []).append(p)

    def near(x, z):
        cx, cz = int(x // r), int(z // r)
        return [q for i in (-1, 0, 1) for j in (-1, 0, 1) for q in cell.get((cx + i, cz + j), ())
                if (q[0] - x) ** 2 + (q[1] - z) ** 2 < r * r]
    dens = sorted(points, key=lambda p: -len(near(p[0], p[1])))
    centers = []
    for p in dens:
        if any((p[0] - c[0]) ** 2 + (p[1] - c[1]) ** 2 < (r * 1.2) ** 2 for c in centers):
            continue
        mem = near(p[0], p[1])
        x = sum(q[0] for q in mem) / len(mem)
        z = sum(q[1] for q in mem) / len(mem)
        mem = near(x, z)
        if mem:
            x = sum(q[0] for q in mem) / len(mem)
            z = sum(q[1] for q in mem) / len(mem)
        if mem and not any((x - c[0]) ** 2 + (z - c[1]) ** 2 < r * r for c in centers):
            centers.append((x, z, len(mem)))
    return sorted(centers, key=lambda c: -c[2])


def _number_spots(spots, api_pos, api_nums, W, H):
    """Numbers for learned spots: the number of the listed position at the same place; spots that
    were moved get the number of the listed position(s) nearest to them that no spot matched, so
    opposite spots keep sharing a number."""
    n = len(spots)
    nums = [None] * n
    pairs = sorted(((s['x'] - a['x']) ** 2 + (s['z'] - a['z']) ** 2, i, j)
                   for i, s in enumerate(spots) for j, a in enumerate(api_pos))
    used = set()
    for d2, i, j in pairs:
        if d2 > 500 ** 2:
            break
        if nums[i] is None and j not in used:
            nums[i] = api_nums[j]
            used.add(j)
    tol = max(W, H) * 0.06
    # Which mirroring makes two spots "opposite" on this map: the one the matched pairs agree on.
    votes = [0] * len(_mirror_points(spots[0], W, H)) if spots else []
    for i in range(n):
        for k in range(i + 1, n):
            if nums[i] is not None and nums[i] == nums[k]:
                for t, (x, z) in enumerate(_mirror_points(spots[i], W, H)):
                    if abs(x - spots[k]['x']) < tol and abs(z - spots[k]['z']) < tol:
                        votes[t] += 1
    best = max(range(len(votes)), key=lambda t: votes[t]) if votes and max(votes) else None

    paired = len(set(api_nums)) < len(api_nums)     # the map numbers opposite spots alike

    def opposite(a, b):
        if not paired:
            return False
        if best is None:
            return _is_mirror(a, b, W, H, tol)
        x, z = _mirror_points(a, W, H)[best]
        return abs(x - b['x']) < tol and abs(z - b['z']) < tol
    taken = {x for x in nums if x is not None}
    free = [j for j in range(len(api_pos)) if j not in used and api_nums[j] not in taken]
    nxt = max(api_nums + [0]) + 1
    for i in range(n):
        if nums[i] is not None:
            continue
        group = [i] + [k for k in range(n) if k != i and nums[k] is None
                       and opposite(spots[i], spots[k])][:1]
        partner = next((k for k in range(n) if nums[k] is not None and k != i
                        and opposite(spots[i], spots[k])
                        and sum(1 for m in nums if m == nums[k]) < 2), None)
        if partner is not None:                 # its opposite spot is known
            num = nums[partner]
            group = [i]
        elif free:
            j = min(free, key=lambda j: min((spots[g]['x'] - api_pos[j]['x']) ** 2 +
                                            (spots[g]['z'] - api_pos[j]['z']) ** 2 for g in group))
            num = api_nums[j]
            free = [k for k in free if api_nums[k] != num]
        else:
            num, nxt = nxt, nxt + 1
        for g in group:
            nums[g] = num
    return nums


def learned_spots(fn, api_pos, api_nums, W, H):
    """(positions, numbers) from where players of this map really started, or None if there are too
    few games, or players place themselves freely on this map."""
    with _spot_lock:
        games = (_spot_points or {}).get(fn)
        if not games or len(games) < 2:
            return None
        count = len(games)
        old = _learned.get(fn)
        if old and (count - old[0]) < max(1, old[0] // 10):      # recompute as more games come in
            return old[1]
        pts = [p for g in games.values() for p in g]
        most = max(len(g) for g in games.values())
    pts = [p for p in pts if 0 < p[0] < W and 0 < p[1] < H]      # (0, 0): did not place
    result = None
    if len(pts) < 24:
        with _spot_lock:
            _learned[fn] = (count, None)
        return None
    centers = _cluster(pts, SPOT_RADIUS)
    # a game can't use more spots than it has players: smaller groups are players who stood off a spot
    big = [c for c in centers if c[2] >= max(2, count * 0.15)][:most]
    on_spot = sum(c[2] for c in big) / len(pts)
    r2 = (SPOT_RADIUS + 100) ** 2
    api_fit = sum(1 for p in pts if any((p[0] - a['x']) ** 2 + (p[1] - a['z']) ** 2 < r2 for a in api_pos)) / len(pts)
    # Only where the listed positions clearly don't fit, and the games show clear fixed spots
    # (on maps where players place freely, the listed positions are kept).
    if len(big) >= 4 and on_spot >= 0.85 and api_fit < 0.9 and on_spot - api_fit >= 0.1:
        spots = [{'x': round(c[0]), 'z': round(c[1])} for c in big]
        spots.sort(key=lambda s: (s['x'], s['z']))
        result = (spots, _number_spots(spots, api_pos, api_nums, W, H))
    with _spot_lock:
        _learned[fn] = (count, result)
    return result


def is_ai_name(name, user_id):
    return not user_id and bool(re.fullmatch(r'\[[^\]]*\]', name or ''))


# ---------------------------------------------------------------- local replay cache
def load_local_cache():
    try:
        with open(LOCAL_CACHE, encoding='utf-8') as fh:
            data = json.load(fh)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_local_cache(cache):
    try:
        os.makedirs(APP_DIR, exist_ok=True)
        tmp = LOCAL_CACHE + '.part'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(cache, fh)
        os.replace(tmp, LOCAL_CACHE)
    except OSError:
        pass


def load_local_detail(fname):
    f = os.path.join(LOCAL_DETAIL_DIR, fname + '.json')
    if os.path.isfile(f):
        try:
            with open(f, encoding='utf-8') as fh:
                data = json.load(fh)
            if isinstance(data, dict) and not (data.get('_local') and data.get('_parser') != LOCAL_PARSER_VERSION):
                return data
        except (OSError, ValueError):
            pass
    return None


def save_local_detail(fname, detail):
    try:
        os.makedirs(LOCAL_DETAIL_DIR, exist_ok=True)
        target = os.path.join(LOCAL_DETAIL_DIR, fname + '.json')
        tmp = target + '.part'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(detail, fh)
        os.replace(tmp, target)
    except OSError:
        pass


def _parse_tdf_game(script):
    """Parse Spring TDF start script into (top_kv, subsections) where subsections maps lower section name -> kv dict."""
    top, subs = {}, {}
    stack = []
    pending_sec = None
    for raw_line in script.splitlines():
        line = raw_line.strip()
        if not line or line.startswith('//'):
            continue
        if line == '{':
            stack.append(pending_sec)
            pending_sec = None
            continue
        if line == '}':
            if stack:
                stack.pop()
            pending_sec = None
            continue
        if line.startswith('[') and line.endswith(']'):
            pending_sec = line[1:-1].strip().lower()
            continue
        if '=' in line:
            k, v = line.split('=', 1)
            k = k.strip().lower()
            v = v.rstrip(';').strip()
            if len(stack) == 1 and stack[0] == 'game':
                top[k] = v
            elif len(stack) == 2 and stack[0] == 'game' and stack[1]:
                subs.setdefault(stack[1], {})[k] = v
    return top, subs


def enrich_map_info(mp, map_pos):
    """Fill Map fileName/width/height from map_positions.json when missing."""
    if not mp or not map_pos:
        return mp
    if mp.get('fileName') and mp.get('width') and mp.get('height'):
        return mp
    sname = (mp.get('scriptName') or '').strip()
    if not sname:
        return mp
    low = sname.lower()
    norm = _norm_map_stem(sname)
    match = None
    for fn, info in map_pos.items():
        if (info.get('name') or '').strip().lower() == low:
            match = (fn, info)
            break
    if not match and norm:
        for fn, info in map_pos.items():
            if _norm_map_stem(fn) == norm or _norm_map_stem(info.get('name') or '') == norm:
                match = (fn, info)
                break
    if match:
        fn, info = match
        mp['fileName'] = fn
        if info.get('w'):
            mp['width'] = info['w'] / 512.0
        if info.get('h'):
            mp['height'] = info['h'] / 512.0
    return mp


def parse_local_replay(path, map_pos=None):
    """Extract replay metadata (map, teams, players/AIs, start boxes, start positions, winner, duration)
    directly from a local .sdfz file in the same schema as the BAR online API."""
    try:
        with gzip.open(path, 'rb') as f:
            raw = f.read()
    except (OSError, EOFError, gzip.BadGzipFile):
        return None
    if len(raw) < 352 or raw[:15] != b'spring demofile':
        return None
    hdr_size = struct.unpack_from('<i', raw, 20)[0]
    if hdr_size < 352 or hdr_size > len(raw):
        return None
    (_unix_t, script_sz, demo_sz, game_t, _wall_t, _num_p, _pstat_sz, _pstat_elem,
     _num_t, _tstat_sz, _tstat_elem, _tstat_per, win_sz) = struct.unpack_from('<Qiiiiiiiiiiii', raw, 296)
    if script_sz <= 0 or hdr_size + script_sz > len(raw):
        return None
    script = raw[hdr_size:hdr_size + script_sz].decode('utf-8', 'replace')
    top, subs = _parse_tdf_game(script)

    # Winning ally teams (1 byte per winning allyTeamId right after demoStream)
    winners = set()
    if demo_sz > 0 and 0 < win_sz <= 64:
        win_off = hdr_size + script_sz + demo_sz
        if win_off + win_sz <= len(raw):
            winners = set(raw[win_off:win_off + win_sz])

    # Pre-game NETMSG_STARTPOS (id=36) packets from the start of demoStream. The game can still move
    # players during the start countdown, so read on until NETMSG_STARTPLAYING (id=4) with countdown 0.
    # Recordings of games that were left early have no game time in the header: then the length of
    # the recording (from the real start to the last packet) is used, so the whole stream is read.
    start_pos = {}
    stream_sz = demo_sz if demo_sz > 0 else len(raw) - hdr_size - script_sz
    started_at = last_t = None
    if stream_sz > 0:
        pos = hdr_size + script_sz
        end = min(len(raw), pos + stream_sz)
        while pos + 8 <= end:
            t, plen = struct.unpack_from('<fI', raw, pos)
            pos += 8
            if pos + plen > end:
                break
            last_t = t
            if plen > 0 and started_at is None:
                mid = raw[pos]
                if mid == 36 and plen >= 16:
                    _m, _pnum, tnum, _ready, x, _y, z = struct.unpack_from('<BBBBfff', raw, pos)
                    if x != 0 or z != 0:
                        start_pos[tnum] = {'x': round(x), 'z': round(z)}
                elif mid == 4 and (plen < 5 or struct.unpack_from('<I', raw, pos + 1)[0] == 0):
                    started_at = t
                    if game_t > 0:
                        break
            pos += plen
    if game_t <= 0 and started_at is not None and last_t:
        game_t = int(max(0, last_t - started_at))

    # Parse teams, allyteams, players, AIs
    teams_info = {}
    ally_boxes = {}
    for sec, kv in subs.items():
        m = re.fullmatch(r'team(\d+)', sec)
        if m:
            tid = int(m.group(1))
            rgb = None
            parts = (kv.get('rgbcolor') or '').split()
            if len(parts) >= 3:
                try:
                    rgb = {
                        'r': max(0, min(255, int(round(float(parts[0]) * 255)))),
                        'g': max(0, min(255, int(round(float(parts[1]) * 255)))),
                        'b': max(0, min(255, int(round(float(parts[2]) * 255)))),
                    }
                except ValueError:
                    rgb = None
            sp = start_pos.get(tid)
            if not sp and kv.get('startposx') and kv.get('startposz'):
                try:
                    sp = {'x': round(float(kv['startposx'])), 'z': round(float(kv['startposz']))}
                except ValueError:
                    pass
            try:
                aid = int(kv.get('allyteam', '0'))
            except ValueError:
                aid = 0
            teams_info[tid] = {
                'ally': aid,
                'faction': (kv.get('side') or '').strip() or None,
                'rgb': rgb,
                'startPos': sp,
            }
            continue
        m = re.fullmatch(r'allyteam(\d+)', sec)
        if m:
            aid = int(m.group(1))
            try:
                if all(k in kv for k in ('startrectleft', 'startrecttop', 'startrectright', 'startrectbottom')):
                    ally_boxes[aid] = {
                        'left': float(kv['startrectleft']),
                        'top': float(kv['startrecttop']),
                        'right': float(kv['startrectright']),
                        'bottom': float(kv['startrectbottom']),
                    }
            except ValueError:
                pass

    ally_map = {}
    for aid in set(ally_boxes) | {ti['ally'] for ti in teams_info.values()}:
        ally_map[aid] = {
            'allyTeamId': aid,
            'winningTeam': (aid in winners) if winners else None,
            'startBox': ally_boxes.get(aid),
            'Players': [],
            'AIs': [],
        }

    for sec, kv in subs.items():
        if re.fullmatch(r'player\d+', sec):
            if kv.get('spectator') == '1' or not kv.get('name'):
                continue
            try:
                tid = int(kv.get('team', '-1'))
            except ValueError:
                continue
            ti = teams_info.get(tid)
            if not ti:
                continue
            uid = None
            acc = kv.get('accountid') or ''
            if acc.isdigit():
                uid = int(acc)
            ally_map[ti['ally']]['Players'].append({
                'name': kv['name'],
                'userId': uid,
                'skill': kv.get('skill'),
                'faction': ti['faction'],
                'rgbColor': ti['rgb'],
                'startPos': ti['startPos'],
                'teamId': tid,
            })
        elif re.fullmatch(r'ai\d+', sec):
            try:
                tid = int(kv.get('team', '-1'))
            except ValueError:
                continue
            ti = teams_info.get(tid)
            if not ti:
                continue
            ally_map[ti['ally']]['AIs'].append({
                'shortName': kv.get('shortname') or kv.get('name') or 'AI',
                'faction': ti['faction'],
                'rgbColor': ti['rgb'],
                'startPos': ti['startPos'],
                'teamId': tid,
            })

    ally_teams = [ally_map[aid] for aid in sorted(ally_map)
                  if ally_map[aid]['Players'] or ally_map[aid]['AIs']]
    if not ally_teams and not top.get('mapname'):
        return None

    sizes = [len(t['Players']) + len(t['AIs']) for t in ally_teams]
    if len(sizes) == 2 and sizes == [1, 1]:
        preset = 'duel'
    elif len(sizes) >= 3:
        preset = 'ffa'
    else:
        preset = 'team'

    mp = {'scriptName': top.get('mapname') or ''}
    enrich_map_info(mp, map_pos if map_pos is not None else load_map_positions())

    return {
        '_local': True,
        '_parser': LOCAL_PARSER_VERSION,
        'durationMs': max(0, game_t) * 1000,
        'preset': preset,
        'Map': mp,
        'AllyTeams': ally_teams,
        'gameSettings': {'mapmetadata_startpos': (subs.get('modoptions') or {}).get('mapmetadata_startpos') or ''},
    }


# ---------------------------------------------------------------- your own BAR name
def save_my_name(name):
    """Remember a name the user chose by hand. An empty name goes back to automatic detection."""
    name = (name or '').strip()
    try:
        if name:
            os.makedirs(APP_DIR, exist_ok=True)
            with open(MYNAME_MANUAL_FILE, 'w', encoding='utf-8') as f:
                f.write(name)
        elif os.path.isfile(MYNAME_MANUAL_FILE):
            os.remove(MYNAME_MANUAL_FILE)
    except OSError:
        pass


def _read_name(path):
    try:
        return open(path, encoding='utf-8-sig').read().strip() or None
    except OSError:
        return None


def my_name():
    """The name chosen by hand, otherwise the name BAR used last (from its infolog, checked every
    start, so a renamed account is picked up), otherwise the last name found."""
    if os.path.isfile(MYNAME_MANUAL_FILE):
        name = _read_name(MYNAME_MANUAL_FILE)
        if name:
            return name
    name = None
    try:
        logs = [os.path.join(Paths.data, f) for f in os.listdir(Paths.data)
                if f.lower().startswith('infolog') and f.lower().endswith('.txt')]
        logs.sort(key=os.path.getmtime, reverse=True)
        for log in logs[:5]:
            with open(log, encoding='utf-8', errors='replace') as f:
                hits = re.findall(r'using name (\S+)', f.read())
            if hits:
                name = hits[-1]
                break
    except OSError:
        pass
    if not name:
        return _read_name(MYNAME_FILE)
    try:
        os.makedirs(APP_DIR, exist_ok=True)
        with open(MYNAME_FILE, 'w', encoding='utf-8') as f:
            f.write(name)
    except OSError:
        pass
    return name


# ---------------------------------------------------------------- faction icons from the BAR install
FACTIONS = ('armada', 'cortex', 'legion', 'random')


def extract_faction_icons():
    """Copies the side pictures from the newest game package (.sdp) out of BAR's pool. Returns {name: path}."""
    os.makedirs(ICON_DIR, exist_ok=True)
    if not all(os.path.isfile(os.path.join(ICON_DIR, n + '.png')) for n in FACTIONS):
        try:
            pkg_dir = os.path.join(Paths.data, 'packages')
            pkgs = sorted((os.path.join(pkg_dir, f) for f in os.listdir(pkg_dir) if f.endswith('.sdp')),
                          key=os.path.getmtime, reverse=True)
            for pkg in pkgs:
                # .sdp = gzip list of entries: [name length][name][md5 16][crc32 4][size 4]
                b = gzip.open(pkg).read()
                i, found = 0, {}
                while i < len(b):
                    n = b[i]
                    i += 1
                    name = b[i:i + n].decode('utf-8', 'replace')
                    i += n
                    m = re.fullmatch(r'sidepics/(armada|cortex|legion|random)\.png', name)
                    if m:
                        found[m.group(1)] = b[i:i + 16].hex()
                    i += 24
                if len(found) >= 3:
                    for k, md5 in found.items():
                        pool = os.path.join(Paths.data, 'pool', md5[:2], md5[2:] + '.gz')
                        if os.path.isfile(pool):
                            with gzip.open(pool) as src, open(os.path.join(ICON_DIR, k + '.png'), 'wb') as dst:
                                shutil.copyfileobj(src, dst)
                    break
        except (OSError, EOFError, gzip.BadGzipFile):
            pass
    return {n: os.path.join(ICON_DIR, n + '.png') for n in FACTIONS
            if os.path.isfile(os.path.join(ICON_DIR, n + '.png'))}


# ---------------------------------------------------------------- preparing a replay (download, engine, map, game)
def _seven_zip():
    if IS_WIN:
        root = Paths.bar_root()
        p = os.path.join(root, 'resources', 'app.asar.unpacked', 'node_modules', '7zip-bin', 'win', 'x64', '7za.exe')
        if os.path.isfile(p):
            return p
    for n in ('7z', '7za', '7zz'):
        p = shutil.which(n)
        if p:
            return p
    return None


def _extract_7z(archive, target):
    os.makedirs(target, exist_ok=True)
    sz = _seven_zip()
    if sz:
        subprocess.run([sz, 'x', '-y', '-o' + target, archive], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        return
    try:
        import py7zr
        with py7zr.SevenZipFile(archive) as z:
            z.extractall(target)
        return
    except ImportError:
        pass
    tar = shutil.which('bsdtar') or shutil.which('tar')
    if not tar:
        raise RuntimeError('No 7-Zip found to extract the engine (install p7zip / 7zip).')
    subprocess.run([tar, '-xf', archive, '-C', target], stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)


def install_engine(version, say):
    found = http_json(f'{FIND_URL}?category={ENGINE_CATEGORY}&springname={q(version)}')
    if isinstance(found, dict):
        found = [found]
    if not found or not found[0].get('mirrors'):
        raise RuntimeError(f'Engine {version} was not found online.')
    entry = found[0]
    url = entry['mirrors'][0]
    fname = entry['filename']
    mb = round((entry.get('size') or 0) / 1048576)
    folder = re.sub(r'(_amd64-windows|_windows-64-minimal-portable|_amd64-linux|_linux-64-minimal-portable)?\.7z$',
                    '', fname)
    tmp_dir = os.path.join(Paths.data, 'tmp')
    os.makedirs(tmp_dir, exist_ok=True)
    archive = os.path.join(tmp_dir, fname)
    say(f'Downloading engine {version} ({mb} MB)…', step=2)
    download_file(url, archive, say.bytes(f'Downloading engine {version}', 2) if hasattr(say, 'bytes') else None)
    say(f'Extracting engine {version}…', step=2)
    staging = os.path.join(Paths.engine, '_tmp_' + folder)
    final = os.path.join(Paths.engine, folder)
    shutil.rmtree(staging, ignore_errors=True)
    _extract_7z(archive, staging)
    if not os.path.isfile(os.path.join(staging, SPRING)):
        raise RuntimeError(f'Extracting engine {version} failed.')
    if not IS_WIN:
        for exe in (SPRING, PR_DOWNLOADER, 'spring-headless', 'spring-dedicated'):
            p = os.path.join(staging, exe)
            if os.path.isfile(p):
                os.chmod(p, 0o755)
    shutil.rmtree(final, ignore_errors=True)
    os.rename(staging, final)
    try:
        os.remove(archive)
    except OSError:
        pass


def _norm_map_stem(name):
    return re.sub(r'[^a-z0-9]+', '_', (name or '').lower()).strip('_')


def has_map(mapname):
    """Whether the map archive (.sd7 / .sdz) is already present in Paths.data/maps."""
    if not mapname or not Paths.data:
        return False
    maps_dir = os.path.join(Paths.data, 'maps')
    try:
        entries = [f for f in os.listdir(maps_dir) if f.lower().endswith(('.sd7', '.sdz'))]
    except OSError:
        return False
    by_lower = {f.lower(): f for f in entries}
    by_stem = {_norm_map_stem(os.path.splitext(f)[0]): f for f in entries}

    def _nonempty(fname):
        try:
            return os.path.getsize(os.path.join(maps_dir, fname)) > 0
        except OSError:
            return False

    low = mapname.strip().lower()
    for fn, info in load_map_positions().items():
        if (info.get('name') or '').strip().lower() == low:
            for ext in ('', '.sd7', '.sdz'):
                cand = by_lower.get((fn + ext).lower())
                if cand and _nonempty(cand):
                    return True

    norm = _norm_map_stem(mapname)
    if norm:
        cand = by_stem.get(norm)
        if cand and _nonempty(cand):
            return True

    try:
        found = http_json(f'{FIND_URL}?category=map&springname={q(mapname)}', timeout=10)
        if isinstance(found, dict):
            found = [found]
        if found and found[0].get('filename'):
            cand = by_lower.get(found[0]['filename'].lower())
            if cand:
                want = int(found[0].get('size') or 0)
                got = os.path.getsize(os.path.join(maps_dir, cand))
                if got > 0 and (not want or got == want):
                    return True
    except Exception:
        pass
    return False


def has_game(game):
    """Whether the game version's rapid .sdp package is already installed in Paths.data/packages."""
    if not game or not Paths.data:
        return False
    pkg_dir = os.path.join(Paths.data, 'packages')
    rapid_dir = os.path.join(Paths.data, 'rapid')
    if not os.path.isdir(pkg_dir) or not os.path.isdir(rapid_dir):
        return False
    for root, _dirs, files in os.walk(rapid_dir):
        if 'versions.gz' not in files:
            continue
        vpath = os.path.join(root, 'versions.gz')
        try:
            with gzip.open(vpath, 'rt', encoding='utf-8', errors='replace') as fh:
                for line in fh:
                    parts = line.rstrip('\r\n').split(',')
                    if len(parts) >= 4 and parts[3] == game:
                        md5 = parts[1].strip()
                        dep = parts[2].strip()
                        sdp = os.path.join(pkg_dir, md5 + '.sdp')
                        if md5 and os.path.isfile(sdp) and os.path.getsize(sdp) > 0:
                            if not dep:
                                return True
        except (OSError, EOFError, gzip.BadGzipFile):
            continue
    return False


def _pick_pr_downloader(engine_dir=None):
    # The newest engine's pr-downloader knows the current download servers best; the replay's own
    # (possibly years old) engine is only a fallback.
    cands = [os.path.join(e, PR_DOWNLOADER) for e in sorted(engines(), reverse=True)]
    if engine_dir:
        cands.append(os.path.join(engine_dir, PR_DOWNLOADER))
    for p in cands:
        if os.path.isfile(p):
            return p
    return None


def download_content(game, mapname, say, engine_dir=None):
    need_game = bool(game) and not has_game(game)
    need_map = bool(mapname) and not has_map(mapname)
    if not need_game and not need_map:
        return
    prd = _pick_pr_downloader(engine_dir)
    if not prd:
        say('Note: pr-downloader not found, map and game version are not checked.')
        return
    env = dict(os.environ, PRD_HTTP_SEARCH_URL=FIND_URL, PRD_RAPID_USE_STREAMER='false',
               PRD_RAPID_REPO_MASTER=REPO_MASTER)
    args = [prd, '--filesystem-writepath', Paths.data]
    if need_game:
        args += ['--download-game', game]
    if need_map:
        args += ['--download-map', mapname]
    what = 'Downloading map & game version' if (need_game and need_map) else \
        'Downloading map' if need_map else 'Downloading game version'
    say(what + '…', step=3)
    # pr-downloader prints "[Progress]  54% [=====   ] 1234/5678" while it downloads.
    proc = subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=NO_WINDOW)
    base = say.state['text'] if hasattr(say, 'state') else ''
    buf = b''
    while True:
        chunk = proc.stdout.read1(4096) if hasattr(proc.stdout, 'read1') else proc.stdout.read(4096)
        if not chunk:
            break
        buf = (buf + chunk)[-4096:]
        hits = re.findall(rb'\[Progress\]\s*(\d+)%\s*\[[^\]]*\]\s*(\d+)/(\d+)', buf)
        if hits:
            pct, done, total = (int(x) for x in hits[-1])
            say(what, min(pct, 100), fmt_mb(done, total), 3)
    code = proc.wait()
    say(base, step=3)
    if code != 0:
        say(f'Note: map or game version could not be downloaded (code {code}).')


def prepare_replay(kind, value, say):
    """Makes a replay playable: downloads it (online), its engine, map and game version. Returns the file path."""
    replay = value
    if kind == 'online':
        say('Loading replay info…', step=1)
        d = http_json(f'{API}/replays/{value}')
        replay = os.path.join(Paths.demos, d['fileName'])
        if not os.path.isfile(replay):
            text = f"Downloading replay: {(d.get('Map') or {}).get('scriptName')}"
            say(text + '…', step=1)
            os.makedirs(Paths.demos, exist_ok=True)
            download_file(DEMO_STORE + q(d['fileName']), replay,
                          say.bytes(text, 1) if hasattr(say, 'bytes') else None)
    else:
        say('Reading replay…', step=1)
    if not os.path.isfile(replay):
        raise RuntimeError(f'Replay file not found: {replay}')
    ver = replay_engine_version(replay)
    if not ver:
        raise RuntimeError('Could not read the engine version from the replay.')
    say(f'Checking engine {ver}…', step=2)
    eng = find_engine(ver)
    if not eng:
        install_engine(ver, say)
        eng = find_engine(ver)
    game, mapname = replay_script_info(replay)
    if game or mapname:
        say(f'Checking map ({mapname}) and game version…', step=3)
        download_content(game, mapname, say, engine_dir=eng)
    return replay
