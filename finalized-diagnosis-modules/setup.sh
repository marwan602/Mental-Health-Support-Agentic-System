#!/usr/bin/env bash
# hawen: one-time setup on a new computer. Needs Python 3 and Node.js already installed. Takes several minutes (it downloads the AI libraries).
set -euo pipefail
cd "$(dirname "$0")"
command -v python3 >/dev/null || { echo "Python 3 is missing. Install it from python.org, then run this again."; exit 1; }
command -v npm >/dev/null || { echo "Node.js is missing. Install it from nodejs.org, then run this again."; exit 1; }
[ -x .venv/bin/python ] || python3 -m venv .venv
(cd engine && ../.venv/bin/python -m pip install --quiet --upgrade pip && ../.venv/bin/python -m pip install -r integration/requirements.txt fastapi "uvicorn[standard]" python-multipart httpx pytest)
(cd frontend && npm install --no-audit --no-fund && npm run build)
[ -f .env ] || cp .env.example .env
echo
echo "Setup finished. Next: put your keys in .env (see README), then run ./run.sh and open http://127.0.0.1:8000"
