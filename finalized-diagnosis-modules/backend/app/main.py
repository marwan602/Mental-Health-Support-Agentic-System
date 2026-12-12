"""hawen backend: FastAPI app. One process serves the API and, when built, the frontend."""
import re
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictInt

import time
from collections import defaultdict, deque

from . import assessment_service, care_service, config, core, db, plan_service, review_service, security, therapy_service
from .ports import EngineError

STATUS = {"INVALID_INPUT": 422, "AGE_NOT_ELIGIBLE": 422, "WEAK_PASSWORD": 422, "OUT_OF_SCOPE_CONTENT": 422, "QUESTION_MISMATCH": 409,
          "ASSESSMENT_RETRY_REQUIRED": 409, "ASSESSMENT_REPLAY_UNRECOVERABLE": 409,
          "REPLY_CONFLICT": 409, "SESSION_COMPLETE": 409, "SESSION_ACTIVE": 409, "ASSESSMENT_EXISTS": 409, "PLAN_EXISTS": 409, "EMAIL_TAKEN": 409,
          "SESSION_NOT_FOUND": 404, "NONE": 404, "PLAN_NOT_READY": 403, "GATE_BLOCKED": 403, "FORBIDDEN": 403, "UNAUTHENTICATED": 401,
          "BAD_CREDENTIALS": 401, "MISSING_KEYS": 503, "CSRF": 403, "RATE_LIMITED": 429}


def seed() -> None:
    db.init()
    c = config.DEMO_CLINICIAN
    if not db.one("SELECT 1 FROM users WHERE email=?", c["email"]):
        db.run("INSERT INTO users(id, name, email, password_hash, role, age, created_at) VALUES(?,?,?,?,?,?,?)",
               db.new_id(), c["name"], c["email"], security.hash_password(c["password"]), "clinician", None, db.now())


@asynccontextmanager
async def lifespan(_: FastAPI):
    seed()
    core.recover_jobs()
    yield


