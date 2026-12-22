"""Therapist Model Monitoring service: Sunday-anchored week boundaries, embedded 9-rubric
2-call-per-session grouped evaluation, non-blocking manual batch execution, deployment-proof
weekly scheduling, average session turn length, and 4-week intervention trend."""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import config, db
from . import monitoring_evaluator as ev
from .ports import EngineError

logger = logging.getLogger(__name__)

try:
    APP_TZ = ZoneInfo(os.environ.get("APP_TIMEZONE", "UTC"))
except ZoneInfoNotFoundError:
    APP_TZ = timezone.utc

MIN_MESSAGES_TO_EVALUATE = 4
DEFAULT_MAX_SESSIONS_PER_WEEKLY_BATCH = 25
WEEKLY_LOOP_INTERVAL_SECONDS = 1800  # 30 minutes

_BATCH_START_LOCK = threading.Lock()
_SCHEDULER_LOCK = threading.Lock()
_SCHEDULER_STARTED = False


def _max_sessions_per_batch() -> int:
    try:
        return max(1, int(os.environ.get("MAX_SESSIONS_PER_WEEKLY_BATCH", DEFAULT_MAX_SESSIONS_PER_WEEKLY_BATCH)))
    except ValueError:
        return DEFAULT_MAX_SESSIONS_PER_WEEKLY_BATCH


def _app_now() -> datetime:
    return datetime.now(APP_TZ)


def _sunday_date(dt: datetime | None = None) -> date:
    local_dt = (dt or _app_now()).astimezone(APP_TZ)
    return local_dt.date() - timedelta(days=(local_dt.weekday() + 1) % 7)


def _sunday_week_key(dt: datetime | None = None) -> str:
    """Anchor each week to Sunday 00:00 in APP_TZ (returns sortable YYYY-MM-DD of that Sunday)."""
    return _sunday_date(dt).isoformat()


