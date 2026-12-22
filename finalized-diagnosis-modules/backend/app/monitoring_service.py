"""Therapist Model Monitoring service: Sunday Cairo week boundary, verbatim clinical rubric runner,
per-item normalization respecting null/assessable/applicable/not_done flags, optional Batch API flag,
polling, and non-blocking weekly auto-trigger."""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import config, db
from . import monitoring_evaluator as ev
from .ports import EngineError

logger = logging.getLogger(__name__)

try:
    CAIRO_TZ = ZoneInfo(os.environ.get("APP_TIMEZONE", "Africa/Cairo"))
except ZoneInfoNotFoundError:
    CAIRO_TZ = timezone(timedelta(hours=2))

MIN_MESSAGES_TO_EVALUATE = 4
DEFAULT_MAX_SESSIONS_PER_WEEKLY_BATCH = 25


def _max_sessions_per_batch() -> int:
    try:
        return max(1, int(os.environ.get("MAX_SESSIONS_PER_WEEKLY_BATCH", DEFAULT_MAX_SESSIONS_PER_WEEKLY_BATCH)))
    except ValueError:
        return DEFAULT_MAX_SESSIONS_PER_WEEKLY_BATCH


def _cairo_now() -> datetime:
    return datetime.now(CAIRO_TZ)


def _sunday_week_key(dt: datetime | None = None) -> str:
    """Anchor each week to Sunday 00:00 Africa/Cairo (returns sortable YYYY-MM-DD of that Sunday)."""
    local_dt = (dt or _cairo_now()).astimezone(CAIRO_TZ)
    sunday_start = local_dt.date() - timedelta(days=(local_dt.weekday() + 1) % 7)
    return sunday_start.isoformat()


def _next_sunday_label() -> str:
    local_dt = _cairo_now()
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


