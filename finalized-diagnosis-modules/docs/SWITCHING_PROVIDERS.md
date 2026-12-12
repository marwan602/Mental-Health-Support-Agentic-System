# Changing the API key, vendor or model

Everything below is a change to `.env` followed by a restart (`Ctrl+C`, then `./run.sh`). Check the result at http://127.0.0.1:8000/api/health: it lists each module's mode and any key that is still missing (names only).

## 1. A different key, or a paid key (most common)
Open `.env` (`open -e ~/assessment_app/.env`) and replace the value after `GOOGLE_API_KEY=` and/or `NVIDIA_API_KEY=`. Save and restart. Nothing else changes.

- **Paid Google key:** turn on billing for the Google project in AI Studio, then create the key in that project. The limits are per project, so a **new project** also gives a fresh daily allowance on the free tier.
- If an old key is still in your shell, `unset GOOGLE_API_KEY GEMINI_API_KEY` first: the `.env` file does not override variables already set in the terminal.

## 2. Turn one module off without touching the others
Each module has its own mode: `live` (real AI), `fixture` (the scripted stand-in; no key, no cost), and for the assessment also `mock` (the engine's own offline mock).

```
HAWEN_MODE=live                    # default for all three
HAWEN_ASSESSMENT_MODE=fixture      # e.g. assessment scripted, plan and therapy live
HAWEN_TREATMENT_MODE=live
HAWEN_THERAPY_MODE=live
```
Use this when a provider's daily limit is used up: the other modules keep working live.

## 3. A different vendor for the treatment plan
```
HAWEN_TREATMENT_BACKEND=nvidia     # gemini (default) | nvidia | local
HAWEN_TREATMENT_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b
```
`nvidia` needs `NVIDIA_API_KEY` (and no Google key for this module); `local` runs the model on your own GPU and needs no key.

## 4. A different model for the same vendor
```
HAWEN_THERAPY_NVIDIA_MODEL=...     # therapy planner, reasoning, delivery and state agents
HAWEN_THERAPY_GEMMA_MODEL=...      # the therapist agent
HAWEN_ASSESSMENT_INTERVIEW_MODEL=...   # fast interviewer (Gemini model name)
HAWEN_ASSESSMENT_REVIEW_MODEL=...      # stronger reviewer and fallback (Gemini model name)
```
Use model names exactly as the provider lists them. A wrong name shows up as a failed turn with the provider's error in `data/engine_sessions/.../status.json`.

## 5. What is not a one-line change
- **A new vendor for the assessment or therapy modules** (for example OpenAI or Anthropic): the engine code talks to Gemini and NVIDIA directly. The app is built so only one adapter changes (`backend/app/adapters/<module>.py`) and the same contract tests (`backend/tests/test_contract_assessment.py`) prove the new one works, but the engine itself needs a client for the new vendor first.
- **Prompts and clinical behaviour** live in the engine folders and are not affected by these settings.

## 6. When a provider says its daily limit is reached
The app recognises this (it is different from the per-minute limit). The patient sees: "The AI provider's daily limit for this key has been reached. Your work is saved." An interrupted assessment keeps the patient's last answer and resumes by itself when they return after about five minutes. Your options: wait for the reset (the error shows how long), switch that module to `fixture` meanwhile (section 2), or use a paid key or a new project (section 1).
