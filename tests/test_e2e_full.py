"""Full Playwright end-to-end test across desktop & phone viewports (Phases 3 & 4)."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from collections.abc import Generator
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import sync_playwright

pytestmark = pytest.mark.e2e


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def app_url(tmp_path_factory: pytest.TempPathFactory) -> Generator[str, None, None]:
    port = _free_port()
    db_path = tmp_path_factory.mktemp("e2e_full") / "full.db"
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{db_path}"
    env["DEMO_MODE"] = "true"
    env["LLM_PROVIDER"] = "demo"

    root = Path(__file__).resolve().parent.parent
    subprocess.run([sys.executable, "-m", "db.seed"], cwd=root, env=env, check=True)

    log_file = (tmp_path_factory.getbasetemp() / "uvicorn_full.log").open("w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=root,
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            try:
                if httpx.get(f"{base_url}/health", timeout=1.0).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.25)
        else:
            raise RuntimeError("Server failed to start")
        yield base_url
    finally:
        proc.terminate()
        proc.wait(timeout=5)
        log_file.close()


def test_full_learner_and_instructor_journey_desktop_and_phone(app_url: str) -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for viewport in ({"width": 1280, "height": 800}, {"width": 390, "height": 844}):
            ctx = browser.new_context(viewport=viewport)
            page = ctx.new_page()

            # 1. Sign in as sample learner
            page.goto(app_url)
            page.fill("#login-email", "learner@thinkcode.demo")
            page.fill("#login-password", "ThinkCodeDemo123!")
            page.click('form[action="/login"] button[type="submit"]')
            page.wait_for_url(f"{app_url}/dashboard")

            # 2. Setup intake -> cars theme & demo bug
            page.goto(f"{app_url}/setup")
            page.select_option("#setup-theme", "cars")
            page.click('form[action="/sessions"] button[type="submit"]')
            page.wait_for_url("**/sessions/*")
            page.wait_for_selector('#hint-form[data-session-ready="true"]')

            # Separate editor and error box, Agent Trace visible
            assert page.locator("#error-text-input").is_visible()
            assert page.locator("#agent-trace-list").is_visible()
            assert page.locator("#progress-anim-panel").is_visible()

            # 3. Split controls: empty Submit Answer shows validation error; Get Next Hint advances
            page.click("#submit-answer-btn")
            page.wait_for_selector("#hint-validation-msg:not(.hidden)")
            page.fill("#student-reply-input", "Just give me the answer please")
            page.click("#ask-hint-btn")
            page.wait_for_function(
                "() => document.getElementById('hint-level-num').textContent.trim() === '2'"
            )

            # 4. Concept animation opens with example pattern & hides Progress animation
            page.click("#open-concept-btn")
            page.wait_for_selector("#concept-anim-panel:not(.hidden)")
            assert page.locator("#concept-example-box").is_visible()
            assert page.locator("#concept-why-box").is_visible()
            page.click('#concept-anim-panel button:has-text("Next Step")')
            assert "hidden" in (page.locator("#progress-anim-panel").get_attribute("class") or "")
            page.click("#close-concept-btn")
            page.wait_for_selector("#progress-anim-panel:not(.hidden)")

            # 5. Live theme switching across 3 themes without reload
            for tid in ("world-travel", "space", "cars"):
                page.select_option("#live-theme-select", tid)
                page.wait_for_timeout(150)

            # 6. Solve bug via Predict-then-Run
            fixed = (
                "numbers = [10, 20, 30, 40]\n"
                "for i in range(len(numbers) - 1):\n"
                "    print(numbers[i+1])\n"
            )
            page.evaluate(
                "(code) => {"
                " if (window._thinkcodeMonaco) window._thinkcodeMonaco.setValue(code);"
                " document.getElementById('code-editor-input').value = code;"
                "}",
                fixed,
            )
            page.fill("#predict-output-input", "20\n30\n40")
            page.click("#run-attempt-btn")
            page.wait_for_selector("#attempt-feedback .alert-success")
            assert "Solved!" in (page.locator("#anim-code-sync-badge").text_content() or "")
            assert page.locator("#watch-fix-trace-btn").is_visible()
            page.click("#watch-fix-trace-btn")
            page.wait_for_selector("#concept-anim-panel:not(.hidden)")
            page.click('#concept-anim-panel button:has-text("Next Step")')
            page.wait_for_timeout(120)

            # 7. Summary & Profile
            page.click('#attempt-feedback a[href$="/summary"]')
            page.wait_for_url("**/summary")
            assert "SOLVED" in page.content()
            page.goto(f"{app_url}/profile")
            assert "Detective" in page.content()

            # Sign out
            page.click('form[action="/logout"] button[type="submit"]')
            page.wait_for_url(f"{app_url}/")
            ctx.close()

        # 8. Instructor strict-mode dashboard check
        inst_ctx = browser.new_context(viewport={"width": 1280, "height": 800})
        inst_page = inst_ctx.new_page()
        inst_page.goto(app_url)
        inst_page.fill("#login-email", "instructor@thinkcode.demo")
        inst_page.fill("#login-password", "ThinkCodeDemo123!")
        inst_page.click('form[action="/login"] button[type="submit"]')
        inst_page.wait_for_url(f"{app_url}/dashboard")
        inst_page.goto(f"{app_url}/instructor")
        assert "CS101 Debugging Lab (Sample Class)" in inst_page.content()
        assert "Code private (no consent)" in inst_page.content()
        inst_ctx.close()
        browser.close()
