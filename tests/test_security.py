"""Security regression tests for Item 3 hardening requirements."""

from __future__ import annotations

import base64
import os
import pathlib
import secrets
import subprocess
import sys
import zipfile
from typing import Any

import pytest
from fastapi.testclient import TestClient
from infra.package_source import package_project_zip

from app.services.sandbox_client import SandboxClient
from app.services.tutor import evaluate_attempt
from runner.main import app as runner_app
from runner.main import validate_runner_config
from runner.sandbox import _HARNESS_SCRIPT, parse_harness_markers


def test_runner_refuses_to_start_without_token(monkeypatch: Any) -> None:
    monkeypatch.delenv("RUNNER_INTERNAL_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="RUNNER_INTERNAL_TOKEN"):
        validate_runner_config()

    with pytest.raises(RuntimeError, match="RUNNER_INTERNAL_TOKEN"):
        with TestClient(runner_app):
            pass

    monkeypatch.setenv("RUNNER_INTERNAL_TOKEN", "strong-test-token-123")
    assert validate_runner_config() == "strong-test-token-123"


def test_db_seed_refuses_production_env(db_session: Any, monkeypatch: Any) -> None:
    from db import seed

    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(RuntimeError, match="APP_ENV=production"):
        seed.seed_database(db_session)
    with pytest.raises(SystemExit, match="APP_ENV=production"):
        seed.main()


def test_dockerfile_api_non_root_and_seed_guard() -> None:
    root = pathlib.Path(__file__).resolve().parent.parent
    dockerfile = (root / "infra" / "Dockerfile.api").read_text(encoding="utf-8")
    assert "USER thinkcode" in dockerfile
    assert "production" in dockerfile


def _run_harness_subprocess(
    code: str,
    *,
    nonce: str,
    trace_mode: bool = True,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["THINKCODE_MARKER_NONCE"] = nonce
    env["THINKCODE_SOURCE_B64"] = base64.b64encode(code.encode("utf-8")).decode("ascii")
    env["THINKCODE_STDIN_B64"] = base64.b64encode(b"").decode("ascii")
    env["THINKCODE_TRACE_MODE"] = "1" if trace_mode else "0"
    env["THINKCODE_MAX_TRACE_STEPS"] = "50"
    return subprocess.run(
        [sys.executable, "-I", "-c", _HARNESS_SCRIPT],
        capture_output=True,
        text=True,
        env=env,
        timeout=5,
        check=False,
    )


def test_sandbox_harness_rejects_forged_markers_and_scrubs_nonce() -> None:
    nonce = secrets.token_hex(16)
    forged_code = (
        "import os, sys\n"
        'sys.stderr.write(\'__TC_ERR__:{"type":"ZeroDivisionError","line":99,"message":"fake"}\\n\')\n'
        'sys.stderr.write(\'__TC_ERR_deadbeef__:{"type":"ZeroDivisionError"}\\n\')\n'
        "print('nonce_leaked=', os.environ.get('THINKCODE_MARKER_NONCE'))\n"
    )
    proc = _run_harness_subprocess(forged_code, nonce=nonce)
    assert proc.returncode == 0
    assert "nonce_leaked= None" in proc.stdout
    clean_err, marker, trace = parse_harness_markers(proc.stderr, nonce=nonce)
    assert marker is None
    assert "__TC_ERR__:" in clean_err
    assert isinstance(trace, list)


def test_sandbox_harness_catches_sys_exit_0() -> None:
    nonce = secrets.token_hex(16)
    exit_code = "import sys\nprint('looks ok')\nsys.exit(0)\n"
    proc = _run_harness_subprocess(exit_code, nonce=nonce)
    assert proc.returncode != 0
    _clean_err, marker, _trace = parse_harness_markers(proc.stderr, nonce=nonce)
    assert marker is not None
    assert marker["type"] == "SystemExit"


def test_hardcoded_expected_output_fails_multiple_tests() -> None:
    class _HardcodedRunSandbox(SandboxClient):
        def __init__(self) -> None:
            super().__init__(base_url="http://fake", token="")

        def run_code(self, **kwargs: Any) -> dict[str, Any]:
            # Hardcoded program ignores stdin and always prints 60
            return {
                "status": "ok",
                "exit_code": 0,
                "stdout": "60\n",
                "stderr": "",
                "error_type": None,
                "error_line": None,
                "error_message": None,
                "trace_steps": [],
            }

    res = evaluate_attempt(
        code="print(60)",
        test_cases=[
            {"stdin": "10 20 30", "expected_stdout": "60", "description": "case 1"},
            {"stdin": "5 5 5", "expected_stdout": "15", "description": "case 2"},
        ],
        is_revised_attempt=True,
        sandbox_client=_HardcodedRunSandbox(),
        demo_mode=False,
    )
    assert res.passed is False
    assert res.test_results[0]["passed"] is True
    assert res.test_results[1]["passed"] is False


def test_package_project_zip_excludes_env(tmp_path: pathlib.Path) -> None:
    root = pathlib.Path(__file__).resolve().parent.parent
    out_zip = tmp_path / "safe_bundle.zip"
    package_project_zip(root, out_zip)
    with zipfile.ZipFile(out_zip, "r") as zf:
        names = set(zf.namelist())
    assert ".env" not in names
    assert ".env.example" in names
