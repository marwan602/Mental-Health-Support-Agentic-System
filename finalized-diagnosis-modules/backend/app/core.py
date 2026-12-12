"""Adapter registry, unified patient record, and the background job runner."""
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from . import config, db
from .ports import EngineError

_adapters: dict[str, object] = {}
_adapter_lock = threading.Lock()


def adapter(module: str):
    """Build (once) the adapter for a module in its configured mode. Missing keys surface as EngineError('MISSING_KEYS')."""
    with _adapter_lock:
        if module in _adapters:
            return _adapters[module]
        from .adapters import assessment, therapy, treatment
        mode = {"assessment": config.ASSESSMENT_MODE, "treatment": config.TREATMENT_MODE, "therapy": config.THERAPY_MODE}[module]
        built = {"assessment": assessment.build, "treatment": treatment.build, "therapy": therapy.build}[module](mode)
        _adapters[module] = built
        return built


def adapter_for_assessment(mode: str):
    """Sessions stay pinned to the mode they started with."""
    with _adapter_lock:
        key = f"assessment:{mode}"
        if key not in _adapters:
            from .adapters import assessment
            _adapters[key] = assessment.build(mode)
        return _adapters[key]


def reset_adapters() -> None:
    _adapters.clear()


# ------------------------------------------------------------------ gate and record ---

def clinical_gate(handoff: dict) -> list[str]:
    """Same rule as integration.pipeline.check_clinical_gate (verified equal in the preflight)."""
    config.engine_paths()
    from integration.pipeline import check_clinical_gate
    return check_clinical_gate(handoff or {})


def patient_record(patient_id: str) -> dict:
    """Build the engine's unified patient_record from the app database."""
    config.engine_paths()
    from integration.patient_record import build_treatment_input, create_record, empty_therapy_state
    user = db.one("SELECT * FROM users WHERE id=?", patient_id)
    record = create_record(name=user["name"], age=int(user["age"] or 30), run_id=patient_id[:12])
    a = db.one("SELECT * FROM assessments WHERE patient_id=? AND state='complete' ORDER BY created_at DESC LIMIT 1", patient_id)
    if a and a["handoff_json"]:
        record["assessment_handoff"] = db.jload(a["handoff_json"])
        record["assessment_meta"] = {"assessment_id": a["id"], "engine_mode": a["engine_mode"]}
        record["treatment_input"] = build_treatment_input(record)
    plan = db.one("SELECT * FROM plans WHERE patient_id=? AND status IN ('ready','approved') ORDER BY created_at DESC LIMIT 1", patient_id)
    if plan:
        record["treatment_plan"] = plan["raw_text"]
        record["treatment_review_approved"] = plan["decision"] == "approved"
    ts = db.one("SELECT * FROM therapy_state WHERE patient_id=?", patient_id)
    if ts:
        record["therapy_state"] = db.jload(ts["state_json"], empty_therapy_state())
        record["sessions"] = db.jload(ts["sessions_json"], [])
    return record


def save_therapy_state(patient_id: str, state: dict, sessions: list) -> None:
    db.run("""INSERT INTO therapy_state(patient_id, state_json, sessions_json) VALUES(?,?,?)
              ON CONFLICT(patient_id) DO UPDATE SET state_json=excluded.state_json, sessions_json=excluded.sessions_json""",
           patient_id, db.jdump(state), db.jdump(sessions))


# ------------------------------------------------------------------ jobs ---

_handlers: dict[str, Callable[[str], None]] = {}
_pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="hawen-job")
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


_on_failure: dict[str, Callable[[str, str], None]] = {}


def handler(kind: str, on_failure: Callable[[str, str], None] | None = None):
    def deco(fn):
        _handlers[kind] = fn
        if on_failure:
            _on_failure[kind] = on_failure
        return fn
    return deco


def _lock_for(ref: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(ref, threading.Lock())


def create_job(kind: str, ref: str) -> str:
    job_id = db.new_id()
    db.run("INSERT INTO jobs(id, kind, ref, status, created_at, updated_at) VALUES(?,?,?,?,?,?)",
           job_id, kind, ref, "queued", db.now(), db.now())
    return job_id


def dispatch_job(job_id: str) -> None:
    _pool.submit(_run_job, job_id)


def enqueue(kind: str, ref: str) -> str:
    job_id = create_job(kind, ref)
    dispatch_job(job_id)
    return job_id


def _run_job(job_id: str) -> None:
    job = db.one("SELECT * FROM jobs WHERE id=?", job_id)
    if not job or job["status"] == "done":
        return
    with _lock_for(job["ref"]):
        db.run("UPDATE jobs SET status='running', attempts=attempts+1, updated_at=? WHERE id=?", db.now(), job_id)
        try:
            _handlers[job["kind"]](job["ref"])
            db.run("UPDATE jobs SET status='done', updated_at=? WHERE id=?", db.now(), job_id)
        except Exception as exc:  # noqa: BLE001 - recorded, never raised to the pool
            db.run("UPDATE jobs SET status='failed', error=?, updated_at=? WHERE id=?",
                   f"{type(exc).__name__}: {exc}\n{traceback.format_exc()[-800:]}", db.now(), job_id)
            hook = _on_failure.get(job["kind"])
            if hook:                                     # never leave a patient waiting on a job that died
                try:
                    hook(job["ref"], f"UNEXPECTED: {type(exc).__name__}")
                except Exception:  # noqa: BLE001
                    pass


def recover_jobs() -> int:
    """After a restart, run again every job that was queued or running. Handlers are idempotent."""
    rows = db.q("SELECT id FROM jobs WHERE status IN ('queued','running') ORDER BY created_at")
    for r in rows:
        _pool.submit(_run_job, r["id"])
    return len(rows)


def backoff_delays():
    """2s, 5s, 10s, then 20s and 30s repeated, until the reconnect window closes (HAWEN_BACKOFF_SCALE shrinks it for tests)."""
    import os
    scale = float(os.environ.get("HAWEN_BACKOFF_SCALE", "1"))
    for d in (2, 5, 10, 20):
        yield d * scale
    while True:
        yield 30 * scale


def with_reconnect(call: Callable[[], object], on_state: Callable[[bool], None]):
    """Run `call`, retrying retryable EngineErrors automatically. Shows 'reconnecting' to the patient meanwhile."""
    started = time.monotonic()
    delays = backoff_delays()
    while True:
        try:
            result = call()
            on_state(False)
            return result
        except EngineError as err:
            if not err.retryable or time.monotonic() - started > config.RECONNECT_MAX_SECONDS:
                on_state(False)
                raise
            on_state(True)
            time.sleep(next(delays))
