"""Patient care, home, check-ins, progress, activities, journal, talk, and profile routes (Developer B)."""
from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field, StrictInt

from .. import care_service, config, db, plan_service, security, therapy_service
from ..ports import EngineError
from .deps import current_user, patient_only

router = APIRouter()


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


class CompanionIn(BaseModel):
    name: str | None = Field(default=None, max_length=24)
    action: str | None = Field(default=None, max_length=20)
    ambiance: str | None = Field(default=None, max_length=20)
    toggle_keepsake: str | None = Field(default=None, max_length=20)


@router.get("/api/home")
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
    comp = therapy_service._completed(pid)
    weeks = therapy_service._weeks(pid, plan=p) if p else []
    info = (
        therapy_service.next_session(pid, plan=p, completed=comp, weeks=weeks)
        if p
        else {"number": 1, "focus": None, "can_start": False, "reason_blocked": "No plan yet.", "active_session_id": None}
    )
    practices = [
        {"id": r["id"], "text": r["text"], "done": bool(r["done"]), "from_session": r["from_session"]}
        for r in db.q("SELECT * FROM practices WHERE patient_id=? ORDER BY created_at DESC", pid)
    ]
    rhythm = care_service.weekly_rhythm(pid)
    return {
        "stage": stage,
        "weekly_rhythm": rhythm["days"],
        "weekly_total": rhythm["total"],
        "daily_goals_done": care_service.today_daily_goals(pid),
        "total_sessions": len(weeks),
        "completed_sessions": comp,
        "checkin_completed_this_week": care_service.checkin_completed_this_week(pid),
        "user": {"name": user["name"]},
        "assessment": {"id": a["id"], "state": a["state"], "accepted_replies": a["accepted_replies"]} if a else None,
        "plan": {"status": pstatus},
        "next_session": {k: info[k] for k in ("number", "focus", "can_start", "reason_blocked")},
        "active_session_id": info["active_session_id"],
        "practices": practices,
        "recent_activities": care_service.recent_activities(pid),
    }


@router.post("/api/practices/{practice_id}/toggle")
def toggle_practice(practice_id: str, user: dict = Depends(patient_only)):
    row = db.one("SELECT * FROM practices WHERE id=? AND patient_id=?", practice_id, user["id"])
    if not row:
        raise EngineError("SESSION_NOT_FOUND", "Practice not found.")
    done = 0 if row["done"] else 1
    db.run("UPDATE practices SET done=? WHERE id=?", done, practice_id)
    return {"id": practice_id, "done": bool(done)}


@router.get("/api/checkins/core10")
def core10(user: dict = Depends(patient_only)):
    return care_service.core10_form()


@router.post("/api/daily-goals/{goal_id}/toggle")
def toggle_daily_goal(goal_id: str, user: dict = Depends(patient_only)):
    return care_service.toggle_daily_goal(user, goal_id)


@router.post("/api/checkins")
def checkin(body: Checkin, user: dict = Depends(patient_only)):
    return care_service.submit_checkin(user, body.answers)


@router.get("/api/progress")
def progress(user: dict = Depends(patient_only)):
    return care_service.progress(user)


@router.get("/api/activities")
def activities(user: dict = Depends(patient_only)):
    return care_service.activity_categories()


@router.get("/api/activities/{key}")
def activity_category(key: str, user: dict = Depends(patient_only)):
    return care_service.activity_category(user, key)


@router.post("/api/activities/{activity_id}/complete")
def activity_complete(activity_id: str, user: dict = Depends(patient_only)):
    return care_service.complete_activity(user, activity_id)


@router.get("/api/journal")
def journal(user: dict = Depends(patient_only)):
    return care_service.journal_list(user)


@router.post("/api/journal", status_code=201)
def journal_add(body: JournalIn, user: dict = Depends(patient_only)):
    return care_service.journal_add(user, body.title, body.body, body.tag)


@router.delete("/api/journal/{eid}")
def journal_delete(eid: str, user: dict = Depends(patient_only)):
    return care_service.journal_delete(user, eid)


@router.get("/api/talk")
def talk(user: dict = Depends(patient_only)):
    return care_service.talk_history(user)


@router.post("/api/talk")
def talk_send(body: TalkIn, user: dict = Depends(patient_only)):
    return care_service.talk_send(user, body.text)


@router.get("/api/profile")
def profile(user: dict = Depends(current_user)):
    return care_service.profile(user)


@router.patch("/api/profile")
def profile_update(body: dict, user: dict = Depends(current_user)):
    return care_service.update_profile(user, body)


@router.put("/api/trusted-contact")
def trusted_contact_set(body: ContactIn, user: dict = Depends(patient_only)):
    return care_service.set_contact(user, body.name, body.phone, body.note)


@router.delete("/api/trusted-contact")
def trusted_contact_clear(user: dict = Depends(patient_only)):
    return care_service.clear_contact(user)


@router.get("/api/companion")
def companion_get(user: dict = Depends(patient_only)):
    return care_service.companion_view(user)


@router.patch("/api/companion")
def companion_patch(body: CompanionIn, user: dict = Depends(patient_only)):
    return care_service.companion_update(
        user,
        name=body.name,
        action=body.action,
        ambiance=body.ambiance,
        toggle_keepsake=body.toggle_keepsake,
    )


@router.post("/api/me/export")
def me_export(user: dict = Depends(patient_only)):
    return care_service.export_data(user)


@router.post("/api/me/delete")
def me_delete(body: DeleteIn, response: Response, user: dict = Depends(patient_only)):
    if not security.verify_password(body.password, user["password_hash"]):
        raise EngineError("BAD_CREDENTIALS", "That password is not right.")
    out = care_service.delete_account(user)
    response.delete_cookie(config.COOKIE_NAME, path="/")
    return out
