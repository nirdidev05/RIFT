#!/bin/sh
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PYTHON=${PYTHON:-python3}
command -v "$PYTHON" >/dev/null 2>&1 || { echo "Python 3 is required" >&2; exit 2; }
command -v ollama >/dev/null 2>&1 || { echo "Install Ollama and start its service first" >&2; exit 2; }
"$PYTHON" "$HERE/model_setup.py" download
"$PYTHON" "$HERE/model_setup.py" verify
"$PYTHON" "$HERE/model_setup.py" register
"$PYTHON" "$HERE/model_setup.py" smoke
