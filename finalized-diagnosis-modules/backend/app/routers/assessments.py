"""Assessment routes (Developer A)."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from .. import assessment_service, db
from ..ports import EngineError
from .deps import patient_only

router = APIRouter()


class Reply(BaseModel):
    question_id: str = Field(max_length=64)
    text: str = Field(max_length=4000)
    idempotency_key: str | None = Field(default=None, max_length=64)


@router.post("/api/assessments", status_code=201)
def assessments_start(user: dict = Depends(patient_only)):
    return assessment_service.start(user)


@router.get("/api/assessments/current")
def assessments_current(user: dict = Depends(patient_only)):
    row = db.one("SELECT id FROM assessments WHERE patient_id=? ORDER BY created_at DESC LIMIT 1", user["id"])
    if not row:
        raise EngineError("NONE", "No assessment yet.")
    return assessment_service.view(row["id"])


@router.get("/api/assessments/{aid}")
def assessments_get(aid: str, user: dict = Depends(patient_only)):
    assessment_service.owned(user, aid)
    return assessment_service.view(aid)


@router.post("/api/assessments/{aid}/replies", status_code=202)
def assessments_reply(aid: str, body: Reply, user: dict = Depends(patient_only)):
    return assessment_service.submit(user, aid, body.question_id, body.text, body.idempotency_key)


@router.post("/api/assessments/{aid}/retry", status_code=202)
def assessments_retry(aid: str, user: dict = Depends(patient_only)):
    return assessment_service.retry_saved_reply(user, aid)


@router.post("/api/assessments/{aid}/resume")
def assessments_resume(aid: str, user: dict = Depends(patient_only)):
    return assessment_service.resume(user, aid)


@router.post("/api/assessments/{aid}/end", status_code=202)
def assessments_end(aid: str, user: dict = Depends(patient_only)):
    return assessment_service.end(user, aid)
