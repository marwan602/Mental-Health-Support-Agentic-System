"""Treatment plan routes (Developer A)."""
from fastapi import APIRouter, Depends

from .. import plan_service
from .deps import patient_only

router = APIRouter()


@router.get("/api/plan")
def plan_get(user: dict = Depends(patient_only)):
    return plan_service.patient_view(user["id"])


@router.post("/api/plan/generate", status_code=202)
def plan_generate(user: dict = Depends(patient_only)):
    return plan_service.generate_requested(user["id"])
