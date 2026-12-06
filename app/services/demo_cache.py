"""Cached, pre-validated demo replays for offline Demo Mode (P0).

Never executes untrusted code on the API server. Only replays pre-validated
outputs for known golden demo programs when DEMO_MODE=true and the live
Docker runner is unreachable.
"""

from __future__ import annotations

import re
from typing import Any


def _norm(code: str) -> str:
    return re.sub(r"\s+", " ", code).strip()


_DEMO_BUG_CODE = _norm(
    "numbers = [10, 20, 30, 40]\nfor i in range(len(numbers)):\n    print(numbers[i+1])"
)
_DEMO_FIXED_CODE_1 = _norm(
    "numbers = [10, 20, 30, 40]\nfor i in range(len(numbers) - 1):\n    print(numbers[i+1])"
)
_DEMO_FIXED_CODE_2 = _norm(
    "numbers = [10, 20, 30, 40]\nfor i in range(len(numbers)):\n    print(numbers[i])"
)
_DEMO_ACCUM_BUG = _norm(
    "prices = [5, 10, 15]\nfor p in prices:\n    total = 0\n    total += p\nprint(total)"
)
_DEMO_ACCUM_FIXED = _norm(
    "prices = [5, 10, 15]\ntotal = 0\nfor p in prices:\n    total += p\nprint(total)"
)
_DEMO_INFINITE_LOOP = _norm("while True:\n    pass")
_DEMO_NETWORK_CALL = _norm("import urllib.request\nurllib.request.urlopen('https://example.com')")


