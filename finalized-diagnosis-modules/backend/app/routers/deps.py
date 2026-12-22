"""Shared HTTP helpers and auth/RBAC dependencies used across routers."""
import threading
import time
from datetime import datetime, timedelta, timezone

from fastapi import Depends, Request, Response
from fastapi.responses import JSONResponse

from .. import config, db, security
from ..ports import EngineError

_SESSION_CACHE_TTL = 30.0
_SESSION_CACHE: dict[tuple[str, str, str], tuple[float, dict]] = {}
_SESSION_CACHE_LOCK = threading.Lock()


def _cache_scope() -> tuple[str, str]:
    return (config.DB_BACKEND, config.DATABASE_URL if db.is_postgres() else str(config.DB_PATH))


def invalidate_session(token_hash: str) -> None:
    scope = _cache_scope()
    with _SESSION_CACHE_LOCK:
        _SESSION_CACHE.pop((scope[0], scope[1], token_hash), None)


def invalidate_user_sessions(user_id: str) -> None:
    with _SESSION_CACHE_LOCK:
        stale = [k for k, (_, u) in _SESSION_CACHE.items() if u.get("id") == user_id]
        for k in stale:
            _SESSION_CACHE.pop(k, None)

STATUS = {
    "INVALID_INPUT": 422,
    "AGE_NOT_ELIGIBLE": 422,
    "WEAK_PASSWORD": 422,
    "OUT_OF_SCOPE_CONTENT": 422,
    "QUESTION_MISMATCH": 409,
    "ASSESSMENT_RETRY_REQUIRED": 409,
    "ASSESSMENT_REPLAY_UNRECOVERABLE": 409,
    "REPLY_CONFLICT": 409,
    "SESSION_COMPLETE": 409,
    "SESSION_ACTIVE": 409,
    "SESSION_RETRY_UNAVAILABLE": 409,
    "INTERVENTION_REQUIRED": 409,
    "ASSESSMENT_EXISTS": 409,
    "PLAN_EXISTS": 409,
    "EMAIL_TAKEN": 409,
    "SESSION_NOT_FOUND": 404,
    "NONE": 404,
    "PLAN_NOT_READY": 403,
    "GATE_BLOCKED": 403,
    "FORBIDDEN": 403,
    "UNAUTHENTICATED": 401,
    "BAD_CREDENTIALS": 401,
    "MISSING_KEYS": 503,
    "CSRF": 403,
    "RATE_LIMITED": 429,
}


def err_response(code: str, message: str, status: int | None = None, retryable: bool = False) -> JSONResponse:
    status = status or (503 if retryable else STATUS.get(code, 500))
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def current_user(request: Request) -> dict:
    token = request.cookies.get(config.COOKIE_NAME)
    if not token:
        raise EngineError("UNAUTHENTICATED", "Please sign in.")
    th = security.token_hash(token)
    cache_key = (*_cache_scope(), th)
    now_mono = time.monotonic()
    with _SESSION_CACHE_LOCK:
        cached = _SESSION_CACHE.get(cache_key)
        if cached and cached[0] > now_mono:
            return dict(cached[1])
    row = db.one(
        """SELECT u.* FROM auth_sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires_at>?""",
        th,
        db.now(),
    )
    if not row:
        with _SESSION_CACHE_LOCK:
            _SESSION_CACHE.pop(cache_key, None)
        raise EngineError("UNAUTHENTICATED", "Please sign in.")
    user = dict(row)
    with _SESSION_CACHE_LOCK:
        if len(_SESSION_CACHE) > 256:
            _SESSION_CACHE.clear()
        _SESSION_CACHE[cache_key] = (now_mono + _SESSION_CACHE_TTL, user)
    return dict(user)


def patient_only(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "patient":
        raise EngineError("FORBIDDEN", "This page is for patients.")
    return user


def clinician_only(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "clinician":
        raise EngineError("FORBIDDEN", "This page is for clinicians.")
    return user


def public(user: dict) -> dict:
    return {
        "id": user["id"],
        "name": user["name"],
        "email": user["email"],
        "role": user["role"],
        "age": user["age"],
    }


def start_session(response: Response, user_id: str) -> None:
    token = security.new_token()
    expires = (datetime.now(timezone.utc) + timedelta(days=config.SESSION_DAYS)).isoformat(timespec="seconds")
    db.run(
        "INSERT INTO auth_sessions(token_hash, user_id, expires_at) VALUES(?,?,?)",
        security.token_hash(token),
        user_id,
        expires,
    )
    response.set_cookie(
        config.COOKIE_NAME,
        token,
        httponly=True,
        samesite="lax",
        secure=config.SECURE_COOKIES,
        max_age=config.SESSION_DAYS * 86400,
        path="/",
    )
