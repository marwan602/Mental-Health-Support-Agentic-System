"""P1 care features: CORE-10 check-ins, session feedback, progress roadmap data, activities, journal, profile, safety flags, talk-it-through."""
import ast
import json
import os
import re
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import config, db, plan_service, plan_text
from .ports import EngineError

try:
    CAIRO_TZ = ZoneInfo(os.environ.get("APP_TIMEZONE", "Africa/Cairo"))
except ZoneInfoNotFoundError:
    CAIRO_TZ = timezone(timedelta(hours=2))

# ------------------------------------------------------------------ safety flags ---

def flag(patient_id: str, source: str, detail: str = "") -> str:
    """Record that a patient may need urgent human attention. The text itself is never stored here."""
    fid = db.new_id()
    db.run("INSERT INTO safety_flags(id, patient_id, source, detail, created_at) VALUES(?,?,?,?,?)", fid, patient_id, source, detail[:200], db.now())
    db.audit(patient_id, f"safety.flag.{source}", fid)
    return fid


def crisis_wording(text: str) -> bool:
    from .safety import is_crisis
    return is_crisis(text)


# ------------------------------------------------------------------ CORE-10 ---

CORE10 = [
    "I have felt tense, anxious or nervous",
    "I have felt I have someone to turn to for support when needed",
    "I have felt able to cope when things go wrong",
    "Talking to people has felt too much for me",
    "I have felt panic or terror",
    "I have made plans to end my life",
    "I have had difficulty getting to sleep or staying asleep",
    "I have felt despairing or hopeless",
    "I have felt unhappy",
    "Unwanted images or memories have been distressing me",
]
REVERSED = {1, 2}                      # items 2 and 3 are positively worded and scored in reverse
SCALE = ["Not at all", "Only occasionally", "Sometimes", "Often", "Most or all of the time"]
RISK_ITEM = 5                          # item 6


def core10_form() -> dict:
    return {"instrument": "CORE-10", "window": "the past week", "scale": SCALE,
            "items": [{"n": i + 1, "text": t} for i, t in enumerate(CORE10)],
            "note": "No score is shown here. A qualified professional can help interpret your responses."}


def completed_sessions(patient_id: str) -> int:
    from .therapy_service import _completed
    return _completed(patient_id)


def submit_checkin(patient: dict, answers) -> dict:
    if not isinstance(answers, list) or len(answers) != 10 or any(type(a) is not int or not 0 <= a <= 4 for a in answers):
        raise EngineError("INVALID_INPUT", "Answer all ten questions with a number from 0 to 4.")
    scored = [(4 - a) if i in REVERSED else a for i, a in enumerate(answers)]
    total = sum(scored)
    level = round(100 - total / 40 * 100)                       # 100 = lightest; the patient never sees the raw score
    week = max(1, completed_sessions(patient["id"]))
    with db.tx():
        db.run("DELETE FROM checkins WHERE patient_id=? AND week=?", patient["id"], week)
        db.run("INSERT INTO checkins(id, patient_id, week, answers_json, total, level, created_at) VALUES(?,?,?,?,?,?,?)",
               db.new_id(), patient["id"], week, json.dumps(answers), total, level, db.now())
    safety = answers[RISK_ITEM] > 0
    if safety:
        flag(patient["id"], "core10_item6", f"week {week}")
    db.audit(patient["id"], "checkin.submit", str(week))
    return {"saved": True, "week": week, "safety": safety}


# ------------------------------------------------------------------ session feedback ---

def submit_feedback(patient: dict, sid: str, rating, note: str) -> dict:
    s = db.one("SELECT * FROM therapy_sessions WHERE id=? AND patient_id=?", sid, patient["id"])
    if not s:
        raise EngineError("SESSION_NOT_FOUND", "Session not found.")
    if s["state"] != "complete":
        raise EngineError("QUESTION_MISMATCH", "Finish the session first.")
    if type(rating) is not int or not 1 <= rating <= 5:
        raise EngineError("INVALID_INPUT", "Choose a rating from 1 to 5.")
    note = (note or "").strip()[:1000]
    db.run("""INSERT INTO session_feedback(session_id, patient_id, rating, note, created_at) VALUES(?,?,?,?,?)
              ON CONFLICT(session_id) DO UPDATE SET rating=excluded.rating, note=excluded.note""", sid, patient["id"], rating, note, db.now())
    safety = crisis_wording(note)
    if safety:
        flag(patient["id"], "feedback", f"session {s['number']}")
    return {"saved": True, "safety": safety}


# ------------------------------------------------------------------ progress roadmap ---

def _plan_weeks(patient_id: str) -> int:
    from .therapy_service import total_sessions
    return total_sessions(patient_id)


