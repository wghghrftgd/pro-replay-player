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
APP_VERSION = '1.8.8'     # shown in the window's bottom left corner; raise with every release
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
LOCAL_PARSER_VERSION = 8      # raise when parse_local_replay changes, so cached results are made again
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


STARTED_CACHE = os.path.join(APP_DIR, 'started_cache3.json')     # 3: also games stopped by a vote
_started_cache = None


def replay_state(path):
    """How the game of a recording ended:
    'not_started' - it never began (e.g. stopped by a vote before the start). A recording that stopped in
                    the lobby while the game went on (BAR closed, a crash) is not: the server's recording
                    of the same game shows it began.
    'stopped'     - it began but was stopped (e.g. by a vote): the server says it did not end normally
                    and no team won.
    'ok'          - anything else (also games the server does not know).
    None when the server cannot be asked now. Cached per file (name, size, time)."""
    global _started_cache
    if _started_cache is None:
        try:
            with open(STARTED_CACHE, encoding='utf-8') as f:
                _started_cache = json.load(f)
        except (OSError, ValueError):
            _started_cache = {}
    try:
        st = os.stat(path)
    except OSError:
        return 'ok'
    key, stamp = os.path.basename(path), [st.st_size, int(st.st_mtime)]
    hit = _started_cache.get(key)
    if hit and hit[:2] == stamp:
        return hit[2]
    state = _replay_state(path, replay_length_seconds(path) > 0 or _has_frame(path))
    if state is None:
        return None             # not cached: asked again next time
    if state != 'stopped' and time.time() - st.st_mtime < 3 * 3600:
        return state            # a fresh game may not be on the server yet: ask again later
    _started_cache[key] = stamp + [state]
    try:
        tmp = STARTED_CACHE + '.part'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(_started_cache, f)
        os.replace(tmp, STARTED_CACHE)
    except OSError:
        pass
    return state


