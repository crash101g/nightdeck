#!/bin/sh
# Starts Nightdeck from this folder.
exec /usr/bin/python3 -I "$(dirname "$(readlink -f "$0")")/src/nightdeck.py"