def _session_week_key(completed_at: str | None) -> str:
    """Compute the Sunday-anchored week key from a session's own completed_at timestamp."""
    if not completed_at:
        return _sunday_week_key()
    try:
        dt = datetime.fromisoformat(str(completed_at).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return _sunday_week_key(dt)
    except Exception:
        return _sunday_week_key()


def _current_sunday_start_utc() -> str:
    """Return the current week's Sunday 00:00 in APP_TZ converted to a UTC ISO timestamp."""
    sun = _sunday_date()
    local_midnight = datetime(sun.year, sun.month, sun.day, 0, 0, 0, tzinfo=APP_TZ)
    return local_midnight.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _four_week_keys() -> list[str]:
    """Always return 4 consecutive Sunday week keys ending on the current APP_TZ Sunday."""
    curr = _sunday_date()
    return [(curr - timedelta(weeks=offset)).isoformat() for offset in (3, 2, 1, 0)]


def _next_sunday_label() -> str:
    local_dt = _app_now()
    days = (6 - local_dt.weekday()) % 7 or 7
    nxt = local_dt + timedelta(days=days)
    return nxt.strftime("%a")


def _avg(vals: list[float | None]) -> float | None:
    clean = [float(v) for v in vals if v is not None]
    return round(sum(clean) / len(clean), 2) if clean else None


def _delta(curr: float | None, prev: float | None) -> float | None:
    if curr is None or prev is None:
        return None
    return round(curr - prev, 2)


def _scale_summary(rows: list[dict], scales: tuple[str, ...]) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for sc in scales:
        vals = [float(r["scores"][sc]) for r in rows if r["scores"].get(sc) is not None]
        out[sc] = round(sum(vals) / len(vals), 2) if vals else None
    return out


def _matches_modality(row_mod: str, filt: str) -> bool:
    if filt == "all":
        return True
    if filt == "cbt_ba":
        return row_mod in ("CBT", "BA", "CBT / BA", "Mixed")
    if filt == "ipt":
        return row_mod in ("IPT", "Mixed")
    return True


def _intervention_scales_for_filter(filt: str) -> tuple[str, ...]:
    if filt == "cbt_ba":
        return ev.CBT_SCALES
    if filt == "ipt":
        return ev.IPT_SCALES
    return ev.MODALITY_SCALES


def _build_weekly_trend(rows: list[dict], modality_filter: str) -> list[dict[str, Any]]:
    """Build a fixed 4-week calendar window (W1..W4) plotting the average of intervention/modality
    rubric scores (CTRS, CSPRS-CBT, plus IPT-AQS and CSPRS-IPT when present)."""
    by_week: dict[str, list[dict]] = {}
    for r in rows:
        by_week.setdefault(r["week_key"], []).append(r)

    target_scales = _intervention_scales_for_filter(modality_filter)
    trend: list[dict[str, Any]] = []
    for idx, wk in enumerate(_four_week_keys(), 1):
        wk_rows = by_week.get(wk) or []
        scale_means = _scale_summary(wk_rows, target_scales) if wk_rows else {}
        present = [(sc, scale_means[sc]) for sc in target_scales if scale_means.get(sc) is not None]
        avg_score = round(sum(v for _, v in present) / len(present), 2) if present else None
        trend.append(
            {
                "week_key": wk,
                "week_label": f"W{idx}",
                "avg_score": avg_score,
                "included_scales": [sc for sc, _ in present],
                "session_count": len(wk_rows),
            }
        )
    return trend


def _patient_intake_text(patient_id: str) -> str:
    """Build client background summary for {{intake_form}} from the patient's latest completed assessment."""
    a = db.one(
        "SELECT closing_text, handoff_json FROM assessments WHERE patient_id=? AND state='complete' ORDER BY created_at DESC LIMIT 1",
        patient_id,
    )
    if not a:
        return "Not provided"
    parts: list[str] = []
    handoff = db.jload(a["handoff_json"], {})
    label = (handoff.get("assessment") or {}).get("primary_label_display")
    if label:
        parts.append(f"Presenting profile: {label}")
    concerns = handoff.get("presenting_concerns") or []
    if concerns:
        parts.append("Concerns: " + "; ".join(str(c.get("text") if isinstance(c, dict) else c) for c in concerns if c))
    if a["closing_text"]:
        parts.append(str(a["closing_text"]).strip())
    return "\n".join(parts).strip() or "Not provided"


def _apply_scored_scale(bucket: dict[str, Any], sc: str, scored: dict[str, Any]) -> None:
    bucket["scores"][sc] = scored.get("normalized_score")
    rationale_entry: dict[str, Any] = {
        "summary": scored.get("summary_rationale", ""),
        "native_mean": scored.get("native_mean"),
        "native_range": scored.get("native_range"),
        "valid_item_count": scored.get("valid_item_count", 0),
        "total_item_count": scored.get("total_item_count", 0),
        "items": scored.get("items", []),
    }
    if scored.get("error"):
        rationale_entry["error"] = scored["error"]
    bucket["rationales"][sc] = rationale_entry


def _save_batch_results(batch_row: dict, scored_results: list[dict]) -> int:
    """Persist grouped ({session_id}::universal / {session_id}::modality) or legacy per-scale
    scored outputs into monitoring_evaluations, bucketed by each session's own completion week."""
    req_keys = db.jload(batch_row.get("request_keys_json"), [])
    if not req_keys or not scored_results:
        return 0

    keyed_map: dict[str, Any] = {}
    positional: list[Any] = []
    for item in scored_results:
        if isinstance(item, dict) and "key" in item and "scales" in item:
            keyed_map[str(item["key"])] = item["scales"]
        elif isinstance(item, dict) and "key" in item and "scored" in item:
            keyed_map[str(item["key"])] = item["scored"]
        elif isinstance(item, dict) and "key" in item and "parsed" in item:
            keyed_map[str(item["key"])] = item["parsed"]
        else:
            positional.append(item)

    per_session: dict[str, dict[str, Any]] = {}
    for idx, meta in enumerate(req_keys):
        sid = meta["session_id"]
        bucket = per_session.setdefault(
            sid,
            {
                "patient_id": meta["patient_id"],
                "modality": meta["modality"],
                "adherence_pct": meta.get("adherence_pct", 0.0),
                "week_key": meta.get("week_key") or batch_row["week_key"],
                "scores": {s: None for s in ev.ALL_SCALES},
                "rationales": {s: None for s in ev.ALL_SCALES},
            },
        )

        # New 2-call grouped format: meta has "group" ("universal"|"modality") and "scales" list
        if "scales" in meta:
            lookup_key = meta.get("key") or f"{sid}::{meta.get('group', 'universal')}"
            raw_group = keyed_map.get(lookup_key) if keyed_map else (positional[idx] if idx < len(positional) else None)
            if not isinstance(raw_group, dict):
                continue
            for sc in meta["scales"]:
                sub = ev.extract_scale_from_grouped(raw_group, sc)
                if sub is None:
                    continue
                scored = sub if "normalized_score" in sub else ev.score_verbatim_rubric_output(sc, sub)
                _apply_scored_scale(bucket, sc, scored)
        else:
            # Legacy per-scale format compatibility
            sc = meta["scale"]
            lookup_key = meta.get("key") or f"{sid}::{sc}"
            raw = keyed_map.get(lookup_key) if keyed_map else (positional[idx] if idx < len(positional) else None)
            if not isinstance(raw, dict):
                continue
            scored = raw if "normalized_score" in raw else ev.score_verbatim_rubric_output(sc, raw)
            _apply_scored_scale(bucket, sc, scored)

    saved = 0
    now_str = db.now()
    for sid, data in per_session.items():
        if db.one("SELECT 1 FROM monitoring_evaluations WHERE session_id=?", sid):
            continue
        univ_avg = _avg([data["scores"][s] for s in ev.UNIVERSAL_SCALES]) or 0.0
        db.run(
            """INSERT INTO monitoring_evaluations
               (id, batch_id, session_id, patient_id, week_key, modality, adherence_pct, universal_avg, scores_json, rationales_json, created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            db.new_id(),
            batch_row["id"],
            sid,
            data["patient_id"],
            data["week_key"],
            data["modality"],
            data["adherence_pct"],
            univ_avg,
            json.dumps(data["scores"]),
            json.dumps(data["rationales"]),
            now_str,
        )
        saved += 1
    return saved


def poll_pending_batches() -> dict[str, Any]:
    """Poll any pending/running Gemini Batch API jobs and persist results when succeeded.
    Local background-thread batches are left running until their worker thread updates state."""
    pending = db.q(
        "SELECT * FROM monitoring_batches WHERE state IN ('JOB_STATE_PENDING','JOB_STATE_RUNNING') ORDER BY created_at DESC"
    )
    if not pending:
        return {"polled": 0, "batch_running": False}
    api_key = ev.resolve_api_key()

    still_running = False
    for b in pending:
        b_dict = dict(b)
        job_name = b_dict.get("batch_job_name") or ""
        if not job_name or job_name.startswith(("local-", "fixture-", "sync-", "grouped-")):
            still_running = True
            continue
        if not api_key:
            still_running = True
            continue
        try:
            res = ev.poll_gemini_batch(job_name, api_key)
        except Exception:  # noqa: BLE001
            still_running = True
            continue
        state = res["state"]
        if "SUCCEEDED" in state:
            _save_batch_results(b_dict, res.get("results") or [])
            db.run(
                "UPDATE monitoring_batches SET state='JOB_STATE_SUCCEEDED', completed_at=? WHERE id=?",
                db.now(),
                b_dict["id"],
            )
        elif "FAILED" in state or "CANCELLED" in state:
            db.run(
                "UPDATE monitoring_batches SET state=?, error=?, completed_at=? WHERE id=?",
                state,
                res.get("error") or "Batch job failed.",
                db.now(),
                b_dict["id"],
            )
        else:
            db.run("UPDATE monitoring_batches SET state=? WHERE id=?", state, b_dict["id"])
            still_running = True
    return {"polled": len(pending), "batch_running": still_running}


def _load_eval_rows(clinician_id: str, modality_filter: str = "all") -> list[dict]:
    rows = db.q(
        """SELECT e.*,
                  u.name AS patient_name,
                  s.number AS session_number,
                  s.completed_at AS session_completed_at,
                  COALESCE(m.patient_turns, 0) AS patient_turns,
                  COALESCE(m.message_count, 0) AS message_count
           FROM monitoring_evaluations e
           JOIN users u ON u.id = e.patient_id
           JOIN therapy_sessions s ON s.id = e.session_id
           JOIN assignments a ON a.patient_id = e.patient_id
           LEFT JOIN (
               SELECT session_id,
                      SUM(CASE WHEN speaker = 'patient' THEN 1 ELSE 0 END) AS patient_turns,
                      COUNT(*) AS message_count
               FROM therapy_messages
               GROUP BY session_id
           ) m ON m.session_id = e.session_id
           WHERE a.clinician_id = ?
           ORDER BY e.created_at DESC""",
        clinician_id,
    )
    out = []
    for r in rows:
        if not _matches_modality(r["modality"], modality_filter):
            continue
        p_turns = int(r["patient_turns"] or 0)
        msg_count = int(r["message_count"] or 0)
        turn_count = p_turns if p_turns > 0 else (msg_count // 2)
        out.append(
            {
                "id": r["id"],
                "batch_id": r["batch_id"],
                "session_id": r["session_id"],
                "patient_id": r["patient_id"],
                "patient_name": r["patient_name"],
                "session_number": r["session_number"],
                "week_key": r["week_key"],
                "modality": r["modality"],
                "adherence_pct": float(r["adherence_pct"]),
                "turn_count": turn_count,
                "message_count": msg_count,
                "universal_avg": float(r["universal_avg"]),
                "scores": db.jload(r["scores_json"], {}),
                "rationales": db.jload(r["rationales_json"], {}),
                "created_at": r["session_completed_at"] or r["created_at"],
            }
        )
    return out


def get_monitoring(clinician_id: str, modality: str = "all") -> dict[str, Any]:
    poll_pending_batches()
    filt = modality if modality in ("all", "cbt_ba", "ipt") else "all"
    active_batch = db.one(
        "SELECT * FROM monitoring_batches WHERE state IN ('JOB_STATE_PENDING','JOB_STATE_RUNNING') ORDER BY created_at DESC LIMIT 1"
    )
    latest_batch = db.one(
        "SELECT state, error FROM monitoring_batches ORDER BY created_at DESC LIMIT 1"
    )
    batch_error = (
        latest_batch["error"]
        if (
            latest_batch
            and latest_batch["state"] in ("JOB_STATE_FAILED", "JOB_STATE_CANCELLED")
            and not active_batch
        )
        else None
    )
    all_rows = _load_eval_rows(clinician_id, "all")
    rows = [r for r in all_rows if _matches_modality(r["modality"], filt)]
    weekly_trend = _build_weekly_trend(rows, filt)

    if not rows:
        return {
            "has_scores": False,
            "has_prior_week": False,
            "batch_running": bool(active_batch),
            "batch_error": batch_error,
            "active_batch": dict(active_batch) if active_batch else None,
            "modality_filter": filt,
            "overall_score": None,
            "overall_delta": None,
            "avg_session_turns": None,
            "avg_session_turns_delta": None,
            "adherence_avg": None,
            "adherence_delta": None,
            "last_run_label": None,
            "next_run_label": _next_sunday_label(),
            "session_counts": {"total": 0, "cbt_ba": 0, "ipt": 0, "mixed": 0},
            "weekly_trend": weekly_trend,
            "universal_profile": {s: {"current": None, "prior": None, "delta": None} for s in ev.UNIVERSAL_SCALES},
            "modality_breakdown": {
                "cbt_ba": {s: {"current": None, "prior": None, "delta": None} for s in ev.CBT_SCALES},
                "ipt": {s: {"current": None, "prior": None, "delta": None} for s in ev.IPT_SCALES},
                "cbt_ba_sessions": 0,
                "ipt_sessions": 0,
            },
            "sessions": [],
        }

    by_week: dict[str, list[dict]] = {}
    for r in rows:
        by_week.setdefault(r["week_key"], []).append(r)
    week_keys = sorted(by_week.keys())
    curr_wk = week_keys[-1]
    prev_wk = week_keys[-2] if len(week_keys) >= 2 else None
    curr_rows = by_week[curr_wk]
    prev_rows = by_week[prev_wk] if prev_wk else []
    has_prior = bool(prev_rows)

    curr_overall = _avg([r["universal_avg"] for r in curr_rows])
    prev_overall = _avg([r["universal_avg"] for r in prev_rows]) if has_prior else None
    curr_adh = _avg([r["adherence_pct"] for r in curr_rows])
    prev_adh = _avg([r["adherence_pct"] for r in prev_rows]) if has_prior else None

    curr_turns_raw = sum(r["turn_count"] for r in curr_rows) / len(curr_rows) if curr_rows else None
    prev_turns_raw = (sum(r["turn_count"] for r in prev_rows) / len(prev_rows)) if (has_prior and prev_rows) else None
    avg_session_turns = round(curr_turns_raw, 1) if curr_turns_raw is not None else None
    avg_session_turns_delta = (
        round(curr_turns_raw - prev_turns_raw, 1)
        if (curr_turns_raw is not None and prev_turns_raw is not None)
        else None
    )

    curr_univ = _scale_summary(curr_rows, ev.UNIVERSAL_SCALES)
    prev_univ = _scale_summary(prev_rows, ev.UNIVERSAL_SCALES) if has_prior else {s: None for s in ev.UNIVERSAL_SCALES}

    curr_cbt = _scale_summary(curr_rows, ev.CBT_SCALES)
    prev_cbt = _scale_summary(prev_rows, ev.CBT_SCALES) if has_prior else {s: None for s in ev.CBT_SCALES}

    curr_ipt = _scale_summary(curr_rows, ev.IPT_SCALES)
    prev_ipt = _scale_summary(prev_rows, ev.IPT_SCALES) if has_prior else {s: None for s in ev.IPT_SCALES}

    cbt_count = sum(1 for r in curr_rows if r["modality"] in ("CBT", "BA", "CBT / BA"))
    ipt_count = sum(1 for r in curr_rows if r["modality"] == "IPT")
    mixed_count = sum(1 for r in curr_rows if r["modality"] == "Mixed")

    last_batch = db.one(
        "SELECT completed_at, created_at FROM monitoring_batches WHERE state='JOB_STATE_SUCCEEDED' ORDER BY created_at DESC LIMIT 1"
    )
    last_run_label = "Today"
    if last_batch and (last_batch["completed_at"] or last_batch["created_at"]):
        try:
            dt = datetime.fromisoformat((last_batch["completed_at"] or last_batch["created_at"]).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            last_run_label = dt.astimezone(APP_TZ).strftime("%a")
        except Exception:
            pass

    session_items = []
    for r in rows[:20]:
        mod_scores = {sc: r["scores"][sc] for sc in ev.MODALITY_SCALES if r["scores"].get(sc) is not None}
        session_items.append(
            {
                "session_id": r["session_id"],
                "patient_name": r["patient_name"],
                "session_number": r["session_number"],
                "modality": r["modality"],
                "universal_avg": r["universal_avg"],
                "universal_delta": _delta(r["universal_avg"], prev_overall) if has_prior else None,
                "modality_scores": mod_scores,
                "turn_count": r["turn_count"],
                "adherence_pct": r["adherence_pct"],
                "date": r["created_at"],
            }
        )

    return {
        "has_scores": True,
        "has_prior_week": has_prior,
        "batch_running": bool(active_batch),
        "batch_error": batch_error,
        "active_batch": dict(active_batch) if active_batch else None,
        "modality_filter": filt,
        "overall_score": curr_overall,
        "overall_delta": _delta(curr_overall, prev_overall),
        "avg_session_turns": avg_session_turns,
        "avg_session_turns_delta": avg_session_turns_delta,
        "adherence_avg": round(curr_adh) if curr_adh is not None else None,
        "adherence_delta": round(curr_adh - prev_adh) if (curr_adh is not None and prev_adh is not None) else None,
        "last_run_label": last_run_label,
        "next_run_label": _next_sunday_label(),
        "session_counts": {
            "total": len(curr_rows),
            "cbt_ba": cbt_count + mixed_count,
            "ipt": ipt_count + mixed_count,
            "mixed": mixed_count,
        },
        "weekly_trend": weekly_trend,
        "universal_profile": {
            s: {"current": curr_univ[s], "prior": prev_univ[s], "delta": _delta(curr_univ[s], prev_univ[s])}
            for s in ev.UNIVERSAL_SCALES
        },
        "modality_breakdown": {
            "cbt_ba": {s: {"current": curr_cbt[s], "prior": prev_cbt[s], "delta": _delta(curr_cbt[s], prev_cbt[s])} for s in ev.CBT_SCALES},
            "ipt": {s: {"current": curr_ipt[s], "prior": prev_ipt[s], "delta": _delta(curr_ipt[s], prev_ipt[s])} for s in ev.IPT_SCALES},
            "cbt_ba_sessions": cbt_count + mixed_count,
            "ipt_sessions": ipt_count + mixed_count,
        },
        "sessions": session_items,
    }


def _is_failed_precondition(exc: Exception) -> bool:
    text = f"{type(exc).__name__} {exc}".upper()
    return "FAILED_PRECONDITION" in text and "400" in text


def _collect_candidates(
    clinician_id: str | None = None,
    completed_before_utc: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Collect completed, unevaluated sessions eligible for rubric evaluation."""
    if clinician_id is not None:
        if completed_before_utc is not None:
            raw_unevaluated = db.q(
                """SELECT s.*, p.raw_text AS plan_raw
                   FROM therapy_sessions s
                   JOIN plans p ON p.id = s.plan_id
                   JOIN assignments a ON a.patient_id = s.patient_id
                   WHERE a.clinician_id = ?
                     AND s.state = 'complete'
                     AND s.completed_at IS NOT NULL
                     AND s.completed_at < ?
                     AND s.id NOT IN (SELECT session_id FROM monitoring_evaluations)
                   ORDER BY s.completed_at ASC""",
                clinician_id,
                completed_before_utc,
            )
        else:
            raw_unevaluated = db.q(
                """SELECT s.*, p.raw_text AS plan_raw
                   FROM therapy_sessions s
                   JOIN plans p ON p.id = s.plan_id
                   JOIN assignments a ON a.patient_id = s.patient_id
                   WHERE a.clinician_id = ?
                     AND s.state = 'complete'
                     AND s.id NOT IN (SELECT session_id FROM monitoring_evaluations)
                   ORDER BY s.completed_at ASC""",
                clinician_id,
            )
    else:
        if completed_before_utc is not None:
            raw_unevaluated = db.q(
                """SELECT s.*, p.raw_text AS plan_raw
                   FROM therapy_sessions s
                   JOIN plans p ON p.id = s.plan_id
                   WHERE s.state = 'complete'
                     AND s.completed_at IS NOT NULL
                     AND s.completed_at < ?
                     AND s.id NOT IN (SELECT session_id FROM monitoring_evaluations)
                   ORDER BY s.completed_at ASC""",
                completed_before_utc,
            )
        else:
            raw_unevaluated = db.q(
                """SELECT s.*, p.raw_text AS plan_raw
                   FROM therapy_sessions s
                   JOIN plans p ON p.id = s.plan_id
                   WHERE s.state = 'complete'
                     AND s.id NOT IN (SELECT session_id FROM monitoring_evaluations)
                   ORDER BY s.completed_at ASC"""
            )

    candidates: list[dict[str, Any]] = []
    skipped_short = 0
    for s in raw_unevaluated:
        summary = db.jload(s["summary_json"], {})
        if isinstance(summary, dict) and summary.get("empty"):
            continue
        msgs = db.q("SELECT speaker, text FROM therapy_messages WHERE session_id=? ORDER BY seq", s["id"])
        if len(msgs) < MIN_MESSAGES_TO_EVALUATE:
            skipped_short += 1
            continue
        s_dict = dict(s)
        modality = ev.detect_modality(s_dict, s["plan_raw"] or "")
        adherence = ev.compute_adherence_pct(s_dict)
        transcript = "\n".join(
            f"{'THERAPIST' if m['speaker'] == 'therapist' else 'CLINICIAN' if m['speaker'] == 'clinician' else 'CLIENT'}: {m['text']}"
            for m in msgs
        )
        intake_text = _patient_intake_text(s["patient_id"])
        candidates.append(
            {
                "row": s_dict,
                "modality": modality,
                "adherence": adherence,
                "week_key": _session_week_key(s_dict.get("completed_at")),
                "transcript": transcript,
                "intake_text": intake_text,
            }
        )

    cap = _max_sessions_per_batch()
    if len(candidates) > cap:
        candidates.sort(key=lambda c: c["adherence"])
        candidates = candidates[:cap]
    return candidates, skipped_short


def _build_grouped_requests(candidates: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build exactly 2 grouped requests per session: {session_id}::universal and {session_id}::modality."""
    batch_requests: list[dict[str, Any]] = []
    request_keys: list[dict[str, Any]] = []
    for c in candidates:
        s = c["row"]
        sid = s["id"]
        groups = [
            ("universal", list(ev.UNIVERSAL_SCALES)),
            ("modality", list(ev.modality_scales_for_modality(c["modality"]))),
        ]
        for group_name, scales in groups:
            key = f"{sid}::{group_name}"
            prompt = ev.build_grouped_prompt(scales, c["transcript"], c["intake_text"])
            batch_requests.append(
                {
                    "key": key,
                    "group": group_name,
                    "scales": scales,
                    "prompt": prompt,
                    "transcript": c["transcript"],
                    "intake_text": c["intake_text"],
                }
            )
            request_keys.append(
                {
                    "key": key,
                    "group": group_name,
                    "scales": scales,
                    "session_id": sid,
                    "patient_id": s["patient_id"],
                    "modality": c["modality"],
                    "adherence_pct": c["adherence"],
                    "week_key": c["week_key"],
                }
            )
    return batch_requests, request_keys


def _execute_grouped_batch_worker(
    batch_id: str,
    week_key: str,
    batch_requests: list[dict[str, Any]],
    request_keys: list[dict[str, Any]],
    api_key: str,
) -> None:
    """Background daemon worker executing 2 grouped calls per session (or Gemini Batch API)."""
    try:
        if ev.use_gemini_batch_api():
            try:
                job = ev.submit_gemini_batch(batch_requests, api_key, display_name=f"haven-{week_key}")
                db.run(
                    "UPDATE monitoring_batches SET batch_job_name=?, state=? WHERE id=?",
                    job["batch_job_name"],
                    job["state"],
                    batch_id,
                )
                return
            except Exception as exc:  # noqa: BLE001
                if not _is_failed_precondition(exc):
                    raise

        scored_results: list[dict[str, Any]] = []
        failed_scales: list[str] = []
        success_scales = 0

        for idx, req in enumerate(batch_requests):
            if idx > 0:
                time.sleep(1.5)
            group_scored = ev.run_grouped_rubrics_sync(
                req["scales"],
                req["transcript"],
                req["intake_text"],
                api_key,
            )
            for sc, sc_res in group_scored.items():
                if sc_res.get("error"):
                    failed_scales.append(f"{req['key']}/{sc}")
                else:
                    success_scales += 1
            scored_results.append({"key": req["key"], "scales": group_scored})

        if success_scales == 0:
            err_msg = f"Grouped rubric evaluation failed for all {len(batch_requests)} call(s) ({', '.join(failed_scales[:5])})."
            db.run(
                "UPDATE monitoring_batches SET state='JOB_STATE_FAILED', error=?, completed_at=? WHERE id=?",
                err_msg,
                db.now(),
                batch_id,
            )
            return

        batch_row = {
            "id": batch_id,
            "week_key": week_key,
            "request_keys_json": json.dumps(request_keys),
        }
        _save_batch_results(batch_row, scored_results)
        db.run(
            "UPDATE monitoring_batches SET state='JOB_STATE_SUCCEEDED', error=NULL, completed_at=? WHERE id=?",
            db.now(),
            batch_id,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Monitoring batch %s failed: %s: %s", batch_id, type(exc).__name__, exc)
        db.run(
            "UPDATE monitoring_batches SET state='JOB_STATE_FAILED', error=?, completed_at=? WHERE id=?",
            f"Evaluation batch failed: {type(exc).__name__}: {exc}",
            db.now(),
            batch_id,
        )


def _launch_batch(
    *,
    trigger_type: str,
    clinician_id: str | None,
    completed_before_utc: str | None = None,
    async_worker: bool = True,
) -> dict[str, Any]:
    """Atomically claim a batch slot, insert monitoring_batches row BEFORE any LLM calls,
    and run evaluations in a background daemon thread (or synchronously in fixture mode)."""
    week_key = _sunday_week_key()

    with _BATCH_START_LOCK:
        with db.tx():
            active = db.one(
                "SELECT * FROM monitoring_batches WHERE state IN ('JOB_STATE_PENDING','JOB_STATE_RUNNING') ORDER BY created_at DESC LIMIT 1"
            )
            if active:
                return {
                    "ok": True,
                    "batch_id": active["id"],
                    "batch_job_name": active["batch_job_name"],
                    "state": "JOB_STATE_RUNNING",
                    "message": "An evaluation batch is already running.",
                }
            if trigger_type == "scheduled":
                existing_sched = db.one(
                    """SELECT id, state FROM monitoring_batches
                       WHERE week_key=? AND trigger_type='scheduled'
                         AND state NOT IN ('JOB_STATE_FAILED','JOB_STATE_CANCELLED')
                       LIMIT 1""",
                    week_key,
                )
                if existing_sched:
                    return {
                        "ok": True,
                        "skipped": True,
                        "batch_id": existing_sched["id"],
                        "state": existing_sched["state"],
                        "message": "Weekly scheduled batch has already run for this week.",
                    }

            candidates, skipped_short = _collect_candidates(
                clinician_id=clinician_id,
                completed_before_utc=completed_before_utc,
            )
            if not candidates:
                msg = (
                    f"No eligible sessions to evaluate ({skipped_short} skipped with < {MIN_MESSAGES_TO_EVALUATE} messages)."
                    if skipped_short
                    else "All completed sessions are already evaluated."
                )
                return {"ok": True, "evaluated": 0, "skipped_short": skipped_short, "message": msg}

            api_key = ev.resolve_api_key()
            if config.THERAPY_MODE != "fixture" and not api_key:
                raise EngineError("MISSING_KEYS", "GEMINI_API_KEY is required to run live model monitoring evaluations.")

            batch_id = db.new_id()
            now_str = db.now()

            if config.THERAPY_MODE == "fixture":
                db.run(
                    """INSERT INTO monitoring_batches
                       (id, week_key, batch_job_name, state, trigger_type, clinician_id, session_count, created_at, completed_at)
                       VALUES(?,?,?,?,?,?,?,?,?)""",
                    batch_id, week_key, f"fixture-{batch_id[:8]}", "JOB_STATE_SUCCEEDED",
                    trigger_type, clinician_id, len(candidates), now_str, now_str,
                )
                for c in candidates:
                    s = c["row"]
                    scores: dict[str, float | None] = {sc: None for sc in ev.ALL_SCALES}
                    rationales: dict[str, Any] = {sc: None for sc in ev.ALL_SCALES}
                    for sc in ev.applicable_scales_for_modality(c["modality"]):
                        spec = ev.RUBRIC_SPECS[sc]
                        scores[sc] = 4.2
                        rationales[sc] = {
                            "summary": f"Fixture evaluation for {c['modality']} on {sc}.",
                            "native_mean": 4.2,
                            "native_range": f"{spec['min']}–{spec['max']}",
                            "valid_item_count": 1,
                            "total_item_count": 1,
                            "items": [{"item": "fixture_item", "score": 4, "excluded": False, "flag": None, "evidence": "Fixture", "rationale": "Fixture evaluation."}],
                        }
                    univ_avg = _avg([scores[sc] for sc in ev.UNIVERSAL_SCALES]) or 4.2
                    db.run(
                        """INSERT INTO monitoring_evaluations
                           (id, batch_id, session_id, patient_id, week_key, modality, adherence_pct, universal_avg, scores_json, rationales_json, created_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                        db.new_id(), batch_id, s["id"], s["patient_id"], c["week_key"], c["modality"],
                        c["adherence"], univ_avg, json.dumps(scores), json.dumps(rationales), now_str,
                    )
                return {"ok": True, "batch_id": batch_id, "state": "JOB_STATE_SUCCEEDED", "evaluated": len(candidates)}

            batch_requests, request_keys = _build_grouped_requests(candidates)
            if not batch_requests:
                raise EngineError("ENGINE_FAILED", "No rubric prompts found to evaluate.")

            db.run(
                """INSERT INTO monitoring_batches
                   (id, week_key, batch_job_name, state, trigger_type, clinician_id, session_count, request_keys_json, created_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                batch_id, week_key, f"grouped-{batch_id[:8]}", "JOB_STATE_RUNNING",
                trigger_type, clinician_id, len(candidates), json.dumps(request_keys), now_str,
            )

    if async_worker:
        threading.Thread(
            target=_execute_grouped_batch_worker,
            args=(batch_id, week_key, batch_requests, request_keys, api_key),
            name=f"monitoring-batch-{batch_id[:8]}",
            daemon=True,
        ).start()
        return {
            "ok": True,
            "batch_id": batch_id,
            "state": "JOB_STATE_RUNNING",
            "session_count": len(candidates),
            "calls_planned": len(batch_requests),
            "mode": "grouped_async",
            "message": f"Evaluating {len(candidates)} session(s) in the background…",
        }

    _execute_grouped_batch_worker(batch_id, week_key, batch_requests, request_keys, api_key)
    final = db.one("SELECT state, error FROM monitoring_batches WHERE id=?", batch_id)
    return {
        "ok": final is not None and final["state"] == "JOB_STATE_SUCCEEDED",
        "batch_id": batch_id,
        "state": final["state"] if final else "JOB_STATE_FAILED",
        "error": final["error"] if final else None,
        "session_count": len(candidates),
    }


def run_batch_now(clinician_id: str) -> dict[str, Any]:
    """Manual clinician trigger: non-blocking, race-safe, evaluates all completed ungraded sessions
    for this clinician in 2 grouped Gemini calls per session."""
    return _launch_batch(
        trigger_type="manual",
        clinician_id=clinician_id,
        completed_before_utc=None,
        async_worker=True,
    )


def run_weekly_scheduled_batch() -> dict[str, Any]:
    """Idempotent Sunday-anchored weekly batch across all clinicians.
    Checks trigger_type='scheduled' so manual runs never block it, and evaluates only
    completed ungraded sessions with completed_at < current Sunday 00:00 (APP_TZ)."""
    if config.THERAPY_MODE == "fixture":
        return {"ok": True, "skipped": True, "message": "Scheduled monitoring is disabled in fixture mode."}
    cutoff = _current_sunday_start_utc()
    return _launch_batch(
        trigger_type="scheduled",
        clinician_id=None,
        completed_before_utc=cutoff,
        async_worker=True,
    )


def maybe_auto_trigger_weekly_batch() -> None:
    """Start a single lightweight background daemon loop that checks on startup and every 30 minutes
    whether a new Sunday 00:00 (APP_TZ) week needs its scheduled monitoring batch."""
    global _SCHEDULER_STARTED
    if config.THERAPY_MODE == "fixture":
        return
    with _SCHEDULER_LOCK:
        if _SCHEDULER_STARTED:
            return
        _SCHEDULER_STARTED = True

    def _scheduler_loop() -> None:
        while True:
            try:
                run_weekly_scheduled_batch()
            except Exception as exc:  # noqa: BLE001
                logger.warning("Weekly monitoring scheduler tick failed: %s: %s", type(exc).__name__, exc)
            time.sleep(WEEKLY_LOOP_INTERVAL_SECONDS)

    threading.Thread(target=_scheduler_loop, name="monitoring-weekly-scheduler", daemon=True).start()


def get_session_evaluation(clinician_id: str, session_id: str) -> dict[str, Any]:
    row = db.one(
        """SELECT e.*,
                  u.name AS patient_name,
                  s.number AS session_number,
                  COALESCE(m.patient_turns, 0) AS patient_turns,
                  COALESCE(m.message_count, 0) AS message_count
           FROM monitoring_evaluations e
           JOIN users u ON u.id = e.patient_id
           JOIN therapy_sessions s ON s.id = e.session_id
           JOIN assignments a ON a.patient_id = e.patient_id
           LEFT JOIN (
               SELECT session_id,
                      SUM(CASE WHEN speaker = 'patient' THEN 1 ELSE 0 END) AS patient_turns,
                      COUNT(*) AS message_count
               FROM therapy_messages
               GROUP BY session_id
           ) m ON m.session_id = e.session_id
           WHERE e.session_id = ? AND a.clinician_id = ?""",
        session_id,
        clinician_id,
    )
    if not row:
        raise EngineError("SESSION_NOT_FOUND", "Evaluation not found.")
    raw_rats = db.jload(row["rationales_json"], {})
    details: dict[str, Any] = {}
    flat_rats: dict[str, str | None] = {}
    for sc, info in raw_rats.items():
        if isinstance(info, dict):
            details[sc] = info
            flat_rats[sc] = info.get("summary") or ""
        else:
            details[sc] = None
            flat_rats[sc] = info
    p_turns = int(row["patient_turns"] or 0)
    msg_count = int(row["message_count"] or 0)
    turn_count = p_turns if p_turns > 0 else (msg_count // 2)
    return {
        "session_id": row["session_id"],
        "patient_name": row["patient_name"],
        "session_number": row["session_number"],
        "week_key": row["week_key"],
        "modality": row["modality"],
        "turn_count": turn_count,
        "adherence_pct": row["adherence_pct"],
        "universal_avg": row["universal_avg"],
        "scores": db.jload(row["scores_json"], {}),
        "rationales": flat_rats,
        "details": details,
        "created_at": row["created_at"],
    }
