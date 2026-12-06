"""Plays a replay while protecting the user's BAR settings (runs in its own background process).

Older engines / game versions rewrite springsettings.cfg and LuaUI/Config in the shared data folder,
and the current game can then crash while loading. So: back up before, restore after.
The in-game seek widget is written to LuaUI/Widgets only while the replay runs."""
import os
import re
import shutil
import subprocess
import tempfile

import core
from core import Paths


def _fix_particles(cfg_file):
    # BAR sometimes multiplies MaxParticles/MaxNanoParticles by 1.5 on start. Runaway values make the
    # game crash at "Loading LuaRules" (Fire & Smoke GL4). Reset absurd values before playing.
    if not os.path.isfile(cfg_file):
        return
    with open(cfg_file, encoding='utf-8', errors='surrogateescape') as f:
        lines = f.read().splitlines()
    changed = False
    for i, line in enumerate(lines):
        m = re.match(r'^MaxParticles\s*=\s*(\d+)', line)
        if m and int(m.group(1)) > 200000:
            lines[i] = 'MaxParticles = 33750'
            changed = True
        m = re.match(r'^MaxNanoParticles\s*=\s*(\d+)', line)
        if m and int(m.group(1)) > 120000:
            lines[i] = 'MaxNanoParticles = 20250'
            changed = True
    if changed:
        with open(cfg_file, 'w', encoding='utf-8', errors='surrogateescape') as f:
            f.write('\n'.join(lines) + '\n')


def started_file():
    return os.path.join(Paths.data, 'LuaUI', 'Config', 'bar_replay_seek_started.txt')


def _rm(*paths):
    for p in paths:
        try:
            os.remove(p)
        except OSError:
            pass


REPLAY_BUTTONS_MARK = os.path.join(core.APP_DIR, 'replay_buttons_original.txt')
_RB = r'(\["Replay buttons"\]\s*=\s*)(\d+)'


def _read(path):
    with open(path, encoding='utf-8', errors='surrogateescape') as f:
        return f.read()


def _write(path, text):
    with open(path, 'w', encoding='utf-8', errors='surrogateescape') as f:
        f.write(text)


def _set_replay_buttons(widget_cfg, value):
    """Set BAR's "Replay buttons" entry in BYAR.lua to value (0 = off)."""
    try:
        wc = _read(widget_cfg)
        wc2 = re.sub(_RB, lambda m: m.group(1) + str(value), wc)
        if wc2 != wc:
            _write(widget_cfg, wc2)
    except OSError:
        pass


def _enable_seek_widget(widget_cfg):
    """Our widget must be switched on, even if BAR has it stored as off (0) in its widget list.
    (BAR's own "Replay buttons" are not touched here: the widget says it replaces them, so BAR itself
    switches them off while it runs and back on once it is gone.)"""
    if not os.path.isfile(widget_cfg):
        return
    try:
        wc = _read(widget_cfg)
        wc2 = re.sub(r'(\["PRO Replay Player Seek"\]\s*=\s*)0\b', r'\g<1>999', wc)
        if wc2 != wc:
            _write(widget_cfg, wc2)
    except OSError:
        pass


