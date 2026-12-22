"""Clinician review routes (Developer B)."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from .. import care_service, monitoring_service, review_service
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


@router.get("/api/clinician/model-monitoring")
def r_monitoring(modality: str = "all", user: dict = Depends(clinician_only)):
    return monitoring_service.get_monitoring(user["id"], modality)


@router.post("/api/clinician/model-monitoring/run-batch")
def r_monitoring_run(user: dict = Depends(clinician_only)):
    return monitoring_service.run_batch_now(user["id"])


@router.post("/api/clinician/model-monitoring/poll")
def r_monitoring_poll(user: dict = Depends(clinician_only)):
    return monitoring_service.poll_pending_batches()


@router.get("/api/clinician/model-monitoring/sessions/{sid}")
def r_monitoring_session(sid: str, user: dict = Depends(clinician_only)):
    return monitoring_service.get_session_evaluation(user["id"], sid)
