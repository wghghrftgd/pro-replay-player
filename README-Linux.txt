PRO Replay Player - Linux

1. Install Python 3.10+ and 7-Zip (for downloaded engines), e.g.
     Ubuntu/Debian:  sudo apt install python3 python3-pip p7zip-full
     Arch:           sudo pacman -S python python-pip p7zip
2. Install the GUI library once:
     pip install --user -r requirements.txt
   (or on Debian/Ubuntu: sudo apt install python3-pyside6.qtwidgets)
3. Start:
     ./pro-replay-player.sh

The app looks for BAR's data folder (with the 'engine' folder in it), normally
~/.local/state/Beyond All Reason. If it is not found, it asks for the folder once.
Caches and settings are kept in ~/.local/share/pro-replay-player.
