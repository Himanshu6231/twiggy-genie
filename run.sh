#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null || ! python3 -c 'import sys;sys.exit(sys.version_info<(3,11))'; then
  echo 'Install Python 3.12 from python.org, then run bash run.sh again.'
  exit 1
fi
if [ ! -f .venv/bin/python ]; then
  python3 -m venv .venv
fi
if ! cmp -s .venv/installed.txt requirements.txt; then
  .venv/bin/python -m pip install -r requirements.txt
  cp requirements.txt .venv/installed.txt
fi
if [ ! -f .env ]; then cp .env.example .env; fi
echo 'Twiggy Genie · Open http://127.0.0.1:8000 in your browser. Control-C stops the server.'
exec .venv/bin/python -m uvicorn server:app --env-file .env --host 127.0.0.1 --port 8000
