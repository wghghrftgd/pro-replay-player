"""PRO Replay Player - shared logic (no GUI): paths, replay files, engines, online API, labels."""
import gzip
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import urllib.parse
import urllib.request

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
MAP_CACHE_DIR = os.path.join(APP_DIR, 'mapcache')
ICON_DIR = os.path.join(APP_DIR, 'icons')
USERS_CACHE = os.path.join(APP_DIR, 'players.txt')
MAPS_CACHE = os.path.join(APP_DIR, 'maps.txt')
MAP_POS_CACHE = os.path.join(APP_DIR, 'map_positions.json')
SEEK_LAYOUT = os.path.join(APP_DIR, 'seek_layout.txt')
MYNAME_FILE = os.path.join(APP_DIR, 'myname.txt')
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


def replay_file_info(path):
    """Date, map and engine version from the file name (date falls back to the file time)."""
    name = os.path.splitext(os.path.basename(path))[0]
    m = re.match(r'^(\d{4})-(\d{2})-(\d{2})_(\d{2})-(\d{2})-\d{2}-\d+_(.+)_([^_]+)$', name)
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
    for e in all_e:
        n = os.path.basename(e)
        if n == 'recoil_' + version or n == version:
            return e
    short = version.split()[0]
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
    if not e or not e['pos']:
        return [], []
    pos, W, H = e['pos'], e['w'], e['h']
    if W > 0 and H > 0:     # some maps list a broken position outside the map
        pos = [p for p in pos if 0 <= p['x'] <= W and 0 <= p['z'] <= H]
    if len(pos) < 4:        # duel maps: two spots, numbers say nothing there
        return [], []
    return pos, position_numbers(pos, W, H)


def replay_spots(detail, map_pos):
    """Who started on which numbered position: {player_key: index into positions}, positions, numbers."""
    pos, nums = map_spots(map_pos, detail.get('Map') or {})
    if not pos:
        return {}, pos, nums
    players = {}
    for t in detail.get('AllyTeams') or []:
        for pl in players_of(t) + ais_of(t):
            sp = pl.get('startPos')
            if sp and sp.get('x') is not None and sp.get('z') is not None:
                players[player_key(pl)] = (sp['x'], sp['z'])
    return assign_positions(players, pos), pos, nums


def is_ai_name(name, user_id):
    return not user_id and bool(re.fullmatch(r'\[[^\]]*\]', name or ''))


# ---------------------------------------------------------------- your own BAR name
def my_name():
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
    if name:
        try:
            open(MYNAME_FILE, 'w', encoding='utf-8').write(name)
        except OSError:
            pass
    elif os.path.isfile(MYNAME_FILE):
        name = open(MYNAME_FILE, encoding='utf-8-sig').read().strip()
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


def download_content(game, mapname, say):
    prds = [os.path.join(e, PR_DOWNLOADER) for e in sorted(engines(), reverse=True)]
    prds = [p for p in prds if os.path.isfile(p)]
    if not prds:
        say('Note: pr-downloader not found, map and game version are not checked.')
        return
    env = dict(os.environ, PRD_HTTP_SEARCH_URL=FIND_URL, PRD_RAPID_USE_STREAMER='false',
               PRD_RAPID_REPO_MASTER=REPO_MASTER)
    args = [prds[0], '--filesystem-writepath', Paths.data]
    if game:
        args += ['--download-game', game]
    if mapname:
        args += ['--download-map', mapname]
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
            say('Downloading map & game version', min(pct, 100), fmt_mb(done, total), 3)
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
    if not find_engine(ver):
        install_engine(ver, say)
    game, mapname = replay_script_info(replay)
    if game or mapname:
        say(f'Checking map ({mapname}) and game version…', step=3)
        download_content(game, mapname, say)
    return replay
