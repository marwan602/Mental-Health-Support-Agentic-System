"""Authentication, crisis info, and upgraded /api/health preflight checks."""
import re
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field, StrictInt

from .. import care_service, config, db, security
from ..ports import EngineError
from .deps import current_user, err_response, invalidate_session, public, start_session

router = APIRouter()

_fails: dict[str, deque] = defaultdict(deque)
LOGIN_LIMIT, LOGIN_WINDOW = 8, 600


def _rate_limited(key: str) -> bool:
    q = _fails[key]
    while q and time.time() - q[0] > LOGIN_WINDOW:
        q.popleft()
    return len(q) >= LOGIN_LIMIT


class Signup(BaseModel):
    name: str = Field(max_length=100)
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)
    age: StrictInt = Field(ge=0, le=130)


class Login(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


@router.post("/api/auth/signup", status_code=201)
def signup(body: Signup, response: Response):
    email = body.email.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or not body.name.strip():
        raise EngineError("INVALID_INPUT", "Enter your name and a valid email.")
    if body.age < 18:
        raise EngineError("AGE_NOT_ELIGIBLE", "You need to be 18 or older.")
    problem = security.password_problem(body.password)
    if problem:
        raise EngineError("WEAK_PASSWORD", problem)
    if db.one("SELECT 1 FROM users WHERE email=?", email):
        raise EngineError("EMAIL_TAKEN", "That email already has an account.")
    uid = db.new_id()
    pw_hash = security.hash_password(body.password)
    try:
        with db.tx():
            db.run(
                "INSERT INTO users(id, name, email, password_hash, role, age, created_at) VALUES(?,?,?,?,?,?,?)",
                uid,
                body.name.strip(),
                email,
                pw_hash,
                "patient",
                body.age,
                db.now(),
            )
            clinician = db.one("SELECT id FROM users WHERE role='clinician' ORDER BY created_at LIMIT 1")
            if clinician:
                db.run("INSERT INTO assignments(patient_id, clinician_id) VALUES(?,?)", uid, clinician["id"])
    except db.IntegrityError:
        raise EngineError("EMAIL_TAKEN", "That email already has an account.")
    start_session(response, uid)
    db.audit(uid, "auth.signup")
    return {"user": public(dict(db.one("SELECT * FROM users WHERE id=?", uid)))}


@router.post("/api/auth/login")
def login(body: Login, response: Response):
    key = body.email.strip().lower()
    if _rate_limited(key):
        return err_response("RATE_LIMITED", "Too many attempts. Wait a few minutes and try again.", 429)
    user = db.one("SELECT * FROM users WHERE email=?", key)
    if not user or not security.verify_password(body.password, user["password_hash"]):
        _fails[key].append(time.time())
        raise EngineError("BAD_CREDENTIALS", "Email or password is not right.")
    _fails.pop(key, None)
    start_session(response, user["id"])
    return {"user": public(dict(user))}


@router.post("/api/auth/logout", status_code=204)
def logout(request: Request, response: Response):
    token = request.cookies.get(config.COOKIE_NAME)
    if token:
        th = security.token_hash(token)
        db.run("DELETE FROM auth_sessions WHERE token_hash=?", th)
        invalidate_session(th)
    response.delete_cookie(config.COOKIE_NAME, path="/")
    return Response(status_code=204)


@router.get("/api/me")
def me(user: dict = Depends(current_user)):
    return {"user": public(user)}


@router.get("/api/crisis")
def crisis(request: Request):
    out = dict(config.CRISIS)
    try:
        user = current_user(request)
        if user["role"] == "patient":
            out["trusted_contact"] = care_service.contact(user["id"])
    except EngineError:
        pass
    return out


def _nice_index_status() -> dict:
    chroma_dir = config.ENGINE_ROOT / "integration" / ".chroma_nice"
    pdf_path = config.ENGINE_ROOT / "Treatment Planning" / "NICE_Guidelines.pdf"
    has_chroma = chroma_dir.is_dir() and any(chroma_dir.iterdir())
    has_pdf = pdf_path.is_file()
    return {
        "ready": has_chroma or has_pdf,
        "chroma_indexed": has_chroma,
        "pdf_present": has_pdf,
    }


@router.get("/api/health")
def health():
    modes = {
        "assessment": config.ASSESSMENT_MODE,
        "treatment": config.TREATMENT_MODE,
        "therapy": config.THERAPY_MODE,
    }
    missing = {m: config.missing_keys(m, mode) for m, mode in modes.items()}
    nice = _nice_index_status()
    keys_ready = all(len(v) == 0 for v in missing.values())
    treatment_ready = (config.TREATMENT_MODE != "live") or (len(missing["treatment"]) == 0 and nice["ready"])
    ready = keys_ready and treatment_ready
    return {
        "ok": True,
        "ready": ready,
        "database": config.DB_BACKEND,
        "modes": modes,
        "missing_keys": missing,
        "nice_index": nice,
        "engine_root": str(config.ENGINE_ROOT),
    }
