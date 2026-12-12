#!/usr/bin/env bash
# hawen: one command to start. Builds the frontend if needed, then serves API + UI on http://127.0.0.1:8000
set -euo pipefail
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || { echo "Missing .venv. Run ./setup.sh first (one time)."; exit 1; }
if [ -d frontend ] && [ ! -d frontend/dist ]; then (cd frontend && npm install --no-audit --no-fund && npm run build); fi
cd backend
exec ../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "${PORT:-8000}"
