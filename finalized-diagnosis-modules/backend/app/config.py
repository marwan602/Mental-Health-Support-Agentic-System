"""Runtime settings. Modes pick how each of the three modules runs:

  assessment: live (Gemini via the engine) | mock (the engine's own offline MockClient) | fixture (scripted stand-in for the whole module)
  treatment : live (NICE RAG + Gemma) | fixture (template plan stand-in for the whole module)
  therapy   : live (TherapySession) | fixture (scripted session stand-in for the whole module)

HAWEN_MODE=live switches all three; HAWEN_<MODULE>_MODE overrides one module.
"""
import os
import sys
from pathlib import Path

# Prevent transformers/sentence-transformers from loading system TensorFlow/Keras 3 (PyTorch is used).
os.environ.setdefault("USE_TF", "0")
os.environ.setdefault("TRANSFORMERS_NO_TF", "1")

ROOT = Path(__file__).resolve().parents[2]
# Prefer the canonical repository root (single source of truth for Assessment_Diagnosis_Integration,
# integration, Therapy, and Treatment Planning); fall back to a vendored engine/ only if standalone.
ENGINE_ROOT = ROOT.parent if (ROOT.parent / "integration").is_dir() else (ROOT / "engine")
FRONTEND_DIST = ROOT / "frontend" / "dist"


def _load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ and value:
            os.environ[key] = value


for _env_candidate in (ROOT / ".env", ENGINE_ROOT / ".env", ENGINE_ROOT / "Therapy" / ".env"):
    _load_env_file(_env_candidate)

# The assessment engine reads GEMINI_API_KEY while the treatment and therapy modules read GOOGLE_API_KEY: accept either.
if os.environ.get("GEMINI_API_KEY") and not os.environ.get("GOOGLE_API_KEY"):
    os.environ["GOOGLE_API_KEY"] = os.environ["GEMINI_API_KEY"]
if os.environ.get("GOOGLE_API_KEY") and not os.environ.get("GEMINI_API_KEY"):
    os.environ["GEMINI_API_KEY"] = os.environ["GOOGLE_API_KEY"]

DATA_DIR = Path(os.environ.get("HAWEN_DATA", ROOT / "data"))
DB_PATH = DATA_DIR / "hawen.sqlite3"
DATABASE_URL = (os.environ.get("DATABASE_URL") or os.environ.get("SUPABASE_DB_URL") or "").strip()
DB_BACKEND = "postgres" if DATABASE_URL.startswith(("postgres://", "postgresql://")) else "sqlite"
_default_engine_storage = DATA_DIR / "engine_sessions"
if (
    os.name == "nt"
    and not os.environ.get("ENGINE_SESSIONS_DIR")
    and not os.environ.get("HAWEN_DATA")
    and len(str(_default_engine_storage)) > 110
):
    _default_engine_storage = Path.home() / ".haven-data" / "engine_sessions"
ENGINE_STORAGE = Path(os.environ.get("ENGINE_SESSIONS_DIR", _default_engine_storage))

_default = os.environ.get("HAWEN_MODE", "fixture").lower()


def _mode(name: str, allowed: tuple[str, ...]) -> str:
    value = os.environ.get(f"HAWEN_{name.upper()}_MODE", _default).lower()
    if value not in allowed:
        raise ValueError(f"HAWEN_{name.upper()}_MODE must be one of {allowed}, got {value!r}")
    return value


ASSESSMENT_MODE = _mode("assessment", ("live", "mock", "fixture"))
TREATMENT_MODE = _mode("treatment", ("live", "fixture"))
THERAPY_MODE = _mode("therapy", ("live", "fixture"))

COOKIE_NAME = "hawen_session"
SESSION_DAYS = 14
SECURE_COOKIES = os.environ.get("HAWEN_SECURE_COOKIES", "0") == "1"
RECONNECT_MAX_SECONDS = int(os.environ.get("HAWEN_RECONNECT_MAX_SECONDS", "600"))

DEMO_CLINICIAN = {
    "name": "Harrison Wells",
    "email": os.environ.get("HAWEN_CLINICIAN_EMAIL", "clinician@hawen.demo"),
    "password": os.environ.get("HAWEN_CLINICIAN_PASSWORD", "Clinician-demo-1"),
}

CRISIS = {
    "country": "EG",
    "emergency": {"label": "Ambulance", "number": "123"},
    "hotline": {"label": "Egypt mental-health hotline", "number": "16328"},
}


def engine_paths() -> None:
    """Make the vendored engine importable (assessment_component and integration)."""
    for p in (ENGINE_ROOT / "Assessment_Diagnosis_Integration", ENGINE_ROOT):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))


TREATMENT_BACKEND = os.environ.get("HAWEN_TREATMENT_BACKEND", "gemini").lower()      # gemini | nvidia | local
if TREATMENT_BACKEND not in ("gemini", "nvidia", "local"):
    raise ValueError("HAWEN_TREATMENT_BACKEND must be gemini, nvidia or local")


def env_model(name: str) -> str | None:
    """Optional model-name override, e.g. HAWEN_THERAPY_GEMMA_MODEL=gemma-4-26b-a4b-it."""
    return os.environ.get(name, "").strip() or None


def missing_keys(module: str, mode: str) -> list[str]:
    """Names of API keys a live module needs and the environment lacks."""
    if mode != "live":
        return []
    treat = {"gemini": ["GOOGLE_API_KEY"], "nvidia": ["NVIDIA_API_KEY"], "local": []}[TREATMENT_BACKEND]
    need = {"assessment": ["GOOGLE_API_KEY"], "treatment": treat,
            "therapy": ["GOOGLE_API_KEY", "NVIDIA_API_KEY"]}[module]
    return [k for k in need if not os.environ.get(k, "").strip()]
