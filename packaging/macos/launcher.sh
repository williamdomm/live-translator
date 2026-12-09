#!/bin/sh
# livetrans is a terminal application: open it in a new Terminal window.
HERE="$(cd "$(dirname "$0")" && pwd)"
exec open -a Terminal "$HERE/../Resources/livetrans/livetrans"
