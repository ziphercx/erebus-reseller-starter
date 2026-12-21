#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
  echo "[Setup] Creating Python Virtual Environment (.venv)..."
  python3 -m venv .venv
fi

if [ ! -f ".venv/.installed" ]; then
  echo "[Setup] Installing dependencies (first run only)..."
  .venv/bin/pip install --upgrade pip >/dev/null
  .venv/bin/pip install -r requirements.txt
  echo ok > .venv/.installed
fi

exec .venv/bin/python run.py "$@"
