"""Hint ladder level 1 (symptom-only), level-aware no-bug replies, and zero-start progress."""

from __future__ import annotations

import pytest

from app.services.hint_policy import (
    build_symptom_observation,
    collect_observation_facts,
    level1_leak_reasons,
)
from app.services.progress import compute_progress_event

INDEX_CODE = "numbers = [10, 20, 30, 40]\nfor i in range(len(numbers)):\n    print(numbers[i+1])"
DIV_CODE = "a = 10\nb = 0\nprint(a / b)"
OLD_DEMO_TEXT = (
    "In Cars & Garage, line 3 (`print(numbers[i+1])`) raises `IndexError` because Python tried "
    "to open pit stall `i + 1` in `numbers`, which does not exist."
)


@pytest.mark.parametrize("level", ["beginner", "intermediate"])
def test_level1_observation_describes_symptom_only(level: str) -> None:
    facts = collect_observation_facts(stdout="20\n30\n40\n", error_line=3, ended_with_error=True)
    hint, question = build_symptom_observation(facts, level=level, theme_title="Cars & Garage")
    assert "?" not in hint
    assert question.endswith("?") and question.count("?") == 1
    assert "line 3" in hint and "`40`" in hint
    assert level1_leak_reasons(
        f"{hint} {question}",
        code=INDEX_CODE,
        error_line=3,
        error_type="IndexError",
        error_message="list index out of range",
    ) == []


def test_level1_detector_flags_the_old_scripted_demo_text() -> None:
    reasons = level1_leak_reasons(
        OLD_DEMO_TEXT,
        code=INDEX_CODE,
        error_line=3,
        error_type="IndexError",
        error_message="list index out of range",
    )
    assert any("IndexError" in r for r in reasons)
    assert any("failing expression" in r for r in reasons)


def test_level1_with_no_output_and_logic_bug_stays_symptom_only() -> None:
    facts = collect_observation_facts(stdout="", error_line=None, ended_with_error=False)
    hint, question = build_symptom_observation(facts, level="beginner", theme_title="Space")
    assert "nothing" in hint and question.endswith("?")


def test_division_symptom_does_not_name_the_zero_divisor() -> None:
    facts = collect_observation_facts(stdout="", error_line=3, ended_with_error=True)
    hint, question = build_symptom_observation(facts, level="intermediate", theme_title="x")
    assert level1_leak_reasons(
        f"{hint} {question}", code=DIV_CODE, error_line=3, error_type="ZeroDivisionError"
    ) == []


def test_new_session_starts_at_zero_neutral() -> None:
    evt = compute_progress_event(
        solved=False, previous_error_type=None, current_error_type=None, hints_used=1
    )
    assert (evt.value, evt.event, evt.reason) == (0, "neutral", "Session started")


def test_progress_moves_only_on_real_signals() -> None:
    stuck = compute_progress_event(
        solved=False,
        previous_error_type="IndexError",
        current_error_type="IndexError",
        hints_used=5,
    )
    assert stuck.value == 0  # asking for hints is not progress
    resolved = compute_progress_event(
        solved=False, previous_error_type="IndexError", current_error_type=None, hints_used=1
    )
    assert resolved.value > 0 and resolved.event == "closer"
    solved = compute_progress_event(
        solved=True, previous_error_type=None, current_error_type=None, hints_used=1
    )
    assert solved.value == 100


def test_no_bug_reply_differs_by_level() -> None:
    from app.services.tutor import _build_no_bug_turn

    kwargs = {
        "theme_id": "cars",
        "theme_name": "Cars & Garage",
        "theme_analogy": "numbered parking spots",
        "hint_level": 1,
        "student_message": "",
    }
    _d1, beginner_hint, beginner_q = _build_no_bug_turn(level="beginner", **kwargs)
    _d2, inter_hint, inter_q = _build_no_bug_turn(level="intermediate", **kwargs)
    assert "numbered parking spots" in beginner_hint  # theme analogy, warmer
    assert "numbered parking spots" not in inter_hint
    assert len(inter_hint) < len(beginner_hint)
    assert beginner_q != inter_q


def test_summary_follow_up_and_correct_reply_rules_are_in_the_router_source() -> None:
    """Source-level guard (the behavioural tests need the full app stack)."""
    import pathlib

    src = pathlib.Path("app/routers/sessions.py").read_text(encoding="utf-8")
    assert 'if sess.status == "solved":' in src
    assert 'turn_res.answer_verdict == "correct"' in src
