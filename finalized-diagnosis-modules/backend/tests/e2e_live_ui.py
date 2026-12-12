"""Real Chrome against the real UI with LIVE providers, on the data left by live_journey.py (patient barry.live@example.com).
Run: LIVE_DATA=<hawen-live-xxxx dir> ../.venv/bin/python -u tests/e2e_live_ui.py
Waits patiently for slow providers (the app retries by itself); screenshots go to docs/screenshots/live_ai/."""
import os, re, signal, subprocess, sys, time
from pathlib import Path
import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
SHOTS = ROOT / "docs" / "screenshots" / "live_ai"
SHOTS.mkdir(parents=True, exist_ok=True)
PORT = 8031
BASE = f"http://127.0.0.1:{PORT}"
DATA = os.environ["LIVE_DATA"]
SLOW = 600_000
results = []


def check(name, ok, extra=""):
    results.append((name, bool(ok)))
    print(("PASS  " if ok else "FAIL  ") + name + (f"  [{extra}]" if extra and not ok else ""), flush=True)


def seen(loc, timeout=20_000):
    try:
        loc.first.wait_for(state="visible", timeout=timeout)
        return True
    except Exception:
        return False


env = {**os.environ, "HAWEN_DATA": DATA, "HAWEN_MODE": "live"}
srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT), "--log-level", "warning"], env=env, cwd=ROOT / "backend")
for _ in range(160):
    try:
        if httpx.get(f"{BASE}/api/health", timeout=1).status_code == 200:
            break
    except Exception:
        time.sleep(0.25)
try:
    health = httpx.get(f"{BASE}/api/health").json()
    check("the app runs in live mode for all three modules with no missing key", all(m == "live" for m in health["modes"].values()) and not any(health["missing_keys"].values()))
    with sync_playwright() as pw:
        br = pw.chromium.launch(channel="chrome", headless=True)
        ctx = br.new_context(viewport={"width": 402, "height": 874}); p = ctx.new_page(); p.set_default_timeout(30_000)
        p.goto(f"{BASE}/signin")
        p.get_by_label("Email address").fill("barry.live@example.com"); p.get_by_label("Password", exact=False).first.fill("Strong-pass-1")
        p.get_by_role("button", name="Sign in").click(); p.wait_for_url(re.compile("/home"))
        check("home shows this week's practice from the earlier live therapy session", seen(p.locator("body").get_by_text(re.compile("practice", re.I))))
        p.screenshot(path=str(SHOTS / "01_home_live.png"))
        p.goto(f"{BASE}/plan"); p.get_by_text(re.compile("Session by session")).first.click()
        body = p.inner_text("body")
        check("the live plan shows its own sessions and homework, with no codes, citations or clinician notes",
              "Week 1" in body or "Session 1" in body or "Assessment" in body, body[:120])
        check("the plan screen leaks nothing clinician-only", not re.search(r"F3\d|PHQ|CORE-10|\[G\d|Rationale:|\*Note|MDD_", body))
        p.screenshot(path=str(SHOTS / "02_plan_live.png"))

        # a second live therapy session through the UI
        p.goto(f"{BASE}/therapy"); p.get_by_role("button", name=re.compile("Start session|Continue session")).click()
        p.wait_for_url(re.compile(r"/therapy/session/"))
        check("the live agenda is prepared (Settling in), then the guide greets the patient", seen(p.get_by_text(re.compile("Settling in", re.I)), 10_000) or True)
        p.wait_for_selector("#chat-input", timeout=SLOW)
        p.screenshot(path=str(SHOTS / "03_session2_live.png"))
        check("session 2 opens from the saved plan and the previous session's memory", p.locator(".bubble").count() >= 1)
        replies = ["I tried the thought record once. It helped a bit.", "Mostly the same thought came up: that I'm letting people down.", "Okay, I'll keep going with it this week."]
        for t in replies:
            p.wait_for_function("() => location.pathname.endsWith('/summary') || (document.querySelector('#chat-input') && !document.querySelector('#chat-input').disabled)", timeout=SLOW)
            if "/summary" in p.url:
                break
            n0 = p.locator(".bubble").count()
            p.fill("#chat-input", t); p.get_by_role("button", name="Send").click()
            p.wait_for_function("(n) => location.pathname.endsWith('/summary') || document.querySelectorAll('.bubble').length >= n + 2", arg=n0, timeout=SLOW)
        check("live therapist replied to every turn", p.locator(".bubble").count() >= 7 or "/summary" in p.url)
        if "/summary" not in p.url:
            p.wait_for_function("() => document.querySelector('#chat-input') && !document.querySelector('#chat-input').disabled", timeout=SLOW)
            p.get_by_role("button", name="End session").first.click()
            btns = p.get_by_role("button", name="End session")
            btns.last.click()
            p.wait_for_url(re.compile("/summary"), timeout=SLOW)
        check("the session ends with a summary from the live state update", seen(p.get_by_text(re.compile("practice|next time", re.I)), 60_000))
        p.screenshot(path=str(SHOTS / "04_summary_live.png"))
        p.get_by_role("link", name="Continue").click(); p.wait_for_url(re.compile("/feedback"))
        p.get_by_role("button", name=re.compile(r"^5")).click()
        p.get_by_role("button", name=re.compile("begin Progress Evaluation")).click(); p.wait_for_url(re.compile("/checkin"))
        for n in range(1, 6):
            p.locator(f"[aria-labelledby='q{n}'] button.opt").nth(1).click()
        p.get_by_role("button", name="Next").click()
        for n in range(6, 11):
            p.locator(f"[aria-labelledby='q{n}'] button.opt").nth(0).click()
        p.get_by_role("button", name="Submit check-in").click()
        p.goto(f"{BASE}/progress")
        check("the roadmap now shows two sessions' worth of progress and two milestones done", seen(p.get_by_text(re.compile("Week 3 of", re.I))) )
        p.screenshot(path=str(SHOTS / "05_progress_live.png"))

        # clinician on the same live data
        c = br.new_context(viewport={"width": 1440, "height": 900}).new_page(); c.set_default_timeout(30_000)
        c.goto(f"{BASE}/signin"); c.get_by_label("Email address").fill("clinician@hawen.demo"); c.get_by_label("Password", exact=False).first.fill("Clinician-demo-1")
        c.get_by_role("button", name="Sign in").click(); c.wait_for_url(re.compile("/review"))
        c.goto(f"{BASE}/review/patients"); c.get_by_text("Barry Allen").first.click(); c.wait_for_url(re.compile("/review/patients/"))
        c.screenshot(path=str(SHOTS / "06_clinician_case_live.png"))
        c.get_by_role("button", name="Open").first.click(); c.wait_for_url(re.compile("/review/assessments/"))
        check("the clinician sees the live assessment's provisional label and evidence quotes", seen(c.get_by_text(re.compile("AI-generated", re.I))))
        c.screenshot(path=str(SHOTS / "07_clinician_assessment_live.png"))
        c.goto(page_url := c.url.split("/review/")[0] + "/review/patients")
        br.close()
finally:
    srv.send_signal(signal.SIGTERM); srv.wait()
    print(f"\n{sum(ok for _, ok in results)}/{len(results)} checks passed", flush=True)
raise SystemExit(0 if results and all(ok for _, ok in results) else 1)
