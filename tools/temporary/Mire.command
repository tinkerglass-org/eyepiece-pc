#!/bin/bash
cd "$(dirname "$0")" || exit 1
exec /bin/bash ./launch.sh desktop.py --test "$@"
