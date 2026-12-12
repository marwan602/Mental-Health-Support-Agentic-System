# Deployment and startup

## Local (the demo)

```bash
cd ~/assessment_app
./run.sh                      # builds the frontend on first run, serves API + UI on http://127.0.0.1:8000
```

Environment (`.env`, copied from `.env.example`): `HAWEN_MODE=fixture|live`; per-module overrides `HAWEN_ASSESSMENT_MODE` (`live|mock|fixture`), `HAWEN_TREATMENT_MODE` and `HAWEN_THERAPY_MODE` (`live|fixture`); `GOOGLE_API_KEY` (or `GEMINI_API_KEY`) and `NVIDIA_API_KEY`; optional `PORT`, `HAWEN_DATA` (data directory), `HAWEN_SECURE_COOKIES=1` behind HTTPS, `HAWEN_RECONNECT_MAX_SECONDS`, `HAWEN_CLINICIAN_EMAIL` / `HAWEN_CLINICIAN_PASSWORD`.

First-time setup on a new machine:

```bash
python3 -m venv .venv
cd engine && ../.venv/bin/python -m pip install -r integration/requirements.txt fastapi "uvicorn[standard]" python-multipart httpx pytest && cd ..
cd frontend && npm install && npm run build && cd ..
```

The first treatment plan downloads the MiniLM embedding model from Hugging Face (about 90 MB) and builds the guideline index (about a minute); later plans reuse it.

## Verify

```bash
cd backend && ../.venv/bin/python -m pytest tests -q          # 38 tests
../.venv/bin/python tests/smoke_restart.py                      # kills and restarts a real server mid-journey
```

## Hosting notes (not needed for the demo)

- One process serves everything. Keep it to **one instance**: live therapy sessions are in process memory and the assessment engine uses file locks on local storage.
- Put it behind HTTPS (a reverse proxy such as Caddy or nginx), set `HAWEN_SECURE_COOKIES=1`, and keep `data/` on a persistent, backed-up disk. `data/engine_sessions/` holds full prompts and conversations: backend only, never expose it.
- API keys come from the environment of the process, never from the browser or the repository.
- This is a prototype for fictional interviews: it is not suitable for real patients without clinical, privacy and security review.
