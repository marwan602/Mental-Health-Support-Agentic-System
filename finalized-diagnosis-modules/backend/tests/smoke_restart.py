"""Real-process restart check: start the server, do half a journey, kill it hard, start it again, and continue.
Run: ../.venv/bin/python tests/smoke_restart.py   (fixture mode; uses a temp data dir and port 8765)"""
import os
import signal
import subprocess
import sys
import tempfile
import time
import uuid

import httpx

PORT = 8765
DATA = tempfile.mkdtemp(prefix="hawen-restart-")
BASE = f"http://127.0.0.1:{PORT}/api"
H = {"X-Requested-With": "hawen"}
env = {**os.environ, "HAWEN_DATA": DATA, "HAWEN_MODE": "fixture"}


def start():
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT), "--log-level", "warning"], env=env,
                         cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    for _ in range(80):
        try:
            if httpx.get(f"{BASE}/health", timeout=1).status_code == 200:
                return p
        except Exception:
            time.sleep(0.25)
    raise SystemExit("server did not start")


def settle(c, path, ok):
    for _ in range(100):
        v = c.get(path).json()
        if ok(v):
            return v
        time.sleep(0.1)
    raise SystemExit(f"timed out on {path}: {v}")


results = []
def check(name, cond):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name)


server = start()
c = httpx.Client(base_url=BASE, headers=H)
c.post("/auth/signup", json={"name": "Barry Allen", "email": "restart@example.com", "password": "Strong-pass-1", "age": 30})
v = c.post("/assessments").json()
aid = v["assessment_id"]
for text in ["I feel low.", "Mornings are worst.", "I wake early."]:
    c.post(f"/assessments/{aid}/replies", json={"question_id": v["question"]["question_id"], "text": text, "idempotency_key": uuid.uuid4().hex})
    v = settle(c, f"/assessments/{aid}", lambda x: x["state"] == "awaiting_reply")
before = (v["accepted_replies"], v["question"]["text"], len(v["messages"]))

server.send_signal(signal.SIGKILL); server.wait()                       # hard kill mid-assessment
server = start()
c2 = httpx.Client(base_url=BASE, headers=H)
check("the patient stays signed in across a restart (cookie still valid)", c.get("/me").status_code == 200)
check("a client without the cookie is refused", c2.get("/me").status_code == 401)
c2.post("/auth/login", json={"email": "restart@example.com", "password": "Strong-pass-1"})
home = c2.get("/home").json()
check("home shows the assessment in progress", home["stage"] == "assessment_in_progress")
v2 = c2.get(f"/assessments/{aid}").json()
check("same question, answers and messages after restart", (v2["accepted_replies"], v2["question"]["text"], len(v2["messages"])) == before)
for text in ["I stopped football.", "It started with work.", "Nothing else."]:
    c2.post(f"/assessments/{aid}/replies", json={"question_id": v2["question"]["question_id"] if v2["question"] else "", "text": text, "idempotency_key": uuid.uuid4().hex})
    v2 = settle(c2, f"/assessments/{aid}", lambda x: x["state"] in ("awaiting_reply", "complete"))
check("assessment completes after restart", v2["state"] == "complete")
plan = settle(c2, "/plan", lambda p: p["status"] in ("ready", "failed"))
check("plan generated from the saved assessment", plan["status"] == "ready")

t = c2.post("/therapy/sessions").json()
sid = t["session_id"]
t = settle(c2, f"/therapy/sessions/{sid}", lambda s: s["state"] == "awaiting_reply")
for i in range(2):
    c2.post(f"/therapy/sessions/{sid}/replies", json={"text": f"message {i}", "turn_id": uuid.uuid4().hex})
    t = settle(c2, f"/therapy/sessions/{sid}", lambda s: s["state"] == "awaiting_reply")
n_before = len(t["messages"])
server.send_signal(signal.SIGKILL); server.wait()                       # hard kill mid-therapy
server = start()
c3 = httpx.Client(base_url=BASE, headers=H)
c3.post("/auth/login", json={"email": "restart@example.com", "password": "Strong-pass-1"})
t2 = c3.get(f"/therapy/sessions/{sid}").json()
check("therapy session and its messages survive a restart", t2["state"] == "awaiting_reply" and len(t2["messages"]) == n_before)
for i in range(2, 8):
    if t2["state"] == "complete":
        break
    c3.post(f"/therapy/sessions/{sid}/replies", json={"text": f"message {i}", "turn_id": uuid.uuid4().hex})
    t2 = settle(c3, f"/therapy/sessions/{sid}", lambda s: s["state"] in ("awaiting_reply", "complete"))
check("therapy session can be finished after the restart", t2["state"] == "complete" and t2["summary"]["homework"])
check("practice from the session is saved", len(c3.get("/home").json()["practices"]) >= 1)

server.send_signal(signal.SIGTERM); server.wait()
print(f"\n{sum(ok for _, ok in results)}/{len(results)} checks passed")
raise SystemExit(0 if all(ok for _, ok in results) else 1)
