"""PRO Replay Player
- Window with drop zone and a list of your own replays
- Online search in the BAR replay database (player, map, mode) with OS ratings and download
- Missing engine, map and game version are downloaded automatically before playback
Runs on Windows and Linux (Python 3.10+, PySide6)."""
import argparse
import datetime
import os
import sys
import traceback

import core
from core import Paths


def log_error(text):
    try:
        with open(core.LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(f'{datetime.datetime.now():%Y-%m-%dT%H:%M:%S}  {text}\n')
    except OSError:
        pass


def ask_for_bar_folder():
    from PySide6.QtWidgets import QMessageBox, QFileDialog
    where = "the one that contains the 'data' folder" if core.IS_WIN else \
        "BAR's data folder, the one that contains the 'engine' folder (often ~/.local/state/Beyond All Reason)"
    QMessageBox.information(None, core.APP_NAME,
                            'Beyond All Reason could not be found automatically.\n\n'
                            f'Please select your Beyond All Reason folder ({where}).')
    while True:
        path = QFileDialog.getExistingDirectory(None, 'Select your Beyond All Reason folder')
        if not path:
            return None
        d = core.data_dir_of(path)
        if d:
            core.save_bar_path(path)
            return d
        QMessageBox.warning(None, core.APP_NAME, f"No 'engine' folder found in:\n{path}\n\n"
                                                 'Please pick the Beyond All Reason folder.')


def main():
    ap = argparse.ArgumentParser(prog='pro-replay-player')
    ap.add_argument('--play', metavar='REPLAY', help=argparse.SUPPRESS)   # internal: background play process
    ap.add_argument('--dry-run', action='store_true', help='only show what a replay needs')
    ap.add_argument('files', nargs='*', help='.sdfz replays to play')
    args = ap.parse_args()

    if args.play:
        d = core.find_data_dir()
        if not d:
            return 2
        Paths.set(d)
        import play
        try:
            return play.play(args.play)
        except Exception:
            log_error(traceback.format_exc())
            return 1

    if args.dry_run:
        d = core.find_data_dir()
        if not d:
            print('Beyond All Reason not found.')
            return 1
        Paths.set(d)
        for f in args.files:
            v = core.replay_engine_version(f)
            e = core.find_engine(v)
            game, mapname = core.replay_script_info(f)
            print(f'Replay:  {f}\nVersion: {v}\nEngine:  {e or "missing (will be downloaded)"}\n'
                  f'Game:    {game}\nMap:     {mapname}')
        return 0

    if not core.IS_WIN:
        if not os.environ.get('QT_QPA_PLATFORM') and os.environ.get('DISPLAY'):
            os.environ['QT_QPA_PLATFORM'] = 'xcb'
        os.environ.setdefault('QT_WAYLAND_DISABLED_INTERFACES', 'xdg_session_manager_v1')

    import play
    play.repair_replay_buttons(only_if_orphaned=True)   # in case a replay of version <= 1.2 was killed
    import gui
    app = gui.setup_app()

    def hook(t, v, tb):
        text = ''.join(traceback.format_exception(t, v, tb))
        log_error(text)
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.critical(None, core.APP_NAME, f'Unexpected error:\n\n{v}\n\nDetails are in:\n{core.LOG_FILE}')
    sys.excepthook = hook

    d = core.find_data_dir() or ask_for_bar_folder()
    if not d:
        return 0
    Paths.set(d)
    try:
        play.fix_replay_buttons_once(d)     # housekeeping only: never keeps the app from starting
    except Exception:
        log_error(traceback.format_exc())
    return gui.run(args.files)


if __name__ == '__main__':
    sys.exit(main())
