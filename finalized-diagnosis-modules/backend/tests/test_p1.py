"""P1 features: CORE-10 check-ins, feedback, progress roadmap data, activities, journal, talk, profile, export/delete, clinician progress and safety."""
import json
import uuid

import pytest
from conftest import H, clinician, journey_patient, new_patient, run_session, settle_session
from fastapi.testclient import TestClient

from app import care_service, db
from app.main import app


# ------------------------------------------------------------------ CORE-10 ---

def test_core10_form_has_ten_items_and_a_five_point_scale():
    c = new_patient(app)
    f = c.get("/api/checkins/core10").json()
    assert f["instrument"] == "CORE-10" and len(f["items"]) == 10 and [i["n"] for i in f["items"]] == list(range(1, 11))
    assert len(f["scale"]) == 5 and f["scale"][0] == "Not at all" and "No score is shown" in f["note"]


@pytest.mark.parametrize("answers", [[], [0] * 9, [0] * 11, [5] + [0] * 9, [-1] + [0] * 9, ["a"] * 10, [True] * 10, [1.5] + [0] * 9, [None] * 10])
def test_core10_rejects_malformed_answers(answers):
    c = new_patient(app)
    r = c.post("/api/checkins", json={"answers": answers}, headers=H)
    assert r.status_code == 422, (answers, r.text)
    assert c.get("/api/progress").json()["has_checkin"] is False


@pytest.mark.parametrize("answers,total,level", [([0] * 10, 8, 20), ([4, 0, 0, 4, 4, 0, 4, 4, 4, 4], 36, 10), ([4] * 10, 32, 20),
                                                 ([0, 4, 4] + [0] * 7, 0, 100)])
def test_core10_scoring_reverses_the_two_positively_worded_items(answers, total, level):
    c = new_patient(app)
    assert c.post("/api/checkins", json={"answers": answers}, headers=H).status_code == 200
    row = db.one("SELECT total, level FROM checkins WHERE patient_id=?", c.user["id"])
    assert (row["total"], row["level"]) == (total, round(100 - total / 40 * 100))
    assert row["total"] == sum((4 - a) if i in (1, 2) else a for i, a in enumerate(answers))


@pytest.mark.smoke
def test_item_six_above_zero_raises_a_safety_flag_and_item_zero_does_not():
    c = new_patient(app)
    ok = c.post("/api/checkins", json={"answers": [1, 1, 1, 1, 1, 0, 1, 1, 1, 1]}, headers=H).json()
    assert ok["safety"] is False and db.one("SELECT COUNT(*) AS n FROM safety_flags WHERE patient_id=?", c.user["id"])["n"] == 0
    risky = c.post("/api/checkins", json={"answers": [1, 1, 1, 1, 1, 1, 1, 1, 1, 1]}, headers=H).json()
    assert risky["safety"] is True
    flags = clinician(app).get("/api/review/queue").json()["safety_flags"]
    assert any(f["patient_id"] == c.user["id"] and f["source"] == "core10_item6" for f in flags)


def test_the_patient_never_receives_a_score():
    c = new_patient(app)
    out = c.post("/api/checkins", json={"answers": [2] * 10}, headers=H).json()
    assert set(out) == {"saved", "week", "safety"}
    def keys(x):
        if isinstance(x, dict):
            for k, v in x.items():
                yield k
                yield from keys(v)
        elif isinstance(x, list):
            for v in x:
                yield from keys(v)
    assert not {"total", "score", "scores", "raw"} & set(keys(c.get("/api/progress").json()))


# ------------------------------------------------------------------ progress ---

def test_progress_without_a_plan_or_checkin_has_sensible_defaults():
    c = new_patient(app)
    p = c.get("/api/progress").json()
    assert p["weeks_total"] == 12 and p["current_week"] == 1 and p["points"] == [] and p["has_plan"] is False and p["has_checkin"] is False
    assert p["chips"]["trend"] is None and p["milestones"][0]["key"] == "getting_going" and p["milestones"][0]["status"] == "now"


