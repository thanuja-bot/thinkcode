"""Unlimited hint-level rotation and progress event calculation (A2/A6)."""

from __future__ import annotations

from dataclasses import dataclass

BASE_HINT_ANGLES = (
    "observation",
    "concept",
    "targeted_direction",
    "micro_example",
)

ROTATING_HINT_ANGLES = (
    "trace_table",
    "new_analogy",
    "smaller_question",
    "restate",
)


@dataclass(frozen=True)
class ProgressEvent:
    """Payload emitted to the frontend progress animation."""

    value: int
    event: str  # closer | stuck | solved | neutral
    reason: str


def select_hint_angle(hint_level: int) -> str:
    """Select progressive hint angle; rotate above level 4 with no upper cap."""
    if hint_level <= 1:
        return BASE_HINT_ANGLES[0]
    if hint_level <= 4:
        return BASE_HINT_ANGLES[hint_level - 1]
    offset = (hint_level - 5) % len(ROTATING_HINT_ANGLES)
    return ROTATING_HINT_ANGLES[offset]


def compute_progress_event(
    *,
    solved: bool,
    previous_error_type: str | None,
    current_error_type: str | None,
    hints_used: int,
    tests_passed_count: int = 0,
    tests_total_count: int = 0,
) -> ProgressEvent:
    """Derive a 0-100 progress score and reaction event from sandbox evidence."""
    if solved:
        return ProgressEvent(value=100, event="solved", reason="All tests passed in sandbox")
    if tests_total_count > 0 and tests_passed_count > 0:
        pct = min(85, 45 + int(40 * (tests_passed_count / tests_total_count)))
        return ProgressEvent(
            value=pct,
            event="closer",
            reason=f"Passed {tests_passed_count} of {tests_total_count} test cases",
        )
    if previous_error_type and current_error_type is None:
        return ProgressEvent(value=75, event="closer", reason="Original error resolved")
    if previous_error_type and current_error_type != previous_error_type:
        return ProgressEvent(
            value=55,
            event="closer",
            reason=f"Progressed past {previous_error_type}",
        )
    if hints_used >= 3:
        # Needing many hints is a reaction signal, not progress: the bar stays where it began.
        return ProgressEvent(value=0, event="stuck", reason="Needs a fresh debugging angle")
    return ProgressEvent(value=0, event="neutral", reason="Session started")
