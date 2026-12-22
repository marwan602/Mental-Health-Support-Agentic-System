"""Tests for Therapist Clinical Rubric Monitoring: embedded 9 rubrics, 2-call grouped evaluation,
WAI reverse-scoring, non-blocking manual lock, weekly scheduled cron endpoint, Avg Session Length,
and 4-week intervention trend."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from conftest import H, STRONG, clinician, complete_assessment, new_patient, ready_plan, run_session

from app import care_service, config, db, monitoring_evaluator, monitoring_prompts, monitoring_service
from app.main import app


def _clear_monitoring_tables() -> None:
    db.run("DELETE FROM monitoring_evaluations")
    db.run("DELETE FROM monitoring_batches")


def test_rubric_monitoring_empty_and_auth_enforcement(client):
    _clear_monitoring_tables()
    patient = new_patient(app, "Rubric Auth Patient")
    clin = clinician(app)

    assert patient.get("/api/clinician/model-monitoring").status_code == 403
    assert patient.post("/api/clinician/model-monitoring/run-batch", headers=H).status_code == 403

    response = clin.get("/api/clinician/model-monitoring")
    assert response.status_code == 200
    body = response.json()
    assert body["has_scores"] is False
    assert body["batch_error"] is None
    assert body["sessions"] == []
    assert body["avg_session_turns"] is None
    assert len(body["weekly_trend"]) == 4
    assert [w["week_label"] for w in body["weekly_trend"]] == ["W1", "W2", "W3", "W4"]
    assert all(w["avg_score"] is None and w["session_count"] == 0 for w in body["weekly_trend"])
    assert set(body["universal_profile"].keys()) == set(monitoring_evaluator.UNIVERSAL_SCALES)


def test_rubric_monitoring_fixture_batch_and_session_drawer(client):
    _clear_monitoring_tables()
    patient = new_patient(app, "Rubric Eval Patient")
    complete_assessment(patient)
    ready_plan(patient)
    session = run_session(patient)
    sid = session["session_id"]
    clin = clinician(app)

    run_response = clin.post("/api/clinician/model-monitoring/run-batch", headers=H)
    assert run_response.status_code == 200, run_response.text
    run_body = run_response.json()
    assert run_body["state"] == "JOB_STATE_SUCCEEDED"
    assert run_body["evaluated"] >= 1

    overview = clin.get("/api/clinician/model-monitoring").json()
    assert overview["has_scores"] is True
    assert overview["batch_error"] is None
    assert overview["overall_score"] is not None
    assert overview["avg_session_turns"] is not None
    assert overview["avg_session_turns"] >= 1
    assert len(overview["weekly_trend"]) == 4
    matching = [item for item in overview["sessions"] if item["session_id"] == sid]
    assert matching and matching[0]["turn_count"] >= 1

    detail_response = clin.get(f"/api/clinician/model-monitoring/sessions/{sid}")
    assert detail_response.status_code == 200, detail_response.text
    detail = detail_response.json()
    assert detail["session_id"] == sid
    assert detail["turn_count"] >= 1
    assert detail["modality"] in ("CBT", "BA", "CBT / BA", "IPT", "Mixed")
    for scale in monitoring_evaluator.ALL_SCALES:
        assert scale in detail["scores"]
    scored_scales = [sc for sc, val in detail["scores"].items() if val is not None]
    assert scored_scales
    for sc in scored_scales:
        scale_detail = detail["details"][sc]
        assert scale_detail["native_mean"] is not None
        assert scale_detail["native_range"]
        assert scale_detail["items"]


def test_zero_runtime_txt_reads_embedded_prompts():
    rubrics = monitoring_evaluator.load_rubrics(Path("/nonexistent/does/not/exist"))
    assert set(rubrics.keys()) == set(monitoring_evaluator.ALL_SCALES)
    assert len(rubrics) == 9
    assert monitoring_prompts.RUBRIC_SPECS["WAI"]["reverse_items"] == {
        1, 3, 7, 9, 10, 11, 12, 15, 20, 27, 29, 31, 33, 34
    }


def test_wai_36_item_parsing_and_reverse_scoring():
    reverse_set = monitoring_prompts.RUBRIC_SPECS["WAI"]["reverse_items"]
    assert len(reverse_set) == 14

    items = []
    for n in range(1, 37):
        # Mix integer, numeric string, and "Item N" formats to verify defensive parsing
        label = n if n % 3 == 0 else (str(n) if n % 3 == 1 else f"Item {n}")
        if n == 1:
            raw = 1  # (R) -> 8 - 1 = 7
        elif n == 3:
            raw = 2  # (R) -> 8 - 2 = 6
        elif n == 7:
            raw = 4  # (R) -> 8 - 4 = 4
        elif n in reverse_set:
            raw = 1  # (R) -> 7
        else:
            raw = 7  # forward -> 7
        items.append({"item": label, "score": raw, "evidence": "quote", "rationale": "ok"})

    scored = monitoring_evaluator.score_verbatim_rubric_output("WAI", {"items": items})
    assert scored["valid_item_count"] == 36
    assert scored["total_item_count"] == 36
    by_idx = {i + 1: rec for i, rec in enumerate(scored["items"])}
    assert by_idx[1]["score"] == 7 and by_idx[1]["raw_score"] == 1 and by_idx[1]["reversed"] is True
    assert by_idx[3]["score"] == 6 and by_idx[3]["raw_score"] == 2 and by_idx[3]["reversed"] is True
    assert by_idx[7]["score"] == 4 and by_idx[7]["raw_score"] == 4 and by_idx[7]["reversed"] is True
    assert by_idx[2]["score"] == 7 and "reversed" not in by_idx[2]
    # 34 items at 7 + item 3 at 6 + item 7 at 4 => mean = (34*7 + 6 + 4)/36 = 248/36 = 6.89
    assert scored["native_mean"] == round(248 / 36, 2)
    assert scored["normalized_score"] > 4.9


def test_two_call_grouped_unpacking_and_single_scale_fallback(monkeypatch):
    calls: list[str] = []

    def fake_generate_json(prompt, _api_key, model_id=None, max_attempts=2):
        calls.append(prompt)
        # First call is grouped Universal: intentionally omit WAI to trigger single-scale fallback!
        if "GROUPED EVALUATION OUTPUT INSTRUCTIONS" in prompt and '"WAI"' in prompt:
            return {
                "TES": {"items": [{"item": 1, "score": 6, "rationale": "warm"}]},
                "HTAIS": {"items": [{"item": 1, "score": 4, "rationale": "clear"}]},
                "PCEPS": {"items": [{"item": 1, "score": 5, "rationale": "attuned"}]},
                "RRO": {"items": [{"item": 2, "score": 1, "rationale": "likes client"}]},  # (R) 6-1=5
            }
        # Single-scale fallback for WAI only
        if "Working Alliance" in prompt or "sense of discomfort" in prompt:
            return {"items": [{"item": 1, "score": 1, "rationale": "comfortable"}]}  # (R) 8-1=7
        # Grouped Modality call
        if '"CTRS"' in prompt and '"IPT-AQS"' in prompt:
            return {
                "CTRS": {"items": [{"item": 1, "score": 5, "rationale": "solid"}]},
                "CSPRS-CBT": {"items": [{"item": 1, "score": 6, "rationale": "solid"}]},
                "IPT-AQS": {"items": [{"item": 1, "score": 4, "rationale": "good"}], "techniques": [{"technique": 1, "used": True, "score": 5}]},
                "CSPRS-IPT": {"items": [{"item": 1, "score": 5, "rationale": "good"}]},
            }
        if '"CTRS"' in prompt:
            return {
                "CTRS": {"items": [{"item": 1, "score": 5, "rationale": "solid"}]},
                "CSPRS-CBT": {"items": [{"item": 1, "score": 6, "rationale": "solid"}]},
            }
        return {
            "IPT-AQS": {"items": [{"item": 1, "score": 4, "rationale": "good"}], "techniques": [{"technique": 1, "used": True, "score": 5}]},
            "CSPRS-IPT": {"items": [{"item": 1, "score": 5, "rationale": "good"}]},
        }

    monkeypatch.setattr(monitoring_evaluator, "_generate_json_sync", fake_generate_json)
    monkeypatch.setattr(monitoring_evaluator.time, "sleep", lambda _s: None)

    # 1) Universal grouped call omits WAI -> fallback retries ONLY WAI (2 total LLM calls)
    univ = monitoring_evaluator.run_grouped_rubrics_sync(
        monitoring_evaluator.UNIVERSAL_SCALES, "CLIENT: hi\nTHERAPIST: hello", "intake", "fake-key"
    )
    assert len(calls) == 2
    assert univ["WAI"]["normalized_score"] == 5.0
    assert univ["RRO"]["normalized_score"] == 5.0
    assert univ["TES"]["normalized_score"] is not None

    # 2) Modality calls for CBT, IPT, Mixed
    for mod, expected_present, expected_absent in [
        ("CBT", ("CTRS", "CSPRS-CBT"), ("IPT-AQS", "CSPRS-IPT")),
        ("IPT", ("IPT-AQS", "CSPRS-IPT"), ("CTRS", "CSPRS-CBT")),
        ("Mixed", ("CTRS", "CSPRS-CBT", "IPT-AQS", "CSPRS-IPT"), ()),
    ]:
        mod_scales = monitoring_evaluator.modality_scales_for_modality(mod)
        mod_res = monitoring_evaluator.run_grouped_rubrics_sync(mod_scales, "CLIENT: hi\nTHERAPIST: hello", "intake", "fake-key")
        for sc in expected_present:
            assert sc in mod_res and mod_res[sc]["normalized_score"] is not None
        for sc in expected_absent:
            assert sc not in mod_res


def test_bugfix_stale_error_banner_cleared_after_newer_success(client):
    _clear_monitoring_tables()
    clin = clinician(app)
    week_key = monitoring_service._sunday_week_key()

    db.run(
        "INSERT INTO monitoring_batches(id, week_key, batch_job_name, state, trigger_type, session_count, error, created_at, completed_at) VALUES(?,?,?,?,?,?,?,?,?)",
        db.new_id(), week_key, "sync-old-fail", "JOB_STATE_FAILED", "manual", 1, "Old transient failure",
        "2026-01-01T10:00:00+00:00", "2026-01-01T10:01:00+00:00",
    )
    data_with_failure = clin.get("/api/clinician/model-monitoring").json()
    assert data_with_failure["batch_error"] == "Old transient failure"

    db.run(
        "INSERT INTO monitoring_batches(id, week_key, batch_job_name, state, trigger_type, session_count, error, created_at, completed_at) VALUES(?,?,?,?,?,?,?,?,?)",
        db.new_id(), week_key, "sync-new-ok", "JOB_STATE_SUCCEEDED", "manual", 1, None,
        "2026-01-02T10:00:00+00:00", "2026-01-02T10:01:00+00:00",
    )
    data_after_success = clin.get("/api/clinician/model-monitoring").json()
    assert data_after_success["batch_error"] is None


def test_manual_non_blocking_lock_and_does_not_block_scheduled(client, monkeypatch):
    _clear_monitoring_tables()
    patient = new_patient(app, "Async Lock Patient")
    complete_assessment(patient)
    ready_plan(patient)
    session = run_session(patient)
    sid = session["session_id"]
    clin_id = db.one("SELECT clinician_id FROM assignments WHERE patient_id=?", patient.user["id"])["clinician_id"]

    # Backdate completed_at to last week so scheduled batch considers it eligible
    last_week_ts = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    db.run("UPDATE therapy_sessions SET completed_at=? WHERE id=?", last_week_ts, sid)

    spawned = []

    class DummyThread:
        def __init__(self, target=None, args=(), name=None, daemon=None):
            self.target = target
            self.args = args
            self.name = name
            self.daemon = daemon

        def start(self):
            spawned.append(self)

    monkeypatch.setattr(config, "THERAPY_MODE", "live")
    monkeypatch.setattr(monitoring_evaluator, "resolve_api_key", lambda: "test-key")
    monkeypatch.setattr(monitoring_evaluator, "use_gemini_batch_api", lambda: False)
    monkeypatch.setattr(monitoring_service.threading, "Thread", DummyThread)

    first = monitoring_service.run_batch_now(clin_id)
    assert first["ok"] is True
    assert first["state"] == "JOB_STATE_RUNNING"
    assert len(spawned) == 1
    assert spawned[0].daemon is True

    # Second concurrent click MUST NOT launch another thread
    second = monitoring_service.run_batch_now(clin_id)
    assert second["ok"] is True
    assert second["state"] == "JOB_STATE_RUNNING"
    assert "already running" in second["message"].lower()
    assert len(spawned) == 1

    # Complete the manual batch; scheduled weekly batch must STILL be allowed to run!
    db.run("UPDATE monitoring_batches SET state='JOB_STATE_SUCCEEDED', completed_at=? WHERE id=?", db.now(), first["batch_id"])
    sched = monitoring_service.run_weekly_scheduled_batch()
    assert sched["ok"] is True
    assert sched["state"] == "JOB_STATE_RUNNING"
    assert len(spawned) == 2


def test_internal_weekly_cron_endpoint_auth_and_execution(client, monkeypatch):
    _clear_monitoring_tables()
    monkeypatch.delenv("CRON_SECRET", raising=False)
    assert client.post("/api/internal/monitoring/weekly").status_code == 403

    monkeypatch.setenv("CRON_SECRET", "super-secret-cron")
    assert client.post("/api/internal/monitoring/weekly").status_code == 403
    assert client.post("/api/internal/monitoring/weekly", headers={"X-Cron-Secret": "wrong"}).status_code == 403

    called = []
    monkeypatch.setattr(monitoring_service, "run_weekly_scheduled_batch", lambda: called.append(True) or {"ok": True, "state": "JOB_STATE_RUNNING"})
    ok_resp = client.post("/api/internal/monitoring/weekly", headers={"X-Cron-Secret": "super-secret-cron"})
    assert ok_resp.status_code == 200
    assert ok_resp.json()["ok"] is True
    assert len(called) == 1


def test_weekly_trend_always_four_weeks_and_averages_intervention_scales(client):
    _clear_monitoring_tables()
    clin = clinician(app)
    clin_id = db.one("SELECT id FROM users WHERE role='clinician' ORDER BY created_at LIMIT 1")["id"]

    # Create 3 completed sessions so we can insert evaluations across specific weeks
    p1 = new_patient(app, "Trend CBT Patient")
    complete_assessment(p1)
    ready_plan(p1)
    s1 = run_session(p1)["session_id"]

    p2 = new_patient(app, "Trend Mixed CBT Patient")
    complete_assessment(p2)
    ready_plan(p2)
    s2 = run_session(p2)["session_id"]

    p3 = new_patient(app, "Trend Mixed IPT Patient")
    complete_assessment(p3)
    ready_plan(p3)
    s3 = run_session(p3)["session_id"]

    four_weeks = monitoring_service._four_week_keys()
    assert len(four_weeks) == 4
    w1, w2, w3, w4 = four_weeks

    bid = db.new_id()
    db.run(
        "INSERT INTO monitoring_batches(id, week_key, batch_job_name, state, trigger_type, session_count, created_at, completed_at) VALUES(?,?,?,?,?,?,?,?)",
        bid, w4, "fixture-trend", "JOB_STATE_SUCCEEDED", "manual", 3, db.now(), db.now(),
    )

    # W1: CBT-only week -> CTRS=3.0, CSPRS-CBT=4.0 => avg 3.5
    scores_w1 = {sc: None for sc in monitoring_evaluator.ALL_SCALES}
    scores_w1.update({"WAI": 4.5, "CTRS": 3.0, "CSPRS-CBT": 4.0})
    db.run(
        """INSERT INTO monitoring_evaluations
           (id, batch_id, session_id, patient_id, week_key, modality, adherence_pct, universal_avg, scores_json, rationales_json, created_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        db.new_id(), bid, s1, p1.user["id"], w1, "CBT", 90.0, 4.5, json.dumps(scores_w1), "{}", db.now(),
    )

    # W2 & W3: empty weeks -> avg_score MUST be None (never 0)

    # W4: Both CBT (CTRS=4.0, CSPRS-CBT=4.4) and IPT (IPT-AQS=3.6, CSPRS-IPT=4.0) => avg (4.0+4.4+3.6+4.0)/4 = 4.0
    scores_w4_cbt = {sc: None for sc in monitoring_evaluator.ALL_SCALES}
    scores_w4_cbt.update({"WAI": 4.2, "CTRS": 4.0, "CSPRS-CBT": 4.4})
    db.run(
        """INSERT INTO monitoring_evaluations
           (id, batch_id, session_id, patient_id, week_key, modality, adherence_pct, universal_avg, scores_json, rationales_json, created_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        db.new_id(), bid, s2, p2.user["id"], w4, "CBT", 92.0, 4.2, json.dumps(scores_w4_cbt), "{}", db.now(),
    )
    scores_w4_ipt = {sc: None for sc in monitoring_evaluator.ALL_SCALES}
    scores_w4_ipt.update({"WAI": 4.1, "IPT-AQS": 3.6, "CSPRS-IPT": 4.0})
    db.run(
        """INSERT INTO monitoring_evaluations
           (id, batch_id, session_id, patient_id, week_key, modality, adherence_pct, universal_avg, scores_json, rationales_json, created_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        db.new_id(), bid, s3, p3.user["id"], w4, "IPT", 88.0, 4.1, json.dumps(scores_w4_ipt), "{}", db.now(),
    )

    data = monitoring_service.get_monitoring(clin_id, "all")
    trend = data["weekly_trend"]
    assert len(trend) == 4
    assert [t["week_key"] for t in trend] == [w1, w2, w3, w4]
    assert [t["week_label"] for t in trend] == ["W1", "W2", "W3", "W4"]

    assert trend[0]["avg_score"] == 3.5
    assert trend[0]["included_scales"] == ["CTRS", "CSPRS-CBT"]
    assert trend[0]["session_count"] == 1

    assert trend[1]["avg_score"] is None and trend[1]["session_count"] == 0
    assert trend[2]["avg_score"] is None and trend[2]["session_count"] == 0

    assert trend[3]["avg_score"] == 4.0
    assert trend[3]["included_scales"] == ["CTRS", "CSPRS-CBT", "IPT-AQS", "CSPRS-IPT"]
    assert trend[3]["session_count"] == 2


def test_delete_patient_with_monitoring_evaluation_succeeds(client):
    _clear_monitoring_tables()
    patient = new_patient(app, "Delete With Eval Patient")
    complete_assessment(patient)
    ready_plan(patient)
    run_session(patient)
    clin = clinician(app)

    run_response = clin.post("/api/clinician/model-monitoring/run-batch", headers=H)
    assert run_response.status_code == 200
    assert db.one("SELECT COUNT(*) AS n FROM monitoring_evaluations WHERE patient_id=?", patient.user["id"])["n"] >= 1

    delete_response = patient.post("/api/me/delete", json={"password": STRONG}, headers=H)
    assert delete_response.status_code == 200, delete_response.text
    assert db.one("SELECT COUNT(*) AS n FROM monitoring_evaluations WHERE patient_id=?", patient.user["id"])["n"] == 0