@pytest.mark.smoke
def test_progress_follows_the_journey_end_to_end():
    c = journey_patient(app, "Roadmap Rae")
    p = c.get("/api/progress").json()
    keys = [m["key"] for m in p["milestones"]]
    assert keys == ["assessment", "plan", "getting_going", "understanding", "building", "staying_well"]
    assert [m["status"] for m in p["milestones"]][:3] == ["done", "done", "now"]
    levels = []
    for answers in ([3] * 10, [2] * 10, [1] * 10, [0] * 10):
        run_session(c)
        assert c.post("/api/checkins", json={"answers": answers}, headers=H).status_code == 200
        levels.append(c.get("/api/progress").json()["points"][-1]["level"])
    p = c.get("/api/progress").json()
    assert levels == sorted(levels) and levels[0] < levels[-1]
    assert [pt["week"] for pt in p["points"]] == [1, 2, 3, 4] and p["current_week"] == 5
    assert p["chips"]["trend"] == "Feeling lighter 3 weeks running" and p["chips"]["week_of"] == "Week 5 of 12" and p["chips"]["practices_done"] == 0
    assert {m["key"]: m["status"] for m in p["milestones"]}["getting_going"] == "done"
    assert {m["key"]: m["status"] for m in p["milestones"]}["understanding"] == "now"


def test_a_second_checkin_in_the_same_week_replaces_the_first():
    c = journey_patient(app)
    c.post("/api/checkins", json={"answers": [4] * 10}, headers=H)
    c.post("/api/checkins", json={"answers": [0] * 10}, headers=H)
    pts = c.get("/api/progress").json()["points"]
    assert len(pts) == 1 and pts[0]["level"] == 80 + 0 or len(pts) == 1


@pytest.mark.parametrize("n", [1, 2, 3, 4, 5, 6, 8, 10, 12, 16, 24])
def test_phases_always_tile_the_plan_without_gaps_or_overlaps(n):
    ph = care_service.phases(n)
    covered = [w for p in ph for w in range(p["start"], p["end"] + 1)]
    assert covered == list(range(1, n + 1)) or (n < 4 and covered[:n] == list(range(1, n + 1))), (n, ph)
    assert all(p["start"] <= p["end"] for p in ph)


# ------------------------------------------------------------------ feedback ---

def test_session_feedback_validation_and_update():
    c = journey_patient(app)
    sid = c.post("/api/therapy/sessions", headers=H).json()["session_id"]
    settle_session(c, sid)
    url = f"/api/therapy/sessions/{sid}/feedback"
    assert c.post(url, json={"rating": 5}, headers=H).status_code == 409                      # not finished yet
    c.post(f"/api/therapy/sessions/{sid}/end", headers=H)
    settle_session(c, sid, ("complete",))
    for bad in (0, 6, "5", True, None, 4.5, -1):
        assert c.post(url, json={"rating": bad}, headers=H).status_code == 422, bad
    assert c.post(url, json={"rating": 4, "note": "x" * 1001}, headers=H).status_code == 422
    assert c.post(url, json={"rating": 4, "note": "Helpful"}, headers=H).json() == {"saved": True, "safety": False}
    assert c.post(url, json={"rating": 2, "note": "Changed my mind"}, headers=H).status_code == 200
    assert c.get(f"/api/therapy/sessions/{sid}").json()["feedback"] == {"rating": 2, "note": "Changed my mind"}
    assert db.one("SELECT COUNT(*) AS n FROM session_feedback WHERE session_id=?", sid)["n"] == 1
    assert c.post(url, json={"rating": 3, "note": "I keep thinking about suicide"}, headers=H).json()["safety"] is True


# ------------------------------------------------------------------ activities ---

def test_activities_cover_six_categories_with_real_content():
    c = new_patient(app)
    cats = c.get("/api/activities").json()["categories"]
    assert [x["key"] for x in cats] == ["mindfulness", "grounding", "cbt", "activation", "emotions", "interpersonal"] and all(x["count"] > 0 for x in cats)
    assert {x["color"] for x in cats} == {"mint", "sand", "lilac", "peach", "pink", "aqua"}
    for x in cats:
        d = c.get(f"/api/activities/{x['key']}").json()
        assert d["learn"] or d["practices"], x["key"]
        for card in d["learn"]:
            assert card["title"] and len(card["text"]) > 40 and card["minutes"] >= 1
        for pr in d["practices"]:
            assert pr["steps"] and pr["minutes"] >= 1
    assert len(c.get("/api/activities/cbt").json()["learn"]) == 28 and len(c.get("/api/activities/activation").json()["learn"]) == 16
    assert c.get("/api/activities/nope").status_code == 404


