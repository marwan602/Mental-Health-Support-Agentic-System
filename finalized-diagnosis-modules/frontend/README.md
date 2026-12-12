# hawen frontend

React 18 + Vite + TypeScript, plain CSS, react-router-dom (BrowserRouter).

## Run

```bash
npm install
npm run dev      # http://localhost:5173, proxies /api to http://127.0.0.1:8000 (override with API_TARGET=...)
npm run mock     # in another terminal: contract mock API on :8000 (no backend needed)
npm run build    # type-checks, writes dist/
```

The built `dist/` needs the server to return `index.html` for unknown non-`/api` paths (BrowserRouter).

## Mock server

`node mock-server.mjs [port]` implements docs/API_CONTRACT.md in memory.
Accounts: `barry@example.com` / `hawen123` (patient), `harrison@example.com` / `hawen123` (clinician).
Typing the word "suicide" in an assessment reply returns 422 OUT_OF_SCOPE_CONTENT.
Jump scenarios (dev only): `curl 'localhost:8000/api/_mock/stage?stage=first|mid|done|generating|plan|approved|returned'`.

## Layout

- `src/api.ts` typed client, one function per endpoint; `src/auth.tsx` session context (cookie only).
- `src/components/` Shell (header, tab bar, sidebar), Chat, CrisisSheet, ui helpers.
- `src/pages/` one file per area (patient, clinician).

## Routes (P1 additions)

Patient:
- `/therapy/session/:id/feedback` session helpfulness (1-5) + note, then `/checkin` or `/home`
- `/checkin` CORE-10 weekly check-in (2 steps of 5), no score shown
- `/progress` growth roadmap (road drawn as a line graph from `GET /progress`; desktop version from 1100px)
- `/activities`, `/activities/:key` (Learn / Practice, "Mark as done")
- `/journal` list, in-place open, delete with confirm, new entry
- `/talk` "Talk it through" (synchronous scripted support chat)
- `/profile` full patient profile (preferences, dark theme, notifications, trusted person, export, delete); `/crisis` shows the trusted person
Clinician:
- `/review/patients/:pid/progress` CORE-10 chart, feedback, engagement, safety flags, escalate / approve
- `/review` shows unhandled safety flags; `/review/patients/:pid` links to Progress & feedback

Notes:
- `openCrisis()` (src/theme.ts) opens the Crisis sheet from any page when an API reply has `safety: true` or `safety_triggered`.
- `appearance: "dark"` sets `data-theme="dark"` on `<html>` (applied after login from `GET /profile`, reset on sign-out). Tokens live in `src/styles.css`.
- The mock server (`npm run mock`) does not implement the P1 endpoints; test against the real backend.
