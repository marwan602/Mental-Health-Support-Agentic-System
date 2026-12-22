"""Tests for Therapist Clinical Rubric Monitoring, its 3 bug fixes, FK deletion order, and Sunday-anchored Cairo rhythm."""
from datetime import datetime, timedelta, timezone

from conftest import H, STRONG, clinician, complete_assessment, new_patient, ready_plan, run_session

from app import care_service, config, db, monitoring_evaluator, monitoring_service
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
    assert any(item["session_id"] == sid for item in overview["sessions"])

    detail_response = clin.get(f"/api/clinician/model-monitoring/sessions/{sid}")
    assert detail_response.status_code == 200, detail_response.text
    detail = detail_response.json()
    assert detail["session_id"] == sid
    assert detail["modality"] in ("CBT", "BA", "CBT / BA", "IPT", "Mixed")
    # Every scale is present; inapplicable modality scales are None (rendered as N/A).
    for scale in monitoring_evaluator.ALL_SCALES:
        assert scale in detail["scores"]
    scored_scales = [sc for sc, val in detail["scores"].items() if val is not None]
    assert scored_scales
    for sc in scored_scales:
        scale_detail = detail["details"][sc]
        assert scale_detail["native_mean"] is not None
        assert scale_detail["native_range"]
        assert scale_detail["items"]


def test_bugfix_stale_error_banner_cleared_after_newer_success(client):
    _clear_monitoring_tables()
    clin = clinician(app)
    week_key = monitoring_service._sunday_week_key()

    # Older failed batch
    db.run(
        "INSERT INTO monitoring_batches(id, week_key, batch_job_name, state, session_count, error, created_at, completed_at) VALUES(?,?,?,?,?,?,?,?)",
        db.new_id(), week_key, "sync-old-fail", "JOB_STATE_FAILED", 1, "Old transient failure",
        "2026-01-01T10:00:00+00:00", "2026-01-01T10:01:00+00:00",
    )
    # When the latest batch IS failed, batch_error must surface.
    data_with_failure = clin.get("/api/clinician/model-monitoring").json()
    assert data_with_failure["batch_error"] == "Old transient failure"

    # Newer succeeded batch should clear the stale error banner.
    db.run(
        "INSERT INTO monitoring_batches(id, week_key, batch_job_name, state, session_count, error, created_at, completed_at) VALUES(?,?,?,?,?,?,?,?)",
        db.new_id(), week_key, "sync-new-ok", "JOB_STATE_SUCCEEDED", 1, None,
        "2026-01-02T10:00:00+00:00", "2026-01-02T10:01:00+00:00",
    )
    data_after_success = clin.get("/api/clinician/model-monitoring").json()
    assert data_after_success["batch_error"] is None


def test_bugfix_non_blocking_weekly_auto_trigger_retries_after_failed_week(client, monkeypatch):
    _clear_monitoring_tables()
    week_key = monitoring_service._sunday_week_key()
    db.run(
        "INSERT INTO monitoring_batches(id, week_key, batch_job_name, state, session_count, error, created_at, completed_at) VALUES(?,?,?,?,?,?,?,?)",
        db.new_id(), week_key, "sync-failed-week", "JOB_STATE_FAILED", 1, "Rate limit", db.now(), db.now(),
    )

    spawned = []

    class DummyThread:
        def __init__(self, target=None, name=None, daemon=None):
            self.target = target
            self.name = name
            self.daemon = daemon

        def start(self):
            spawned.append(self)

    monkeypatch.setattr(config, "THERAPY_MODE", "live")
    monkeypatch.setattr(monitoring_service.threading, "Thread", DummyThread)

    monitoring_service.maybe_auto_trigger_weekly_batch()
    assert len(spawned) == 1
    assert spawned[0].daemon is True

    # Once a non-failed batch exists for this week, auto-trigger must not spawn again.
    db.run(
        "INSERT INTO monitoring_batches(id, week_key, batch_job_name, state, session_count, error, created_at, completed_at) VALUES(?,?,?,?,?,?,?,?)",
        db.new_id(), week_key, "sync-ok-week", "JOB_STATE_SUCCEEDED", 1, None, db.now(), db.now(),
    )
    spawned.clear()
    monitoring_service.maybe_auto_trigger_weekly_batch()
    assert spawned == []


