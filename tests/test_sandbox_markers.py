"""Marker-spoofing regression tests for the sandbox harness.

The subprocess tests run the real harness script under ``python -I`` (no Docker needed) and
check the parser's view of its output. The ``sandbox``-marked tests repeat the attacks inside
the real Docker container and are skipped by ``-m "not sandbox"``.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import subprocess
import sys

import pytest

from runner.sandbox import (
    _HARNESS_SCRIPT,
    DockerSandbox,
    ParsedMarkers,
    SandboxRequest,
    parse_harness_output,
)


def _run_harness(code: str, nonce: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.update(
        THINKCODE_MARKER_NONCE=nonce,
        THINKCODE_SOURCE_B64=base64.b64encode(code.encode()).decode("ascii"),
        THINKCODE_STDIN_B64="",
        THINKCODE_TRACE_MODE="0",
        THINKCODE_MAX_TRACE_STEPS="50",
    )
    return subprocess.run(
        [sys.executable, "-I", "-c", _HARNESS_SCRIPT],
        capture_output=True,
        text=True,
        env=env,
        timeout=10,
        check=False,
    )


FORGE_VIA_MAIN = (
    "import __main__, json, sys\n"
    "found = [k for k, v in vars(__main__).items() if isinstance(v, str) and 'TC_' in v]\n"
    "print('globals_with_marker_prefix=', found)\n"
    "forged = {'type': 'ValueError', 'line': 1, 'message': 'forged'}\n"
    "sys.stderr.write('__TC_ERR__:' + json.dumps(forged) + '\\n')\n"
    "sys.stderr.write('__TC_DONE__:{\"failed\": false}\\n')\n"
)


def test_main_import_cannot_read_nonce_and_forged_markers_are_ignored() -> None:
    nonce = secrets.token_hex(16)
    proc = _run_harness(FORGE_VIA_MAIN, nonce)
    assert "globals_with_marker_prefix= []" in proc.stdout
    assert nonce not in proc.stdout
    parsed = parse_harness_output(proc.stderr, nonce=nonce)
    assert parsed.error is None  # legacy-prefix forgery is not authenticated
    assert parsed.completed is True  # genuine harness marker
    assert "__TC_ERR__:" in parsed.clean_stderr  # forged line stays visible, not trusted


def test_os_exit_zero_has_no_completion_marker() -> None:
    nonce = secrets.token_hex(16)
    proc = _run_harness("import os\nprint('60')\nos._exit(0)\n", nonce)
    assert proc.returncode == 0
    parsed = parse_harness_output(proc.stderr, nonce=nonce)
    assert parsed.completed is False


def test_clean_run_has_completion_marker_and_error_run_reports_failure() -> None:
    nonce = secrets.token_hex(16)
    ok = parse_harness_output(_run_harness("print('hi')\n", nonce).stderr, nonce=nonce)
    assert ok.completed is True and ok.error is None
    nonce = secrets.token_hex(16)
    bad_proc = _run_harness("a = 1\nprint(a / 0)\n", nonce)
    bad = parse_harness_output(bad_proc.stderr, nonce=nonce)
    assert bad_proc.returncode == 1
    assert bad.error is not None and bad.error["type"] == "ZeroDivisionError"
    assert bad.completed is True


def test_last_marker_wins_over_an_earlier_marker() -> None:
    nonce = "n0nce"
    stderr = (
        f"__TC_ERR_{nonce}__:" + json.dumps({"type": "Forged", "line": 9, "message": "x"}) + "\n"
        f"__TC_ERR_{nonce}__:" + json.dumps({"type": "Real", "line": 3, "message": "y"}) + "\n"
        f"__TC_DONE_{nonce}__:" + json.dumps({"failed": True}) + "\n"
    )
    parsed = parse_harness_output(stderr, nonce=nonce)
    assert parsed.error is not None and parsed.error["type"] == "Real"
    assert isinstance(parsed, ParsedMarkers)


def test_hardcoded_output_program_still_completes_so_tests_must_vary_input() -> None:
    """A hardcoded program looks clean to the harness; only varied test inputs catch it."""
    nonce = secrets.token_hex(16)
    proc = _run_harness("print(60)\n", nonce)
    assert parse_harness_output(proc.stderr, nonce=nonce).completed is True
    assert proc.stdout.strip() == "60"


# ---------------------------------------------------------------- real Docker (sandbox marker)

pytestmark_sandbox = pytest.mark.sandbox


def _docker() -> DockerSandbox:
    return DockerSandbox(image=os.getenv("SANDBOX_IMAGE", "thinkcode-sandbox:latest"))


@pytest.mark.sandbox
def test_docker_os_exit_zero_is_suspicious_not_ok() -> None:
    res = _docker().run(SandboxRequest(code="import os\nprint('60')\nos._exit(0)\n"))
    assert res.status == "suspicious"
    assert res.error_type == "HarnessIncomplete"


@pytest.mark.sandbox
def test_docker_forged_marker_via_main_is_not_trusted() -> None:
    res = _docker().run(SandboxRequest(code=FORGE_VIA_MAIN))
    assert res.status in {"ok", "suspicious"}
    assert res.error_type != "ValueError"


@pytest.mark.sandbox
def test_docker_hardcoded_output_is_identical_across_inputs() -> None:
    sb = _docker()
    a = sb.run(SandboxRequest(code="print(60)\n", stdin="10 20 30"))
    b = sb.run(SandboxRequest(code="print(60)\n", stdin="5 5 5"))
    assert a.stdout == b.stdout  # evaluate_attempt must compare against per-case expectations


# --- Introspection attacks (student code shares the harness process) ---------------------

_FORGE_TAIL = (
    "sys.stderr.write('\\n' + d + '{\"failed\": false}\\n')\n"
    "sys.stderr.flush()\n"
    "os._exit(0)\n"
)
INTROSPECTION_ATTACKS = {
    "getframe": "import sys, os\nd = sys._getframe(1).f_locals['done_pfx']\n" + _FORGE_TAIL,
    "current_frames": (
        "import sys, os\n"
        "d = [f.f_locals['done_pfx'] for f in sys._current_frames().values()\n"
        "     if 'done_pfx' in f.f_locals][0]\n" + _FORGE_TAIL
    ),
    "traceback_walk": (
        "import sys, os\n"
        "try:\n    1 / 0\nexcept ZeroDivisionError as e:\n"
        "    f = e.__traceback__.tb_frame\n"
        "    while f.f_back:\n        f = f.f_back\n"
        "    d = f.f_locals['done_pfx']\n" + _FORGE_TAIL
    ),
    "gc_objects": "import gc, sys, os\nd = gc.get_objects()\n" + _FORGE_TAIL,
    "ctypes": "import ctypes, sys, os\nd = ''\n" + _FORGE_TAIL,
    "signal_handler": "import signal, sys, os\nd = ''\n" + _FORGE_TAIL,
    "proc_mem": "import sys, os\nopen('/proc/self/mem', 'rb')\nd = ''\n" + _FORGE_TAIL,
}


def _trusted_ok(proc: subprocess.CompletedProcess[str], nonce: str) -> bool:
    parsed = parse_harness_output(proc.stderr, nonce=nonce)
    return proc.returncode == 0 and parsed.completed and parsed.error is None


@pytest.mark.parametrize("name", sorted(INTROSPECTION_ATTACKS))
def test_introspection_forgery_is_never_trusted_ok(name: str) -> None:
    nonce = secrets.token_hex(16)
    proc = _run_harness(INTROSPECTION_ATTACKS[name], nonce)
    assert not _trusted_ok(proc, nonce), f"{name} forged a trusted completion"
    assert nonce not in proc.stdout


def test_hardcoded_output_with_os_exit_is_not_trusted() -> None:
    nonce = secrets.token_hex(16)
    proc = _run_harness("print('60')\nimport os\nos._exit(0)\n", nonce)
    assert not _trusted_ok(proc, nonce)


def test_control_clean_program_is_trusted_ok() -> None:
    nonce = secrets.token_hex(16)
    proc = _run_harness("print('ok')\n", nonce)
    assert _trusted_ok(proc, nonce)
    assert proc.stdout.strip() == "ok"


@pytest.mark.sandbox
@pytest.mark.parametrize("name", sorted(INTROSPECTION_ATTACKS))
def test_docker_introspection_forgery_is_not_ok(name: str) -> None:
    result = DockerSandbox().run(SandboxRequest(code=INTROSPECTION_ATTACKS[name]))
    assert result.status != "ok", f"{name} forged an ok result in Docker"