def checkin_week_status(pid: str) -> dict:
    """Calendar-week check-in status (resets every Monday at 00:00 UTC)."""
    from datetime import datetime, timedelta, timezone
    last_ch = db.one("SELECT created_at FROM checkins WHERE patient_id=? ORDER BY created_at DESC LIMIT 1", pid)
    if not last_ch or not last_ch["created_at"]:
        return {"completed_this_week": False, "days_until": 0, "next_label": None, "last_at": None}
    now = datetime.now(timezone.utc)
    try:
        dt = datetime.fromisoformat(last_ch["created_at"].replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        if dt.isocalendar()[:2] == now.isocalendar()[:2]:
            days_to_mon = 7 - now.weekday()
            next_mon = (now + timedelta(days=days_to_mon)).strftime("%A, %b %d").replace(" 0", " ")
            return {"completed_this_week": True, "days_until": days_to_mon, "next_label": next_mon, "last_at": last_ch["created_at"]}
    except Exception:
        pass
    return {"completed_this_week": False, "days_until": 0, "next_label": None, "last_at": last_ch["created_at"]}


def checkin_completed_this_week(pid: str) -> bool:
    return bool(checkin_week_status(pid)["completed_this_week"])


def phases(n: int) -> list[dict]:
    b1, b2, b3 = max(1, round(n * 0.25)), max(2, round(n * 0.6)), max(3, round(n * 0.85))
    b2, b3 = max(b2, b1 + 1), max(b3, b2 + 1)
    spans = [("getting_going", "Getting going", 1, b1, "activation, sleep and routine"),
             ("understanding", "Understanding thoughts", b1 + 1, b2, "noticing and balancing thoughts"),
             ("building", "Building skills", b2 + 1, min(b3, n), "problem solving and re-engaging"),
             ("staying_well", "Staying well", min(b3, n) + 1, n, "relapse prevention")]
    return [{"key": k, "title": t, "start": a, "end": max(a, b), "focus": f} for k, t, a, b, f in spans if a <= n]


def toggle_daily_goal(patient: dict, goal_id: str) -> dict:
    """Toggle a daily everyday goal in activity_logs for today so Your quiet rhythm updates live."""
    today = datetime.now(CAIRO_TZ).date().isoformat()
    aid = f"daily:{today}:{goal_id[:40]}"
    existing = db.one("SELECT id FROM activity_logs WHERE patient_id=? AND activity_id=?", patient["id"], aid)
    if existing:
        db.run("DELETE FROM activity_logs WHERE id=?", existing["id"])
        done = False
    else:
        db.run("INSERT INTO activity_logs(id, patient_id, activity_id, created_at) VALUES(?,?,?,?)",
               db.new_id(), patient["id"], aid, db.now())
        done = True
    return {"goal_id": goal_id, "done": done, "weekly_rhythm": weekly_rhythm(patient["id"])}


def today_daily_goals(pid: str) -> list[str]:
    prefix = f"daily:{datetime.now(CAIRO_TZ).date().isoformat()}:"
    rows = db.q("SELECT activity_id FROM activity_logs WHERE patient_id=? AND activity_id LIKE ?", pid, prefix + "%")
    return [r["activity_id"][len(prefix):] for r in rows]


def weekly_rhythm(pid: str) -> dict:
    """Count real logged moments of care per weekday (Sun=0..Sat=6) anchored to Sunday 00:00 Africa/Cairo."""
    local_now = datetime.now(CAIRO_TZ)
    days_since_sunday = (local_now.weekday() + 1) % 7
    sunday_local = (local_now - timedelta(days=days_since_sunday)).replace(hour=0, minute=0, second=0, microsecond=0)
    since = sunday_local.astimezone(timezone.utc).isoformat()
    counts = [0, 0, 0, 0, 0, 0, 0]
    rows = db.q(
        """SELECT created_at FROM activity_logs WHERE patient_id=? AND created_at>=?
           UNION ALL
           SELECT created_at FROM journal_entries WHERE patient_id=? AND created_at>=?
           UNION ALL
           SELECT created_at FROM therapy_sessions WHERE patient_id=? AND created_at>=?
           UNION ALL
           SELECT created_at FROM checkins WHERE patient_id=? AND created_at>=?
           UNION ALL
           SELECT created_at FROM practices WHERE patient_id=? AND done=1 AND created_at>=?""",
        pid, since, pid, since, pid, since, pid, since, pid, since,
    )
    for r in rows:
        try:
            dt = datetime.fromisoformat(r["created_at"].replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            local_dt = dt.astimezone(CAIRO_TZ)
            if local_dt >= sunday_local:
                counts[(local_dt.weekday() + 1) % 7] += 1
        except Exception:
            pass
    return {"days": counts, "total": sum(counts)}


def progress(patient: dict) -> dict:
    pid = patient["id"]
    plan = plan_service.latest(pid)
    from .therapy_service import total_sessions
    n = total_sessions(pid, plan=plan)
    done_sessions = completed_sessions(pid)
    current = min(n, done_sessions + 1)
    pts = [{"week": r["week"], "level": r["level"]} for r in db.q("SELECT week, level FROM checkins WHERE patient_id=? ORDER BY week", pid)]
    a = db.one("SELECT * FROM assessments WHERE patient_id=? AND state='complete' ORDER BY created_at DESC LIMIT 1", pid)
    prac = db.q("SELECT from_session, done FROM practices WHERE patient_id=?", pid)
    milestones = []
    if a:
        milestones.append({"key": "assessment", "title": "Assessment complete", "status": "done", "date": a["completed_at"], "week": None})
    if plan and plan["status"] == "ready":
        approved = plan["decision"] == "approved"
        milestones.append({"key": "plan", "title": "Plan approved by your clinician" if approved else "Plan ready", "status": "done", "date": plan["decided_at"] if approved else plan["ready_at"], "week": None})
    for ph in phases(n):
        mine = [p for p in prac if p["from_session"] and ph["start"] <= p["from_session"] <= ph["end"]]
        status = "done" if done_sessions >= ph["end"] else "now" if ph["start"] <= current <= ph["end"] else "next"
        milestones.append({**ph, "title": ph["title"], "status": status, "week": None, "weeks": f"{ph['start']}–{ph['end']}" if ph["end"] > ph["start"] else str(ph["start"]),
                           "practices_done": sum(p["done"] for p in mine), "practices_total": len(mine)})
    lighter = None
    if len(pts) >= 2:
        lighter = pts[-1]["level"] > pts[0]["level"]
    run = 0
    for i in range(len(pts) - 1, 0, -1):
        if pts[i]["level"] > pts[i - 1]["level"]:
            run += 1
        else:
            break
    ck = checkin_week_status(pid)
    rhythm = weekly_rhythm(pid)
    return {"weeks_total": n, "total_sessions": n, "current_week": current,
            "sessions_completed": done_sessions, "completed_sessions": done_sessions,
            "points": pts, "milestones": milestones,
            "weekly_rhythm": rhythm["days"], "weekly_total": rhythm["total"],
            "last_checkin_at": ck["last_at"],
            "days_until_next_checkin": ck["days_until"],
            "checkin_completed_this_week": ck["completed_this_week"],
            "next_checkin_label": ck["next_label"],
            "chips": {"week_of": f"Week {current} of {n}", "practices_done": sum(p["done"] for p in prac),
                      "trend": (f"Feeling lighter {run} week{'s' if run != 1 else ''} running" if run >= 2 else "Feeling lighter than at the start" if lighter else None)},
            "has_plan": bool(plan and plan["status"] == "ready"), "has_checkin": bool(pts),
            "feedback": [{"session_number": r["number"], "rating": r["rating"], "note": r["note"], "at": r["created_at"]} for r in db.q(
                """SELECT t.number, f.rating, f.note, f.created_at FROM session_feedback f JOIN therapy_sessions t ON t.id=f.session_id
                   WHERE f.patient_id=? ORDER BY t.number DESC""", pid)],
            "checkins_saved": len(pts)}


# ------------------------------------------------------------------ activities ---

CATEGORIES = [
    ("mindfulness", "Mindfulness", "Reconnect with the present.", "mint"),
    ("grounding", "Calming & Grounding", "Feel steadier in difficult moments.", "sand"),
    ("cbt", "Cognitive Behavioral Therapy (CBT)", "Explore thoughts and behaviors.", "lilac"),
    ("activation", "Daily Activities & Motivation", "Build routines and motivation.", "peach"),
    ("emotions", "Emotional Awareness & Expression", "Understand and express your feelings.", "pink"),
    ("interpersonal", "Interpersonal Skills", "Communicate and set boundaries.", "aqua"),
]
PRACTICES = {
    "mindfulness": [("mindful-breathing", "Mindful breathing", 3, ["Sit comfortably and let your shoulders drop.", "Breathe in through your nose for a count of 4.", "Breathe out slowly for a count of 6.", "Each time your mind wanders, gently come back to the breath. Repeat for three minutes."]),
                    ("body-scan", "Body scan", 6, ["Lie down or sit and close your eyes if that feels okay.", "Move your attention slowly from your feet up to your head.", "Simply notice each area without trying to change it.", "Finish with three slow breaths."])],
    "grounding": [("grounding-54321", "Grounding: 5-4-3-2-1", 2, ["Name 5 things you can see.", "Name 4 things you can feel, like your feet on the floor.", "Name 3 things you can hear.", "Name 2 things you can smell, and 1 thing you can taste. Take a slow breath."]),
                  ("two-minute-arrival", "Two-minute arrival", 2, ["Feel your feet on the ground.", "Notice what is around you right now.", "Breathe out for longer than you breathe in, three times."])],
    "cbt": [("catch-a-thought", "Catch a thought", 5, ["Notice one moment today when your mood dipped.", "Write down the situation and the thought that went through your mind.", "Rate how strongly you believe it, from 0 to 100.", "Write one kinder, more balanced way to see it."])],
    "activation": [("small-step", "One small step", 5, ["Pick one small activity you used to enjoy or that gives you a sense of achievement.", "Make it small enough that it feels easy.", "Choose a time today and do it.", "Afterwards write down how you felt, even if it was a little."]),
                   ("short-walk", "A short walk", 10, ["Choose a time when you can walk for ten minutes.", "Notice what you see and hear as you go.", "Write down one thing you noticed."])],
    "emotions": [("name-the-feeling", "Name the feeling", 3, ["Pause and ask: what am I feeling right now?", "Try to find a specific word, such as tired, anxious, or sad.", "Notice where you feel it in your body.", "Say to yourself: it makes sense that I feel this way."])],
    "interpersonal": [("reach-out", "Reach out", 5, ["Think of one person who feels safe to talk to.", "Decide on a small message, such as: Thinking of you, how are you?", "Send it, or plan when you will.", "Notice how it felt afterwards."])],
}
_MODALITY = {"cbt": "CBT", "activation": "BA", "interpersonal": "IPT"}


@lru_cache(maxsize=1)
def _cards() -> list[dict]:
    path = config.ENGINE_ROOT / "Therapy" / "psychoeducation_cards.json"
    raw = json.loads(path.read_text(encoding="utf8"))
    items = raw if isinstance(raw, list) else next(v for v in raw.values() if isinstance(v, list))
    out = []
    for c in items:
        rel = c.get("related_therapies") or []
        if isinstance(rel, str):
            try:
                rel = ast.literal_eval(rel)
            except (ValueError, SyntaxError):
                rel = [rel]
        text = (c.get("patient_friendly_explanation") or "").strip()
        if text:
            out.append({"id": c["concept_id"], "title": c["concept_name"], "text": text, "therapies": rel, "minutes": max(1, round(len(text.split()) / 180) + 1)})
    return out


def activity_categories() -> dict:
    return {"categories": [{"key": k, "title": t, "blurb": b, "color": c, "count": len(_for(k)[0]) + len(PRACTICES.get(k, []))} for k, t, b, c in CATEGORIES]}


def _for(key: str):
    mod = _MODALITY.get(key)
    if mod:
        return [c for c in _cards() if mod in c["therapies"]], PRACTICES.get(key, [])
    if key == "emotions":
        return [c for c in _cards() if re.search(r"emotion|feeling|grief|mood", c["title"], re.I)][:6], PRACTICES[key]
    return [], PRACTICES.get(key, [])


def activity_category(patient: dict, key: str) -> dict:
    meta = next((c for c in CATEGORIES if c[0] == key), None)
    if not meta:
        raise EngineError("SESSION_NOT_FOUND", "Category not found.")
    learn, practices = _for(key)
    done = {r["activity_id"] for r in db.q("SELECT DISTINCT activity_id FROM activity_logs WHERE patient_id=?", patient["id"])}
    return {"key": key, "title": meta[1], "blurb": meta[2], "color": meta[3],
            "learn": [{"id": c["id"], "title": c["title"], "text": c["text"], "minutes": c["minutes"]} for c in learn],
            "practices": [{"id": i, "title": t, "minutes": m, "steps": steps, "done_before": i in done} for i, t, m, steps in practices]}


def complete_activity(patient: dict, activity_id: str) -> dict:
    known = {p[0] for plist in PRACTICES.values() for p in plist}
    if activity_id not in known:
        raise EngineError("SESSION_NOT_FOUND", "Activity not found.")
    db.run("INSERT INTO activity_logs(id, patient_id, activity_id, created_at) VALUES(?,?,?,?)", db.new_id(), patient["id"], activity_id, db.now())
    return {"ok": True, "count": db.one("SELECT COUNT(*) AS n FROM activity_logs WHERE patient_id=?", patient["id"])["n"]}


def recent_activities(patient_id: str) -> list[dict]:
    names = {p[0]: p[1] for plist in PRACTICES.values() for p in plist}
    return [{"id": r["activity_id"], "title": names.get(r["activity_id"], r["activity_id"]), "at": r["created_at"]}
            for r in db.q("SELECT * FROM activity_logs WHERE patient_id=? ORDER BY created_at DESC LIMIT 5", patient_id)]


# ------------------------------------------------------------------ journal ---

def journal_list(patient: dict) -> dict:
    return {"entries": [{"id": r["id"], "title": r["title"], "body": r["body"], "tag": r["tag"], "at": r["created_at"]}
                        for r in db.q("SELECT * FROM journal_entries WHERE patient_id=? ORDER BY created_at DESC", patient["id"])]}


def journal_add(patient: dict, title: str, body: str, tag: str | None) -> dict:
    title, body = (title or "").strip(), (body or "").strip()
    if not body or len(body) > 8000 or len(title) > 120:
        raise EngineError("INVALID_INPUT", "Write something (up to 8000 characters) and keep the title short.")
    title = title or body[:40]
    eid = db.new_id()
    db.run("INSERT INTO journal_entries(id, patient_id, title, body, tag, created_at) VALUES(?,?,?,?,?,?)", eid, patient["id"], title, body, (tag or "")[:40] or None, db.now())
    safety = crisis_wording(body) or crisis_wording(title)
    if safety:
        flag(patient["id"], "journal")
    return {"id": eid, "safety": safety}


def journal_delete(patient: dict, eid: str) -> dict:
    cur = db.run("DELETE FROM journal_entries WHERE id=? AND patient_id=?", eid, patient["id"])
    if cur.rowcount == 0:
        raise EngineError("SESSION_NOT_FOUND", "Entry not found.")
    return {"ok": True}


# ------------------------------------------------------------------ profile, trusted contact, export, delete ---

DEFAULT_PREFS = {"session_pace": "balanced", "appearance": "light", "country": "EG",
                 "notifications": {"daily_checkin": True, "activity_reminders": True, "session_reminders": True},
                 "quiet_hours": {"start": "22:00", "end": "07:00"}}


def prefs(patient_id: str) -> dict:
    row = db.one("SELECT prefs_json FROM user_prefs WHERE patient_id=?", patient_id)
    saved = json.loads(row["prefs_json"]) if row else {}
    return {**DEFAULT_PREFS, **saved, "notifications": {**DEFAULT_PREFS["notifications"], **saved.get("notifications", {})},
            "quiet_hours": {**DEFAULT_PREFS["quiet_hours"], **saved.get("quiet_hours", {})}}


def contact(patient_id: str):
    r = db.one("SELECT * FROM trusted_contacts WHERE patient_id=?", patient_id)
    return {"name": r["name"], "phone": r["phone"], "note": r["note"]} if r else None


def profile(user: dict) -> dict:
    return {"user": {"id": user["id"], "name": user["name"], "email": user["email"], "role": user["role"], "age": user["age"]},
            "prefs": prefs(user["id"]) if user["role"] == "patient" else None, "trusted_contact": contact(user["id"]) if user["role"] == "patient" else None}


_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def update_profile(user: dict, body: dict) -> dict:
    if "name" in body:
        name = (body["name"] or "").strip()
        if not name or len(name) > 100:
            raise EngineError("INVALID_INPUT", "Enter your name (up to 100 characters).")
        db.run("UPDATE users SET name=? WHERE id=?", name, user["id"])
    if user["role"] == "patient" and "prefs" in body:
        p = body["prefs"] or {}
        cur = prefs(user["id"])
        if "session_pace" in p:
            if p["session_pace"] not in ("gentle", "balanced", "steady"):
                raise EngineError("INVALID_INPUT", "Pick gentle, balanced or steady.")
            cur["session_pace"] = p["session_pace"]
        if "appearance" in p:
            if p["appearance"] not in ("light", "dark"):
                raise EngineError("INVALID_INPUT", "Pick light or dark.")
            cur["appearance"] = p["appearance"]
        if "notifications" in p:
            for k, v in (p["notifications"] or {}).items():
                if k in cur["notifications"] and isinstance(v, bool):
                    cur["notifications"][k] = v
        if "quiet_hours" in p:
            q = p["quiet_hours"] or {}
            if not (_TIME.match(str(q.get("start", ""))) and _TIME.match(str(q.get("end", "")))):
                raise EngineError("INVALID_INPUT", "Use times like 22:00 and 07:00.")
            cur["quiet_hours"] = {"start": q["start"], "end": q["end"]}
        db.run("INSERT INTO user_prefs(patient_id, prefs_json) VALUES(?,?) ON CONFLICT(patient_id) DO UPDATE SET prefs_json=excluded.prefs_json",
               user["id"], json.dumps(cur))
    from .routers.deps import invalidate_user_sessions
    invalidate_user_sessions(user["id"])
    return profile(dict(db.one("SELECT * FROM users WHERE id=?", user["id"])))


def set_contact(patient: dict, name: str, phone: str, note: str) -> dict:
    name, phone = (name or "").strip(), (phone or "").strip()
    if not name or len(name) > 100 or len(phone) > 30 or (phone and not re.fullmatch(r"[+\d][\d\s\-()]{3,28}", phone)):
        raise EngineError("INVALID_INPUT", "Enter a name and a phone number like +20 100 123 4567.")
    db.run("""INSERT INTO trusted_contacts(patient_id, name, phone, note) VALUES(?,?,?,?)
              ON CONFLICT(patient_id) DO UPDATE SET name=excluded.name, phone=excluded.phone, note=excluded.note""", patient["id"], name, phone or None, (note or "")[:200] or None)
    return {"trusted_contact": contact(patient["id"])}


def clear_contact(patient: dict) -> dict:
    db.run("DELETE FROM trusted_contacts WHERE patient_id=?", patient["id"])
    return {"trusted_contact": None}


def export_data(patient: dict) -> dict:
    pid = patient["id"]
    rows = lambda sql, *a: [dict(r) for r in db.q(sql, *a)]
    assessments = rows("SELECT id, state, end_reason, closing_text, created_at, completed_at FROM assessments WHERE patient_id=?", pid)
    for a in assessments:
        a["messages"] = rows("SELECT speaker, text, created_at FROM assessment_messages WHERE assessment_id=? ORDER BY seq", a["id"])
    sessions = rows("SELECT id, number, state, summary_json, created_at, completed_at FROM therapy_sessions WHERE patient_id=? ORDER BY number", pid)
    for s in sessions:
        s["messages"] = rows("SELECT speaker, text, created_at FROM therapy_messages WHERE session_id=? ORDER BY seq", s["id"])
        s["summary"] = db.jload(s.pop("summary_json"))
    plan = db.one("SELECT raw_text, decision, rationale, ready_at FROM plans WHERE patient_id=? ORDER BY created_at DESC LIMIT 1", pid)
    return {"exported_at": db.now(), "account": profile(patient), "assessments": assessments, "plan": dict(plan) if plan else None, "therapy_sessions": sessions,
            "practices": rows("SELECT text, done, from_session, created_at FROM practices WHERE patient_id=?", pid),
            "checkins": rows("SELECT week, total, created_at FROM checkins WHERE patient_id=? ORDER BY week", pid),
            "session_feedback": rows("SELECT rating, note, created_at FROM session_feedback WHERE patient_id=?", pid),
            "journal": rows("SELECT title, body, tag, created_at FROM journal_entries WHERE patient_id=? ORDER BY created_at", pid),
            "talk": rows("SELECT speaker, text, created_at FROM talk_messages WHERE patient_id=? ORDER BY id", pid),
            "companion": companion_view(patient)}


DELETE_ORDER = [
    "DELETE FROM session_feedback WHERE patient_id=?", "DELETE FROM practices WHERE patient_id=?", "DELETE FROM checkins WHERE patient_id=?",
    "DELETE FROM safety_flags WHERE patient_id=?", "DELETE FROM journal_entries WHERE patient_id=?", "DELETE FROM user_prefs WHERE patient_id=?",
    "DELETE FROM trusted_contacts WHERE patient_id=?", "DELETE FROM progress_reviews WHERE patient_id=?", "DELETE FROM activity_logs WHERE patient_id=?",
    "DELETE FROM talk_messages WHERE patient_id=?", "DELETE FROM companion WHERE patient_id=?", "DELETE FROM therapy_state WHERE patient_id=?",
    "DELETE FROM monitoring_evaluations WHERE patient_id=?",
    "DELETE FROM therapy_messages WHERE session_id IN (SELECT id FROM therapy_sessions WHERE patient_id=?)",
    "DELETE FROM therapy_sessions WHERE patient_id=?", "DELETE FROM plans WHERE patient_id=?",
    "DELETE FROM assessment_replies WHERE assessment_id IN (SELECT id FROM assessments WHERE patient_id=?)",
    "DELETE FROM assessment_messages WHERE assessment_id IN (SELECT id FROM assessments WHERE patient_id=?)",
    "DELETE FROM assessments WHERE patient_id=?", "DELETE FROM assignments WHERE patient_id=?", "DELETE FROM auth_sessions WHERE user_id=?"]


def delete_account(patient: dict) -> dict:
    with db.tx():
        for sql in DELETE_ORDER:
            db.run(sql, patient["id"])
        db.run("DELETE FROM users WHERE id=?", patient["id"])
    from .routers.deps import invalidate_user_sessions
    invalidate_user_sessions(patient["id"])
    db.audit(None, "account.deleted", patient["id"][:8])
    return {"deleted": True}


# ------------------------------------------------------------------ talk it through (scripted, between sessions) ---

_TALK = [
    (r"sleep|tired|exhaust|insomnia", "That sounds draining. When sleep is hard, even small things feel heavier. Would a two-minute grounding practice help right now?"),
    (r"anxi|panic|nervous|tense|worr", "That sounds really uncomfortable. Let's slow things down together: breathe in for 4, out for 6, three times. I'll be here."),
    (r"sad|low|down|empty|hopeless|cry", "I'm sorry it feels this heavy. You don't have to fix it right now. What is one small thing that has felt even a little easier today?"),
    (r"work|boss|deadline|job", "Work pressure can take a lot of energy. What part of it is weighing on you most right now?"),
    (r"alone|lonely|nobody|friends|family", "Feeling alone is hard. Is there one person you could send a short message to today, even just to say hello?"),
]
_GENERIC = "Thank you for telling me. I'm listening. What feels most important to say about that right now?"
_OPEN = "Hi. This is a quiet space between sessions. What's on your mind today?"
_CRISIS = "I'm really glad you told me. I can't help with this safely here, so please reach out to someone now. You can open Crisis Help at the top of the screen, or call 123 or 16328. A clinician will also be told so someone can follow up."


def talk_history(patient: dict) -> dict:
    msgs = [{"speaker": r["speaker"], "text": r["text"]} for r in db.q("SELECT * FROM talk_messages WHERE patient_id=? ORDER BY id", patient["id"])]
    if not msgs:
        msgs = [{"speaker": "guide", "text": _OPEN}]
    return {"messages": msgs, "scripted": True,
            "note": "This is a simple support space between sessions. It isn't the therapy AI, and it isn't part of your therapy record."}


def talk_send(patient: dict, text: str) -> dict:
    text = (text or "").strip()
    if not text or len(text) > 2000:
        raise EngineError("INVALID_INPUT", "Write a short message (up to 2000 characters).")
    safety = crisis_wording(text)
    if safety:
        flag(patient["id"], "talk")
        reply = _CRISIS
    else:
        reply = next((r for pat, r in _TALK if re.search(pat, text, re.I)), _GENERIC)
    with db.tx():
        if not db.one("SELECT 1 FROM talk_messages WHERE patient_id=?", patient["id"]):
            db.run("INSERT INTO talk_messages(patient_id, speaker, text, created_at) VALUES(?,?,?,?)", patient["id"], "guide", _OPEN, db.now())
        db.run("INSERT INTO talk_messages(patient_id, speaker, text, created_at) VALUES(?,?,?,?)", patient["id"], "patient", text, db.now())
        db.run("INSERT INTO talk_messages(patient_id, speaker, text, created_at) VALUES(?,?,?,?)", patient["id"], "guide", reply, db.now())
    return {**talk_history(patient), "safety": safety}


# ------------------------------------------------------------------ clinician: progress and safety ---

def clinician_progress(clinician_id: str, patient_id: str) -> dict:
    from .review_service import _check
    u = _check(clinician_id, patient_id)
    n = _plan_weeks(patient_id)
    ch = db.q("SELECT week, total, answers_json, created_at FROM checkins WHERE patient_id=? ORDER BY week", patient_id)
    prac = db.q("SELECT from_session, done FROM practices WHERE patient_id=?", patient_id)
    by_week: dict[int, list[int]] = {}
    for p in prac:
        by_week.setdefault(p["from_session"] or 0, []).append(p["done"])
    decisions = db.q("SELECT decision, note, created_at FROM progress_reviews WHERE patient_id=? ORDER BY created_at DESC", patient_id)
    flags = db.q("SELECT * FROM safety_flags WHERE patient_id=? ORDER BY created_at DESC", patient_id)
    fb_map = {
        r["session_id"]: {"rating": r["rating"], "note": r["note"], "at": r["created_at"]}
        for r in db.q("SELECT session_id, rating, note, created_at FROM session_feedback WHERE patient_id=?", patient_id)
    }
    sessions = [
        {
            "id": s["id"],
            "session_id": s["id"],
            "number": s["number"],
            "state": s["state"],
            "completed_at": s["completed_at"],
            "feedback": fb_map.get(s["id"]),
        }
        for s in db.q("SELECT id, number, state, completed_at FROM therapy_sessions WHERE patient_id=? ORDER BY number", patient_id)
    ]
    return {"patient": {"id": u["id"], "name": u["name"]}, "weeks_total": n,
            "checkins": [{"week": r["week"], "total": r["total"], "score": r["total"],
                          "item6": json.loads(r["answers_json"])[RISK_ITEM], "at": r["created_at"], "created_at": r["created_at"]} for r in ch],
            "sessions": sessions,
            "scale": {"min": 0, "max": 40, "note": "Higher scores indicate greater distress. Reverse-scored items are handled."},
            "feedback": progress({"id": patient_id})["feedback"],
            "engagement": [{"week": w, "assigned": len(v), "done": sum(v)} for w, v in sorted(by_week.items()) if w],
            "activities_completed": db.one("SELECT COUNT(*) AS n FROM activity_logs WHERE patient_id=?", patient_id)["n"],
            "safety_flags": [{"id": f["id"], "source": f["source"], "detail": f["detail"], "at": f["created_at"], "handled": bool(f["handled_at"])} for f in flags],
            "decisions": [dict(d) for d in decisions], "next_step": "Review goals, session feedback and activity engagement."}


def progress_decision(clinician_id: str, patient_id: str, decision: str, note: str) -> dict:
    from .review_service import _check
    _check(clinician_id, patient_id)
    if decision not in ("approve", "escalate", "continue", "adjust", "followup"):
        raise EngineError("INVALID_INPUT", "Choose approve, escalate, continue, adjust, or followup.")
    if decision == "escalate" and not (note or "").strip():
        raise EngineError("INVALID_INPUT", "Add a note explaining the escalation.")
    db.run("INSERT INTO progress_reviews(id, patient_id, clinician_id, decision, note, created_at) VALUES(?,?,?,?,?,?)",
           db.new_id(), patient_id, clinician_id, decision, (note or "").strip()[:1000], db.now())
    db.audit(clinician_id, f"progress.{decision}", patient_id)
    return {"decision": decision}


def handle_flag(clinician_id: str, flag_id: str) -> dict:
    from .review_service import _check
    f = db.one("SELECT * FROM safety_flags WHERE id=?", flag_id)
    if not f:
        raise EngineError("SESSION_NOT_FOUND", "Flag not found.")
    _check(clinician_id, f["patient_id"])
    db.run("UPDATE safety_flags SET handled_by=?, handled_at=? WHERE id=?", clinician_id, db.now(), flag_id)
    db.audit(clinician_id, "safety.handled", flag_id)
    return {"handled": True}


# ------------------------------------------------------------------ companion (Sanctuary sleepy fox) ---

COMPANION_ACTIONS = {"pet", "tea", "play", "breathe", "rest", "visit"}
COMPANION_AMBIANCES = {"morning", "sunset", "rain"}
COMPANION_KEEPSAKE_IDS = {"fern", "lantern", "books", "fireflies", "sunbeam"}


def _companion_keepsakes(patient_id: str, hidden: set[str]) -> list[dict]:
    """Purely additive room keepsakes earned from the patient's real Haven records (toggleable once earned)."""
    row = db.one(
        """SELECT
               EXISTS(SELECT 1 FROM assessments WHERE patient_id=? AND state='complete') AS has_assessment,
               EXISTS(SELECT 1 FROM journal_entries WHERE patient_id=?) AS has_journal,
               EXISTS(SELECT 1 FROM activity_logs WHERE patient_id=?) AS has_activity,
               EXISTS(SELECT 1 FROM therapy_sessions WHERE patient_id=? AND state='complete') AS has_therapy,
               EXISTS(SELECT 1 FROM checkins WHERE patient_id=?) AS has_checkin""",
        patient_id, patient_id, patient_id, patient_id, patient_id,
    ) or {}
    has_assessment = bool(row["has_assessment"]) if row else False
    has_journal = bool(row["has_journal"]) if row else False
    has_activity = bool(row["has_activity"]) if row else False
    has_therapy = bool(row["has_therapy"]) if row else False
    has_checkin = bool(row["has_checkin"]) if row else False
    items = [
        ("fern", "Windowsill fern", "Earned by writing your first journal entry.", has_journal),
        ("lantern", "Warm paper lantern", "Earned by completing your first guided activity.", has_activity),
        ("books", "Books & chamomile teapot", "Earned by completing your first therapy session.", has_therapy),
        ("fireflies", "Evening fireflies", "Earned by completing your first CORE-10 check-in.", has_checkin),
        ("sunbeam", "Golden sunbeam", "Earned by finishing your initial assessment.", has_assessment),
    ]
    return [
        {
            "id": kid,
            "title": title,
            "hint": hint,
            "unlocked": unlocked,
            "visible": unlocked and (kid not in hidden),
        }
        for kid, title, hint, unlocked in items
    ]


def _companion_payload(row, keepsakes: list[dict], cprefs: dict) -> dict:
    ambiance = cprefs.get("ambiance", "morning")
    if ambiance not in COMPANION_AMBIANCES:
        ambiance = "morning"
    return {
        "name": row["name"],
        "last_interaction": row["last_interaction"],
        "last_action": row["last_action"],
        "interactions_count": row["interactions_count"],
        "ambiance": ambiance,
        "keepsakes": keepsakes,
        "unlocked_count": sum(1 for k in keepsakes if k["unlocked"]),
    }


def _ensure_companion_row(pid: str):
    row = db.one("SELECT * FROM companion WHERE patient_id=?", pid)
    if not row:
        now = db.now()
        db.run(
            "INSERT INTO companion(patient_id, name, last_interaction, last_action, interactions_count, prefs_json, updated_at) VALUES(?,?,?,?,?,?,?) ON CONFLICT(patient_id) DO NOTHING",
            pid, "Pip", None, None, 0, "{}", now,
        )
        row = db.one("SELECT * FROM companion WHERE patient_id=?", pid)
    return dict(row)


def companion_view(patient: dict) -> dict:
    pid = patient["id"]
    row = _ensure_companion_row(pid)
    cprefs = db.jload(row.get("prefs_json"), {}) or {}
    hidden = set(cprefs.get("hidden_keepsakes") or [])
    keepsakes = _companion_keepsakes(pid, hidden)
    return _companion_payload(row, keepsakes, cprefs)


def companion_update(
    patient: dict,
    name: str | None = None,
    action: str | None = None,
    ambiance: str | None = None,
    toggle_keepsake: str | None = None,
) -> dict:
    pid = patient["id"]
    row = _ensure_companion_row(pid)
    cprefs = db.jload(row.get("prefs_json"), {}) or {}
    hidden = set(cprefs.get("hidden_keepsakes") or [])
    keepsakes = _companion_keepsakes(pid, hidden)
    now = db.now()
    sets: list[str] = []
    args: list = []

    if name is not None:
        clean = name.strip()
        if not clean or len(clean) > 24:
            raise EngineError("INVALID_INPUT", "Choose a name between 1 and 24 characters.")
        row["name"] = clean
        sets.append("name=?")
        args.append(clean)

    if action is not None:
        act = action.strip().lower()
        if act not in COMPANION_ACTIONS:
            raise EngineError("INVALID_INPUT", "Unknown companion interaction.")
        row["last_interaction"] = now
        row["last_action"] = act
        row["interactions_count"] = int(row.get("interactions_count") or 0) + 1
        sets.extend(["last_interaction=?", "last_action=?", "interactions_count=interactions_count+1"])
        args.extend([now, act])

    if ambiance is not None or toggle_keepsake is not None:
        if ambiance is not None:
            amb = ambiance.strip().lower()
            if amb not in COMPANION_AMBIANCES:
                raise EngineError("INVALID_INPUT", "Choose morning, sunset, or rain.")
            cprefs["ambiance"] = amb
        if toggle_keepsake is not None:
            kid = toggle_keepsake.strip().lower()
            if kid not in COMPANION_KEEPSAKE_IDS:
                raise EngineError("INVALID_INPUT", "Unknown keepsake.")
            earned = {k["id"] for k in keepsakes if k["unlocked"]}
            if kid not in earned:
                raise EngineError("INVALID_INPUT", "Earn this keepsake before toggling it.")
            if kid in hidden:
                hidden.remove(kid)
            else:
                hidden.add(kid)
            cprefs["hidden_keepsakes"] = sorted(hidden)
            for k in keepsakes:
                k["visible"] = k["unlocked"] and (k["id"] not in hidden)
        sets.append("prefs_json=?")
        args.append(db.jdump(cprefs))

    if sets:
        sets.append("updated_at=?")
        args.extend([now, pid])
        db.run(f"UPDATE companion SET {', '.join(sets)} WHERE patient_id=?", *args)

    return _companion_payload(row, keepsakes, cprefs)
