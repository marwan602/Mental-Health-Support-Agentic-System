"""Clinician review routes (Developer B)."""
import hmac
import os

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field

from .. import care_service, monitoring_service, review_service
from ..ports import EngineError
from .deps import clinician_only

router = APIRouter()


class Outcome(BaseModel):
    outcome: str = Field(max_length=40)
    interpretation: str = Field(default="", max_length=4000)


class Note(BaseModel):
    note: str = Field(default="", max_length=4000)


class Decision(BaseModel):
    decision: str = Field(max_length=40)
    rationale: str = Field(default="", max_length=4000)


class ProgressDecision(BaseModel):
    decision: str = Field(max_length=40)
    note: str = Field(default="", max_length=1000)


class InterveneBody(BaseModel):
    message: str = Field(default="", max_length=4000)


class InterventionMessage(BaseModel):
    text: str = Field(max_length=4000)


@router.get("/api/review/queue")
def r_queue(user: dict = Depends(clinician_only)):
    return review_service.queue(user["id"])


@router.get("/api/review/patients")
def r_patients(filter: str = "all", search: str = "", user: dict = Depends(clinician_only)):
    return review_service.patients(user["id"], filter, search)


@router.get("/api/review/patients/{pid}")
def r_case(pid: str, user: dict = Depends(clinician_only)):
    return review_service.case(user["id"], pid)


@router.get("/api/review/assessments/{aid}")
def r_assessment(aid: str, user: dict = Depends(clinician_only)):
    return review_service.assessment(user["id"], aid)


@router.post("/api/review/assessments/{aid}/outcome")
def r_outcome(aid: str, body: Outcome, user: dict = Depends(clinician_only)):
    return review_service.set_outcome(user["id"], aid, body.outcome, body.interpretation)


@router.post("/api/review/assessments/{aid}/request-info")
def r_request_info(aid: str, body: Note, user: dict = Depends(clinician_only)):
    return review_service.request_info(user["id"], aid, body.note)


@router.get("/api/review/patients/{pid}/plan")
def r_plan(pid: str, user: dict = Depends(clinician_only)):
    return review_service.plan(user["id"], pid)


@router.post("/api/review/patients/{pid}/plan/decision")
def r_plan_decision(pid: str, body: Decision, user: dict = Depends(clinician_only)):
    return review_service.plan_decision(user["id"], pid, body.decision, body.rationale)


@router.get("/api/review/patients/{pid}/progress")
def r_progress(pid: str, user: dict = Depends(clinician_only)):
    return care_service.clinician_progress(user["id"], pid)


@router.post("/api/review/patients/{pid}/progress/decision")
def r_progress_decision(pid: str, body: ProgressDecision, user: dict = Depends(clinician_only)):
    return care_service.progress_decision(user["id"], pid, body.decision, body.note)


@router.post("/api/review/safety/{flag_id}/handled")
def r_flag_handled(flag_id: str, user: dict = Depends(clinician_only)):
    return care_service.handle_flag(user["id"], flag_id)


@router.get("/api/review/sessions/{sid}")
def r_session(sid: str, user: dict = Depends(clinician_only)):
    return review_service.session(user["id"], sid)


@router.get("/api/review/monitoring")
def r_monitoring(user: dict = Depends(clinician_only)):
    return review_service.monitoring_overview(user["id"])


@router.get("/api/review/monitoring/sessions/{kind}/{session_id}")
def r_monitoring_session(kind: str, session_id: str, user: dict = Depends(clinician_only)):
    return review_service.monitoring_session(user["id"], kind, session_id)


@router.post("/api/review/monitoring/sessions/{kind}/{session_id}/intervene")
def r_monitoring_intervene(kind: str, session_id: str, body: InterveneBody, user: dict = Depends(clinician_only)):
    return review_service.intervene_session(user["id"], kind, session_id, body.message)


@router.post("/api/review/monitoring/sessions/{kind}/{session_id}/message")
def r_monitoring_message(kind: str, session_id: str, body: InterventionMessage, user: dict = Depends(clinician_only)):
    return review_service.send_intervention_message(user["id"], kind, session_id, body.text)


@router.post("/api/review/monitoring/sessions/{kind}/{session_id}/release")
def r_monitoring_release(kind: str, session_id: str, user: dict = Depends(clinician_only)):
    return review_service.release_session(user["id"], kind, session_id)


@router.post("/api/review/monitoring/sessions/{kind}/{session_id}/end")
def r_monitoring_end(kind: str, session_id: str, user: dict = Depends(clinician_only)):
    return review_service.end_monitored_session(user["id"], kind, session_id)


@router.get("/api/clinician/model-monitoring")
def r_rubric_monitoring(modality: str = "all", user: dict = Depends(clinician_only)):
    return monitoring_service.get_monitoring(user["id"], modality)


@router.post("/api/clinician/model-monitoring/run-batch")
def r_rubric_monitoring_run_batch(user: dict = Depends(clinician_only)):
    return monitoring_service.run_batch_now(user["id"])


@router.post("/api/clinician/model-monitoring/poll")
def r_rubric_monitoring_poll(user: dict = Depends(clinician_only)):
    return monitoring_service.poll_pending_batches()


@router.get("/api/clinician/model-monitoring/sessions/{sid}")
def r_rubric_monitoring_session(sid: str, user: dict = Depends(clinician_only)):
    return monitoring_service.get_session_evaluation(user["id"], sid)


@router.post("/api/internal/monitoring/weekly")
def r_internal_weekly_monitoring(x_cron_secret: str | None = Header(default=None, alias="X-Cron-Secret")):
    expected = (os.environ.get("CRON_SECRET") or "").strip()
    provided = (x_cron_secret or "").strip()
    if not expected or not provided or not hmac.compare_digest(provided, expected):
        raise EngineError("FORBIDDEN", "Invalid or missing cron secret.")
    return monitoring_service.run_weekly_scheduled_batch()
