#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-or-later
set -euo pipefail
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if ! command -v adb >/dev/null; then
    for folder in "$HOME/Library/Android/sdk/platform-tools" "$HOME/Downloads/platform-tools"; do
        if [ -x "$folder/adb" ]; then
            export PATH="$PATH:$folder"
            break
        fi
    done
fi
if ! command -v adb >/dev/null; then
    echo "ADB manque. Télécharge les Platform Tools pour Mac depuis Google et décompresse le ZIP dans Téléchargements."
    echo "https://developer.android.com/tools/releases/platform-tools"
    exit 1
fi
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
    echo "Python 3.9 ou ultérieur requis. https://www.python.org/downloads/macos/"
    exit 1
fi
exec python3 -B "$@"
