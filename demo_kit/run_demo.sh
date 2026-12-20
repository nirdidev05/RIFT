#!/usr/bin/env bash
# RIFT demo launcher: picks the repository's Python, sets a safe environment, forwards every argument to rift_demo.py.
#
#   ./run_demo.sh --check
#   ./run_demo.sh --retrieval-only --validation-id val-0001
#   ./run_demo.sh --live --validation-id val-0001 --show-reference
#
# Variables (all optional):
#   RIFT_REPO                      folder containing scripts/ and rift_d/   (default: ../code)
#   RIFT_PYTHON                    Python interpreter                         (default: <repo>/var/venv-c/bin/python, then python3)
#   RIFT_COALITIONTRAVEL_ROOT      CoalitionTravel checkout (validation view, official scorer); not needed for the two recorded demo queries
#   RIFT_GGUF_PATH                 frozen GGUF (default: the Ollama blob sha256-1731fe44...)
set -euo pipefail
KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="${RIFT_REPO:-}"
if [ -z "$REPO" ]; then
  for candidate in "$KIT/../code" "$KIT/../../code"; do
    [ -f "$candidate/scripts/experiment_adapter.py" ] && REPO="$(cd "$candidate" && pwd)" && break
  done
fi
[ -n "$REPO" ] || { echo "RIFT repository not found: set RIFT_REPO" >&2; exit 2; }
PY="${RIFT_PYTHON:-}"
if [ -z "$PY" ]; then
  for candidate in "$REPO/var/venv-c/bin/python" "$(command -v python3 || true)"; do
    [ -n "$candidate" ] && [ -x "$candidate" ] && PY="$candidate" && break
  done
fi
[ -n "$PY" ] || { echo "no Python interpreter found: set RIFT_PYTHON" >&2; exit 2; }
export PYTHONDONTWRITEBYTECODE=1 TOKENIZERS_PARALLELISM=false
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
exec "$PY" -B "$KIT/rift_demo.py" --repo "$REPO" "$@"