def _save_batch_results(batch_row: dict, scored_results: list[dict]) -> int:
    """Persist per-rubric verbatim scored outputs into monitoring_evaluations."""
    req_keys = db.jload(batch_row.get("request_keys_json"), [])
    if not req_keys or not scored_results:
        return 0

    keyed_map: dict[str, dict] = {}
    positional: list[dict] = []
    for item in scored_results:
        if isinstance(item, dict) and "key" in item and "scored" in item:
            keyed_map[str(item["key"])] = item["scored"]
        elif isinstance(item, dict) and "key" in item and "parsed" in item:
            keyed_map[str(item["key"])] = item["parsed"]
        else:
            positional.append(item)

    per_session: dict[str, dict[str, Any]] = {}
    for idx, meta in enumerate(req_keys):
        sid = meta["session_id"]
        sc = meta["scale"]
        lookup_key = meta.get("key") or f"{sid}::{sc}"
        raw = keyed_map.get(lookup_key) if keyed_map else (positional[idx] if idx < len(positional) else None)
        if not isinstance(raw, dict):
            continue
        scored = raw if "normalized_score" in raw else ev.score_verbatim_rubric_output(sc, raw)
        bucket = per_session.setdefault(
            sid,
            {
                "patient_id": meta["patient_id"],
                "modality": meta["modality"],
                "adherence_pct": meta["adherence_pct"],
                "scores": {s: None for s in ev.ALL_SCALES},
                "rationales": {s: None for s in ev.ALL_SCALES},
            },
        )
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
            batch_row["week_key"],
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
    """Poll any pending/running Gemini Batch API jobs and persist results when succeeded."""
    pending = db.q(
        "SELECT * FROM monitoring_batches WHERE state IN ('JOB_STATE_PENDING','JOB_STATE_RUNNING') ORDER BY created_at DESC"
    )
    if not pending:
        return {"polled": 0, "batch_running": False}
    api_key = ev.resolve_api_key()
    if not api_key:
        return {"polled": 0, "batch_running": True}

    still_running = False
    for b in pending:
        b_dict = dict(b)
        job_name = b_dict.get("batch_job_name")
        if not job_name or job_name.startswith(("local-", "fixture-", "sync-")):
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
        """SELECT e.*, u.name AS patient_name, s.number AS session_number, s.completed_at AS session_completed_at
           FROM monitoring_evaluations e
           JOIN users u ON u.id = e.patient_id
           JOIN therapy_sessions s ON s.id = e.session_id
           JOIN assignments a ON a.patient_id = e.patient_id
           WHERE a.clinician_id = ?
           ORDER BY e.created_at DESC""",
        clinician_id,
    )
    out = []
    for r in rows:
        if not _matches_modality(r["modality"], modality_filter):
            continue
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
            "adherence_avg": None,
            "adherence_delta": None,
            "last_run_label": None,
            "next_run_label": _next_sunday_label(),
            "session_counts": {"total": 0, "cbt_ba": 0, "ipt": 0, "mixed": 0},
            "weekly_trend": [],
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

    curr_univ = _scale_summary(curr_rows, ev.UNIVERSAL_SCALES)
    prev_univ = _scale_summary(prev_rows, ev.UNIVERSAL_SCALES) if has_prior else {s: None for s in ev.UNIVERSAL_SCALES}

    curr_cbt = _scale_summary(curr_rows, ev.CBT_SCALES)
    prev_cbt = _scale_summary(prev_rows, ev.CBT_SCALES) if has_prior else {s: None for s in ev.CBT_SCALES}

    curr_ipt = _scale_summary(curr_rows, ev.IPT_SCALES)
    prev_ipt = _scale_summary(prev_rows, ev.IPT_SCALES) if has_prior else {s: None for s in ev.IPT_SCALES}

    weekly_trend = [
        {
            "week_key": wk,
            "week_label": f"W{idx}",
            "avg_score": _avg([r["universal_avg"] for r in by_week[wk]]),
            "session_count": len(by_week[wk]),
        }
        for idx, wk in enumerate(week_keys[-8:], 1)
    ]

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
            last_run_label = dt.astimezone(CAIRO_TZ).strftime("%a")
        except Exception:
            pass

    session_items = []
    for r in rows[:20]:
        mod_scores = {sc: r["scores"][sc] for sc in (ev.CBT_SCALES + ev.IPT_SCALES) if r["scores"].get(sc) is not None}
        session_items.append(
            {
                "session_id": r["session_id"],
                "patient_name": r["patient_name"],
                "session_number": r["session_number"],
                "modality": r["modality"],
                "universal_avg": r["universal_avg"],
                "universal_delta": _delta(r["universal_avg"], prev_overall) if has_prior else None,
                "modality_scores": mod_scores,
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


def run_batch_now(clinician_id: str) -> dict[str, Any]:
    """Evaluate completed, unevaluated therapy sessions using the ORIGINAL rubric prompts verbatim.
    Uses sequential generate_content by default (USE_GEMINI_BATCH_API=false), or Gemini Batch API when true."""
    active = db.one(
        "SELECT * FROM monitoring_batches WHERE state IN ('JOB_STATE_PENDING','JOB_STATE_RUNNING') ORDER BY created_at DESC LIMIT 1"
    )
    if active:
        return {
            "ok": True,
            "batch_id": active["id"],
            "batch_job_name": active["batch_job_name"],
            "state": active["state"],
            "message": "A batch job is already running.",
        }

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
    if not raw_unevaluated:
        return {"ok": True, "evaluated": 0, "message": "All completed sessions are already evaluated."}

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
                "transcript": transcript,
                "intake_text": intake_text,
            }
        )

    if not candidates:
        return {
            "ok": True,
            "evaluated": 0,
            "skipped_short": skipped_short,
            "message": f"No eligible sessions to evaluate ({skipped_short} skipped with < {MIN_MESSAGES_TO_EVALUATE} messages).",
        }

    cap = _max_sessions_per_batch()
    if len(candidates) > cap:
        candidates.sort(key=lambda c: c["adherence"])
        candidates = candidates[:cap]

    prompts_root = config.ENGINE_ROOT / "Therapy" / "Evaluation Prompts"
    rubrics = ev.load_rubrics(prompts_root)
    week_key = _sunday_week_key()
    batch_id = db.new_id()
    now_str = db.now()

    api_key = ev.resolve_api_key()
    if config.THERAPY_MODE != "fixture" and not api_key:
        raise EngineError("MISSING_KEYS", "GEMINI_API_KEY is required to run live model monitoring evaluations.")

    # Explicit fixture-only test mode
    if config.THERAPY_MODE == "fixture":
        db.run(
            "INSERT INTO monitoring_batches(id, week_key, batch_job_name, state, session_count, created_at, completed_at) VALUES(?,?,?,?,?,?,?)",
            batch_id, week_key, f"fixture-{batch_id[:8]}", "JOB_STATE_SUCCEEDED", len(candidates), now_str, now_str,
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
                db.new_id(), batch_id, s["id"], s["patient_id"], week_key, c["modality"],
                c["adherence"], univ_avg, json.dumps(scores), json.dumps(rationales), now_str,
            )
        return {"ok": True, "batch_id": batch_id, "state": "JOB_STATE_SUCCEEDED", "evaluated": len(candidates)}

    # Build one verbatim request per (session x applicable rubric prompt)
    batch_requests: list[dict[str, Any]] = []
    request_keys: list[dict[str, Any]] = []
    for c in candidates:
        s = c["row"]
        for sc in ev.applicable_scales_for_modality(c["modality"]):
            template = rubrics.get(sc)
            if not template:
                continue
            key = f"{s['id']}::{sc}"
            prompt = ev.render_verbatim_prompt(template, c["transcript"], c["intake_text"])
            batch_requests.append({"key": key, "scale": sc, "prompt": prompt})
            request_keys.append(
                {
                    "key": key,
                    "session_id": s["id"],
                    "patient_id": s["patient_id"],
                    "scale": sc,
                    "modality": c["modality"],
                    "adherence_pct": c["adherence"],
                }
            )

    if not batch_requests:
        raise EngineError("ENGINE_FAILED", "No rubric prompts found to evaluate.")

    # Use Gemini Batch API ONLY when USE_GEMINI_BATCH_API=true
    if ev.use_gemini_batch_api():
        try:
            job = ev.submit_gemini_batch(batch_requests, api_key, display_name=f"haven-{week_key}")
            db.run(
                "INSERT INTO monitoring_batches(id, week_key, batch_job_name, state, session_count, request_keys_json, created_at) VALUES(?,?,?,?,?,?,?)",
                batch_id, week_key, job["batch_job_name"], job["state"], len(candidates), json.dumps(request_keys), now_str,
            )
            return {
                "ok": True,
                "batch_id": batch_id,
                "batch_job_name": job["batch_job_name"],
                "state": job["state"],
                "evaluated": 0,
                "mode": "batch",
            }
        except Exception as exc:  # noqa: BLE001
            if not _is_failed_precondition(exc):
                raise EngineError("ENGINE_FAILED", f"Model monitoring batch failed: {type(exc).__name__}: {exc}") from exc

    # Default sequential verbatim rubric execution (1.5s pacing + 429 exponential backoff)
    # with per-rubric error resilience so a single failed scale does not discard the batch.
    scored_results: list[dict[str, Any]] = []
    failed_rubrics: list[str] = []
    success_count = 0
    for idx, req in enumerate(batch_requests):
        if idx > 0:
            time.sleep(1.5)
        try:
            scored = ev.run_verbatim_rubric_sync(req["scale"], req["prompt"], api_key)
            scored_results.append({"key": req["key"], "scored": scored})
            success_count += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("Rubric %s failed for %s: %s: %s", req["scale"], req["key"], type(exc).__name__, exc)
            spec = ev.RUBRIC_SPECS[req["scale"]]
            err_note = f"Evaluation failed: {type(exc).__name__}: {exc}"
            scored_results.append(
                {
                    "key": req["key"],
                    "scored": {
                        "normalized_score": None,
                        "native_mean": None,
                        "native_range": f"{spec['min']}–{spec['max']}",
                        "valid_item_count": 0,
                        "total_item_count": 0,
                        "summary_rationale": err_note,
                        "error": err_note,
                        "items": [],
                    },
                }
            )
            failed_rubrics.append(f"{req['key']}: {type(exc).__name__}")

    if success_count == 0:
        err_msg = f"Verbatim evaluation failed for all {len(batch_requests)} rubric calls ({', '.join(failed_rubrics[:5])})."
        db.run(
            "INSERT INTO monitoring_batches(id, week_key, batch_job_name, state, session_count, request_keys_json, error, created_at, completed_at) VALUES(?,?,?,?,?,?,?,?,?)",
            batch_id, week_key, f"sync-{batch_id[:8]}", "JOB_STATE_FAILED", len(candidates),
            json.dumps(request_keys), err_msg, now_str, db.now(),
        )
        raise EngineError("ENGINE_FAILED", err_msg)

    batch_row = {
        "id": batch_id,
        "week_key": week_key,
        "request_keys_json": json.dumps(request_keys),
    }
    db.run(
        "INSERT INTO monitoring_batches(id, week_key, batch_job_name, state, session_count, request_keys_json, created_at, completed_at) VALUES(?,?,?,?,?,?,?,?)",
        batch_id, week_key, f"sync-{batch_id[:8]}", "JOB_STATE_SUCCEEDED", len(candidates),
        json.dumps(request_keys), now_str, db.now(),
    )
    saved = _save_batch_results(batch_row, scored_results)
    message = f"Evaluated {saved} session(s) across {success_count} verbatim clinical rubric calls."
    if failed_rubrics:
        message += f" ({len(failed_rubrics)} rubric call(s) failed and were left blank.)"
    return {
        "ok": True,
        "batch_id": batch_id,
        "state": "JOB_STATE_SUCCEEDED",
        "evaluated": saved,
        "partial_errors": len(failed_rubrics),
        "mode": "sequential_verbatim",
        "message": message,
    }