def _bar_running():
    """Whether a BAR game/lobby (spring) is running right now."""
    try:
        if os.name == 'nt':
            r = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq spring.exe', '/NH'], capture_output=True,
                               text=True, errors='replace', timeout=10, creationflags=0x08000000)
            if r.returncode != 0 or not r.stdout:
                return True     # tasklist gave no answer: unknown
            return 'spring.exe' in r.stdout.lower()
        return subprocess.run(['pgrep', '-x', 'spring'], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return True     # unknown: better not touch BAR's files


REPLAY_BUTTONS_FIXED = os.path.join(core.APP_DIR, 'replay_buttons_fixed.txt')


def fix_replay_buttons_once(data_dir):
    """Versions up to 1.2 switched BAR's "Replay buttons" off in BYAR.lua during a replay. If BAR was
    running at the same time, it could save that off-state for good. Switch them back on, once."""
    if os.path.isfile(REPLAY_BUTTONS_FIXED) or _bar_running():
        return      # (a running BAR would write its own copy back when it quits: try again next time)
    widget_cfg = os.path.join(data_dir, 'LuaUI', 'Config', 'BYAR.lua')
    try:
        wc = _read(widget_cfg)
        if not re.search(r'\[?"?Replay buttons"?\]?\s*=\s*"', wc):     # not switched off by a replacing widget
            wc2 = re.sub(r'(\["Replay buttons"\]\s*=\s*)0\b', r'\g<1>1', wc)
            if wc2 != wc:
                _write(widget_cfg, wc2)
        os.makedirs(core.APP_DIR, exist_ok=True)
        _write(REPLAY_BUTTONS_FIXED, 'done\n')
    except OSError:
        pass


def _alive(pid):
    if pid == os.getpid():
        return True
    if os.name == 'nt':
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return code.value == 259                     # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


def repair_replay_buttons(only_if_orphaned=False):
    """Put BAR's "Replay buttons" back to the value it had before our replay changed it.
    only_if_orphaned: leave it alone while the replay that changed it is still running."""
    try:
        lines = _read(REPLAY_BUTTONS_MARK).split('\n')
        value, widget_cfg = int(lines[0]), lines[1]
        pid = int(lines[2]) if len(lines) > 2 and lines[2].strip() else 0
    except (OSError, ValueError, IndexError):
        return
    if only_if_orphaned and pid and pid != os.getpid() and _alive(pid):
        return
    if os.path.isfile(widget_cfg):
        _set_replay_buttons(widget_cfg, value)
    _rm(REPLAY_BUTTONS_MARK)


def play(replay):
    engine = core.find_engine(core.replay_engine_version(replay))
    if not engine:
        return 2
    data = Paths.data
    settings = os.path.join(data, 'springsettings.cfg')
    lua_config = os.path.join(data, 'LuaUI', 'Config')
    _fix_particles(settings)

    backup = tempfile.mkdtemp(prefix='pro-replay-player-backup-')
    backup_cfg = os.path.join(backup, 'LuaUIConfig')
    if os.path.isfile(settings):
        shutil.copy2(settings, backup)
    if os.path.isdir(lua_config):
        shutil.copytree(lua_config, backup_cfg)

    widget_cfg = os.path.join(lua_config, 'BYAR.lua')
    _enable_seek_widget(widget_cfg)

    # Jumping forward uses the engine's "skip"; jumping back writes a request file and quits,
    # and the replay is restarted and skipped to that time.
    widget_dir = os.path.join(data, 'LuaUI', 'Widgets')
    widget_file = os.path.join(widget_dir, 'bar_replay_player_seek.lua')
    seek_config = os.path.join(lua_config, 'bar_replay_seek.txt')
    seek_request = os.path.join(lua_config, 'bar_replay_seek_request.txt')
    # Position/size of the widget (Ctrl + drag = move, Ctrl + wheel = size) is kept next to this app,
    # because BAR's LuaUI config is put back to its original state after every replay.
    seek_layout = os.path.join(lua_config, 'bar_replay_seek_layout.txt')
    seek_started = started_file()     # written by the widget once the game has loaded
    length = core.replay_length_seconds(replay)
    try:
        os.makedirs(widget_dir, exist_ok=True)
        os.makedirs(lua_config, exist_ok=True)
        with open(core.resource_path('seek_widget.lua'), encoding='utf-8') as f:
            lua = f.read()
        with open(widget_file, 'w', encoding='utf-8', newline='\n') as f:
            f.write(lua)
        target = 0
        while True:
            _rm(seek_request, seek_started)
            with open(seek_config, 'w', encoding='utf-8', newline='\n') as f:
                f.write(f'length={length}\ntarget={target}\n')
            if os.path.isfile(core.SEEK_LAYOUT):
                try:
                    shutil.copyfile(core.SEEK_LAYOUT, seek_layout)
                except OSError:
                    pass
            subprocess.run(core.launch_command(engine, replay), cwd=engine)
            if os.path.isfile(seek_layout):
                try:
                    shutil.copyfile(seek_layout, core.SEEK_LAYOUT)
                except OSError:
                    pass
            if not os.path.isfile(seek_request):
                break
            with open(seek_request, encoding='utf-8', errors='replace') as f:
                m = re.search(r'restart=(\d+)', f.read())
            if not m:
                break
            target = int(m.group(1))
    finally:
        _rm(widget_file, seek_config, seek_request, seek_layout, seek_started)
        b = os.path.join(backup, 'springsettings.cfg')
        if os.path.isfile(b):
            shutil.copy2(b, settings)
        if os.path.isdir(backup_cfg):
            # Remove files the replay created, then put the originals back.
            for root, _dirs, files in os.walk(lua_config):
                for fn in files:
                    full = os.path.join(root, fn)
                    if not os.path.exists(os.path.join(backup_cfg, os.path.relpath(full, lua_config))):
                        _rm(full)
            shutil.copytree(backup_cfg, lua_config, dirs_exist_ok=True)
        shutil.rmtree(backup, ignore_errors=True)
        repair_replay_buttons()
    return 0