def _replay_state(path, started):
    gid = replay_game_id(path)
    if not gid:
        return 'ok' if started else 'not_started'
    try:
        d = http_json(f'{API}/replays/{gid}')
    except Exception as e:
        if '404' in str(e):
            return 'ok' if started else 'not_started'
        return None
    d = d.get('data', d) if isinstance(d, dict) else {}
    if not started:
        if not d.get('fileName'):
            return 'not_started'
        req = urllib.request.Request(DEMO_STORE + urllib.parse.quote(d['fileName']), headers={'User-Agent': USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                if not _has_frame(r):
                    return 'not_started'
        except OSError:
            return None
    won = any(t.get('winningTeam') is True for t in d.get('AllyTeams') or [])
    return 'stopped' if d.get('gameEndedNormally') is False and not won else 'ok'


def _has_frame(src):
    """Whether a recording's stream has a game frame (NETMSG_KEYFRAME or NEWFRAME), read as a stream up to
    the first one (frames follow right after the start). `src` is a path or an open (gzipped) stream."""
    try:
        with (gzip.open(src, 'rb') if isinstance(src, str) else gzip.GzipFile(fileobj=src)) as f:
            buf = f.read(1 << 20)
            if len(buf) < 352:
                return False
            i = struct.unpack_from('<i', buf, 20)[0] + struct.unpack_from('<i', buf, 304)[0]
            while True:
                while i + 9 <= len(buf):
                    size = struct.unpack_from('<I', buf, i + 4)[0]
                    if size and buf[i + 8] in (1, 2):
                        return True
                    i += 8 + size
                more = f.read(1 << 20)
                if not more:
                    return False
                buf = buf[i:] + more
                i = 0
    except (OSError, EOFError, struct.error, gzip.BadGzipFile, zlib.error):
        return True     # unreadable: not marked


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
def assign_positions(players, positions, max_dist=600):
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
    """(positions, numbers) of a map (mp = a replay's 'Map') from BAR's own start position list, as last
    seen in a game on it, or ([], []) if none was seen. (map_pos is not needed any more.)"""
    return _map_meta_spots(mp.get('fileName') or '') or ([], [])


def replay_spots(detail, map_pos=None):
    """Who started on which numbered position: {player_key: index into positions}, positions, numbers.
    Only from the start position list BAR used in this game; without one, nothing."""
    spots = game_spots(detail)
    if not spots:
        return {}, [], []
    players = {}
    for t in detail.get('AllyTeams') or []:
        for pl in players_of(t) + ais_of(t):
            sp = start_pos(pl, t, detail.get('Map'))
            if sp:
                players[player_key(pl)] = (sp['x'], sp['z'])
    return assign_positions(players, spots[0]), spots[0], spots[1]


def start_pos(pl, team, mp):
    """Where a player started, or None if unknown. The replay keeps the last place a player clicked,
    even when BAR refused it (outside the team's start box). Such players are placed by the game itself
    at the start, somewhere in their box, and that place is not in the replay."""
    sp = pl.get('startPos')
    if not sp or not isinstance(sp.get('x'), (int, float)) or not isinstance(sp.get('z'), (int, float)):
        return None
    if sp.get('final'):
        return sp           # where BAR itself said the player spawned
    box = (team or {}).get('startBox') or {}
    W, H = ((mp or {}).get('width') or 0) * 512, ((mp or {}).get('height') or 0) * 512
    if W > 0 and H > 0 and all(isinstance(box.get(k), (int, float)) for k in ('left', 'top', 'right', 'bottom')):
        if box['left'] < box['right'] and box['top'] < box['bottom'] and not (
                box['left'] * W + 1 < sp['x'] < box['right'] * W - 1 and box['top'] * H + 1 < sp['z'] < box['bottom'] * H - 1):
            return None
    return sp


# ---------------------------------------------------------------- BAR's own start positions
# The lobby sends the start positions of the map to the game (option mapmetadata_startpos: zlib + base64
# JSON). For each lobby size (teams x players per team) it lists, per team, the spots in order; the game
# shows them numbered 1, 2, 3 ... per team. Only these are shown: where a game has no such list (older
# games, or no list for that lobby size), there are no numbered positions.
MAP_META_FILE = os.path.join(APP_DIR, 'map_startpos.json')
_OLD_START_POINTS = os.path.join(APP_DIR, 'start_points.json')     # from 1.5 (learned spots), not used now
_meta_lock = threading.Lock()
_map_meta = {}              # map file name -> that option, from the newest game seen on the map
_map_meta_time = {}         # map file name -> start time of that game
_meta_dirty = False
_meta_cache = {}            # option -> decoded JSON (or None)


def _decode_meta(raw):
    if not raw:
        return None
    if raw not in _meta_cache:
        data = None
        try:
            b = raw.replace('-', '+').replace('_', '/')
            data = json.loads(zlib.decompress(base64.b64decode(b + '=' * (-len(b) % 4))).decode('utf-8'))
        except (ValueError, zlib.error, UnicodeDecodeError):
            pass
        ok = isinstance(data, dict) and isinstance(data.get('positions'), dict) and isinstance(data.get('team'), list)
        _meta_cache[raw] = data if ok else None
    return _meta_cache[raw]


def _meta_config_spots(data, cfg):
    """(positions, numbers) of one lobby-size entry of the list, or None."""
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
    """The start positions BAR showed in this game (the entry for its number of teams and players per
    team), or None."""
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
    """A map's positions from BAR's list (its biggest two-team entry), if a game on it was seen."""
    with _meta_lock:
        raw = _map_meta.get(fn)
    data = _decode_meta(raw)
    if not data:
        return None
    cfgs = [c for c in data['team'] if isinstance(c, dict) and isinstance(c.get('playersPerTeam'), int)]
    cfgs.sort(key=lambda c: (c.get('teamCount') == 2, c['playersPerTeam']), reverse=True)
    for cfg in cfgs:
        r = _meta_config_spots(data, cfg)
        if r:
            return r
    return None


def _note_meta(store, times, detail):
    """Keep the map's list from the newest game. True if it changed."""
    fn = ((detail or {}).get('Map') or {}).get('fileName')
    raw = _meta_raw(detail)
    t = str((detail or {}).get('startTime') or '')
    if fn and raw and store.get(fn) != raw and t >= times.get(fn, '') and _decode_meta(raw):
        store[fn] = raw
        times[fn] = t
        return True
    return False


def record_meta(detail):
    """Remember the start position list of a game's map (called for every replay detail that is loaded)."""
    global _meta_dirty
    with _meta_lock:
        if _note_meta(_map_meta, _map_meta_time, detail):
            _meta_dirty = True


def load_map_meta():
    """Load the remembered lists; the first time, they are collected from the replay details already
    on disk. Runs in the background."""
    global _meta_dirty
    store, times, found = {}, {}, False
    try:
        with open(MAP_META_FILE, encoding='utf-8') as fh:
            saved = json.load(fh)
        store, times = saved['lists'], saved['times']
        found = isinstance(store, dict) and isinstance(times, dict)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    if not found:
        store, times = {}, {}
        try:
            names = os.listdir(DETAIL_CACHE_DIR)
        except OSError:
            names = []
        for name in names:
            if name.endswith('.json'):
                try:
                    with open(os.path.join(DETAIL_CACHE_DIR, name), encoding='utf-8') as fh:
                        d = json.load(fh)
                    _note_meta(store, times, d.get('data', d) if isinstance(d, dict) else None)
                except (OSError, ValueError, AttributeError):
                    pass
    try:
        os.remove(_OLD_START_POINTS)
    except OSError:
        pass
    with _meta_lock:
        for fn, raw in list(_map_meta.items()):      # games recorded meanwhile
            if _map_meta_time.get(fn, '') >= times.get(fn, ''):
                store[fn], times[fn] = raw, _map_meta_time[fn]
        _map_meta.clear()
        _map_meta.update(store)
        _map_meta_time.clear()
        _map_meta_time.update(times)
        _meta_dirty = _meta_dirty or not found
    save_map_meta()


def save_map_meta():
    global _meta_dirty
    with _meta_lock:
        if not _meta_dirty:
            return
        text = json.dumps({'lists': _map_meta, 'times': _map_meta_time}, separators=(',', ':'))
        _meta_dirty = False
    try:
        os.makedirs(APP_DIR, exist_ok=True)
        tmp = MAP_META_FILE + '.part'
        with open(tmp, 'w', encoding='utf-8') as fh:
            fh.write(text)
        os.replace(tmp, MAP_META_FILE)
    except OSError:
        pass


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
    # Right after the start BAR also sends where every team really spawned (see _StartReader).
    mp = {'scriptName': top.get('mapname') or ''}
    enrich_map_info(mp, map_pos if map_pos is not None else load_map_positions())
    W, H = (mp.get('width') or 0) * 512, (mp.get('height') or 0) * 512
    reader = _StartReader()
    stream_sz = demo_sz if demo_sz > 0 else len(raw) - hdr_size - script_sz
    last_t = None
    if stream_sz > 0:
        pos = hdr_size + script_sz
        end = min(len(raw), pos + stream_sz)
        while pos + 8 <= end:
            if reader.done and game_t > 0:
                break
            t, plen = struct.unpack_from('<fI', raw, pos)
            pos += 8
            if pos + plen > end:
                break
            last_t = t
            if plen > 0 and not reader.done:
                reader.packet(t, raw, pos, plen)
            pos += plen
    started_at = reader.started_at
    if game_t <= 0 and started_at is not None and last_t:
        game_t = int(max(0, last_t - started_at))
    start_pos, moved_boxes = reader.result(subs, W, H)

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

    for aid, b in moved_boxes.items():
        ally_boxes[aid] = _box_dict(b)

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

    return {
        '_local': True,
        '_parser': LOCAL_PARSER_VERSION,
        # the recording stopped before the game began: where everyone spawned is only in the server's
        # full recording of the same game (see fetch_starts)
        '_notStarted': started_at is None,
        '_gameId': None if re.fullmatch('0+', raw[280:296].hex()) else raw[280:296].hex(),
        'durationMs': max(0, game_t) * 1000,
        'preset': preset,
        'Map': mp,
        'AllyTeams': ally_teams,
        'gameSettings': {'mapmetadata_startpos': (subs.get('modoptions') or {}).get('mapmetadata_startpos') or ''},
    }


def _team_boxes(subs):
    """{team number: (left, top, right, bottom)} start boxes (0..1) from a start script."""
    out = {}
    for sec, kv in subs.items():
        m = re.fullmatch(r'team(\d+)', sec)
        if m:
            b = subs.get('allyteam' + (kv.get('allyteam') or '').strip()) or {}
            try:
                out[int(m.group(1))] = tuple(float(b[k]) for k in
                                             ('startrectleft', 'startrecttop', 'startrectright', 'startrectbottom'))
            except (KeyError, ValueError):
                pass
    return out


def _in_box(b, W, H, x, z):
    """BAR's own test (game_initial_spawn): a start position must lie inside the team's start box."""
    if not b or W <= 0 or H <= 0 or b[0] >= b[2] or b[1] >= b[3]:
        return True
    return b[0] * W + 1 < x < b[2] * W - 1 and b[1] * H + 1 < z < b[3] * H - 1


def _box_dict(b):
    return {'left': b[0], 'top': b[1], 'right': b[2], 'bottom': b[3]}


FINAL_STARTS_WAIT = 90      # seconds of game after the start in which BAR says where everyone spawned


class _StartReader:
    """Reads the start of a replay's demo stream, packet by packet: every start click (NETMSG_STARTPOS),
    the start of the game (NETMSG_STARTPLAYING with countdown 0), and the message BAR's game sends right
    after it (a NETMSG_LUAMSG 'startpos|team,x,y,z|...') with where every team really spawned, also players
    BAR placed itself. That message is used where it exists (BAR since about August 2026); older replays
    fall back to the last click BAR would have accepted."""

    def __init__(self):
        self.clicks, self.final, self.started_at, self.done = [], {}, None, False

    def packet(self, t, raw, pos, plen):
        mid = raw[pos]
        if self.started_at is None:
            if mid == 36 and plen >= 16:
                _m, _pn, tnum, _rd, x, _y, z = struct.unpack_from('<BBBBfff', raw, pos)
                x, z = round(x), round(z)       # the engine rounds start positions, then BAR checks them
                if x != 0 or z != 0:
                    self.clicks.append((tnum, x, z))
            elif mid == 4 and (plen < 5 or struct.unpack_from('<I', raw, pos + 1)[0] == 0):
                self.started_at = t
        elif mid == 50:
            i = raw.find(b'startpos|', pos, pos + plen)
            if i >= 0:
                for part in bytes(raw[i + 9:pos + plen]).decode('ascii', 'replace').split('|'):
                    f = part.strip('\x00 ').split(',')
                    try:
                        if len(f) == 4:
                            self.final[int(f[0])] = (round(float(f[1])), round(float(f[3])))
                    except ValueError:
                        pass
                self.done = True
        elif t > self.started_at + FINAL_STARTS_WAIT:
            self.done = True

    def result(self, subs, W, H):
        """({team: {'x', 'z'(, 'final')}}, {ally team: moved box}), see _real_starts."""
        fin = [(tnum, x, z) for tnum, (x, z) in self.final.items() if x > 0 and z > 0]
        starts, moved = _real_starts(subs, self.clicks + fin, W, H)
        for tnum, x, z in fin:
            starts[tnum] = {'x': x, 'z': z, 'final': True}
        return starts, moved


def _real_starts(subs, clicks, W, H):
    """Where each team really started, from its start clicks [(team, x, z), ...] in order.
    BAR can shuffle the start boxes between the ally teams (modoption teamffa_start_boxes_shuffle); the
    start script still names the old box then. So an ally team's real box is the one most of its players
    clicked inside. Returns ({team: {'x', 'z'}} the last click inside the real box,
    {ally team: (left, top, right, bottom)} for the ally teams whose box was moved)."""
    ally_of, boxes = {}, {}
    for sec, kv in subs.items():
        m = re.fullmatch(r'(team|allyteam)(\d+)', sec)
        if not m:
            continue
        try:
            if m.group(1) == 'team':
                ally_of[int(m.group(2))] = int(kv.get('allyteam', ''))
            else:
                boxes[int(m.group(2))] = tuple(float(kv[k]) for k in
                                               ('startrectleft', 'startrecttop', 'startrectright', 'startrectbottom'))
        except (KeyError, ValueError):
            pass
    # Boxes the host drew in the lobby (0..200 units) can stand in for the script's boxes
    candidates = dict(boxes)
    try:
        ov = (subs.get('modoptions') or {}).get('mapmetadata_startbox_override') or ''
        ov = json.loads(zlib.decompress(base64.urlsafe_b64decode(ov + '=' * (-len(ov) % 4)))) if ov else {}
        for i, b in enumerate(ov.get('startboxes') or []):
            pts = b.get('poly') or []
            if len(pts) == 2:
                xs, ys = sorted(p['x'] / 200 for p in pts), sorted(p['y'] / 200 for p in pts)
                candidates[('lobby', i)] = (xs[0], ys[0], xs[1], ys[1])
    except (ValueError, TypeError, KeyError, AttributeError, zlib.error):
        pass
    votes = {}
    for tnum in {c[0] for c in clicks}:
        a = ally_of.get(tnum)
        for b_a, b in candidates.items():
            if any(t == tnum and _in_box(b, W, H, x, z) for t, x, z in clicks):
                votes.setdefault(a, {}).setdefault(b_a, 0)
                votes[a][b_a] += 1
    moved = {}
    for a, v in votes.items():
        best = max(v, key=v.get)
        if a in boxes and v[best] > v.get(a, 0) and candidates[best] != boxes[a]:
            moved[a] = candidates[best]
    starts = {}
    for t, x, z in clicks:
        a = ally_of.get(t)
        if _in_box(moved.get(a) or boxes.get(a), W, H, x, z):
            starts[t] = {'x': x, 'z': z}
    return starts, moved


# ---------------------------------------------------------------- real start positions of online games
# The replay server keeps only the last start position each player clicked, also when BAR refused it.
# Every click is in the replay file, right at its start: so the first few hundred KB of it are read
# (not the whole file) to find the last click inside the box, where the player really started.
REAL_STARTS_VERSION = 5     # raise when fetch_real_starts changes, so games are read again


def needs_real_starts(detail):
    """Whether an online game has a player without a valid start position (and it was not looked up yet)."""
    if not detail or detail.get('_realStarts') == REAL_STARTS_VERSION:
        return False
    if detail.get('_local'):
        if not (detail.get('_notStarted') and detail.get('_gameId')):
            return False
    elif not detail.get('fileName'):
        return False
    if detail.get('_realStarts'):
        return True         # read with an older version: read again
    return any(not start_pos(pl, t, detail.get('Map'))      # refused, or never placed
               for t in detail.get('AllyTeams') or [] for pl in players_of(t) + ais_of(t))


def fetch_real_starts(detail, limit=4 << 20):
    """{'starts': {team number: {'x', 'z'}}, 'boxes': {ally team: box}}: the last start position inside
    the box per team, and the boxes BAR shuffled, read from the start of the replay file.
    None if the file can't be read."""
    url = DEMO_STORE + urllib.parse.quote(detail['fileName'])
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    mp = detail.get('Map') or {}
    W, H = (mp.get('width') or 0) * 512, (mp.get('height') or 0) * 512
    dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
    raw = bytearray()
    subs, pos, read, reader = None, None, 0, _StartReader()
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            while read < limit:
                chunk = r.read(32768)
                if not chunk:       # whole file read (a short game, or one stopped before it started)
                    break
                read += len(chunk)
                raw += dec.decompress(chunk)
                if subs is None:
                    if len(raw) < 352:
                        continue
                    if raw[:15] != b'spring demofile':
                        return None
                    hdr = struct.unpack_from('<i', raw, 20)[0]
                    script_sz = struct.unpack_from('<i', raw, 304)[0]
                    if len(raw) < hdr + script_sz:
                        continue
                    _top, subs = _parse_tdf_game(bytes(raw[hdr:hdr + script_sz]).decode('utf-8', 'replace'))
                    pos = hdr + script_sz
                while pos + 8 <= len(raw) and not reader.done:
                    t, plen = struct.unpack_from('<fI', raw, pos)
                    if pos + 8 + plen > len(raw):
                        break
                    pos += 8
                    if plen:
                        reader.packet(t, raw, pos, plen)
                    pos += plen
                if reader.done:
                    break
                if len(raw) > (2 << 20) and pos:            # keep only what is not read yet
                    del raw[:pos]
                    pos = 0
    except (OSError, ValueError, zlib.error, struct.error):
        return None
    if subs is None:
        return None
    starts, moved = reader.result(subs, W, H)
    return {'starts': starts, 'boxes': moved}


def fetch_starts(detail):
    """fetch_real_starts for an online game, and for a local recording that stopped before the game
    began: from the server's full recording of the same game ({} when the server has none)."""
    if not detail.get('_local'):
        return fetch_real_starts(detail)
    try:
        d = http_json(f"{API}/replays/{detail['_gameId']}")
    except Exception:
        return None         # server not reachable: tried again next time
    if not d.get('fileName') or not d.get('durationMs'):
        return {'starts': {}, 'boxes': {}}
    return fetch_real_starts({'fileName': d['fileName'], 'Map': detail.get('Map')})


def apply_real_starts(detail, starts):
    """Put the real start positions into a game's details (players whose last click BAR refused)."""
    boxes = starts.get('boxes') or {}
    starts = starts.get('starts') or {}
    for t in detail.get('AllyTeams') or []:
        b = boxes.get(t.get('allyTeamId'))
        if b:
            t['startBox'] = _box_dict(b)        # BAR gave this team another start box
        for pl in players_of(t) + ais_of(t):
            real = starts.get(pl.get('teamId'))
            if real and (real.get('final') or not start_pos(pl, t, detail.get('Map'))):
                pl['startPos'] = dict(real)     # also players an older version left without one
            elif pl.get('startPos') and not start_pos(pl, t, detail.get('Map')):
                pl['startPos'] = None           # never placed inside the box: BAR placed them itself
    detail['_realStarts'] = REAL_STARTS_VERSION
    return detail


# ---------------------------------------------------------------- BAR-Rewind
# BAR-Rewind (https://github.com/LuEklund/BAR-Rewind, GPL-2.0) is a program of its own, shipped in the
# folder 'bar-rewind' next to this one with its license and source. This app only starts it: it plays
# a replay backwards and lets you jump anywhere, after re-simulating it once in the background.
REWIND_OUT = os.path.join(APP_DIR, 'rewind')        # its parsed replays (.curves) and logs
REWIND_WORK = os.path.join(REWIND_OUT, 'work')      # BAR write folder for re-simulating (BAR's own stays untouched)


def rewind_dir():
    """The BAR-Rewind folder, or None when it is not there. The one inside the program file is copied
    next to the app's settings first (and again when it changed), so it keeps running when the app is
    closed: the program file's own folder is removed then."""
    if os.environ.get('BAR_REWIND_DIR'):
        d = os.environ['BAR_REWIND_DIR']
        return d if os.path.isfile(os.path.join(d, 'LICENSE')) else None
    src = resource_path('bar-rewind')
    if not os.path.isfile(os.path.join(src, 'LICENSE')):
        return None
    if not getattr(sys, 'frozen', False):
        return src
    dst = os.path.join(APP_DIR, 'bar-rewind')
    stamp = os.path.join(dst, '.copied-from')
    want = f'{APP_VERSION} {os.path.getsize(sys.executable)}'
    try:
        if _read_text(stamp) != want:
            shutil.rmtree(dst, ignore_errors=True)
            shutil.copytree(src, dst)
            with open(stamp, 'w', encoding='utf-8') as f:
                f.write(want)
        return dst
    except OSError:
        return src


def _read_text(path):
    try:
        with open(path, encoding='utf-8') as f:
            return f.read()
    except OSError:
        return None


def rewind_command(replay, action='replay'):
    """The command that re-simulates a replay once (cached) and plays it in BAR-Rewind ('replay'), or
    only re-simulates it ('parse'), or None."""
    d = rewind_dir()
    if not d:
        return None
    if IS_WIN:
        exe = os.path.join(d, 'bar-rewind-pipeline.exe')
        return [exe, action, replay] if os.path.isfile(exe) else None
    script = os.path.join(d, 'tools', 'pipeline.py')
    py = shutil.which('python3') if getattr(sys, 'frozen', False) else sys.executable
    return [py, script, action, replay] if py and os.path.isfile(script) else None


def rewind_env():
    return {**os.environ, 'BAR_REWIND_DATA': Paths.data or '', 'BAR_REWIND_OUT': REWIND_OUT,
            'BAR_REWIND_WORK': REWIND_WORK,
            'PYTHONUNBUFFERED': '1', 'PYTHONIOENCODING': 'utf-8'}


def rewind_progress(line):
    """(percent or None, text) for a progress line of BAR-Rewind."""
    m = re.search(r'(\d+):(\d\d) of (\d+):(\d\d) game time', line)
    if m:
        done, total = int(m[1]) * 60 + int(m[2]), int(m[3]) * 60 + int(m[4])
        return (min(100, done * 100 // total) if total else None), line
    return None, line


# ---------------------------------------------------------------- BAR-Rewind in the background
# Optional (off by default): the newest replays are re-simulated while nothing else uses BAR, one at
# a time and at the lowest CPU priority, so Rewind starts at once. Measured on a 15 minute 8v8: about
# 2 CPU cores, up to 4-5 GB of memory and 1 GB of temporary files for 1.5 minutes (longer on slower PCs).
REWIND_BG_CFG = os.path.join(APP_DIR, 'rewind_background.txt')
REWIND_BG_COUNT = 10                    # the newest replays that are prepared
REWIND_BG_MIN_FREE_GB = 6               # free memory needed to start one
REWIND_BG_WARN_RAM_GB = 16              # less memory in the PC: a warning when it is switched on
REWIND_CACHE_LIMIT = 2 << 30            # prepared replays kept (about 25-80 MB each)
REWIND_FAILED = os.path.join(REWIND_OUT, 'failed.txt')
IDLE_PRIORITY = 0x00000040              # IDLE_PRIORITY_CLASS: Windows runs it only when nothing else wants the CPU


REWIND_BG_BAR_CFG = os.path.join(APP_DIR, 'rewind_background_bar.txt')
REWIND_BG_SETTLE = 180                  # seconds a replay file must be unchanged: BAR writes the one being played


def rewind_bg_enabled():
    return _read_text(REWIND_BG_CFG) == '1'


def set_rewind_bg(on):
    try:
        with open(REWIND_BG_CFG, 'w', encoding='utf-8') as f:
            f.write('1' if on else '0')
    except OSError:
        pass


def rewind_bg_with_bar():
    """Whether the background preparation goes on while BAR runs (on unless switched off)."""
    return _read_text(REWIND_BG_BAR_CFG) != '0'


def set_rewind_bg_with_bar(on):
    try:
        with open(REWIND_BG_BAR_CFG, 'w', encoding='utf-8') as f:
            f.write('1' if on else '0')
    except OSError:
        pass


def memory_gb():
    """(total, available) memory of this PC in GB, or (None, None)."""
    try:
        if IS_WIN:
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [('len', ctypes.c_ulong), ('load', ctypes.c_ulong), ('total', ctypes.c_ulonglong),
                            ('avail', ctypes.c_ulonglong), ('tpage', ctypes.c_ulonglong), ('apage', ctypes.c_ulonglong),
                            ('tvirt', ctypes.c_ulonglong), ('avirt', ctypes.c_ulonglong), ('aext', ctypes.c_ulonglong)]
            m = MS()
            m.len = ctypes.sizeof(MS)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                return None, None
            return m.total / 2 ** 30, m.avail / 2 ** 30
        info = {}
        with open('/proc/meminfo', encoding='utf-8') as f:
            for line in f:
                k, v = line.split(':', 1)
                info[k] = int(v.split()[0]) * 1024
        return info['MemTotal'] / 2 ** 30, info.get('MemAvailable', 0) / 2 ** 30
    except (OSError, ValueError, KeyError, AttributeError):
        return None, None


def rewind_curves(replay):
    return os.path.join(REWIND_OUT, 'curves', os.path.splitext(os.path.basename(replay))[0] + '.curves')


def import_rewind_file(curves, replay):
    """Takes a shared Rewind file (.curves) for a replay; whether it is one. One already there is kept."""
    try:
        with open(curves, 'rb') as f:
            if f.read(4) not in (b'BRCP', b'BRC1'):
                return False
    except OSError:
        return False
    if not rewind_ready(replay):
        dst = rewind_curves(replay)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(curves, dst + '.part')
        os.replace(dst + '.part', dst)
    return True


def show_in_folder(path):
    """Opens the file manager at a file, the file selected where the system can."""
    if os.name == 'nt':
        subprocess.Popen(['explorer', '/select,', os.path.normpath(path)])
    else:
        subprocess.Popen(['xdg-open', os.path.dirname(path)])


def rewind_ready(replay):
    """Whether a replay is already prepared for BAR-Rewind."""
    try:
        with open(rewind_curves(replay), 'rb') as f:
            return f.read(4) in (b'BRCP', b'BRC1')
    except OSError:
        return False


_ready_seen = {}    # curves file -> (mtime, ready)


def rewind_ready_names():
    """File names (without .sdfz) of the replays prepared for BAR-Rewind."""
    d = os.path.join(REWIND_OUT, 'curves')
    out = set()
    try:
        names = [n for n in os.listdir(d) if n.endswith('.curves')]
    except OSError:
        return out
    for n in names:
        f = os.path.join(d, n)
        try:
            mtime = os.path.getmtime(f)
        except OSError:
            continue
        seen = _ready_seen.get(f)
        if not seen or seen[0] != mtime:
            try:
                with open(f, 'rb') as fh:
                    ok = fh.read(4) in (b'BRCP', b'BRC1')
            except OSError:
                ok = False
            seen = _ready_seen[f] = (mtime, ok)
        if seen[1]:
            out.add(n[:-len('.curves')])
    return out


def rewind_name(replay):
    """The name a replay is prepared under: its own, or that of the server's full recording that replaces
    it (see complete_replay)."""
    full = _complete.get(replay) or replay
    return os.path.splitext(os.path.basename(full))[0]


def _rewind_failed():
    return set((_read_text(REWIND_FAILED) or '').splitlines())


def mark_rewind_failed(replay):
    try:
        os.makedirs(REWIND_OUT, exist_ok=True)
        with open(REWIND_FAILED, 'a', encoding='utf-8') as f:
            f.write(os.path.basename(replay) + '\n')
    except OSError:
        pass


def newest_replays(n=REWIND_BG_COUNT):
    try:
        files = [os.path.join(Paths.demos, f) for f in os.listdir(Paths.demos) if f.lower().endswith('.sdfz')]
    except (OSError, TypeError):
        return []
    files.sort(key=lambda p: os.path.getmtime(p) if os.path.exists(p) else 0, reverse=True)
    return files[:n]


def rewind_bg_next():
    """The next of the newest replays that still needs preparing (its engine installed), or None.
    Recordings that stopped before the game began (only the lobby) are skipped."""
    failed = _rewind_failed()
    for replay in newest_replays():
        if rewind_ready(replay) or os.path.basename(replay) in failed:
            continue
        try:
            if time.time() - os.path.getmtime(replay) < REWIND_BG_SETTLE:
                continue                # maybe still being recorded: a game in BAR right now
        except OSError:
            continue
        if not replay_has_frames(replay):
            mark_rewind_failed(replay)
            continue
        if find_engine(replay_engine_version(replay)):
            return replay
    return None


def start_rewind_bg(replay, log):
    """Starts re-simulating `replay` at the lowest priority, output to `log`; the Popen, or None."""
    cmd = rewind_command(replay, 'parse')
    if not cmd:
        return None
    os.makedirs(REWIND_OUT, exist_ok=True)
    if IS_WIN:
        kw = {'creationflags': NO_WINDOW | IDLE_PRIORITY}
    else:
        kw = {'start_new_session': True, 'preexec_fn': lambda: os.nice(19)}
    with open(log, 'w', encoding='utf-8') as out:
        return subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                env=rewind_env(), **kw)


def stop_rewind_bg(proc):
    """Stops a background re-simulation with its engine, and removes what it left in BAR's folder:
    the dump widget would otherwise record the next replay watched in BAR."""
    try:
        if proc.poll() is None:
            if IS_WIN:
                subprocess.run(['taskkill', '/T', '/F', '/PID', str(proc.pid)], capture_output=True,
                               timeout=20, creationflags=NO_WINDOW)
            else:
                # the engine runs in a session of its own: stop it by its parent first
                subprocess.run(['pkill', '-9', '-P', str(proc.pid)], capture_output=True, timeout=20)
                os.killpg(proc.pid, 9)
            proc.wait(timeout=20)
    except (OSError, subprocess.SubprocessError):
        pass
    cleanup_rewind_files()


def _process_tree(pid):
    """`pid` and all processes started below it."""
    children = {}
    try:
        if IS_WIN:
            import ctypes
            from ctypes import wintypes

            class PE(ctypes.Structure):
                _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD), ('th32ProcessID', wintypes.DWORD),
                            ('th32DefaultHeapID', ctypes.c_size_t), ('th32ModuleID', wintypes.DWORD),
                            ('cntThreads', wintypes.DWORD), ('th32ParentProcessID', wintypes.DWORD),
                            ('pcPriClassBase', ctypes.c_long), ('dwFlags', wintypes.DWORD),
                            ('szExeFile', ctypes.c_char * 260)]
            k = ctypes.windll.kernel32
            k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
            snap = k.CreateToolhelp32Snapshot(0x2, 0)       # TH32CS_SNAPPROCESS
            e = PE()
            e.dwSize = ctypes.sizeof(PE)
            ok = k.Process32First(snap, ctypes.byref(e))
            while ok:
                children.setdefault(e.th32ParentProcessID, []).append(e.th32ProcessID)
                ok = k.Process32Next(snap, ctypes.byref(e))
            k.CloseHandle(snap)
        else:
            for d in os.listdir('/proc'):
                if d.isdigit():
                    try:
                        with open(f'/proc/{d}/stat', encoding='utf-8', errors='replace') as f:
                            ppid = int(f.read().rsplit(')', 1)[1].split()[1])
                        children.setdefault(ppid, []).append(int(d))
                    except (OSError, ValueError, IndexError):
                        pass
    except (OSError, AttributeError):
        pass
    out, todo = [], [pid]
    while todo:
        p = todo.pop()
        if p in out:
            continue
        out.append(p)
        todo += children.get(p, [])
    return out


def freeze_rewind_bg(proc, frozen):
    """Freezes (True) or thaws (False) a background re-simulation with its engine: frozen it takes no
    CPU and keeps its progress, but keeps its memory."""
    tree = _process_tree(proc.pid)
    if IS_WIN:
        import ctypes
        nt, k = ctypes.windll.ntdll, ctypes.windll.kernel32
        k.OpenProcess.restype = ctypes.c_void_p
        for pid in tree:
            h = k.OpenProcess(0x0800, False, pid)          # PROCESS_SUSPEND_RESUME
            if h:
                (nt.NtSuspendProcess if frozen else nt.NtResumeProcess)(ctypes.c_void_p(h))
                k.CloseHandle(ctypes.c_void_p(h))
    else:
        import signal
        for pid in tree:
            try:
                os.kill(pid, signal.SIGSTOP if frozen else signal.SIGCONT)
            except OSError:
                pass


def cleanup_rewind_files():
    names = []
    # its own write folder, and BAR's (where versions before it left them)
    for data in (REWIND_WORK, Paths.data):
        if not data:
            continue
        names += [os.path.join(data, 'LuaUI', 'Widgets', n) for n in ('dump_replay.lua', 'dump_replay_eco.lua')]
        names += [os.path.join(data, 'LuaUI', 'Config', n) for n in
                  ('bardump.request', 'bardump.jsonl', 'bardump.bin', 'bardump_eco.bin', 'bardump_view.bin')]
    d = os.path.join(REWIND_OUT, 'curves')
    if os.path.isdir(d):
        names += [os.path.join(d, n) for n in os.listdir(d) if not n.endswith('.curves')]
    for n in names:
        try:
            os.remove(n)
        except OSError:
            pass


def trim_rewind_cache():
    """Deletes the oldest prepared replays above REWIND_CACHE_LIMIT, never those of the newest replays."""
    d = os.path.join(REWIND_OUT, 'curves')
    try:
        files = [os.path.join(d, n) for n in os.listdir(d) if n.endswith('.curves')]
    except OSError:
        return
    keep = {os.path.normcase(rewind_curves(r)) for r in newest_replays()}
    files.sort(key=os.path.getmtime)
    total = sum(os.path.getsize(f) for f in files)
    for f in files:
        if total <= REWIND_CACHE_LIMIT:
            break
        if os.path.normcase(f) in keep:
            continue
        try:
            size = os.path.getsize(f)
            os.remove(f)
            total -= size
        except OSError:
            pass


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


def replay_has_frames(path):
    """Whether a recording holds the game itself. BAR writes the length into the header only when the
    game ends normally; without it the stream is searched for a frame (keyframe or new frame packet)."""
    if replay_length_seconds(path) > 0:
        return True
    try:
        with gzip.open(path, 'rb') as f:
            b = f.read()
        head = struct.unpack_from('<i', b, 20)[0]
        i = head + struct.unpack_from('<i', b, 304)[0]
        while i + 8 <= len(b):
            size = struct.unpack_from('<I', b, i + 4)[0]
            i += 8
            if size and i < len(b) and b[i] in (1, 2):      # NETMSG_KEYFRAME, NETMSG_NEWFRAME
                return True
            i += size
    except (OSError, EOFError, struct.error, gzip.BadGzipFile, zlib.error):
        pass
    return False


_complete = {}      # recording without the game -> the server's full one (None: it has none), this session


def complete_replay(path, say=None):
    """`path`, or, when that recording stopped before the game began (BAR closed in the lobby, a crash),
    the server's full recording of the same game, downloaded next to it. None when there is none;
    raises when the server cannot be asked."""
    if path in _complete and (_complete[path] is None or os.path.isfile(_complete[path])):
        return _complete[path]
    if replay_has_frames(path):
        return path
    gid = replay_game_id(path)
    if not gid:
        return None
    d = http_json(f'{API}/replays/{gid}')
    name = d.get('fileName') if d.get('durationMs') else None
    if not name:
        _complete[path] = None
        return None
    full = os.path.join(os.path.dirname(path) or Paths.demos, name)
    if not os.path.isfile(full):
        text = 'This recording stopped before the game began: downloading the full one'
        if say:
            say(text + '…', step=1)
        download_file(DEMO_STORE + q(name), full,
                      say.bytes(text, 1) if say is not None and hasattr(say, 'bytes') else None)
    _complete[path] = full if replay_has_frames(full) else None
    return _complete[path]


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
    if kind == 'local':
        full = complete_replay(replay, say)
        if not full:
            raise RuntimeError('This recording stopped before the game began, and the BAR server has no '
                               'full recording of this game.')
        replay = full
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