app = FastAPI(title="hawen", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")


def err_response(code: str, message: str, status: int | None = None, retryable: bool = False) -> JSONResponse:
    status = status or (503 if retryable else STATUS.get(code, 500))
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


@app.exception_handler(EngineError)
async def _engine_error(_: Request, exc: EngineError):
    return err_response(exc.code, exc.message, retryable=exc.retryable)


@app.exception_handler(RequestValidationError)
async def _validation(_: Request, exc: RequestValidationError):
    return err_response("INVALID_INPUT", "Check the details and try again.", 422)


@app.middleware("http")
async def csrf_guard(request: Request, call_next):
    if request.url.path.startswith("/api") and request.method in ("POST", "PUT", "PATCH", "DELETE") \
            and request.headers.get("x-requested-with") != "hawen":
        return err_response("CSRF", "Missing request header.", 403)
    return await call_next(request)


# ------------------------------------------------------------------ auth ---

def current_user(request: Request) -> dict:
    token = request.cookies.get(config.COOKIE_NAME)
    if not token:
        raise EngineError("UNAUTHENTICATED", "Please sign in.")
    row = db.one("""SELECT u.* FROM auth_sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires_at>?""",
                 security.token_hash(token), db.now())
    if not row:
        raise EngineError("UNAUTHENTICATED", "Please sign in.")
    return dict(row)


def patient_only(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "patient":
        raise EngineError("FORBIDDEN", "This page is for patients.")
    return user


def clinician_only(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "clinician":
        raise EngineError("FORBIDDEN", "This page is for clinicians.")
    return user


def public(user: dict) -> dict:
    return {"id": user["id"], "name": user["name"], "email": user["email"], "role": user["role"], "age": user["age"]}


def start_session(response: Response, user_id: str) -> None:
    token = security.new_token()
    expires = (datetime.now(timezone.utc) + timedelta(days=config.SESSION_DAYS)).isoformat(timespec="seconds")
    db.run("INSERT INTO auth_sessions(token_hash, user_id, expires_at) VALUES(?,?,?)", security.token_hash(token), user_id, expires)
    response.set_cookie(config.COOKIE_NAME, token, httponly=True, samesite="lax", secure=config.SECURE_COOKIES,
                        max_age=config.SESSION_DAYS * 86400, path="/")


class Signup(BaseModel):
    name: str = Field(max_length=100)
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)
    age: StrictInt = Field(ge=0, le=130)


class Login(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


_fails: dict[str, deque] = defaultdict(deque)
LOGIN_LIMIT, LOGIN_WINDOW = 8, 600


def _rate_limited(key: str) -> bool:
    q = _fails[key]
    while q and time.time() - q[0] > LOGIN_WINDOW:
        q.popleft()
    return len(q) >= LOGIN_LIMIT


@app.post("/api/auth/signup", status_code=201)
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
            db.run("INSERT INTO users(id, name, email, password_hash, role, age, created_at) VALUES(?,?,?,?,?,?,?)",
                   uid, body.name.strip(), email, pw_hash, "patient", body.age, db.now())
            clinician = db.one("SELECT id FROM users WHERE role='clinician' ORDER BY created_at LIMIT 1")
            if clinician:
                db.run("INSERT INTO assignments(patient_id, clinician_id) VALUES(?,?)", uid, clinician["id"])
    except sqlite3.IntegrityError:                    # two sign-ups with the same email at the same moment
        raise EngineError("EMAIL_TAKEN", "That email already has an account.")
    start_session(response, uid)
    db.audit(uid, "auth.signup")
    return {"user": public(dict(db.one("SELECT * FROM users WHERE id=?", uid)))}


@app.post("/api/auth/login")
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


@app.post("/api/auth/logout", status_code=204)
def logout(request: Request, response: Response):
    token = request.cookies.get(config.COOKIE_NAME)
    if token:
        db.run("DELETE FROM auth_sessions WHERE token_hash=?", security.token_hash(token))
    response.delete_cookie(config.COOKIE_NAME, path="/")
    return Response(status_code=204)


@app.get("/api/me")
def me(user: dict = Depends(current_user)):
    return {"user": public(user)}


@app.get("/api/crisis")
def crisis(request: Request):
    out = dict(config.CRISIS)
    try:
        user = current_user(request)
        if user["role"] == "patient":
            out["trusted_contact"] = care_service.contact(user["id"])
    except EngineError:
        pass
    return out


@app.get("/api/health")
def health():
    return {"ok": True, "modes": {"assessment": config.ASSESSMENT_MODE, "treatment": config.TREATMENT_MODE, "therapy": config.THERAPY_MODE},
            "missing_keys": {m: config.missing_keys(m, mode) for m, mode in
                             (("assessment", config.ASSESSMENT_MODE), ("treatment", config.TREATMENT_MODE), ("therapy", config.THERAPY_MODE))}}


# ------------------------------------------------------------------ patient ---

@app.get("/api/home")
def home(user: dict = Depends(patient_only)):
    pid = user["id"]
    a = db.one("SELECT * FROM assessments WHERE patient_id=? ORDER BY created_at DESC LIMIT 1", pid)
    p = plan_service.latest(pid)
    pstatus = plan_service.api_status(p)
    if not a:
        stage = "assessment_not_started"
    elif a["state"] != "complete":
        stage = "assessment_in_progress"
    elif pstatus == "none" or pstatus == "failed":
        stage = "assessment_done_no_plan"
    elif pstatus == "generating":
        stage = "plan_generating"
    else:
        stage = {"ready": "plan_ready", "approved": "plan_approved", "returned": "plan_returned"}[pstatus]
    info = therapy_service.next_session(pid) if p else {"number": 1, "focus": None, "can_start": False, "reason_blocked": "No plan yet.", "active_session_id": None}
    practices = [{"id": r["id"], "text": r["text"], "done": bool(r["done"]), "from_session": r["from_session"]}
                 for r in db.q("SELECT * FROM practices WHERE patient_id=? ORDER BY created_at DESC", pid)]
    return {"stage": stage, "user": {"name": user["name"]},
            "assessment": {"id": a["id"], "state": a["state"], "accepted_replies": a["accepted_replies"]} if a else None,
            "plan": {"status": pstatus}, "next_session": {k: info[k] for k in ("number", "focus", "can_start", "reason_blocked")},
            "active_session_id": info["active_session_id"], "practices": practices, "recent_activities": care_service.recent_activities(pid)}


@app.post("/api/practices/{practice_id}/toggle")
def toggle_practice(practice_id: str, user: dict = Depends(patient_only)):
    row = db.one("SELECT * FROM practices WHERE id=? AND patient_id=?", practice_id, user["id"])
    if not row:
        raise EngineError("SESSION_NOT_FOUND", "Practice not found.")
    done = 0 if row["done"] else 1
    db.run("UPDATE practices SET done=? WHERE id=?", done, practice_id)
    return {"id": practice_id, "done": bool(done)}


class Reply(BaseModel):
    question_id: str = Field(max_length=64)
    text: str = Field(max_length=4000)
    idempotency_key: str | None = Field(default=None, max_length=64)


@app.post("/api/assessments", status_code=201)
def assessments_start(user: dict = Depends(patient_only)):
    return assessment_service.start(user)


@app.get("/api/assessments/current")
def assessments_current(user: dict = Depends(patient_only)):
    row = db.one("SELECT id FROM assessments WHERE patient_id=? ORDER BY created_at DESC LIMIT 1", user["id"])
    if not row:
        raise EngineError("NONE", "No assessment yet.")
    return assessment_service.view(row["id"])


@app.get("/api/assessments/{aid}")
def assessments_get(aid: str, user: dict = Depends(patient_only)):
    assessment_service.owned(user, aid)
    return assessment_service.view(aid)


@app.post("/api/assessments/{aid}/replies", status_code=202)
def assessments_reply(aid: str, body: Reply, user: dict = Depends(patient_only)):
    return assessment_service.submit(user, aid, body.question_id, body.text, body.idempotency_key)


@app.post("/api/assessments/{aid}/retry", status_code=202)
def assessments_retry(aid: str, user: dict = Depends(patient_only)):
    return assessment_service.retry_saved_reply(user, aid)


@app.post("/api/assessments/{aid}/resume")
def assessments_resume(aid: str, user: dict = Depends(patient_only)):
    return assessment_service.resume(user, aid)


@app.post("/api/assessments/{aid}/end", status_code=202)
def assessments_end(aid: str, user: dict = Depends(patient_only)):
    return assessment_service.end(user, aid)


@app.get("/api/plan")
def plan_get(user: dict = Depends(patient_only)):
    return plan_service.patient_view(user["id"])


@app.post("/api/plan/generate", status_code=202)
def plan_generate(user: dict = Depends(patient_only)):
    return plan_service.generate_requested(user["id"])


class TherapyReply(BaseModel):
    text: str = Field(max_length=4000)
    turn_id: str = Field(max_length=64)


@app.get("/api/therapy")
def therapy_overview(user: dict = Depends(patient_only)):
    return therapy_service.overview(user)


@app.post("/api/therapy/sessions", status_code=201)
def therapy_start(user: dict = Depends(patient_only)):
    return therapy_service.start(user)


@app.get("/api/therapy/sessions/{sid}")
def therapy_get(sid: str, user: dict = Depends(patient_only)):
    return therapy_service.view(user, sid)


@app.post("/api/therapy/sessions/{sid}/replies", status_code=202)
def therapy_reply(sid: str, body: TherapyReply, user: dict = Depends(patient_only)):
    return therapy_service.reply(user, sid, body.text, body.turn_id)


@app.post("/api/therapy/sessions/{sid}/end", status_code=202)
def therapy_end(sid: str, user: dict = Depends(patient_only)):
    return therapy_service.end(user, sid)


# ------------------------------------------------------------------ P1: care features (patient) ---

class Feedback(BaseModel):
    rating: StrictInt
    note: str = Field(default="", max_length=1000)


class Checkin(BaseModel):
    answers: list[StrictInt] = Field(max_length=10)


class JournalIn(BaseModel):
    title: str = Field(default="", max_length=120)
    body: str = Field(max_length=8000)
    tag: str | None = Field(default=None, max_length=40)


class TalkIn(BaseModel):
    text: str = Field(max_length=2000)


class ContactIn(BaseModel):
    name: str = Field(max_length=100)
    phone: str = Field(default="", max_length=30)
    note: str = Field(default="", max_length=200)


class DeleteIn(BaseModel):
    password: str = Field(max_length=200)


@app.post("/api/therapy/sessions/{sid}/feedback")
def therapy_feedback(sid: str, body: Feedback, user: dict = Depends(patient_only)):
    return care_service.submit_feedback(user, sid, body.rating, body.note)


@app.get("/api/checkins/core10")
def core10(user: dict = Depends(patient_only)):
    return care_service.core10_form()


@app.post("/api/checkins")
def checkin(body: Checkin, user: dict = Depends(patient_only)):
    return care_service.submit_checkin(user, body.answers)


@app.get("/api/progress")
def progress(user: dict = Depends(patient_only)):
    return care_service.progress(user)


@app.get("/api/activities")
def activities(user: dict = Depends(patient_only)):
    return care_service.activity_categories()


@app.get("/api/activities/{key}")
def activity_category(key: str, user: dict = Depends(patient_only)):
    return care_service.activity_category(user, key)


@app.post("/api/activities/{activity_id}/complete")
def activity_complete(activity_id: str, user: dict = Depends(patient_only)):
    return care_service.complete_activity(user, activity_id)


@app.get("/api/journal")
def journal(user: dict = Depends(patient_only)):
    return care_service.journal_list(user)


@app.post("/api/journal", status_code=201)
def journal_add(body: JournalIn, user: dict = Depends(patient_only)):
    return care_service.journal_add(user, body.title, body.body, body.tag)


@app.delete("/api/journal/{eid}")
def journal_delete(eid: str, user: dict = Depends(patient_only)):
    return care_service.journal_delete(user, eid)


@app.get("/api/talk")
def talk(user: dict = Depends(patient_only)):
    return care_service.talk_history(user)


@app.post("/api/talk")
def talk_send(body: TalkIn, user: dict = Depends(patient_only)):
    return care_service.talk_send(user, body.text)


@app.get("/api/profile")
def profile(user: dict = Depends(current_user)):
    return care_service.profile(user)


@app.patch("/api/profile")
def profile_update(body: dict, user: dict = Depends(current_user)):
    return care_service.update_profile(user, body)


@app.put("/api/trusted-contact")
def trusted_contact_set(body: ContactIn, user: dict = Depends(patient_only)):
    return care_service.set_contact(user, body.name, body.phone, body.note)


@app.delete("/api/trusted-contact")
def trusted_contact_clear(user: dict = Depends(patient_only)):
    return care_service.clear_contact(user)


@app.post("/api/me/export")
def me_export(user: dict = Depends(patient_only)):
    return care_service.export_data(user)


@app.post("/api/me/delete")
def me_delete(body: DeleteIn, response: Response, user: dict = Depends(patient_only)):
    if not security.verify_password(body.password, user["password_hash"]):
        raise EngineError("BAD_CREDENTIALS", "That password is not right.")
    out = care_service.delete_account(user)
    response.delete_cookie(config.COOKIE_NAME, path="/")
    return out


# ------------------------------------------------------------------ clinician ---

class Outcome(BaseModel):
    outcome: str = Field(max_length=40)
    interpretation: str = Field(default="", max_length=4000)


class Note(BaseModel):
    note: str = Field(default="", max_length=4000)


class Decision(BaseModel):
    decision: str = Field(max_length=40)
    rationale: str = Field(default="", max_length=4000)


@app.get("/api/review/queue")
def r_queue(user: dict = Depends(clinician_only)):
    return review_service.queue(user["id"])


@app.get("/api/review/patients")
def r_patients(filter: str = "all", user: dict = Depends(clinician_only)):
    return review_service.patients(user["id"], filter)


@app.get("/api/review/patients/{pid}")
def r_case(pid: str, user: dict = Depends(clinician_only)):
    return review_service.case(user["id"], pid)


@app.get("/api/review/assessments/{aid}")
def r_assessment(aid: str, user: dict = Depends(clinician_only)):
    return review_service.assessment(user["id"], aid)


@app.post("/api/review/assessments/{aid}/outcome")
def r_outcome(aid: str, body: Outcome, user: dict = Depends(clinician_only)):
    return review_service.set_outcome(user["id"], aid, body.outcome, body.interpretation)


@app.post("/api/review/assessments/{aid}/request-info")
def r_request_info(aid: str, body: Note, user: dict = Depends(clinician_only)):
    return review_service.request_info(user["id"], aid, body.note)


@app.get("/api/review/patients/{pid}/plan")
def r_plan(pid: str, user: dict = Depends(clinician_only)):
    return review_service.plan(user["id"], pid)


@app.post("/api/review/patients/{pid}/plan/decision")
def r_plan_decision(pid: str, body: Decision, user: dict = Depends(clinician_only)):
    return review_service.plan_decision(user["id"], pid, body.decision, body.rationale)


class ProgressDecision(BaseModel):
    decision: str = Field(max_length=40)
    note: str = Field(default="", max_length=1000)


@app.get("/api/review/patients/{pid}/progress")
def r_progress(pid: str, user: dict = Depends(clinician_only)):
    return care_service.clinician_progress(user["id"], pid)


@app.post("/api/review/patients/{pid}/progress/decision")
def r_progress_decision(pid: str, body: ProgressDecision, user: dict = Depends(clinician_only)):
    return care_service.progress_decision(user["id"], pid, body.decision, body.note)


@app.post("/api/review/safety/{flag_id}/handled")
def r_flag_handled(flag_id: str, user: dict = Depends(clinician_only)):
    return care_service.handle_flag(user["id"], flag_id)


@app.get("/api/review/sessions/{sid}")
def r_session(sid: str, user: dict = Depends(clinician_only)):
    return review_service.session(user["id"], sid)


# ------------------------------------------------------------------ frontend ---

if config.FRONTEND_DIST.is_dir():
    app.mount("/assets", StaticFiles(directory=config.FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            return err_response("NONE", "Not found.", 404)
        target = config.FRONTEND_DIST / path
        return FileResponse(target if path and target.is_file() else config.FRONTEND_DIST / "index.html")
