"""Whole journey through the app's real HTTP API with every module LIVE (Gemini, Gemma, Nemotron).
Waits and keeps going when a provider is slow (the app retries by itself). Run: ../.venv/bin/python -u tests/live_journey.py
Prints a timing line per step and a final PASS/FAIL table; stops only after the whole journey is delivered or a step is truly broken."""
import os, signal, subprocess, sys, tempfile, time, uuid
import httpx

PORT = int(os.environ.get("LIVE_PORT", "8030"))
BASE = f"http://127.0.0.1:{PORT}/api"
H = {"X-Requested-With": "hawen"}
DATA = tempfile.mkdtemp(prefix="hawen-live-")
env = {**os.environ, "HAWEN_DATA": DATA, "HAWEN_MODE": "live"}
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

REPLIES = [
    "Honestly not great. I've felt low for about three weeks now, and mornings are the worst.",
    "It's hard to get started with anything. Even making breakfast feels like a lot some days.",
    "I wake up around 4am and can't get back to sleep. I'm tired all day.",
    "I stopped going to football on Sundays, I just can't be bothered. I used to love it.",
    "I think it started when work got busier, after a colleague left and I took on their projects.",
    "My appetite is a bit lower than usual but my weight hasn't really changed.",
    "I find it hard to concentrate. I missed a shift last week because I couldn't focus.",
    "I feel like I'm letting people down. I'm quite critical of myself lately.",
    "No, I've never had periods of unusually high energy. Nothing like that.",
    "I don't take any regular medication and I don't drink much. A coffee or two a day.",
    "My sister is supportive but I haven't really told her how bad it is.",
    "I'd like to feel like myself again and get back to work properly.",
    "I haven't tried therapy before. I'm open to it, I just don't know where to start.",
    "That's about everything I can think of.",
]
THERAPY = [
    "I'm okay I guess. Pretty tired, work has been a lot.",
    "Yes that sounds right. I keep putting things off and then feel guilty about it.",
    "Mostly I think I'm letting everyone down. My manager noticed I missed a shift.",
    "I could try writing the thought down. I think I'd forget though.",
    "Okay, I'll try a short thought record once this week.",
    "Thanks, that helped. I'll see how it goes.",
]
results = []


def step(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(("PASS  " if ok else "FAIL  ") + name + (f"   [{detail}]" if detail else ""), flush=True)


def start_server():
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT), "--log-level", "warning"], env=env, cwd=ROOT)
    for _ in range(160):
        try:
            if httpx.get(f"{BASE}/health", timeout=1).status_code == 200:
                return p
        except Exception:
            time.sleep(0.25)
    raise SystemExit("server did not start")


def poll(c, path, ok, timeout, every=2.0):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        last = c.get(path).json()
        if ok(last):
            return last
        time.sleep(every)
    raise SystemExit(f"timed out after {timeout}s on {path}; last: {str(last)[:300]}")