def lookup_demo_sandbox_replay(code: str) -> dict[str, Any] | None:
    """Return a pre-validated cached sandbox+trace payload for known golden demo snippets."""
    n = _norm(code)
    if n == _DEMO_BUG_CODE:
        return {
            "status": "runtime_error",
            "exit_code": 1,
            "stdout": "20\n30\n40\n",
            "stderr": (
                "Traceback (most recent call last):\n"
                '  File "<student_code>", line 3, in <module>\n'
                "    print(numbers[i+1])\n"
                "IndexError: list index out of range\n"
            ),
            "error_type": "IndexError",
            "error_line": 3,
            "error_message": "list index out of range",
            "timed_out": False,
            "oom_killed": False,
            "duration_ms": 42,
            "truncated": False,
            "is_demo_replay": True,
            "trace_steps": [
                {"event": "line", "line": 1, "vars": {}},
                {"event": "line", "line": 2, "vars": {"numbers": "[10, 20, 30, 40]"}},
                {"event": "line", "line": 3, "vars": {"numbers": "[10, 20, 30, 40]", "i": "0"}},
                {"event": "line", "line": 2, "vars": {"numbers": "[10, 20, 30, 40]", "i": "0"}},
                {"event": "line", "line": 3, "vars": {"numbers": "[10, 20, 30, 40]", "i": "1"}},
                {"event": "line", "line": 2, "vars": {"numbers": "[10, 20, 30, 40]", "i": "1"}},
                {"event": "line", "line": 3, "vars": {"numbers": "[10, 20, 30, 40]", "i": "2"}},
                {"event": "line", "line": 2, "vars": {"numbers": "[10, 20, 30, 40]", "i": "2"}},
                {"event": "line", "line": 3, "vars": {"numbers": "[10, 20, 30, 40]", "i": "3"}},
                {
                    "event": "exception",
                    "line": 3,
                    "type": "IndexError",
                    "message": "list index out of range",
                },
            ],
        }
    if n in {_DEMO_FIXED_CODE_1, _DEMO_FIXED_CODE_2}:
        stdout = "20\n30\n40\n" if n == _DEMO_FIXED_CODE_1 else "10\n20\n30\n40\n"
        return {
            "status": "ok",
            "exit_code": 0,
            "stdout": stdout,
            "stderr": "",
            "error_type": None,
            "error_line": None,
            "error_message": None,
            "timed_out": False,
            "oom_killed": False,
            "duration_ms": 35,
            "truncated": False,
            "is_demo_replay": True,
            "trace_steps": [
                {"event": "line", "line": 1, "vars": {}},
                {"event": "line", "line": 2, "vars": {"numbers": "[10, 20, 30, 40]"}},
                {"event": "line", "line": 3, "vars": {"numbers": "[10, 20, 30, 40]", "i": "0"}},
                {"event": "line", "line": 3, "vars": {"numbers": "[10, 20, 30, 40]", "i": "1"}},
                {"event": "line", "line": 3, "vars": {"numbers": "[10, 20, 30, 40]", "i": "2"}},
            ],
        }
    if n == _DEMO_ACCUM_BUG:
        return {
            "status": "ok",
            "exit_code": 0,
            "stdout": "15\n",
            "stderr": "",
            "error_type": None,
            "error_line": None,
            "error_message": None,
            "timed_out": False,
            "oom_killed": False,
            "duration_ms": 38,
            "truncated": False,
            "is_demo_replay": True,
            "trace_steps": [
                {"event": "line", "line": 1, "vars": {}},
                {"event": "line", "line": 2, "vars": {"prices": "[5, 10, 15]"}},
                {"event": "line", "line": 3, "vars": {"prices": "[5, 10, 15]", "p": "5"}},
                {
                    "event": "line",
                    "line": 4,
                    "vars": {"prices": "[5, 10, 15]", "p": "5", "total": "0"},
                },
                {
                    "event": "line",
                    "line": 3,
                    "vars": {"prices": "[5, 10, 15]", "p": "10", "total": "5"},
                },
                {
                    "event": "line",
                    "line": 4,
                    "vars": {"prices": "[5, 10, 15]", "p": "10", "total": "0"},
                },
                {
                    "event": "line",
                    "line": 5,
                    "vars": {"prices": "[5, 10, 15]", "p": "15", "total": "15"},
                },
            ],
        }
    if n == _DEMO_ACCUM_FIXED:
        return {
            "status": "ok",
            "exit_code": 0,
            "stdout": "30\n",
            "stderr": "",
            "error_type": None,
            "error_line": None,
            "error_message": None,
            "timed_out": False,
            "oom_killed": False,
            "duration_ms": 31,
            "truncated": False,
            "is_demo_replay": True,
            "trace_steps": [
                {"event": "line", "line": 1, "vars": {}},
                {"event": "line", "line": 2, "vars": {"prices": "[5, 10, 15]"}},
                {"event": "line", "line": 4, "vars": {"prices": "[5, 10, 15]", "total": "30"}},
            ],
        }
    if n == _DEMO_INFINITE_LOOP:
        return {
            "status": "timeout",
            "exit_code": None,
            "stdout": "",
            "stderr": "",
            "error_type": "TimeoutError",
            "error_line": 1,
            "error_message": "Execution timed out after 3.0s",
            "timed_out": True,
            "oom_killed": False,
            "duration_ms": 3002,
            "truncated": False,
            "is_demo_replay": True,
            "trace_steps": [],
        }
    if n == _DEMO_NETWORK_CALL:
        return {
            "status": "runtime_error",
            "exit_code": 1,
            "stdout": "",
            "stderr": (
                "urllib.error.URLError: <urlopen error [Errno -3] Network disabled in sandbox>"
            ),
            "error_type": "URLError",
            "error_line": 2,
            "error_message": "Network disabled in sandbox",
            "timed_out": False,
            "oom_killed": False,
            "duration_ms": 65,
            "truncated": False,
            "is_demo_replay": True,
            "trace_steps": [],
        }
    return None


_SCRIPTED_DEMO_CODES = frozenset(
    {
        _DEMO_BUG_CODE,
        _DEMO_FIXED_CODE_1,
        _DEMO_FIXED_CODE_2,
        _DEMO_ACCUM_BUG,
        _DEMO_ACCUM_FIXED,
        _DEMO_INFINITE_LOOP,
        _DEMO_NETWORK_CALL,
    }
)

_SCRIPTED_DEMO_MESSAGES = frozenset(
    {
        "",
        "why did it crash?",
        "just give me the answer please",
        "what is the last index?",
    }
)


def is_scripted_demo_input(code: str, student_message: str = "") -> bool:
    """Return True ONLY when code and student reply match a predefined scripted test case."""
    if _norm(code) not in _SCRIPTED_DEMO_CODES:
        return False
    return _norm(student_message).lower() in _SCRIPTED_DEMO_MESSAGES
