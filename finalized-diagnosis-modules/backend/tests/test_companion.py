"""Tests for the Sanctuary sleepy-fox companion table, endpoints, real milestone keepsakes, and account deletion."""
from conftest import H, clinician, complete_assessment, new_patient, ready_plan, run_session
from app.main import app


def test_companion_defaults_and_persists_name_and_interactions(client):
    c = new_patient(app, email="comp1@example.com")
    r = c.get("/api/companion")
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == "Pip"
    assert body["interactions_count"] == 0
    assert body["unlocked_count"] == 0
    assert {k["id"] for k in body["keepsakes"]} == {"fern", "lantern", "books", "fireflies", "sunbeam"}

    # Rename + pet interaction
    r2 = c.patch("/api/companion", json={"name": "Mochi", "action": "pet"}, headers=H)
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["name"] == "Mochi"
    assert b2["last_action"] == "pet"
    assert b2["interactions_count"] == 1
    assert b2["last_interaction"] is not None

    # Persists across subsequent GETs
    r3 = c.get("/api/companion")
    assert r3.status_code == 200
    assert r3.json()["name"] == "Mochi"
    assert r3.json()["interactions_count"] == 1


def test_companion_validation_and_rbac(client):
    c = new_patient(app, email="comp2@example.com")
    assert c.patch("/api/companion", json={"name": "   "}, headers=H).status_code == 422
    assert c.patch("/api/companion", json={"action": "unknown_cmd"}, headers=H).status_code == 422
    assert c.patch("/api/companion", json={"ambiance": "disco"}, headers=H).status_code == 422
    # Cannot toggle an unearned keepsake
    assert c.patch("/api/companion", json={"toggle_keepsake": "fern"}, headers=H).status_code == 422

    # Ambiance persists cleanly
    r = c.patch("/api/companion", json={"ambiance": "rain"}, headers=H)
    assert r.status_code == 200 and r.json()["ambiance"] == "rain"
    assert c.get("/api/companion").json()["ambiance"] == "rain"

    # Clinician cannot access patient companion endpoint
    cl = clinician(app)
    assert cl.get("/api/companion").status_code == 403
    assert cl.patch("/api/companion", json={"action": "pet"}, headers=H).status_code == 403


def test_companion_keepsakes_unlock_from_real_haven_records(client):
    c = new_patient(app, email="comp3@example.com")

    # 1. Journal entry unlocks windowsill fern (visible by default, toggleable off/on)
    assert c.post("/api/journal", json={"title": "Quiet evening", "body": "Took a slow walk."}, headers=H).status_code == 201
    kmap = {k["id"]: k for k in c.get("/api/companion").json()["keepsakes"]}
    assert kmap["fern"]["unlocked"] is True and kmap["fern"]["visible"] is True
    assert kmap["lantern"]["unlocked"] is False

    # Toggle fern off, then back on
    r_off = c.patch("/api/companion", json={"toggle_keepsake": "fern"}, headers=H)
    assert r_off.status_code == 200
    assert {k["id"]: k["visible"] for k in r_off.json()["keepsakes"]}["fern"] is False
    r_on = c.patch("/api/companion", json={"toggle_keepsake": "fern"}, headers=H)
    assert r_on.status_code == 200
    assert {k["id"]: k["visible"] for k in r_on.json()["keepsakes"]}["fern"] is True

    # 2. Guided activity unlocks warm paper lantern
    assert c.post("/api/activities/mindful-breathing/complete", headers=H).status_code == 200
    ks = {k["id"]: k["unlocked"] for k in c.get("/api/companion").json()["keepsakes"]}
    assert ks["lantern"] is True

    # 3. CORE-10 check-in unlocks evening fireflies
    assert c.post("/api/checkins", json={"answers": [1, 2, 2, 1, 0, 0, 1, 1, 1, 0]}, headers=H).status_code == 200
    ks = {k["id"]: k["unlocked"] for k in c.get("/api/companion").json()["keepsakes"]}
    assert ks["fireflies"] is True

    # 4. Assessment completion unlocks golden sunbeam, therapy session unlocks books & teapot
    complete_assessment(c)
    assert ready_plan(c)["status"] == "ready"
    ks = {k["id"]: k["unlocked"] for k in c.get("/api/companion").json()["keepsakes"]}
    assert ks["sunbeam"] is True and ks["books"] is False

    run_session(c)
    ks = {k["id"]: k["unlocked"] for k in c.get("/api/companion").json()["keepsakes"]}
    assert ks["books"] is True
    assert c.get("/api/companion").json()["unlocked_count"] == 5


def test_companion_export_and_account_delete(client):
    from conftest import STRONG
    c = new_patient(app, email="comp4@example.com")
    c.patch("/api/companion", json={"name": "Clover", "action": "tea"}, headers=H)
    exp = c.post("/api/me/export", headers=H)
    assert exp.status_code == 200
    assert exp.json()["companion"]["name"] == "Clover"

    d = c.post("/api/me/delete", json={"password": STRONG}, headers=H)
    assert d.status_code == 200 and d.json()["deleted"] is True