def test_bugfix_per_rubric_error_resilience(client, monkeypatch):
    _clear_monitoring_tables()
    patient = new_patient(app, "Partial Failure Patient")
    complete_assessment(patient)
    ready_plan(patient)
    session = run_session(patient)
    sid = session["session_id"]
    clin_id = db.one("SELECT clinician_id FROM assignments WHERE patient_id=?", patient.user["id"])["clinician_id"]

    monkeypatch.setattr(config, "THERAPY_MODE", "live")
    monkeypatch.setattr(monitoring_evaluator, "resolve_api_key", lambda: "test-key")
    monkeypatch.setattr(monitoring_evaluator, "use_gemini_batch_api", lambda: False)
    monkeypatch.setattr(monitoring_service.time, "sleep", lambda _seconds: None)

    def fake_rubric_sync(scale, _prompt, _api_key):
        if scale == "WAI":
            raise RuntimeError("Transient 500 on WAI")
        spec = monitoring_evaluator.RUBRIC_SPECS[scale]
        return {
            "normalized_score": 4.0,
            "native_mean": 4.0,
            "native_range": f"{spec['min']}–{spec['max']}",
            "valid_item_count": 1,
            "total_item_count": 1,
            "summary_rationale": f"Scored {scale} cleanly.",
            "items": [{"item": "q1", "score": 4, "excluded": False, "flag": None, "evidence": "quote", "rationale": "good"}],
        }

    monkeypatch.setattr(monitoring_evaluator, "run_verbatim_rubric_sync", fake_rubric_sync)

    result = monitoring_service.run_batch_now(clin_id)
    assert result["ok"] is True
    assert result["state"] == "JOB_STATE_SUCCEEDED"
    assert result["evaluated"] >= 1
    assert result["partial_errors"] == result["evaluated"]

    evaluation = monitoring_service.get_session_evaluation(clin_id, sid)
    assert evaluation["scores"]["WAI"] is None
    assert "Transient 500 on WAI" in (evaluation["details"]["WAI"]["error"] or "")
    assert evaluation["scores"]["TES"] == 4.0
    assert evaluation["scores"]["HTAIS"] == 4.0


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


def test_weekly_rhythm_starts_on_sunday_cairo(client):
    patient = new_patient(app, "Cairo Rhythm Patient")
    pid = patient.user["id"]

    local_now = datetime.now(care_service.CAIRO_TZ)
    days_since_sunday = (local_now.weekday() + 1) % 7
    sunday_local = (local_now - timedelta(days=days_since_sunday)).replace(hour=2, minute=0, second=0, microsecond=0)
    saturday_prev_local = sunday_local - timedelta(hours=4)

    # Moment on Sunday 02:00 Cairo must land at index 0.
    db.run(
        "INSERT INTO activity_logs(id, patient_id, activity_id, created_at) VALUES(?,?,?,?)",
        db.new_id(), pid, "sunday-check", sunday_local.astimezone(timezone.utc).isoformat(),
    )
    # Moment before Sunday 00:00 Cairo must be excluded from this week.
    db.run(
        "INSERT INTO activity_logs(id, patient_id, activity_id, created_at) VALUES(?,?,?,?)",
        db.new_id(), pid, "prev-saturday-check", saturday_prev_local.astimezone(timezone.utc).isoformat(),
    )

    rhythm = care_service.weekly_rhythm(pid)
    assert len(rhythm["days"]) == 7
    assert rhythm["days"][0] == 1
    assert rhythm["total"] == 1
