"""Tests for the env-selected LLM provider interface and schema validation."""

from __future__ import annotations

from pydantic import BaseModel

from app.config import Settings
from app.services.llm import (
    AnthropicLLMProvider,
    DemoLLMProvider,
    GeminiLLMProvider,
    LLMProvider,
    LLMResult,
    OpenAILLMProvider,
    generate_validated_json,
    get_llm_provider,
)


def test_provider_selection_by_env() -> None:
    demo = get_llm_provider(Settings(llm_provider="demo", demo_mode=True))
    assert isinstance(demo, DemoLLMProvider)
    assert isinstance(
        get_llm_provider(Settings(llm_provider="gemini", demo_mode=False, gemini_api_key="k-test")),
        GeminiLLMProvider,
    )
    assert isinstance(
        get_llm_provider(Settings(llm_provider="openai", demo_mode=False, openai_api_key="k-test")),
        OpenAILLMProvider,
    )
    assert isinstance(
        get_llm_provider(
            Settings(llm_provider="anthropic", demo_mode=False, anthropic_api_key="k-test")
        ),
        AnthropicLLMProvider,
    )
    # Missing key falls back to DemoLLMProvider
    assert isinstance(
        get_llm_provider(Settings(llm_provider="gemini", demo_mode=False, gemini_api_key="")),
        DemoLLMProvider,
    )


class _DummyOut(BaseModel):
    answer: str


class _FlakyProvider(LLMProvider):
    provider_name = "flaky"

    def __init__(self, responses: list[str]) -> None:
        self._responses = responses
        self.calls = 0

    def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        json_mode: bool = True,
    ) -> LLMResult:
        raw = self._responses[self.calls]
        self.calls += 1
        return LLMResult(raw_text=raw, provider="flaky", model="test")


def test_retry_once_and_fallback() -> None:
    fallback = _DummyOut(answer="safe-fallback")

    # Fails first, succeeds on retry
    p1 = _FlakyProvider(["not-json", '{"answer": "ok"}'])
    out1, _res1, used_fb1 = generate_validated_json(
        p1, _DummyOut, system_prompt="s", user_prompt="u", fallback=fallback
    )
    assert out1.answer == "ok"
    assert used_fb1 is False
    assert p1.calls == 2

    # Fails twice -> deterministic fallback
    p2 = _FlakyProvider(["bad", "still-bad"])
    out2, _res2, used_fb2 = generate_validated_json(
        p2, _DummyOut, system_prompt="s", user_prompt="u", fallback=fallback
    )
    assert out2.answer == "safe-fallback"
    assert used_fb2 is True
    assert p2.calls == 2


def test_demo_replay_only_on_scripted_input_and_ai_fallback(monkeypatch: object) -> None:
    import httpx

    from app.services.llm import ResilientAIProvider, get_llm_provider_for_input

    scripted_code = (
        "numbers = [10, 20, 30, 40]\nfor i in range(len(numbers)):\n    print(numbers[i+1])"
    )
    custom_code = "total = 10\ncount = 0\nprint(total / count)"
    cfg = Settings(llm_provider="openai", demo_mode=True, openai_api_key="sk-test")

    # Exact scripted input uses Demo Replay
    p_scripted = get_llm_provider_for_input(cfg, code=scripted_code, student_message="")
    assert isinstance(p_scripted, DemoLLMProvider)
    assert p_scripted.is_scripted is True

    # Custom code or custom message routes to real AI provider wrapper instead of Demo Replay
    p_custom = get_llm_provider_for_input(cfg, code=custom_code, student_message="count seems zero")
    assert isinstance(p_custom, ResilientAIProvider)

    # Real AI provider HTTPError gracefully falls back without setting is_demo_replay=True
    class _DownProvider(LLMProvider):
        provider_name = "openai"
        model = "gpt-test"

        def generate(self, **kwargs: object) -> LLMResult:
            raise httpx.ConnectError("offline")

    resilient = ResilientAIProvider(
        primary=_DownProvider(),
        fallback=DemoLLMProvider(model="local-socratic-fallback", is_scripted=False),
    )
    fb_res = resilient.generate(
        system_prompt="s", user_prompt="Sandbox error_type: ZeroDivisionError"
    )
    assert fb_res.is_demo_replay is False
    assert "hint" in fb_res.raw_text


def test_live_provider_wiring_and_startup_log(caplog: object) -> None:
    """Verify Gemini/OpenAI/Anthropic wiring, smart model defaults, and startup log line."""
    import logging
    from typing import Any

    from app.main import create_app
    from app.services.llm import describe_active_provider, get_live_ai_provider

    gemini = get_live_ai_provider(
        Settings(llm_provider="gemini", gemini_api_key="g-key", llm_model="gemini-2.5-flash")
    )
    assert isinstance(gemini, GeminiLLMProvider)
    assert gemini.model == "gemini-2.5-flash"

    openai = get_live_ai_provider(
        Settings(llm_provider="openai", openai_api_key="o-key", llm_model="gemini-2.5-flash")
    )
    assert isinstance(openai, OpenAILLMProvider)
    assert openai.model == "gpt-4o-mini"

    anthropic = get_live_ai_provider(
        Settings(llm_provider="anthropic", anthropic_api_key="a-key", llm_model="gemini-2.5-flash")
    )
    assert isinstance(anthropic, AnthropicLLMProvider)
    assert anthropic.model == "claude-3-5-haiku-latest"

    assert get_live_ai_provider(Settings(llm_provider="demo")) is None
    assert "local_template" in describe_active_provider(Settings(llm_provider="demo"))
    assert "gemini" in describe_active_provider(
        Settings(llm_provider="gemini", gemini_api_key="g-key")
    )

    cap_log: Any = caplog
    with cap_log.at_level(logging.INFO, logger="thinkcode.startup"):
        create_app()
    assert any("Active LLM provider:" in rec.message for rec in cap_log.records)
