#!/bin/bash
# For development from another computer: runs the tests, copies this checkout to the Pi
# and runs the installer there without questions (settings on the Pi are kept).
# Usage: ./deploy.sh <host>     (the Pi's ssh name or address, e.g. raspberrypi.local)
# On the Pi itself, use sudo ./install.sh instead.
set -euo pipefail
if [ $# -lt 1 ]; then
    echo "Usage: ./deploy.sh <host>   (the Pi's ssh name or address, e.g. raspberrypi.local)" >&2
    exit 2
fi
HOST="$1"
cd "$(dirname "$0")"

echo "Running tests..."
PYTHON=python3
[ -x .venv/bin/python ] && PYTHON=.venv/bin/python
if ! output=$("$PYTHON" -m unittest discover -s tests -t . 2>&1); then
    echo "$output" | tail -30 >&2
    echo "Tests failed; nothing deployed." >&2
    exit 1
fi

echo "Copying to $HOST..."
rsync -rlt --mkpath --delete --exclude __pycache__ --exclude preview.png \
    install.sh ePaperScreenDriver lang systemd tools web "$HOST:einkdisplay-staging/"

echo "Installing..."
ssh "$HOST" 'sudo einkdisplay-staging/install.sh' </dev/null