server = start_server()
try:
    health = httpx.get(f"{BASE}/health").json()
    step("server is in live mode with every key present", all(m == "live" for m in health["modes"].values()) and not any(health["missing_keys"].values()), str(health))
    c = httpx.Client(base_url=BASE, headers=H, timeout=60)
    c.post("/auth/signup", json={"name": "Barry Allen", "email": "barry.live@example.com", "password": "Strong-pass-1", "age": 30})

    # ---------------- module 1
    t0 = time.time()
    v = c.post("/assessments").json()
    aid = v["assessment_id"]
    step("assessment opens with the live interviewer's first question", v["state"] == "awaiting_reply" and len(v["messages"][0]["text"]) > 20, v["messages"][0]["text"][:80])
    reconnect_seen = False
    turns = 0
    for text in REPLIES:
        if v["state"] == "complete":
            break
        t1 = time.time()
        r = c.post(f"/assessments/{aid}/replies", json={"question_id": v["question"]["question_id"], "text": text, "idempotency_key": uuid.uuid4().hex})
        assert r.status_code == 202, r.text
        def settled(x):
            global reconnect_seen
            reconnect_seen |= bool(x.get("reconnecting"))
            return x["state"] != "processing"
        v = poll(c, f"/assessments/{aid}", settled, 900)
        turns += 1
        q = (v["question"] or {}).get("text", v.get("closing_text", ""))
        print(f"  turn {turns} ({time.time()-t1:.0f}s) state={v['state']} reconnecting_seen={reconnect_seen}\n     AI: {q[:170]}", flush=True)
        if v["state"] == "failed":
            raise SystemExit(f"assessment failed: {v.get('error')}")
    if v["state"] != "complete":                 # the live interviewer had not finished: the patient chooses to end the interview
        print("  (script answers used up; ending the interview as a patient would)", flush=True)
        c.post(f"/assessments/{aid}/end")
        v = poll(c, f"/assessments/{aid}", lambda x: x["state"] != "processing", 900)
    step(f"assessment completed after {turns} answers ({time.time()-t0:.0f}s)", v["state"] == "complete", f"end_reason={v.get('end_reason')}")
    res = v["result"]
    step("results: provisional category, not-a-diagnosis notice", res and res["provisional"] and "not a confirmed" in res["not_diagnosis_notice"], f"{res['title']} | plan_available={res['plan_available']}")
    print("   closing:", (v["closing_text"] or "")[:300], flush=True)
    if not res["plan_available"]:
        step("(branch) the clinical gate blocked the plan; the live label was not eligible", True, res["title"])
        raise SystemExit(0)

    # ---------------- module 2
    t0 = time.time()
    plan = poll(c, "/plan", lambda p: p["status"] in ("ready", "failed"), 900, every=3)
    step(f"plan generated live ({time.time()-t0:.0f}s)", plan["status"] == "ready", str(plan)[:200])
    body = plan["plan"]
    step("plan has a goal, objectives and a weekly timeline", body["goal"] and body["objectives"] and len(body["weeks"]) >= 4, f"{len(body['objectives'])} objectives, {len(body['weeks'])} weeks")
    import re
    step("patient plan shows no diagnosis codes, questionnaire names, citations or clinician notes", not re.search(r"F3\d|PHQ|GAD-|CORE-10|\[G\d|Rationale:|\*Note|MDD_", str(body)))

    # ---------------- module 3
    t0 = time.time()
    s = c.post("/therapy/sessions").json()
    sid = s["session_id"]
    s = poll(c, f"/therapy/sessions/{sid}", lambda x: x["state"] in ("awaiting_reply", "failed"), 900)
    step(f"therapy session started live ({time.time()-t0:.0f}s) with an agenda", s["state"] == "awaiting_reply" and s["agenda"] and s["agenda"]["objectives"], s["messages"][0]["text"][:90])
    phases = []
    for text in THERAPY:
        if s["state"] == "complete":
            break
        t1 = time.time()
        r = c.post(f"/therapy/sessions/{sid}/replies", json={"text": text, "turn_id": uuid.uuid4().hex})
        assert r.status_code == 202, r.text
        s = poll(c, f"/therapy/sessions/{sid}", lambda x: x["state"] in ("awaiting_reply", "complete", "failed"), 900, every=1.5)
        phases.append(s["phase"])
        print(f"  turn ({time.time()-t1:.0f}s) phase={s['phase']}\n     GUIDE: {s['messages'][-1]['text'][:170]}", flush=True)
        if s["state"] == "failed":
            raise SystemExit(f"therapy failed: {s.get('error')}")
    if s["state"] != "complete":
        c.post(f"/therapy/sessions/{sid}/end")
        s = poll(c, f"/therapy/sessions/{sid}", lambda x: x["state"] in ("complete", "failed"), 900)
    step("therapy session finished with a summary", s["state"] == "complete" and s["summary"], str(s["summary"])[:200])
    step("phases only move forward", phases == sorted(phases, key=["check_in", "agenda", "practice", "wrap_up"].index), str(phases))
    home = c.get("/home").json()
    step("homework from the real session appears as this week's practice", len(home["practices"]) >= 1, str([p["text"] for p in home["practices"]])[:200])
    step("the next session is number 2 and uses the saved plan", home["next_session"]["number"] == 2 and home["next_session"]["can_start"], str(home["next_session"]))

    # ---------------- clinician
    cl = httpx.Client(base_url=BASE, headers=H, timeout=60)
    cl.post("/auth/login", json={"email": "clinician@hawen.demo", "password": "Clinician-demo-1"})
    q = cl.get("/review/queue").json()
    step("clinician queue lists the assessment and the plan", {i["kind"] for i in q["items"]} >= {"assessment", "plan"})
    pid = q["items"][0]["patient_id"]
    case = cl.get(f"/review/patients/{pid}").json()
    a = cl.get(f"/review/assessments/{next(x['id'] for x in case['sections'] if x['key']=='assessment')}").json()
    grounded = all(e["quote"] in next(m["text"] for m in a["transcript"] if m["message_id"] == e["message_id"]) for e in a["evidence"])
    step(f"assessment review: {len(a['evidence'])} evidence quotes, each found in its cited message", a["evidence"] and grounded, f"label={a['label']} | alt={len(a['alternatives'])}")
    pl = cl.get(f"/review/patients/{pid}/plan").json()
    step("clinician sees the full plan text and can approve it", pl["raw_text"] and cl.post(f"/review/patients/{pid}/plan/decision", json={"decision": "approve", "rationale": "Consistent with the assessment."}).status_code == 200)
    sd = cl.get(f"/review/sessions/{sid}").json()
    step("session detail shows what the live therapy recorded", sd["turns"] >= 3 and (sd["updates"]["homework"] or sd["next_topics"]), str(sd["updates"])[:200])
finally:
    server.send_signal(signal.SIGTERM)
    server.wait()
    print(f"\n{sum(ok for _, ok in results)}/{len(results)} steps passed", flush=True)
    raise SystemExit(0 if results and all(ok for _, ok in results) else 1)
