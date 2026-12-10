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
- **Rewind** – play a replay backwards and jump anywhere, forward and back, with
  [BAR-Rewind](https://github.com/LuEklund/BAR-Rewind). Optionally prepared in the background.
  See [Rewind](#rewind) below.
- **Incomplete recordings** – if your recording stopped before the game began (BAR closed in the lobby,
  a crash), Play uses the BAR server's full recording of the same game instead (downloaded automatically).
- **Leaves your BAR setup alone** – settings that older engines change are backed up before
  a replay and restored afterwards. The timeline widget only exists while the replay runs.

## Rewind

The **Play with Rewind** button (My Replays) plays the selected replay in BAR-Rewind: you can play it backwards,
at any speed, and jump to any point – also back in time, which normal BAR replays cannot do.

**How it works:** BAR cannot run a replay backwards. So the replay is first re-simulated once, invisibly,
at full speed, and everything that happens (units, shots, terrain, economy, …) is recorded. BAR-Rewind
then plays that recording in BAR, forwards or backwards. The recording is kept, so the next Rewind of the
same replay starts at once.

Rewind is part of the Windows version; the Linux package does not include it yet (there the button and
the checkbox are not shown).

- **The first time takes a while:** about 1.5 minutes for a 15 minute game on a fast PC, longer on slower
  PCs. The progress is shown in the status line.
- **Stored losslessly packed**, about 25–120 MB per game (4–5 times smaller than BAR-Rewind's own files).
- **Marks in the list:** replays that are ready show a blue **↺ Rewind** badge next to the map name;
  the one being prepared shows its progress (e.g. **↺ 43 %**).
- **Double-click or drag & drop** a replay that is ready, and it opens in Rewind. A replay that is not
  ready plays normally on double-click; on drag & drop the app asks whether to play it or Rewind it.

### Sharing a replay with its Rewind file

The prepared recording is a file of its own (`.curves`). Share it together with the replay, and the other
person can Rewind at once, without preparing it:

- **Find it:** select the replay and click **Share Rewind file**, or right-click the replay and choose
  **Show Rewind file**. The folder opens with the file selected.
- **Use it:** drop the replay (`.sdfz`) and its Rewind file (`.curves`) into the app together. The app keeps
  the Rewind file and starts Rewind right away. (A Rewind file needs its replay; on its own it is refused.)

### The Rewind timeline (in game)

A panel at the bottom, left of the player list, in the look of the seek widget:

- **Speed buttons:** `||` pause/play, `-4x` `-2x` `-1x` backwards, `0.5x` … `20x` forwards.
  The current speed is orange.
- **Timeline:** click or drag anywhere to jump there (forward and back). The time under the mouse is shown.
- **Keys:** `Space` play/pause, `R` reverse direction; with the mouse over the timeline:
  `Left` / `Right` 10 seconds back / ahead, `Up` / `Down` double / halve the speed.
- **Ctrl + drag** moves it, **Ctrl + mouse wheel** resizes it (remembered).

### "Prepare Rewind in the background" (checkbox)

Off by default. When ticked, the app prepares your **10 newest replays** for Rewind ahead of time, so
Rewind starts at once:

- **One replay at a time**, at the **lowest CPU priority** – any other program gets the CPU first.
- **Only while BAR is closed** and at least **6 GB of memory are free**.
- **Paused, not lost:** when you start BAR or a replay, the preparation is frozen (it uses no CPU then and
  keeps its progress) and goes on where it stopped when BAR is closed again. It is stopped instead if
  you untick the box, start a Rewind yourself, close the app, or less than 2 GB of memory are left.
- **Never touches your BAR folder:** it runs BAR in a folder of its own and only reads maps and games
  from BAR's folder.
- **Skipped:** recordings that only contain the lobby (the game never started in them), and replays whose
  engine is not installed.
- **Disk space:** prepared replays are kept up to 2 GB; above that the oldest are deleted (never those of
  the 10 newest replays).

**What it costs** (measured: 15 minute 8v8 on a fast PC): about 2 CPU cores, up to 4–5 GB of memory and
about 1 GB of temporary files for 1.5 minutes per replay. On a PC with **less than 16 GB of memory** the
app shows a warning when you tick the box – you can still switch it on.

### BAR-Rewind

BAR-Rewind is a separate program by LuEklund and contributors, licensed under the
[GPL-2.0](https://github.com/LuEklund/BAR-Rewind/blob/main/LICENSE). PRO Replay Player ships it in the
folder `bar-rewind` (with its license and a `SOURCE.md`) and only starts it. The copy shipped here is
changed: packed recordings, a work folder of its own, pausing, and the timeline's look. Its complete
source code, with these changes, is attached to every release as `BAR-Rewind-source.zip`.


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

In there, `rewind\curves` holds the replays prepared for Rewind (delete it to free the space; they are
made again when needed), `rewind\work` is BAR-Rewind's own BAR folder, and `bar-rewind` its program.

## Notes

This is a community tool and not an official part of Beyond All Reason.
It uses the public BAR replay API (`api.bar-rts.com`) and BAR's own downloader.

## License

[MIT](LICENSE)
