#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
if ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
  echo "LingoScreen requires Python 3.11 or newer."
  exit 1
fi
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
"$ROOT/scripts/install_desktop_linux.sh"
echo "Installed. Find LingoScreen in your desktop app launcher. Background startup is enabled; disable it in Startup Applications if desired."
