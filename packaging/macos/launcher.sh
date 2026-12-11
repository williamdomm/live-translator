#!/bin/sh
# Open the desktop app (the same executable also serves the command line from a terminal).
HERE="$(cd "$(dirname "$0")" && pwd)"
exec "$HERE/../Resources/livetrans/livetrans" gui
