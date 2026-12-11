<img src="docs/logo.png" width="96" align="right" alt="">

# PRO Replay Player

A replay browser and player for [Beyond All Reason](https://www.beyondallreason.info/) (BAR), for Windows and Linux.
Find any replay – on your PC or on the BAR server – see the map with everyone's start position, and play it
with one click. On Windows you can also **rewind**: play a replay backwards and jump anywhere in it.

![PRO Replay Player – My Replays](docs/my-replays-v2.png)

## Download

Get the latest version from the [Releases](../../releases) page:

- **Windows:** `PRO Replay Player.exe` – just start it, nothing to install.
- **Linux:** `PRO-Replay-Player-Linux.zip` – see [Linux](#linux) below.

The app finds BAR's data folder by itself. If it can't, it asks for it once.

## Features at a glance

- **[My Replays](#my-replays)** – all replays on your PC, with mode, map, duration and your result.
- **[Search Online](#search-online)** – find replays on the BAR server by player, map, mode, date and start position.
- **[Map preview](#map-preview)** – the map with everyone's start position, teams and OS.
- **Plays any replay** – the right engine, map and game version are downloaded automatically
  (with a progress bar, also in the Windows taskbar).
- **[Seek in replays](#seek-in-replays)** – an in-game timeline to jump forward to any point.
- **[Rewind](#rewind)** – play backwards, at any speed, and jump anywhere, forward and back (Windows).
- **Leaves your BAR setup alone** – settings that older engines change are backed up before a replay and
  restored afterwards. The timeline widgets only exist while the replay runs.

## My Replays

All replays on your PC, newest first. Filter by player (several, separated by commas), map, date, mode and
result. Click a replay to see it in the [map preview](#map-preview); double-click it to play it.

![Replay list with Rewind marks](docs/replay-list-v2.png)

**The Result column:**

- **Won / Lost** and your OS in that game, with your faction.
- **–** – you were not a player in that game (spectator, or someone else's replay).
- **not started** (orange) – the game never began, e.g. it was stopped by a vote before the start.
  The recording only contains the lobby.
- **stopped** (orange) – the game began but was stopped, e.g. by a vote: the BAR server says it did not
  end normally and no team won.

**↺ Rewind** next to the map name means the replay is prepared for [Rewind](#rewind) and starts at once;
while one is being prepared, its progress is shown instead (e.g. **↺ 43 %**).

**Incomplete recordings:** if your recording stopped before the game began (BAR closed in the lobby, a
crash) but the game went on without you, **Play** uses the BAR server's full recording of the same game
instead (downloaded automatically). Such recordings are *not* marked as "not started".

**Drag & drop:** drop `.sdfz` files onto the dashed box to play them. For a
replay that is not prepared for Rewind, the app asks how to play it:

![Play or Rewind?](docs/drop-question.png)

**The buttons below the list:**

![Buttons](docs/buttons-v2.png)

| Button | What it does |
|---|---|
| **Open replay folder** | Opens BAR's replay folder. |
| **Share Rewind file** | Shows the selected replay's Rewind file, to [share it](#sharing-a-replay-with-its-rewind-file). Greyed out when the replay has none. |
| **Prepare Rewind in the background** | Prepares your newest replays for Rewind ahead of time, see [below](#prepare-rewind-in-the-background-checkbox). |
| **also while BAR runs** | Lets that preparation go on while BAR is open, see [below](#prepare-rewind-in-the-background-checkbox). |
| **Play with Rewind** | Plays the selected replay in [Rewind](#rewind). |
| **Play** | Plays the selected replay normally. |

Right-click a replay for **Show replay file** and **Show Rewind file**.

## Search Online

![Search Online](docs/search-online-v2.png)

Search the BAR replay server:

- **Player** – one or several (separated by commas). Names are suggested while you type.
- **Map**, **mode** (duel, small team, large team, FFA) and **date range**.
- **Position** – with a player and a map chosen, find only games where that player started on a certain
  numbered start position.
- **No bots** / **Only games that ended normally** – leave out games with AIs, or games that were stopped early.

The searched players are highlighted in the results. **Download & play** downloads the replay and starts it;
**Download only** saves it to your replay folder; **Load more** gets the next page of results.

## Map preview

<img src="docs/map-preview-v2.png" width="420" align="right" alt="Map preview">

The panel on the right shows the selected game:

- **The map** with the teams' start boxes and a dot in each player's colour where they started, with
  their name and faction. Hover a player in the team list (or a dot) to highlight them.
- **Numbered start positions** – where BAR suggests start positions for that map and lobby size, they are
  shown numbered per team, as in the game. A player on one fills it with their colour, and their number is
  shown next to their name in the team list (e.g. **#3**).
- **Near a position:** a player who started close to a numbered position, but outside its circle, still
  counts as that position; their own dot shows exactly where they started.
- **Where BAR placed a player itself** (they did not pick a spot, or picked one outside their start box),
  the real spawn point is read from the replay or, if needed, from the BAR server's recording.
- **The teams** with their players, OS and average OS, and which team won.

<br clear="right">

## Seek in replays

When you play a replay normally, an in-game timeline lets you jump **forward** to any point of the replay
(BAR replays cannot go back – for that, use [Rewind](#rewind)). **Ctrl + drag** moves it,
**Ctrl + mouse wheel** resizes it.

## Rewind

**Play with Rewind** plays the selected replay in BAR-Rewind: play it backwards, at any speed, and jump to
any point – also back in time, which normal BAR replays cannot do.

**How it works:** BAR cannot run a replay backwards. So the replay is first re-simulated once, invisibly,
at full speed, and everything that happens (units, shots, terrain, economy, …) is recorded. BAR-Rewind
then plays that recording in BAR, forwards or backwards. The recording is kept, so the next Rewind of the
same replay starts at once.

Rewind is part of the Windows version; the Linux package does not include it yet (there the button and
the checkbox are not shown).

- **The first time, Rewind starts while it is still being prepared:** after about 25 seconds BAR opens
  with the start of the game. While you watch, the rest is prepared in the background (about 1.5 minutes
  for a 15 minute game on a fast PC, longer on slower PCs) and becomes playable bit by bit. The timeline
  shows the part that is ready in grey and the rest dark, with "preparing …%". If you reach the end of
  the ready part, the replay waits there ("waiting") and plays on as soon as more is ready; jumps further
  ahead go to the end of the ready part.
- **Stored losslessly packed**, about 25–120 MB per game (4–5 times smaller than BAR-Rewind's own files).
- **Double-click or drag & drop** a replay that is ready (**↺ Rewind**), and it opens in Rewind. A replay
  that is not ready plays normally on double-click; on drag & drop the app asks whether to play it or
  Rewind it.

### The Rewind timeline (in game)

![Rewind timeline](docs/rewind-timeline.png)

A panel at the bottom, left of the player list:

- **`||` – pause / play.** It really pauses the game (like BAR's Pause key): everything stops, also
  shots and effects. Play again goes on at the speed from before, also backwards.
- **skip** – before the game has begun, the `||` button reads **skip**: it starts the game at once, so a
  replay never hangs in the countdown.
- **Speed:** `-4x` `-2x` `-1x` backwards, `0.5x` … `20x` forwards. The current speed is orange.
  Choosing a speed while paused plays on at that speed.
- **Timeline:** click or drag anywhere to jump there (forward and back). The time under the mouse is shown.
  While paused, the picture jumps to the new point and stays paused.
- **Keys:** `Space` or `Pause` play/pause (or skip before the start), `R` reverse direction; with the mouse
  over the timeline: `Left` / `Right` 10 seconds back / ahead, `Up` / `Down` double / halve the speed.
- **Ctrl + drag** moves it, **Ctrl + mouse wheel** resizes it (remembered).

### Sharing a replay with its Rewind file

The prepared recording is a file of its own (`.curves`). Share it together with the replay, and the other
person can Rewind at once, without preparing it:

- **Find it:** select the replay and click **Share Rewind file**, or right-click the replay and choose
  **Show Rewind file**. The folder opens with the file selected.
- **Use it:** drop the replay (`.sdfz`) and its Rewind file (`.curves`) into the app together. The app keeps
  the Rewind file and starts Rewind right away. (A Rewind file needs its replay; on its own it is refused.)

### "Prepare Rewind in the background" (checkbox)

Off by default. When ticked, the app prepares your **10 newest replays** for Rewind ahead of time, so
Rewind starts at once:

- **One replay at a time**, at the **lowest CPU priority** – any other program gets the CPU first.
- **Only when at least 6 GB of memory are free.**
- **"also while BAR runs"** (second checkbox, on by default): it goes on while BAR is open – on a CPU core
  of its own, so it does not slow BAR's main core – and a game you just played is usually ready for Rewind
  a minute or two after it ended. A replay is only prepared once its file has not changed for 3 minutes
  (BAR writes the replay of the game being played). It waits while a replay or game started from the app
  is loading.
- **With "also while BAR runs" off**, it only runs while BAR is closed: when you start BAR or a replay, the
  preparation is frozen (it uses no CPU then and keeps its progress) and goes on where it stopped when BAR
  is closed again.
- **Stopped** if you untick the box, start a Rewind yourself, close the app, or less than 2 GB of memory
  are left.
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
changed: packed recordings, a work folder of its own, pausing, playing while still preparing, and the
timeline's look. Its complete
source code, with these changes, is attached to every release as `BAR-Rewind-source.zip`.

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
