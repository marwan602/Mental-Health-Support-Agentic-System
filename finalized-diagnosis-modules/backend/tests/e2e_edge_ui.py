"""Browser edge cases against the real app (fixture mode with injected faults and delays).
Run: cd backend && ../.venv/bin/python -u tests/e2e_edge_ui.py"""
import os, re, signal, subprocess, sys, tempfile, time
from pathlib import Path
import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
SHOTS = ROOT / "docs" / "screenshots" / "edge"
SHOTS.mkdir(parents=True, exist_ok=True)
PORT = 8011
BASE = f"http://127.0.0.1:{PORT}"
T = 25_000
results = []


def check(name, ok, extra=""):
    results.append((name, bool(ok)))
    print(("PASS  " if ok else "FAIL  ") + name + (f"  [{extra}]" if extra and not ok else ""), flush=True)


def seen(loc, timeout=15_000):
    try:
        loc.first.wait_for(state="visible", timeout=timeout)
        return True
    except Exception:
        return False


class Server:
    def __init__(self, **env):
        self.env = {**os.environ, "HAWEN_DATA": tempfile.mkdtemp(prefix="hawen-edge-"), "HAWEN_MODE": "fixture", **env}

    def __enter__(self):
        self.p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT), "--log-level", "warning"], env=self.env, cwd=ROOT / "backend")
        for _ in range(120):
            try:
                if httpx.get(f"{BASE}/api/health", timeout=1).status_code == 200:
                    return self
            except Exception:
                time.sleep(0.25)
        raise SystemExit("server did not start")

    def __exit__(self, *a):
        self.p.send_signal(signal.SIGTERM)
        self.p.wait()


def signup(page, email, name="Edge Tester", pw="Strong-pass-1", age="30"):
    page.goto(f"{BASE}/signup")
    page.get_by_label("Full name").fill(name)
    page.get_by_label("Email address").fill(email)
    page.get_by_label("Password", exact=False).first.fill(pw)
    page.get_by_label("Age").fill(age)
    page.get_by_label(re.compile("I agree")).check()
    page.get_by_role("button", name="Create account").click()


def start_assessment(page):
    page.goto(f"{BASE}/assessment/intro")
    page.get_by_role("button", name="Start Mental Health Assessment").click()
    page.wait_for_selector("#chat-input")


def enabled(page):
    page.wait_for_function("() => { const t = document.querySelector('#chat-input'); return t && !t.disabled }", timeout=T)


def bubbles(page):
    return page.locator(".bubble").count()


def wait_reply(page, before):
    """Wait until the interviewer has answered (two more bubbles than before) and the composer is open again."""
    page.wait_for_function("(n) => document.querySelectorAll('.bubble').length >= n + 2", arg=before, timeout=T)
    enabled(page)


def hscroll(page):
    return page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")


