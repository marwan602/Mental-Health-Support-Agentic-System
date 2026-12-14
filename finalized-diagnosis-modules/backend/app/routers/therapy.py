"""Therapy session routes (Developer A)."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, StrictInt

from .. import care_service, therapy_service
from .deps import patient_only

router = APIRouter()


class TherapyReply(BaseModel):
    text: str = Field(max_length=4000)
    turn_id: str = Field(max_length=64)


class Feedback(BaseModel):
    rating: StrictInt
    note: str = Field(default="", max_length=1000)


@router.get("/api/therapy")
def therapy_overview(user: dict = Depends(patient_only)):
    return therapy_service.overview(user)


@router.post("/api/therapy/sessions", status_code=201)
def therapy_start(user: dict = Depends(patient_only)):
    return therapy_service.start(user)


@router.get("/api/therapy/sessions/{sid}")
def therapy_get(sid: str, user: dict = Depends(patient_only)):
    return therapy_service.view(user, sid)


@router.post("/api/therapy/sessions/{sid}/replies", status_code=202)
def therapy_reply(sid: str, body: TherapyReply, user: dict = Depends(patient_only)):
    return therapy_service.reply(user, sid, body.text, body.turn_id)


@router.post("/api/therapy/sessions/{sid}/retry", status_code=202)
def therapy_retry(sid: str, user: dict = Depends(patient_only)):
    return therapy_service.retry(user, sid)


@router.post("/api/therapy/sessions/{sid}/end", status_code=202)
def therapy_end(sid: str, user: dict = Depends(patient_only)):
    return therapy_service.end(user, sid)


@router.post("/api/therapy/sessions/{sid}/feedback")
def therapy_feedback(sid: str, body: Feedback, user: dict = Depends(patient_only)):
    return care_service.submit_feedback(user, sid, body.rating, body.note)
