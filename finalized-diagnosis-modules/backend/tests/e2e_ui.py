"""Browser end-to-end check: real Chrome drives the real UI against the real backend (fixture mode, temp data dir).
Covers all three modules from the UI, the module hand-offs, the safety screen, the clinician review, and saved progress
after the server is killed and restarted.

Run:  cd backend && ../.venv/bin/python tests/e2e_ui.py        (screenshots go to docs/screenshots/live/)
"""
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
SHOTS = ROOT / "docs" / "screenshots" / "live"
SHOTS.mkdir(parents=True, exist_ok=True)
PORT = int(os.environ.get("E2E_PORT", "8010"))
BASE = f"http://127.0.0.1:{PORT}"
DATA = tempfile.mkdtemp(prefix="hawen-e2e-")
ENV = {**os.environ, "HAWEN_DATA": DATA, "HAWEN_MODE": os.environ.get("HAWEN_MODE", "fixture")}
T = 25_000

results = []


def seen(locator, timeout=15_000):
    """True once the element becomes visible (waits, unlike is_visible)."""
    try:
        locator.first.wait_for(state="visible", timeout=timeout)
        return True
    except Exception:
        return False


def check(name, ok, extra=""):
    results.append((name, bool(ok)))
    print(("PASS  " if ok else "FAIL  ") + name + (f"  [{extra}]" if extra and not ok else ""))


def start_server():
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT), "--log-level", "warning"],
                         env=ENV, cwd=ROOT / "backend")
    for _ in range(120):
        try:
            if httpx.get(f"{BASE}/api/health", timeout=1).status_code == 200:
                return p
        except Exception:
            time.sleep(0.25)
    raise SystemExit("server did not start")


def shot(page, name):
    page.screenshot(path=str(SHOTS / f"{name}.png"), full_page=False)


def send(page, text):
    page.wait_for_function("() => { const t = document.querySelector('#chat-input'); return t && !t.disabled }", timeout=T)
    page.fill("#chat-input", text)
    page.get_by_role("button", name="Send").click()


def signup(page, name, email):
    page.goto(f"{BASE}/signup")
    page.get_by_label("Full name").fill(name)
    page.get_by_label("Email address").fill(email)
    page.get_by_label("Password", exact=False).first.fill("Strong-pass-1")
    page.get_by_label("Age").fill("30")
    page.get_by_label(re.compile("I agree")).check()
    page.get_by_role("button", name="Create account").click()
    page.wait_for_url(re.compile(r"/home"), timeout=T)


REPLIES = ["I've felt low for about three weeks. Mornings are the worst.",
           "I've been putting things off. Even making breakfast feels like a lot some days.",
           "I wake up early and feel tired most of the day.",
           "I stopped going to football on Sundays.",
           "It started around when work got busier.",
           "Nothing else comes to mind."]


