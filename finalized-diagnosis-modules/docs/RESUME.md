# Resume notes (for a new Claude session)

**Last working checkpoint (2026-12-09):** P0 and P1 built. Backend tests 187 passing, browser end-to-end 28/28 (fixture mode), restart smoke 9/9. API keys were added; the live checks are recorded in `SOFTWARE_DESIGN_DOCUMENT.md` §11.4.

## Where things are
- Project: `~/assessment_app` (this folder). `engine/` = vendored `Mental-Health-Support-Agentic-System-main (4).zip` (assessment, treatment, therapy; not edited). `backend/app` = FastAPI app, adapters in `backend/app/adapters`. `frontend/` = React + Vite, built to `frontend/dist`. Docs in `docs/` (`INTEGRATION_PREFLIGHT.md`, `IMPLEMENTATION_STATUS.md`, `API_CONTRACT.md`, `BUILD_ARCHITECTURE.md`, `DEMO_SCRIPT.md`, `DEPLOYMENT.md`, and the Phase 1 `APP_APPROVAL_SPEC.md`).
- Python env: `.venv` (Python 3.14.5). If it is missing: see `docs/DEPLOYMENT.md` first-time setup.

## Exact commands
```bash
cd ~/assessment_app && ./run.sh                                        # start: http://127.0.0.1:8000
cd backend && ../.venv/bin/python -m pytest tests -q                    # 187 tests
cd backend && ../.venv/bin/python tests/smoke_restart.py                # kill/restart a real server: 9 checks
cd backend && ../.venv/bin/python -u tests/e2e_ui.py                    # real Chrome, 28 checks (fixture mode; uses system Chrome)
cd backend && ../.venv/bin/python -u tests/live_journey.py              # whole journey with LIVE providers (uses your keys; can take 15-30 min on a free tier)
python3 docs/build_docs.py                                              # rebuild the SDD markdown, HTML and PDF
cd frontend && npm run build                                            # rebuild the UI (run.sh builds only if dist is missing)
```
Kill stray servers before rerunning tests: `pkill -f "uvicorn app.main:app"`.

## Next action (in order)
1. Run `./run.sh`; open `/api/health` and confirm all three modes say `live` with nothing missing (the `.env` already has the keys and `HAWEN_MODE=live`).
2. If a turn is slow: that is the free-tier rate limit (15 requests per minute per model); the app waits and retries by itself for up to 10 minutes. A paid key removes most of the wait.
3. Possible follow-ups: Google and Apple sign-in, notification delivery, an automated accessibility audit, replacing the scripted "Talk it through".

## Design decisions to remember
- Product name is **hawen**; never "Sage" in user-facing text or new identifiers (engine identifiers such as `SAGE_INTERACTIVE_DEADLINE_SECONDS` stay as they are).
- The treatment judge is **not** part of the system (`run_judge=False`).
- No "Save & Pause" or "Try again" buttons: autosave plus End early; automatic reconnect.
- Modes per module: `fixture` (scripted whole-module stand-in), `mock` (assessment only, the engine's offline mock), `live`. Sessions pin the assessment mode they started with.
- After two failed attempts of the same live assessment turn the adapter switches that session to the engine's stronger fallback model (see ADR-011).
- Live therapy sessions live in process memory; a restart closes them with the saved turns (`therapy_service.interrupt`).