def maybe_auto_trigger_weekly_batch() -> None:
    """On startup, schedule a non-blocking weekly rubric batch if no non-failed batch exists for this Cairo week."""
    if config.THERAPY_MODE == "fixture":
        return
    week_key = _sunday_week_key()
    if db.one(
        "SELECT 1 FROM monitoring_batches WHERE week_key=? AND state NOT IN ('JOB_STATE_FAILED','JOB_STATE_CANCELLED')",
        week_key,
    ):
        return

    def _run_weekly() -> None:
        try:
            clinicians = db.q("SELECT DISTINCT clinician_id FROM assignments")
            for row in clinicians:
                try:
                    run_batch_now(row["clinician_id"])
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Weekly monitoring auto-trigger failed for clinician %s: %s: %s", row["clinician_id"], type(exc).__name__, exc)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Weekly monitoring auto-trigger failed: %s: %s", type(exc).__name__, exc)

    threading.Thread(target=_run_weekly, name="monitoring-weekly-trigger", daemon=True).start()


def get_session_evaluation(clinician_id: str, session_id: str) -> dict[str, Any]:
    row = db.one(
        """SELECT e.*, u.name AS patient_name, s.number AS session_number
           FROM monitoring_evaluations e
           JOIN users u ON u.id = e.patient_id
           JOIN therapy_sessions s ON s.id = e.session_id
           JOIN assignments a ON a.patient_id = e.patient_id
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
    return {
        "session_id": row["session_id"],
        "patient_name": row["patient_name"],
        "session_number": row["session_number"],
        "week_key": row["week_key"],
        "modality": row["modality"],
        "adherence_pct": row["adherence_pct"],
        "universal_avg": row["universal_avg"],
        "scores": db.jload(row["scores_json"], {}),
        "rationales": flat_rats,
        "details": details,
        "created_at": row["created_at"],
    }