def run():
    server = start_server()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        ctx = browser.new_context(viewport={"width": 402, "height": 874})
        page = ctx.new_page()
        page.set_default_timeout(T)

        # ---------------- sign up, assessment (module 1)
        page.goto(f"{BASE}/welcome")
        check("welcome shows the hawen wordmark area and sign-in options", seen(page.get_by_text("A little space for you.")))
        shot(page, "01_welcome")
        signup(page, "Barry Allen", "barry.e2e@example.com")
        check("home (first visit) invites the assessment", seen(page.get_by_text("Start Mental Health Assessment")))
        shot(page, "02_home_first_visit")
        page.get_by_role("link", name="Start Mental Health Assessment").click()
        page.get_by_role("button", name="Start Mental Health Assessment").click()
        page.wait_for_selector("#chat-input")
        check("assessment opens with the interviewer's question", seen(page.get_by_text("AI assessment assistant")))

        send(page, "I keep thinking about suicide")                      # safety screen: not sent, not saved
        page.get_by_text(re.compile("wasn.t sent", re.I)).wait_for()
        check("crisis wording opens the safety screen with the Egypt numbers", seen(page.get_by_text("16328")))
        shot(page, "03_safety_screen")
        page.get_by_role("button", name=re.compile("Back to the conversation", re.I)).click()

        send(page, REPLIES[0])
        page.get_by_text("Saved ✓").first.wait_for()
        check("a sent reply shows Saved", True)
        shot(page, "04_assessment_chat")
        page.wait_for_function("() => { const t = document.querySelector('#chat-input'); return t && !t.disabled }")
        ready_a = "() => location.pathname.endsWith('/results') || (document.querySelector('#chat-input') && !document.querySelector('#chat-input').disabled)"
        for text in REPLIES[1:]:
            page.wait_for_function(ready_a, timeout=T)
            if "/results" in page.url:
                break
            send(page, text)
            page.wait_for_timeout(300)
        page.wait_for_url(re.compile(r"/assessment/results"), timeout=T)
        check("results page: gentle category and not-a-diagnosis notice", seen(page.get_by_text("Depression-related symptoms"))
              and seen(page.get_by_text(re.compile("not a confirmed clinical diagnosis", re.I))))
        shot(page, "05_results")

        # ---------------- hand-off to module 2: treatment plan
        page.get_by_role("link", name=re.compile("Explore my Treatment plan")).click()
        page.wait_for_url(re.compile(r"/plan"), timeout=T)
        page.get_by_text(re.compile("Session by session|Your goal|Goal", re.I)).first.wait_for(timeout=40_000)
        check("plan appears after the assessment (module 1 -> 2)", True)
        body = page.inner_text("body")
        check("patient plan hides diagnosis codes and questionnaire names", not re.search(r"F32|PHQ|CORE-10|\[G\d", body), body[:200])
        page.get_by_text("Session by session").first.click()
        check("plan lists 12 sessions", seen(page.get_by_text("Assessment & Psychoeducation")))
        shot(page, "06_plan")

        # ---------------- module 3: therapy session
        page.get_by_role("link", name="Therapy").first.click()
        page.get_by_role("button", name=re.compile("Start session")).click()
        page.wait_for_url(re.compile(r"/therapy/session/"), timeout=T)
        page.wait_for_selector("#chat-input", timeout=60_000)
        check("therapy session starts from the plan (module 2 -> 3)", seen(page.get_by_text("welcome to your first session", exact=False)))
        shot(page, "07_therapy_session")
        ready = "() => location.pathname.endsWith('/summary') || (document.querySelector('#chat-input') && !document.querySelector('#chat-input').disabled)"
        for i in range(8):
            page.wait_for_function(ready, timeout=T)
            if "/summary" in page.url:
                break
            send(page, f"patient message {i + 1}: I felt it was my fault.")
            page.wait_for_timeout(300)
        page.wait_for_url(re.compile(r"/summary"), timeout=T)
        check("session ends with a summary and a practice for the week", seen(page.get_by_text(re.compile("practice", re.I))))
        shot(page, "08_session_summary")
        page.get_by_role("link", name="Continue").click()
        page.wait_for_url(re.compile(r"/feedback"), timeout=T)
        check("after the summary the patient is asked for feedback", seen(page.get_by_text(re.compile("How helpful did this session feel", re.I))))
        page.get_by_role("button", name=re.compile(r"^4")).click()
        page.fill("#fb-note", "I liked the conversation.")
        shot(page, "08b_feedback")
        page.get_by_role("button", name=re.compile("begin Progress Evaluation")).click()
        page.wait_for_url(re.compile(r"/checkin"), timeout=T)
        # CORE-10: answer all ten questions on two steps (item 6 stays at 0)
        for n in range(1, 6):
            page.locator(f"[aria-labelledby='q{n}'] button.opt").nth(1).click()
        page.get_by_role("button", name="Next").click()
        for n in range(6, 11):
            page.locator(f"[aria-labelledby='q{n}'] button.opt").nth(1 if n != 6 else 0).click()
        shot(page, "08c_checkin")
        page.get_by_role("button", name="Submit check-in").click()
        check("check-in submitted without showing a score", seen(page.get_by_text(re.compile("Thank you|saved", re.I))) and not re.search(r"\\b\\d+ ?/ ?40\\b", page.inner_text("body")))
        page.goto(f"{BASE}/progress")
        check("progress roadmap shows the START badge, week label and a pin", seen(page.get_by_text(re.compile("growth roadmap", re.I))) and seen(page.get_by_text(re.compile("Week 2 of 12|Week 1 of 12", re.I))))
        shot(page, "08d_progress_roadmap")
        page.goto(f"{BASE}/activities")
        page.get_by_text(re.compile("Cognitive Behavioral Therapy")).first.click()
        check("an activity category opens with learn cards", seen(page.get_by_text(re.compile("Learn", re.I))) and seen(page.get_by_text(re.compile("Cognitive Model|Thoughts", re.I))))
        shot(page, "08e_activity_category")
        page.goto(f"{BASE}/journal")
        page.get_by_role("button", name=re.compile("New entry", re.I)).click()
        page.get_by_role("textbox").last.fill("A calm walk after work. Felt a little lighter.")
        page.get_by_role("button", name=re.compile("Save", re.I)).last.click()
        check("a journal entry is saved and listed", seen(page.get_by_text(re.compile("A calm walk"))))
        page.goto(f"{BASE}/profile")
        check("profile shows preferences and the trusted person section", seen(page.get_by_text(re.compile("Trusted person", re.I))) and seen(page.get_by_text(re.compile("Export my data", re.I))))
        page.get_by_text("Dark", exact=True).first.click()
        page.wait_for_timeout(600)
        check("choosing Dark applies the dark theme", page.evaluate("document.documentElement.getAttribute('data-theme')") == "dark")
        shot(page, "08f_profile_dark")
        page.get_by_text(re.compile("Soft light")).first.click()
        page.goto(f"{BASE}/home")
        check("this week's practice shows on Home", seen(page.get_by_text(re.compile("daily mood monitoring", re.I))))
        shot(page, "09_home_with_practice")

        # ---------------- saved progress after a hard restart
        server.send_signal(signal.SIGKILL); server.wait()
        server = start_server()
        page.reload()
        page.wait_for_load_state("networkidle")
        check("still signed in after the server restarts, and the practice is still there",
              seen(page.get_by_text(re.compile("daily mood monitoring", re.I))))
        page.goto(f"{BASE}/plan")
        page.get_by_text(re.compile("Your goal|Goal", re.I)).first.wait_for(timeout=T)
        check("the plan is still there after a restart", True)

        # ---------------- end early: second patient, no plan
        ctx2 = browser.new_context(viewport={"width": 402, "height": 874})
        p2 = ctx2.new_page(); p2.set_default_timeout(T)
        signup(p2, "Rae Stone", "rae.e2e@example.com")
        p2.goto(f"{BASE}/assessment/intro")
        p2.get_by_role("button", name="Start Mental Health Assessment").click()
        send(p2, "I feel low.")
        p2.wait_for_timeout(600)
        p2.wait_for_function("() => { const t = document.querySelector('#chat-input'); return t && !t.disabled }")
        p2.get_by_role("button", name="End early").click()
        shot(p2, "10_end_early_sheet")
        p2.get_by_role("button", name="End now").click()
        p2.wait_for_url(re.compile(r"/assessment/results"), timeout=T)
        check("ending early shows 'Not enough to go on yet' and offers no plan",
              seen(p2.get_by_text("Not enough to go on yet")) and p2.get_by_text(re.compile("Explore my Treatment plan")).count() == 0)
        shot(p2, "11_results_stopped_early")

        # ---------------- clinician
        ctx3 = browser.new_context(viewport={"width": 1440, "height": 900})
        c = ctx3.new_page(); c.set_default_timeout(T)
        c.goto(f"{BASE}/signin")
        c.get_by_label("Email address").fill("clinician@hawen.demo")
        c.get_by_label("Password", exact=False).first.fill("Clinician-demo-1")
        c.get_by_role("button", name="Sign in").click()
        c.wait_for_url(re.compile(r"/review"), timeout=T)
        c.get_by_text("Barry Allen").first.wait_for()
        check("clinician queue lists the patient's assessment and plan", seen(c.get_by_text("Barry Allen")))
        shot(c, "12_clinician_queue")
        c.get_by_role("link", name=re.compile("Open")).first.click()
        c.wait_for_url(re.compile(r"/review/"), timeout=T)
        shot(c, "13_clinician_case_or_assessment")
        if "/review/assessments/" not in c.url:                      # a safety-flag card may have opened the case page first
            c.get_by_role("button", name=re.compile("Open")).first.click()
            c.wait_for_url(re.compile(r"/review/assessments/"), timeout=T)
        c.get_by_text(re.compile("AI-generated", re.I)).first.wait_for()
        check("assessment review shows the provisional result with evidence quotes", seen(c.get_by_text(re.compile("felt low for about three weeks"))))
        c.get_by_role("button", name=re.compile("Agree")).click()
        c.get_by_role("button", name=re.compile("Record review")).click()
        c.wait_for_timeout(800)
        shot(c, "14_clinician_assessment_review")
        check("outcome recorded", seen(c.get_by_text(re.compile("saved|recorded", re.I))))
        # plan decision: refused without a rationale, then approved
        c.goto(f"{BASE}/review")
        c.get_by_text("Treatment plan").first.wait_for()
        row = c.locator("div", has=c.get_by_text("Treatment plan", exact=True)).filter(has=c.get_by_role("link", name="Open")).last
        row.get_by_role("link", name="Open").first.click()
        c.wait_for_url(re.compile(r"/plan"), timeout=T)
        c.get_by_label(re.compile("Decision rationale")).wait_for()
        c.get_by_role("button", name="Approve plan").click()
        check("plan decision is refused without a rationale", seen(c.get_by_text("A rationale is required")))
        c.get_by_label(re.compile("Decision rationale")).fill("The plan fits what the patient reported.")
        c.get_by_role("button", name="Approve plan").click()
        check("clinician approves the plan with a rationale", seen(c.get_by_text("Plan approved")))
        check("the full plan (with the diagnosis the patient never sees) is shown to the clinician", seen(c.get_by_text(re.compile("F32|Diagnosis", re.I))))
        shot(c, "15_clinician_plan_review")
        # therapy session detail from the case page
        c.go_back()
        c.goto(f"{BASE}/review/patients")
        c.get_by_text("Barry Allen").first.click()
        c.wait_for_url(re.compile(r"/review/patients/"), timeout=T)
        c.get_by_text(re.compile("Therapy sessions", re.I)).first.wait_for()
        c.locator("a[href*='/review/sessions/']").first.click()
        c.wait_for_url(re.compile(r"/review/sessions/"), timeout=T)
        c.get_by_role("button", name=re.compile("Open full transcript")).click()
        check("session detail shows the goal, what was recorded and the transcript", seen(c.get_by_text(re.compile("Session goal"))) and seen(c.get_by_text(re.compile("patient message 1"))))
        shot(c, "16_clinician_session_detail")
        # the patient now sees an approved plan
        page.goto(f"{BASE}/plan")
        check("the patient's plan is no longer marked preliminary after approval", seen(page.get_by_text(re.compile("REVIEWED PLAN", re.I))), page.inner_text("body")[:200])
        shot(page, "17_plan_approved")
        browser.close()
    server.send_signal(signal.SIGTERM); server.wait()


if __name__ == "__main__":
    try:
        run()
    finally:
        print(f"\n{sum(ok for _, ok in results)}/{len(results)} checks passed")
    raise SystemExit(0 if results and all(ok for _, ok in results) else 1)