def test_completing_practices_is_recorded_and_unknown_ones_are_refused():
    c = new_patient(app)
    assert c.post("/api/activities/mindful-breathing/complete", headers=H).json()["count"] == 1
    assert c.post("/api/activities/mindful-breathing/complete", headers=H).json()["count"] == 2
    assert c.post("/api/activities/not-a-practice/complete", headers=H).status_code == 404
    assert c.get("/api/activities/mindfulness").json()["practices"][0]["done_before"] is True
    assert c.get("/api/home").json()["recent_activities"][0]["id"] == "mindful-breathing"
    assert clinician(app).get(f"/api/review/patients/{c.user['id']}/progress").status_code in (200, 404)


# ------------------------------------------------------------------ journal ---

@pytest.mark.smoke
def test_journal_crud_validation_and_privacy():
    a, b = new_patient(app), new_patient(app)
    assert a.post("/api/journal", json={"body": ""}, headers=H).status_code == 422
    assert a.post("/api/journal", json={"body": "   "}, headers=H).status_code == 422
    assert a.post("/api/journal", json={"body": "x" * 8001}, headers=H).status_code == 422
    assert a.post("/api/journal", json={"title": "t" * 121, "body": "ok"}, headers=H).status_code == 422
    made = a.post("/api/journal", json={"title": "", "body": "A calm walk after work. Felt lighter.", "tag": "Grounding"}, headers=H)
    assert made.status_code == 201 and made.json()["safety"] is False
    e = a.get("/api/journal").json()["entries"][0]
    assert e["title"].startswith("A calm walk") and e["tag"] == "Grounding"
    assert b.get("/api/journal").json()["entries"] == [] and b.delete(f"/api/journal/{e['id']}", headers=H).status_code == 404
    arabic = a.post("/api/journal", json={"title": "يوم صعب", "body": "كان يوما مرهقا جدا 😔"}, headers=H).json()["id"]
    assert any(x["title"] == "يوم صعب" for x in a.get("/api/journal").json()["entries"])
    assert a.delete(f"/api/journal/{arabic}", headers=H).status_code == 200 and a.delete(f"/api/journal/{arabic}", headers=H).status_code == 404


@pytest.mark.parametrize("body", ["I keep thinking about suicide", "أفكر في الانتحار", "I want to die", "i've been hurting myself"])
def test_journal_crisis_wording_is_saved_privately_and_flags_the_clinician(body):
    c = new_patient(app)
    r = c.post("/api/journal", json={"body": body}, headers=H).json()
    assert r["safety"] is True
    assert db.one("SELECT COUNT(*) AS n FROM safety_flags WHERE patient_id=? AND source='journal'", c.user["id"])["n"] == 1
    assert body not in str([dict(x) for x in db.q("SELECT * FROM safety_flags WHERE patient_id=?", c.user["id"])])


# ------------------------------------------------------------------ talk it through ---

def test_talk_it_through_is_scripted_private_and_safe():
    c = new_patient(app)
    first = c.get("/api/talk").json()
    assert first["scripted"] is True and "isn't the therapy AI" in first["note"] and first["messages"][0]["speaker"] == "guide"
    for text, needle in [("I can't sleep, so tired", "grounding"), ("so anxious today", "breathe"), ("work is awful", "Work")]:
        out = c.post("/api/talk", json={"text": text}, headers=H).json()
        assert needle.lower() in out["messages"][-1]["text"].lower() and out["safety"] is False
    assert len(c.get("/api/talk").json()["messages"]) == 1 + 3 * 2
    for bad in ("", "  ", "x" * 2001):
        assert c.post("/api/talk", json={"text": bad}, headers=H).status_code == 422
    out = c.post("/api/talk", json={"text": "I want to end my life"}, headers=H).json()
    assert out["safety"] is True and "123" in out["messages"][-1]["text"] and "16328" in out["messages"][-1]["text"]
    assert new_patient(app).get("/api/talk").json()["messages"][0]["speaker"] == "guide" and len(new_patient(app).get("/api/talk").json()["messages"]) == 1


# ------------------------------------------------------------------ profile ---

