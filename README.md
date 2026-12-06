<img src="docs/logo.png" width="96" align="right" alt="">

# PRO Replay Player

A replay browser and player for [Beyond All Reason](https://www.beyondallreason.info/) (BAR), for Windows and Linux.

![PRO Replay Player](docs/screenshot.png)

## Features

- **My Replays** – all replays on your PC with mode, map, duration and your result (Won / Lost and OS).
  Filter by date range and map. Drag & drop `.sdfz` files to play them.
- **Search Online** – find replays on the BAR replay server by player (several at once), map, mode and date,
  then download and play them with one click. With a map chosen you can also search for games where
  the player started on a certain position.
- **Map preview** – map picture with everyone's start position, teams and OS. Where BAR suggests start
  positions, they are numbered per team as in the game, with each player's position in the team list.
- **Plays any replay** – the right engine, map and game version are downloaded automatically
  (with a progress bar, also in the Windows taskbar).
- **Seek in replays** – an in-game timeline-widget to jump forward to any point of the replay.
  Ctrl + drag moves it, Ctrl + mouse wheel resizes it.
- **Leaves your BAR setup alone** – settings that older engines change are backed up before
  a replay and restored afterwards. The timeline widget only exists while the replay runs.

## Download

Get the latest version from the [Releases](../../releases) page:

- **Windows:** `PRO Replay Player.exe` – just start it, nothing to install.
- **Linux:** `PRO-Replay-Player-Linux.zip` – see below.

The app finds BAR's data folder by itself. If it can't, it asks for it once.

## Linux

1. Install Python 3.10+ and 7-Zip (for downloaded engines):
   - Ubuntu/Debian: `sudo apt install python3 python3-pip p7zip-full`
   - Arch: `sudo pacman -S python python-pip p7zip`
2. Install the GUI library once: `pip install --user -r requirements.txt`
   (or on Debian/Ubuntu: `sudo apt install python3-pyside6.qtwidgets`)
3. Start: `./pro-replay-player.sh`

BAR's data folder is normally `~/.local/state/Beyond All Reason`.
Caches and settings are kept in `~/.local/share/pro-replay-player`.

## Run from source / build

```
pip install -r requirements.txt
python main.py
```

Build the Windows exe (needs `pip install pyinstaller`): run `build-windows.ps1`.

## Where things are stored

- Windows: `%LOCALAPPDATA%\BAR-ReplayPlayer`
- Linux: `~/.local/share/pro-replay-player`

## Notes

This is a community tool and not an official part of Beyond All Reason.
It uses the public BAR replay API (`api.bar-rts.com`) and BAR's own downloader.

## License

[MIT](LICENSE)
