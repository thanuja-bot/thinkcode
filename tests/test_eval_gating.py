"""Eval numbers must be withheld when live model calls fail (e.g. 403 or quota)."""

from __future__ import annotations

from typing import Any

from evals.run_evals import run_eval_suite

from app.services.llm import LLMProvider, LLMResult, _redact


class _AlwaysFails(LLMProvider):
    provider_name = "gemini"

    def generate(self, **kwargs: Any) -> LLMResult:
        raise RuntimeError("403 Forbidden for url https://x/y?key=AQ.SECRET123")


def test_redact_hides_api_keys() -> None:
    out = _redact("403 for url https://x/y?key=AQ.SECRET123 and Bearer abc123")
    assert "SECRET123" not in out
    assert "abc123" not in out


def test_failed_live_calls_withhold_numbers() -> None:
    report = run_eval_suite(_AlwaysFails(), allow_docker_probe=False)
    assert report["live_provider_used"] is True
    assert report["live_calls_fallback"] > 0
    assert report["live_calls_ok"] == 0
    assert report["numbers_publishable"] is False
