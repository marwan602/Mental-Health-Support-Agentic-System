"""Playwright browser UI smoke tests against the live FastAPI + Haven frontend (fixture mode)."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest

PORT = int(os.environ.get("UI_TEST_PORT", "8015"))
BASE = f"http://127.0.0.1:{PORT}"
BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def live_server():
    data_dir = tempfile.mkdtemp(prefix="haven-ui-")
    env = {**os.environ, "HAWEN_DATA": data_dir, "HAWEN_MODE": "fixture"}
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(PORT), "--log-level", "warning"],
        env=env,
        cwd=str(BACKEND_DIR),
    )
    try:
        for _ in range(60):
            try:
                if httpx.get(f"{BASE}/api/health", timeout=1).status_code == 200:
                    break
            except Exception:
                time.sleep(0.25)
        else:
            raise RuntimeError("Server did not start in time")
        yield BASE
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.mark.ui
def test_haven_frontend_loads_and_navigates(live_server):
    from playwright.sync_api import sync_playwright
    page_errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        # 1. Landing page renders Haven brand and Sign in / Sign up button
        page.goto(live_server, wait_until="networkidle")
        assert "Haven" in page.title()
        assert page.locator("#account-access").is_visible()

        # 2. Clicking Sign in / Sign up opens the auth screen (#welcome)
        page.locator("#account-access").click()
        page.wait_for_timeout(500)
        assert "#welcome" in page.url

        # 3. Crisis Help page renders with support info
        page.goto(f"{live_server}/#crisis", wait_until="networkidle")
        page.wait_for_timeout(500)
        assert "Crisis Help" in page.content()

        browser.close()
    assert not page_errors, f"Uncaught JS errors: {page_errors}"


@pytest.mark.ui
def test_patient_signup_assessment_and_therapy_e2e(live_server):
    """Full browser E2E flow: Sign up -> Complete Assessment -> Plan Ready -> Start Therapy & Reply."""
    from playwright.sync_api import sync_playwright
    replies = [
        "I have felt low for about three weeks. Mornings are the worst.",
        "I have been putting things off and even simple tasks feel hard.",
        "I wake up early and feel tired most of the day.",
        "I stopped going out with friends on weekends.",
        "It started around when work got much busier.",
        "Nothing else comes to mind right now.",
    ]
    page_errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        # 1. Sign up as a new patient
        page.goto(f"{live_server}/#signup", wait_until="networkidle")
        page.fill('input[name="name"]', "Barry Allen")
        page.fill('input[name="email"]', f"ui_{int(time.time())}@example.com")
        page.fill('input[name="age"]', "28")
        page.fill('input[name="password"]', "Strong-pass-1")
        page.locator('button[type="submit"]').click()
        page.locator("h1", has_text="Welcome, Barry.").wait_for(timeout=15000)

        # 2. Start and complete the assessment
        page.goto(f"{live_server}/#assessment", wait_until="networkidle")
        page.locator('button[data-action="begin-assessment"]').click()
        for text in replies:
            if page.locator("h2", has_text="Your Assessment is complete").is_visible():
                break
            box = page.locator('form[data-conversation="assessment"] input[name="reply"]')
            box.wait_for(state="visible", timeout=15000)
            box.fill(text)
            page.locator('form[data-conversation="assessment"] button[type="submit"]').click()
            page.wait_for_timeout(600)
        page.locator("h2", has_text="Your Assessment is complete").wait_for(timeout=20000)

        # 3. Open Therapy Hub (wait for fixture plan to finish generating) & start Session 1
        start_btn = page.locator('button[data-journey="start-session"]')
        for _ in range(15):
            page.goto(f"{live_server}/#sessions", wait_until="networkidle")
            if start_btn.is_visible():
                break
            page.wait_for_timeout(500)
        start_btn.wait_for(state="visible", timeout=15000)
        start_btn.click()

        # 4. Send a reply in the therapy session and verify therapist responds
        tbox = page.locator('form[data-conversation="session"] input[name="reply"]')
        tbox.wait_for(state="visible", timeout=15000)
        page.get_by_text("Take one gentle step forward today", exact=True).wait_for(state="visible", timeout=15000)
        page.get_by_text("Small steady steps still move forward.", exact=False).wait_for(state="visible", timeout=15000)
        tbox.fill("I am feeling a bit overwhelmed today.")
        page.locator('form[data-conversation="session"] button[type="submit"]').click()
        page.locator(".bubble").nth(2).wait_for(state="visible", timeout=15000)
        assert page.locator(".bubble").count() >= 3

        browser.close()
    assert not page_errors, f"Uncaught JS errors: {page_errors}"