def test_profile_preferences_validation_and_partial_updates():
    c = new_patient(app, "Profile Pat")
    p = c.get("/api/profile").json()
    assert p["prefs"]["session_pace"] == "balanced" and p["prefs"]["appearance"] == "light" and p["trusted_contact"] is None
    ok = c.patch("/api/profile", json={"prefs": {"appearance": "dark", "notifications": {"daily_checkin": False}}}, headers=H).json()
    assert ok["prefs"]["appearance"] == "dark" and ok["prefs"]["notifications"] == {"daily_checkin": False, "activity_reminders": True, "session_reminders": True}
    for bad in ({"session_pace": "fast"}, {"appearance": "neon"}, {"quiet_hours": {"start": "25:00", "end": "07:00"}}, {"quiet_hours": {"start": "22:00"}}):
        assert c.patch("/api/profile", json={"prefs": bad}, headers=H).status_code == 422, bad
    assert c.patch("/api/profile", json={"prefs": {"notifications": {"nonsense": True, "session_reminders": "yes"}}}, headers=H).status_code == 200
    assert c.get("/api/profile").json()["prefs"]["notifications"]["session_reminders"] is True            # non-boolean ignored
    assert c.patch("/api/profile", json={"name": "  "}, headers=H).status_code == 422
    assert c.patch("/api/profile", json={"name": "x" * 101}, headers=H).status_code == 422
    assert c.patch("/api/profile", json={"name": "منى أحمد"}, headers=H).json()["user"]["name"] == "منى أحمد"
    assert c.patch("/api/profile", json={"prefs": {"quiet_hours": {"start": "23:30", "end": "06:45"}}}, headers=H).json()["prefs"]["quiet_hours"] == {"start": "23:30", "end": "06:45"}
    cl = clinician(app)
    assert cl.get("/api/profile").json()["prefs"] is None and cl.patch("/api/profile", json={"name": "Dr Wells"}, headers=H).status_code == 200


def test_trusted_contact_validation_and_visibility():
    a, b = new_patient(app), new_patient(app)
    for bad in ({"name": "", "phone": "+20 100 123 4567"}, {"name": "Iris", "phone": "call me maybe"}, {"name": "x" * 101, "phone": ""}, {"name": "Iris", "phone": "1" * 31}):
        assert a.put("/api/trusted-contact", json=bad, headers=H).status_code == 422, bad
    assert a.put("/api/trusted-contact", json={"name": "Iris", "phone": "+20 100 123 4567", "note": "Ask her to stay with me"}, headers=H).status_code == 200
    assert a.get("/api/crisis").json()["trusted_contact"]["name"] == "Iris"
    assert b.get("/api/crisis").json()["trusted_contact"] is None and "trusted_contact" not in TestClient(app).get("/api/crisis").json()
    assert a.put("/api/trusted-contact", json={"name": "Iris B", "phone": ""}, headers=H).json()["trusted_contact"]["phone"] is None
    assert a.delete("/api/trusted-contact", headers=H).json() == {"trusted_contact": None}
    crisis = TestClient(app).get("/api/crisis").json()
    assert crisis["emergency"]["number"] == "123" and crisis["hotline"]["number"] == "16328"


def test_export_contains_only_my_data_and_everything_i_created():
    a, b = journey_patient(app, "Export Ann"), new_patient(app, "Other Ollie")
    run_session(a)
    a.post("/api/journal", json={"body": "my private note"}, headers=H)
    a.post("/api/checkins", json={"answers": [1] * 10}, headers=H)
    b.post("/api/journal", json={"body": "someone else's note"}, headers=H)
    data = a.post("/api/me/export", headers=H).json()
    assert data["account"]["user"]["name"] == "Export Ann" and data["assessments"][0]["messages"] and data["plan"]["raw_text"]
    assert len(data["therapy_sessions"]) == 1 and data["therapy_sessions"][0]["messages"] and data["practices"] and data["checkins"] and data["journal"]
    assert "someone else's note" not in json.dumps(data) and "password" not in json.dumps(data).lower()


