#!/usr/bin/env bash
# JARVIS MVP launcher for macOS/Linux
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/python -m pip install -r requirements.txt
fi
exec .venv/bin/python -m jarvis "$@"
