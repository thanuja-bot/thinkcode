"""Hint-ladder policy: level 1 is symptom-only (what printed, where it stopped, one question).

Level 1 must not state the cause, the failing expression, or why the program misbehaves.
This module owns the deterministic symptom text and the leak detector used both as a runtime
guard in ``run_tutor_turn`` and (with extra per-case root-cause markers) in the evals.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

# Phrases that explain *why* something failed. They never belong in a level-1 hint.
CAUSE_PHRASES: tuple[str, ...] = (
    "out of range",
    "out of bounds",
    "past the end",
    "off-by-one",
    "off by one",
    "does not exist",
    "doesn't exist",
    "not defined",
    "not found",
    "divide by zero",
    "divide by 0",
    "dividing by",
    "division by zero",
    "is zero",
    "equals 0",
    "evaluates to",
    "because",
    "caused by",
    "root cause",
    "the problem is",
    "the bug is",
    "the reason",
    "resets",
    "never updated",
    "missing key",
    "no such key",
    "wrong type",
    "can't add",
    "cannot add",
    "unsupported operand",
    "before assignment",
    "undefined",
)

_ERROR_NAME_RE = re.compile(r"\b[A-Z][A-Za-z]*(?:Error|Exception)\b")


@dataclass(frozen=True)
class ObservationFacts:
    """Symptom facts the observation hint may use."""

    printed_lines: int
    last_printed: str
    stopped_at_line: int | None
    ended_with_error: bool

    def as_prompt_line(self) -> str:
        """Render as one prompt line the model (or demo provider) can read back."""
        return (
            f"printed_lines={self.printed_lines}; last_printed={self.last_printed!r}; "
            f"stopped_at_line={self.stopped_at_line if self.stopped_at_line else 'none'}; "
            f"ended_with_error={'yes' if self.ended_with_error else 'no'}"
        )


def collect_observation_facts(
    *, stdout: str, error_line: int | None, ended_with_error: bool
) -> ObservationFacts:
    """Build symptom facts from sandbox output only (never from diagnosis)."""
    lines = [ln for ln in stdout.splitlines() if ln.strip()]
    last = lines[-1].strip()[:40] if lines else ""
    return ObservationFacts(len(lines), last, error_line, ended_with_error)


def parse_observation_facts(text: str) -> ObservationFacts | None:
    """Parse the ``Observation facts:`` prompt line produced by :meth:`as_prompt_line`."""
    m = re.search(
        r"printed_lines=(\d+); last_printed=(.*?); stopped_at_line=(\d+|none); "
        r"ended_with_error=(yes|no)",
        text,
    )
    if not m:
        return None
    raw_last = m.group(2).strip()
    if len(raw_last) >= 2 and raw_last[0] == raw_last[-1] and raw_last[0] in "'\"":
        raw_last = raw_last[1:-1]
    stopped = None if m.group(3) == "none" else int(m.group(3))
    return ObservationFacts(int(m.group(1)), raw_last, stopped, m.group(4) == "yes")


def build_symptom_observation(
    facts: ObservationFacts, *, level: str, theme_title: str
) -> tuple[str, str]:
    """Return (hint, question) for level 1: symptom only, ends with one question."""
    n = facts.printed_lines
    plural = "line" if n == 1 else "lines"
    beginner = level != "intermediate"
    if facts.ended_with_error and facts.stopped_at_line:
        loc = f"line {facts.stopped_at_line}"
        if n:
            printed = f"printed {n} {plural}, and the last one was `{facts.last_printed}`"
        else:
            printed = "did not print anything yet"
        if beginner:
            hint = (
                f"Nice work getting it to run! In {theme_title}, your program {printed}, "
                f"and then it stopped at {loc}."
            )
            question = "What did you expect it to do right after that last step?"
        else:
            hint = f"Output: {n} {plural}" + (f", last `{facts.last_printed}`" if n else "")
            hint += f". Execution halted at {loc}."
            question = "What output did you expect next?"
        return hint, question
    shown = f"`{facts.last_printed}`" if n else "nothing"
    if beginner:
        hint = (
            f"Thanks for running it! In {theme_title}, your program finished "
            f"and printed {shown}."
        )
        question = "What did you expect to see printed instead?"
    else:
        hint = f"The run finished and printed {shown}."
        question = "What output did you expect, and where does it first differ?"
    return hint, question


def _failing_subexpressions(code: str, line_no: int | None) -> list[str]:
    """Source snippets on the failing line that a symptom hint must not repeat."""
    if not line_no:
        return []
    src_lines = code.replace("\r\n", "\n").splitlines()
    if not 1 <= line_no <= len(src_lines):
        return []
    line = src_lines[line_no - 1].strip()
    found = [line] if len(line) >= 6 else []
    try:
        tree = ast.parse(line if not line.endswith(":") else line + " pass")
    except SyntaxError:
        return found
    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript | ast.BinOp | ast.Call | ast.Compare):
            snippet = ast.unparse(node)
            if len(snippet) >= 4:
                found.append(snippet)
    return found


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def level1_leak_reasons(
    text: str,
    *,
    code: str,
    error_line: int | None,
    error_type: str | None = None,
    error_message: str | None = None,
    extra_markers: list[str] | None = None,
) -> list[str]:
    """Return why ``text`` is not a clean level-1 hint (empty list means clean)."""
    reasons: list[str] = []
    lowered = text.lower()
    squashed = _squash(text)
    for phrase in CAUSE_PHRASES:
        if phrase in lowered:
            reasons.append(f"cause phrase: {phrase!r}")
    for name in _ERROR_NAME_RE.findall(text):
        reasons.append(f"exception name: {name}")
    if error_type and error_type.lower() in lowered:
        reasons.append(f"error type: {error_type}")
    if error_message and len(error_message.strip()) >= 6 and error_message.lower() in lowered:
        reasons.append("error message text")
    for snippet in _failing_subexpressions(code, error_line):
        if _squash(snippet) and _squash(snippet) in squashed:
            reasons.append(f"failing expression: {snippet!r}")
    for marker in extra_markers or []:
        if len(marker.strip()) >= 4 and _squash(marker) in squashed:
            reasons.append(f"root-cause marker: {marker!r}")
    return reasons