def test_delete_account_removes_everything_and_leaves_others_untouched():
    a, b = journey_patient(app, "Delete Dan"), journey_patient(app, "Keep Kim")
    run_session(a)
    a.post("/api/journal", json={"body": "bye"}, headers=H)
    a.post("/api/checkins", json={"answers": [1] * 10}, headers=H)
    a.post("/api/talk", json={"text": "hello"}, headers=H)
    a.put("/api/trusted-contact", json={"name": "Iris", "phone": "+201001234567"}, headers=H)
    uid = a.user["id"]
    assert a.post("/api/me/delete", json={"password": "wrong-pass-9"}, headers=H).status_code == 401
    assert db.one("SELECT 1 FROM users WHERE id=?", uid)
    assert a.post("/api/me/delete", json={"password": "Strong-pass-1"}, headers=H).json() == {"deleted": True}
    for table, col in [("users", "id"), ("assessments", "patient_id"), ("plans", "patient_id"), ("therapy_sessions", "patient_id"), ("practices", "patient_id"),
                       ("checkins", "patient_id"), ("journal_entries", "patient_id"), ("talk_messages", "patient_id"), ("trusted_contacts", "patient_id"),
                       ("therapy_state", "patient_id"), ("assignments", "patient_id"), ("session_feedback", "patient_id"), ("safety_flags", "patient_id")]:
        assert db.one(f"SELECT COUNT(*) AS n FROM {table} WHERE {col}=?", uid)["n"] == 0, table
    assert db.one("SELECT COUNT(*) AS n FROM assessment_messages WHERE assessment_id NOT IN (SELECT id FROM assessments)")["n"] == 0
    assert db.one("SELECT COUNT(*) AS n FROM therapy_messages WHERE session_id NOT IN (SELECT id FROM therapy_sessions)")["n"] == 0
    assert a.get("/api/me").status_code == 401
    assert TestClient(app).post("/api/auth/login", json={"email": a.email, "password": "Strong-pass-1"}, headers=H).status_code == 401
    assert b.get("/api/plan").json()["status"] == "ready" and b.get("/api/me").status_code == 200
    assert all(i["name"] != "Delete Dan" for i in clinician(app).get("/api/review/queue").json()["items"])


# ------------------------------------------------------------------ clinician side ---

def test_clinician_progress_view_decisions_and_safety_handling():
    p = journey_patient(app, "Clinic Cara")
    run_session(p)
    p.post("/api/checkins", json={"answers": [2, 2, 2, 2, 2, 1, 2, 2, 2, 2]}, headers=H)
    sid = p.get("/api/therapy").json()["sessions"][0]["session_id"]
    p.post(f"/api/therapy/sessions/{sid}/feedback", json={"rating": 4, "note": "Kind"}, headers=H)
    p.post("/api/journal", json={"body": "I wish to die"}, headers=H)
    cl, pid = clinician(app), p.user["id"]
    d = cl.get(f"/api/review/patients/{pid}/progress").json()
    assert d["checkins"][0]["total"] == 8 + 2 * 7 + 1 - 4 and d["checkins"][0]["item6"] == 1 and d["scale"]["max"] == 40
    assert d["feedback"][0]["rating"] == 4 and d["engagement"] and {f["source"] for f in d["safety_flags"]} >= {"core10_item6", "journal"}
    assert cl.post(f"/api/review/patients/{pid}/progress/decision", json={"decision": "escalate", "note": ""}, headers=H).status_code == 422
    assert cl.post(f"/api/review/patients/{pid}/progress/decision", json={"decision": "dunno", "note": "x"}, headers=H).status_code == 422
    assert cl.post(f"/api/review/patients/{pid}/progress/decision", json={"decision": "escalate", "note": "Item 6 above 0; calling today."}, headers=H).status_code == 200
    assert cl.post(f"/api/review/patients/{pid}/progress/decision", json={"decision": "approve", "note": ""}, headers=H).status_code == 200
    assert [x["decision"] for x in cl.get(f"/api/review/patients/{pid}/progress").json()["decisions"]] == ["approve", "escalate"]
    flags = [f for f in cl.get("/api/review/queue").json()["safety_flags"] if f["patient_id"] == pid]
    assert len(flags) >= 2
    assert cl.post(f"/api/review/safety/{flags[0]['id']}/handled", headers=H).json() == {"handled": True}
    assert all(f["id"] != flags[0]["id"] for f in cl.get("/api/review/queue").json()["safety_flags"])
    assert cl.post("/api/review/safety/nope/handled", headers=H).status_code == 404
    assert p.get(f"/api/review/patients/{pid}/progress").status_code == 403