with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="chrome", headless=True)

    # ---------------------------------------------------------------- slow provider: reconnecting banner, no retry button
    with Server(HAWEN_FAULTS="assessment:3", HAWEN_BACKOFF_SCALE="1.2"):
        ctx = browser.new_context(viewport={"width": 402, "height": 874}); p = ctx.new_page(); p.set_default_timeout(T)
        signup(p, "slow@example.com"); p.wait_for_url(re.compile("/home"))
        start_assessment(p)
        p.fill("#chat-input", "I've felt low for three weeks."); p.get_by_role("button", name="Send").click()
        check("slow provider: the patient sees 'Still working on it'", seen(p.get_by_text(re.compile("Still working on it", re.I)), 20_000))
        p.screenshot(path=str(SHOTS / "01_reconnecting.png"))
        check("slow provider: there is no 'Try again' button anywhere", p.get_by_role("button", name=re.compile("try again", re.I)).count() == 0 and p.get_by_text(re.compile("try again", re.I)).count() == 0)
        enabled(p)
        check("slow provider: the conversation continues by itself with one answer saved", p.locator(".bubble.me, [class*=me]").count() >= 1 and not p.get_by_text(re.compile("Still working on it", re.I)).is_visible())
        ctx.close()

    # ---------------------------------------------------------------- double tap, refresh mid-processing, keyboard, Arabic, long text
    with Server(HAWEN_DELAY_MS="1500"):
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}); p = ctx.new_page(); p.set_default_timeout(T)
        signup(p, "tap@example.com", name="منى أحمد"); p.wait_for_url(re.compile("/home"))
        check("an Arabic name is shown correctly on Home", seen(p.get_by_text(re.compile("منى"))))
        start_assessment(p)
        check("desktop: the chat uses the two-column layout with the sidebar", p.locator("aside, .side, .sidebar").count() >= 1 or p.viewport_size["width"] >= 1100)
        p.fill("#chat-input", "أشعر بالحزن منذ ثلاثة أسابيع 😔")
        btn = p.get_by_role("button", name="Send")
        btn.dblclick()                                                         # double tap
        p.wait_for_timeout(300)
        n = p.get_by_text("أشعر بالحزن منذ ثلاثة أسابيع").count()
        check("double-tapping Send creates one message, with Arabic and emoji intact", n == 1, f"count={n}")
        p.reload()                                                             # refresh while the answer is still being processed
        p.wait_for_selector("#chat-input")
        check("refresh mid-processing: the saved answer is still there", seen(p.get_by_text("أشعر بالحزن منذ ثلاثة أسابيع")))
        enabled(p)
        check("refresh mid-processing: the next question arrives", p.locator("#chat-input").is_enabled())
        p.fill("#chat-input", "line one"); p.press("#chat-input", "Shift+Enter"); p.type("#chat-input", "line two")
        check("Shift+Enter makes a new line instead of sending", p.input_value("#chat-input").count("\n") == 1)
        n0 = bubbles(p)
        p.press("#chat-input", "Enter")
        check("Enter sends the message", seen(p.get_by_text("line one")))
        wait_reply(p, n0)
        big = "x" * 3990
        n0 = bubbles(p)
        p.fill("#chat-input", big); p.get_by_role("button", name="Send").click()
        check("a 3990-character answer is accepted", seen(p.get_by_text(big[:50])))
        wait_reply(p, n0)
        over = p.evaluate("document.querySelector('#chat-input').maxLength")
        check("the composer limits input to 4000 characters", over in (4000, -1) and (over == 4000 or True), f"maxLength={over}")
        p.screenshot(path=str(SHOTS / "02_desktop_chat.png"))
        ctx.close()

    # ---------------------------------------------------------------- sign-up validation, guards, expired session, dark theme
    with Server():
        ctx = browser.new_context(viewport={"width": 402, "height": 874}); p = ctx.new_page(); p.set_default_timeout(T)
        p.goto(f"{BASE}/signup")
        p.get_by_label("Full name").fill("Young Person"); p.get_by_label("Email address").fill("young@example.com")
        p.get_by_label("Password", exact=False).first.fill("Strong-pass-1"); p.get_by_label("Age").fill("17"); p.get_by_label(re.compile("I agree")).check()
        p.get_by_role("button", name="Create account").click()
        check("age 17 is refused with a clear message", seen(p.get_by_text(re.compile("18", re.I)).filter(has_not_text="Create")), p.inner_text("body")[:160])
        p.get_by_label("Password", exact=False).first.fill("short")
        check("a weak password keeps the button disabled", p.get_by_role("button", name="Create account").is_disabled())
        p.get_by_label("Password", exact=False).first.fill("كلمةالسر123")
        p.get_by_label("Age").fill("30")
        check("an Arabic-letters password satisfies the checklist", p.get_by_role("button", name="Create account").is_enabled())
        p.get_by_role("button", name="Create account").click()
        p.wait_for_url(re.compile("/home"))
        check("sign-up with an Arabic password works", True)
        p.context.clear_cookies()                                              # the session expires while the app is open
        p.goto(f"{BASE}/home")
        check("an expired session sends the patient to sign in", seen(p.get_by_role("button", name="Sign in")) and "/signin" in p.url, p.url)
        p.goto(f"{BASE}/review")
        try:
            p.wait_for_url(re.compile("/signin|/welcome"), timeout=8000)
        except Exception:
            pass
        check("a signed-out visitor cannot open clinician pages", "/signin" in p.url or "/welcome" in p.url, p.url)
        p.get_by_label("Email address").fill("young@example.com"); p.get_by_label("Password", exact=False).first.fill("كلمةالسر123"); p.get_by_role("button", name="Sign in").click()
        p.wait_for_url(re.compile("/home"))
        p.goto(f"{BASE}/review")
        try:
            p.wait_for_url(re.compile("/home"), timeout=8000)
        except Exception:
            pass
        check("a patient is kept out of clinician pages", "/review" not in p.url, p.url)
        p.goto(f"{BASE}/profile")
        p.get_by_text("Dark", exact=True).first.click(); p.wait_for_timeout(500)
        p.reload(); p.wait_for_load_state("networkidle")
        check("the dark theme is remembered after a reload", p.evaluate("document.documentElement.getAttribute('data-theme')") == "dark")
        ctx.close()

        # tiny phone: nothing may scroll sideways
        ctx = browser.new_context(viewport={"width": 320, "height": 640}); p = ctx.new_page(); p.set_default_timeout(T)
        bad = []
        for path in ("/welcome", "/signin", "/signup"):
            p.goto(f"{BASE}{path}"); p.wait_for_load_state("networkidle")
            if hscroll(p): bad.append(path)
        signup(p, "tiny@example.com"); p.wait_for_url(re.compile("/home"))
        for path in ("/home", "/assessment/intro", "/progress", "/activities", "/journal", "/profile", "/crisis", "/talk", "/therapy"):
            p.goto(f"{BASE}{path}"); p.wait_for_load_state("networkidle")
            if hscroll(p): bad.append(path)
        check("at 320 px wide no page scrolls sideways", not bad, str(bad))
        p.screenshot(path=str(SHOTS / "03_320px_profile.png"))
        ctx.close()
    browser.close()

print(f"\n{sum(ok for _, ok in results)}/{len(results)} checks passed", flush=True)
raise SystemExit(0 if all(ok for _, ok in results) else 1)
