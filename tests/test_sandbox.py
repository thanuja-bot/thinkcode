"""Real-Docker sandbox integration tests (rebuilt from A3/Phase 1 criteria).

Never mock Docker here: tests verify real container isolation, limits, and
exact traceback extraction for the demo bug `numbers[i+1]`.
"""

from __future__ import annotations

import os

import pytest

from runner.sandbox import CODE_MAX_BYTES, DockerSandbox, SandboxRequest

pytestmark = pytest.mark.sandbox


def _sandbox() -> DockerSandbox:
    image = os.getenv("SANDBOX_IMAGE", "thinkcode-sandbox:latest")
    return DockerSandbox(image=image)


def test_clean_execution() -> None:
    res = _sandbox().run(SandboxRequest(code="print('hello thinkcode')"))
    assert res.status == "ok", res.error_message
    assert res.exit_code == 0
    assert res.stdout.strip() == "hello thinkcode"


def test_demo_bug_numbers_index_error_line_3() -> None:
    demo_code = (
        "numbers = [10, 20, 30, 40]\nfor i in range(len(numbers)):\n    print(numbers[i+1])\n"
    )
    res = _sandbox().run(SandboxRequest(code=demo_code))
    assert res.status == "runtime_error"
    assert res.error_type == "IndexError"
    assert res.error_line == 3
    assert "IndexError" in res.stderr


def test_infinite_loop_stopped() -> None:
    res = _sandbox().run(SandboxRequest(code="while True:\n    pass\n", timeout_seconds=1.0))
    assert res.status == "timeout"
    assert res.timed_out is True


def test_network_blocked() -> None:
    code = "import urllib.request\nurllib.request.urlopen('https://example.com', timeout=2)\n"
    res = _sandbox().run(SandboxRequest(code=code, timeout_seconds=3.0))
    assert res.status == "runtime_error"
    assert res.exit_code != 0


def test_disk_write_blocked() -> None:
    code = "with open('/workspace/evil.txt', 'w') as f:\n    f.write('x')\n"
    res = _sandbox().run(SandboxRequest(code=code))
    assert res.status == "runtime_error"
    assert res.error_type in {"OSError", "PermissionError"}


def test_memory_bomb_killed() -> None:
    code = "bomb = [bytearray(32 * 1024 * 1024) for _ in range(12)]\nprint(len(bomb))\n"
    res = _sandbox().run(SandboxRequest(code=code, timeout_seconds=5.0))
    assert res.oom_killed or res.error_type == "MemoryError" or res.status == "oom_killed"
    assert res.status != "ok"


def test_code_size_limit_rejected() -> None:
    oversized = "x = 1\n" * (CODE_MAX_BYTES // 2)
    with pytest.raises(ValueError):
        SandboxRequest(code=oversized)


def test_trace_mode_captures_steps_and_exception() -> None:
    demo_code = (
        "numbers = [10, 20, 30, 40]\nfor i in range(len(numbers)):\n    print(numbers[i+1])\n"
    )
    res = _sandbox().run(SandboxRequest(code=demo_code, trace_mode=True))
    assert res.status == "runtime_error"
    assert res.error_type == "IndexError"
    assert res.error_line == 3
    assert len(res.trace_steps) >= 5
    assert any(
        step.get("event") == "exception" and step.get("type") == "IndexError"
        for step in res.trace_steps
    )


def test_zerodivisionerror_real_docker_line_3() -> None:
    code = "a = 10\nb = 0\nprint(a / b)\n"
    res = _sandbox().run(SandboxRequest(code=code, trace_mode=True))
    assert res.status == "runtime_error"
    assert res.error_type == "ZeroDivisionError"
    assert res.error_line == 3
    assert any(
        step.get("event") == "exception" and step.get("type") == "ZeroDivisionError"
        for step in res.trace_steps
    )
