#!/bin/sh
# PRO Replay Player for Linux. First time: pip install --user -r requirements.txt
# (also needs 7z / p7zip on the system to unpack downloaded engines)
# Work around Qt 6.12 + GNOME/Mutter Wayland freezes (prefer XWayland when available)
if [ -z "$QT_QPA_PLATFORM" ] && [ -n "$DISPLAY" ]; then
    export QT_QPA_PLATFORM=xcb
fi
export QT_WAYLAND_DISABLED_INTERFACES="${QT_WAYLAND_DISABLED_INTERFACES:-xdg_session_manager_v1}"
cd "$(dirname "$0")" && exec python3 main.py "$@"
