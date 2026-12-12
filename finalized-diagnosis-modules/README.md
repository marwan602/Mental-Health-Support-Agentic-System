# hawen

A mental-health support demo built on three AI modules (assessment, treatment planning, therapy) for fictional adult interviews. Not for real patients.

## First time on a new computer

You need Python 3 and Node.js installed. Then, in a terminal inside this folder:

```bash
./setup.sh      # one time, several minutes: installs everything and creates .env
./run.sh        # starts the app; then open http://127.0.0.1:8000
```

With no keys, the app runs on **scripted stand-ins** for the three modules (a working demo of every page, but not real AI). For the real AI modules:

1. Open `.env` and paste your keys after `GOOGLE_API_KEY=` and `NVIDIA_API_KEY=` (no spaces, no quotes).
2. Set `HAWEN_MODE=live` in the same file, save, and restart `./run.sh`.
3. Check `http://127.0.0.1:8000/api/health`: all three `missing_keys` lists should be empty.

The first live treatment plan also downloads a small search model from Hugging Face, so it needs internet. Live runs on a free Google key wait and retry because of per-minute and daily limits.

Clinician demo login: `clinician@hawen.demo` / `Clinician-demo-1`. Patients sign up in the app.

Docs: `docs/HAWEN_BUILD_GUIDE.docx` (start here), `docs/SOFTWARE_DESIGN_DOCUMENT.pdf` (diagrams, tests), `docs/DEMO_SCRIPT.md` (what to click), `docs/DEPLOYMENT.md`, `docs/BUILD_ARCHITECTURE.md`, `docs/INTEGRATION_PREFLIGHT.md` (what was verified), `docs/IMPLEMENTATION_STATUS.md` (pages done and deferred), `docs/RESUME.md`.
