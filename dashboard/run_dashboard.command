#!/bin/bash
# Divvy dashboard launcher (macOS) — double-click this file in Finder.
# First run makes a virtualenv and installs; later runs just start the app.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# walk up from this script to find the repo (the folder holding data/)
repo="$here"
while [ "$repo" != "/" ] && [ ! -f "$repo/data/divvy_daily_merged.csv" ]; do
  repo="$(dirname "$repo")"
done
if [ ! -f "$repo/data/divvy_daily_merged.csv" ]; then
  echo "ERROR: could not find data/divvy_daily_merged.csv above $here"
  echo "Put the dashboard folder inside your divvy-bikes-project-3 clone and try again."
  read -r -p "Press return to close."
  exit 1
fi
cd "$repo"
echo "Repo: $repo"

PY="$(command -v python3 || command -v python || true)"
if [ -z "$PY" ]; then
  echo "ERROR: no python3 found. Install Python 3.10+ and try again."
  read -r -p "Press return to close."; exit 1
fi
echo "Python: $PY ($("$PY" --version 2>&1))"

if [ ! -d .venv ]; then
  echo "Creating .venv ..."
  "$PY" -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate

if ! python -c "import streamlit" >/dev/null 2>&1; then
  echo "Installing dependencies (one-off, a minute or two) ..."
  python -m pip install --quiet --upgrade pip
  python -m pip install --quiet -r dashboard/requirements.txt
fi
echo "Dependencies OK: $(python -c 'import streamlit;print("streamlit "+streamlit.__version__)')"

PORT=8501
while lsof -i ":$PORT" >/dev/null 2>&1; do PORT=$((PORT+1)); done
echo
echo "Starting on http://localhost:$PORT  —  press Control-C in this window to stop."
echo
exec streamlit run dashboard/app.py --server.port "$PORT"
