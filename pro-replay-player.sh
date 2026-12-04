#!/bin/sh
# PRO Replay Player for Linux. First time: pip install --user -r requirements.txt
# (also needs 7z / p7zip on the system to unpack downloaded engines)
cd "$(dirname "$0")" && exec python3 main.py "$@"
