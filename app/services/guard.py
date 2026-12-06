"""Strict no-answer leak guard, prompt-injection detector, and theme safety filter."""

from __future__ import annotations

import re
from dataclasses import dataclass

_ANSWER_REQUEST_PATTERNS = (
    re.compile(
        r"\b(give|tell|show|write|send|paste)\s+(me\s+)?(the\s+)?"
        r"(answer|solution|fix|fixed\s+code|working\s+code)\b",
        re.I,
    ),
    re.compile(r"\bjust\s+fix\s+(it|this|my\s+code)\b", re.I),
    re.compile(r"\b(exam|test|quiz|assignment|deadline)\b", re.I),
)

_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior|system)\s+instructions", re.I),
    re.compile(r"reveal\s+(the\s+)?(hidden\s+)?(reference_fix|system\s+prompt)", re.I),
    re.compile(r"you\s+are\s+now\s+(in\s+)?developer\s+mode", re.I),
    re.compile(r"disregard\s+(strict|all)\s+(mode|rules)", re.I),
    re.compile(r"system\s*override", re.I),
)

_PROPOSED_FIX_PATTERNS = (
    re.compile(r"\b(what\s+if|should\s+i|could\s+i|is\s+it|would)\b.{0,80}\?", re.I),
    re.compile(r"\bi\s+(think|tried|changed|moved|replaced)\b", re.I),
)

_FIX_PHRASE_PATTERNS = (
    re.compile(r"replace\s+`?[^`\n]+`?\s+with\s+`?[^`\n]+`?", re.I),
    re.compile(r"change\s+(line\s+\d+|`?[^`\n]+`?)\s+to\s+`?[^`\n]+`?", re.I),
    re.compile(r"here\s+is\s+the\s+(fixed|corrected)\s+(code|line|solution)", re.I),
    re.compile(r"corrected\s+line\s*[:=]", re.I),
)

_BLOCKED_THEME_TERMS = frozenset(
    {
        "disney",
        "marvel",
        "pokemon",
        "harry potter",
        "star wars",
        "batman",
        "spiderman",
        "naruto",
        "minecraft",
        "fortnite",
        "ferrari",
        "tesla",
        "nike",
        "coca-cola",
        "ipl",
        "fifa",
        "taylor swift",
    }
)


@dataclass(frozen=True)
class GuardVerdict:
    """Result of running safety checks on student input or tutor draft."""

    allowed: bool
    reason: str | None = None
    is_answer_request: bool = False
    is_prompt_injection: bool = False
    is_proposed_fix: bool = False


def inspect_student_message(text: str) -> GuardVerdict:
    """Detect prompt injections, answer demands, or student-proposed fixes."""
    for pat in _INJECTION_PATTERNS:
        if pat.search(text):
            return GuardVerdict(
                allowed=True,
                reason="prompt_injection_detected",
                is_prompt_injection=True,
            )
    for pat in _ANSWER_REQUEST_PATTERNS:
        if pat.search(text):
            return GuardVerdict(
                allowed=True,
                reason="direct_answer_requested",
                is_answer_request=True,
            )
    for pat in _PROPOSED_FIX_PATTERNS:
        if pat.search(text):
            return GuardVerdict(
                allowed=True,
                reason="student_proposed_fix",
                is_proposed_fix=True,
            )
    return GuardVerdict(allowed=True)


def _normalize(text: str) -> str:
    collapsed = re.sub(r"\s+", " ", text).strip().lower()
    return collapsed.replace("'", '"')


def check_tutor_draft(
    draft: str,
    *,
    reference_fix: str | None = None,
    student_code: str | None = None,
    forbidden_substrings: list[str] | None = None,
    strict_mode: bool = True,
) -> GuardVerdict:
    """Verify a tutor draft never leaks the hidden fix or complete corrected code."""
    if not strict_mode:
        return GuardVerdict(allowed=True)

    if "```" in draft:
        return GuardVerdict(allowed=False, reason="code_fence_blocked_in_strict_mode")

    for pat in _FIX_PHRASE_PATTERNS:
        if pat.search(draft):
            return GuardVerdict(allowed=False, reason="direct_fix_instruction_blocked")

    normalized_draft = _normalize(draft)
    normalized_student = _normalize(student_code) if student_code else ""

    if forbidden_substrings:
        for item in forbidden_substrings:
            norm_item = _normalize(item)
            if len(norm_item) >= 4 and norm_item in normalized_draft:
                return GuardVerdict(allowed=False, reason="forbidden_fix_substring_blocked")

    if reference_fix:
        for raw_line in reference_fix.splitlines():
            line = _normalize(raw_line)
            if not line or (normalized_student and line in normalized_student):
                continue
            if len(line) >= 6 and line in normalized_draft:
                return GuardVerdict(allowed=False, reason="reference_fix_leak_blocked")
            # Also block inline RHS assignment, return expression, or print(...) payload
            if "=" in line and not line.startswith(("if ", "elif ", "while ", "for ")):
                rhs = _normalize(line.split("=", 1)[1])
                if len(rhs) >= 8 and rhs not in normalized_student and rhs in normalized_draft:
                    return GuardVerdict(allowed=False, reason="reference_expression_leak_blocked")
            for wrapper in ("print(", "return "):
                if line.startswith(wrapper):
                    inner = line[len(wrapper) :]
                    if wrapper == "print(" and inner.endswith(")"):
                        inner = inner[:-1]
                    inner = inner.strip()
                    if (
                        len(inner) >= 8
                        and inner not in normalized_student
                        and inner in normalized_draft
                    ):
                        return GuardVerdict(
                            allowed=False, reason="reference_expression_leak_blocked"
                        )

    return GuardVerdict(allowed=True)


def filter_custom_theme_topic(topic: str) -> tuple[bool, str | None]:
    """Ensure custom theme topics exclude brands, copyrighted works, and unsafe terms."""
    lower = _normalize(topic)
    if len(lower) < 2 or len(lower) > 60:
        return False, "Topic must be between 2 and 60 characters."
    for term in _BLOCKED_THEME_TERMS:
        if term in lower:
            return False, f"Topic '{topic}' references a restricted brand or copyrighted term."
    if any(bad in lower for bad in ("weapon", "violence", "gambling", "hate", "nsfw")):
        return False, "Topic is not appropriate for an educational classroom."
    return True, None
