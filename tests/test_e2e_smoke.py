"""Phase 1 Playwright E2E smoke test against health and auth endpoints/pages."""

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
def live_server_url(tmp_path_factory: pytest.TempPathFactory) -> Generator[str, None, None]:
    """Start a temporary uvicorn process backed by an isolated SQLite DB."""
    port = _free_port()
    db_path = tmp_path_factory.mktemp("e2e") / "e2e.db"
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{db_path}"
    env["DEMO_MODE"] = "true"
    env["LLM_PROVIDER"] = "demo"

    root = Path(__file__).resolve().parent.parent
    subprocess.run([sys.executable, "-m", "db.seed"], cwd=root, env=env, check=True)

    log_file = (tmp_path_factory.getbasetemp() / "uvicorn_smoke.log").open("w", encoding="utf-8")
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
                r = httpx.get(f"{base_url}/health", timeout=1.0)
                if r.status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.25)
        else:
            raise RuntimeError("Uvicorn server failed to become healthy in time")
        yield base_url
    finally:
        proc.terminate()
        proc.wait(timeout=5)
        log_file.close()


def test_health_and_auth_smoke_desktop_and_mobile(live_server_url: str) -> None:
    resp = httpx.get(f"{live_server_url}/health", timeout=3.0)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    with sync_playwright() as p:
        browser = p.chromium.launch()
        for viewport in ({"width": 1280, "height": 800}, {"width": 390, "height": 844}):
            context = browser.new_context(viewport=viewport)
            page = context.new_page()
            page.goto(live_server_url)
            assert "ThinkCode" in page.title()
            assert page.locator(".sample-banner").is_visible()

            page.fill("#login-email", "learner@thinkcode.demo")
            page.fill("#login-password", "ThinkCodeDemo123!")
            page.click('form[action="/login"] button[type="submit"]')
            page.wait_for_url(f"{live_server_url}/dashboard")
            assert "Aarav (Sample Learner)" in page.content()

            page.click('form[action="/logout"] button[type="submit"]')
            page.wait_for_url(f"{live_server_url}/")
            context.close()
        browser.close()
