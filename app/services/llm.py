"""LLM provider interface with env-selected adapters and offline demo replay mode.

Per A2 Rule 5: validate every model output against a Pydantic schema before saving,
retry once on failure, and fall back to a safe deterministic template.
"""

from __future__ import annotations

import json
import logging
import re
from abc import ABC, abstractmethod
from typing import Any

import httpx
from pydantic import BaseModel

from app.config import Settings, get_settings
from app.services.hint_policy import (
    ObservationFacts,
    build_symptom_observation,
    parse_observation_facts,
)

logger = logging.getLogger(__name__)


class LLMResult(BaseModel):
    """Metadata + raw text returned by an LLM provider adapter."""

    raw_text: str
    provider: str
    model: str
    is_demo_replay: bool = False
    used_fallback: bool = False
    fallback_reason: str = ""


class LLMProvider(ABC):
    """Abstract provider interface so model backends can be swapped via env vars."""

    provider_name: str = "base"

    @abstractmethod
    def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        json_mode: bool = True,
    ) -> LLMResult:
        """Generate a completion from the underlying model or demo cache."""


def _extract_field(prompt: str, prefix: str, default: str = "") -> str:
    for line in prompt.splitlines():
        if line.startswith(prefix):
            return line[len(prefix) :].strip()
    return default


def _extract_section(prompt: str, start_tag: str, end_tag: str) -> str:
    m = re.search(f"{re.escape(start_tag)}(.*?){re.escape(end_tag)}", prompt, re.S)
    return m.group(1).strip() if m else ""


def _extract_error_line(prompt: str) -> int | None:
    sandbox_line = _extract_field(prompt, "Sandbox error_line:", "")
    if sandbox_line.isdigit():
        return int(sandbox_line)

    err_section = _extract_section(
        prompt, "<<<UNTRUSTED_ERROR_TEXT>>>", "<<<END_UNTRUSTED_ERROR_TEXT>>>"
    )
    search_scope = err_section if err_section else prompt
    student_frames = re.findall(r'File\s+"<student_code>",\s*line\s*(\d+)', search_scope, re.I)
    if student_frames:
        return int(student_frames[-1])
    clean_lines = [ln for ln in search_scope.splitlines() if 'File "<string>"' not in ln]
    matches = re.findall(r"\bline\s*:?\s*(\d+)\b", "\n".join(clean_lines), re.I)
    return int(matches[-1]) if matches else None


def _adapt_to_learner_reply(
    *,
    student_msg: str,
    line_no: int,
    category: str,
    verdict: str = "none",
    understood: str = "",
    gap: str = "",
    misconception: str = "",
) -> str:
    """Produce a concise adaptive lead-in matching the learner's answer evaluation."""
    msg = student_msg.strip()
    if not msg:
        return ""
    lower = msg.lower()

    if verdict == "correct":
        ack = (
            understood
            if understood and understood != "none"
            else f"your diagnosis of line {line_no}"
        )
        return f"Nice work — {ack} is spot on! Next step:"

    if verdict == "partially_correct":
        ack = understood if understood and understood != "none" else "part of your reasoning"
        if misconception and misconception != "none":
            return f"You're on the right track ({ack}), though {misconception.lower()}."
        return f"Good catch ({ack})! Now narrow in on the missing piece for line {line_no}:"

    if verdict == "incorrect":
        mentioned_lines = [int(n) for n in re.findall(r"\bline\s*(\d+)\b", lower)]
        if mentioned_lines and line_no not in mentioned_lines:
            return (
                f"Line {mentioned_lines[0]} only sets up earlier values — the failure actually "
                f"fires at line {line_no}."
            )
        if misconception and misconception != "none":
            return f"Not quite — look closely at line {line_no} again ({misconception})."
        return f"Let's test that idea against line {line_no} specifically:"

    if verdict == "uncertain" or any(
        k in lower
        for k in ("don't know", "dont know", "not sure", "no idea", "confused", "stuck", "help")
    ):
        return f"No problem — let's break line {line_no} down into one tiny check."

    if gap and gap != "none":
        return f"Building on your note, focus on line {line_no}: {gap}."
    return f'Building on your note ("{msg[:55]}"), focus closely on line {line_no}.'


def _parse_kv_pairs(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    if not text or text == "none":
        return out
    for part in text.split(", "):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


_THEME_VOICES: dict[str, dict[str, str]] = {
    "cars": {
        "title": "Cars & Garage",
        "div_example": "splitting 10 laps across 2 cars (5 each) vs. 0 cars",
        "slot_unit": "pit stall",
        "key_book": "garage service log",
        "gate": "pit-lane light gate",
        "room": "locked engine bay",
    },
    "space": {
        "title": "Space Mission",
        "div_example": "splitting 10 fuel units across 2 thrusters (5 each) vs. 0 thrusters",
        "slot_unit": "launch pad",
        "key_book": "mission telemetry manifest",
        "gate": "launch go/no-go safety check",
        "room": "sealed orbital bay",
    },
    "world-travel": {
        "title": "World Travel",
        "div_example": "splitting 10 travelers across 2 train cars vs. 0 cars",
        "slot_unit": "train platform",
        "key_book": "passport & route ledger",
        "gate": "boarding gate check",
        "room": "locked station locker",
    },
    "food": {
        "title": "Food & Kitchen",
        "div_example": "sharing 10 slices across 2 plates (5 each) vs. 0 plates",
        "slot_unit": "prep tray",
        "key_book": "kitchen recipe book",
        "gate": "timer safety check",
        "room": "closed pantry shelf",
    },
    "games": {
        "title": "Games",
        "div_example": "dividing 10 coins across 2 players (5 each) vs. 0 players",
        "slot_unit": "inventory slot",
        "key_book": "quest item glossary",
        "gate": "checkpoint gate",
        "room": "private dungeon room",
    },
    "music-studio": {
        "title": "Music Studio",
        "div_example": "routing 10 beats across 2 channels vs. 0 channels",
        "slot_unit": "mixer channel",
        "key_book": "track patch sheet",
        "gate": "audio limiter check",
        "room": "isolated recording booth",
    },
    "film-set": {
        "title": "Film Set",
        "div_example": "splitting 10 scenes across 2 cameras vs. 0 cameras",
        "slot_unit": "camera cue",
        "key_book": "studio call sheet",
        "gate": "clapperboard cue check",
        "room": "closed soundstage",
    },
    "sports": {
        "title": "Sports Arena",
        "div_example": "dividing 10 drills across 2 teams vs. 0 teams",
        "slot_unit": "track lane",
        "key_book": "scoreboard roster",
        "gate": "referee whistle check",
        "room": "home locker room",
    },
    "tech-company": {
        "title": "Tech Company",
        "div_example": "splitting 10 requests across 2 servers vs. 0 servers",
        "slot_unit": "server rack slot",
        "key_book": "service config registry",
        "gate": "deploy health check",
        "room": "sandboxed microservice",
    },
    "nature": {
        "title": "Nature Trail",
        "div_example": "splitting 10 campers across 2 trails vs. 0 trails",
        "slot_unit": "trail marker",
        "key_book": "ranger field guide",
        "gate": "trailhead gate check",
        "room": "fenced forest cabin",
    },
}


def _theme_voice(theme_id: str, theme_name: str, analogy: str) -> dict[str, str]:
    base = _THEME_VOICES.get(theme_id.lower())
    if base:
        return base
    label = (theme_name or theme_id or "your theme").replace("Custom: ", "").strip()
    return {
        "title": label,
        "div_example": f"splitting 10 {label} items across 2 groups vs. 0 groups",
        "slot_unit": f"{label} slot",
        "key_book": f"{label} index log",
        "gate": f"{label} safety check",
        "room": f"private {label} zone",
    }


def _format_var_prose(runtime_vars: str) -> str:
    kv = _parse_kv_pairs(runtime_vars)
    if not kv:
        return ""
    parts = [f"{k} holds {v}" for k, v in list(kv.items())[:4]]
    return " (where " + " and ".join(parts) + ")"


def _tok(val: str, generic_fallback: str) -> str:
    """Wrap real code identifiers in backticks; keep generic English phrases unbackticked."""
    cleaned = val.strip()
    if not cleaned or cleaned == "none":
        return generic_fallback
    return f"`{cleaned}`"


def _angle_pack(
    *,
    category: str,
    line_no: int,
    analogy: str,
    level: str,
    angle: str,
    theme_id: str = "cars",
    theme_name: str = "",
    line_code: str = "",
    expr_info: str = "",
    runtime_vars: str = "",
    trace_summary: str = "",
    error_message: str = "",
    expected_behavior: str = "",
    actual_result: str = "",
    secondary_issues: str = "",
    observation_facts: ObservationFacts | None = None,
) -> tuple[str, str]:
    """Return a genuinely distinct, code- & theme-grounded (hint, question) pair across 8 angles."""
    is_inter = level == "intermediate"
    tv = _theme_voice(theme_id, theme_name, analogy)
    theme_title = tv["title"]
    if angle == "observation":
        facts = observation_facts or ObservationFacts(
            printed_lines=0,
            last_printed="",
            stopped_at_line=line_no if category != "logic" else None,
            ended_with_error=category != "logic",
        )
        return build_symptom_observation(facts, level=level, theme_title=theme_title)
    expr_kv = _parse_kv_pairs(expr_info)
    var_kv = _parse_kv_pairs(runtime_vars)
    kind = expr_kv.get("kind", "")
    raw_line = line_code.strip() if line_code and line_code != "none" else ""
    code_ref = f"`{raw_line}`" if raw_line else f"line {line_no}"
    code_paren = f" (`{raw_line}`)" if raw_line else ""
    raw_expr = expr_kv.get("expr", "")
    expr_ref = f"`{raw_expr}`" if raw_expr and raw_expr != "none" else code_ref
    var_note = _format_var_prose(runtime_vars)
    trace_note = (
        f" Trace history showed {trace_summary}."
        if trace_summary and trace_summary != "none"
        else ""
    )
    multi_note = (
        f" Solve line {line_no} first, then check {secondary_issues.split(';')[0].strip()}."
        if secondary_issues and secondary_issues != "none"
        else ""
    )

    if category == "boundary" or kind == "division":
        raw_div = expr_kv.get("divisor", "")
        divisor_name = raw_div if raw_div else "the divisor"
        div_ref = _tok(raw_div, "the divisor")
        divisor_val = var_kv.get(divisor_name, "0") if divisor_name in var_kv else "0"
        if is_inter:
            table: dict[str, tuple[str, str]] = {
                "observation": (
                    f"In this {theme_title} check, line {line_no} ({expr_ref}) triggers a "
                    f"{tv['gate']} halt because {div_ref} evaluates to {divisor_val}{var_note}.",
                    f"Which expression on line {line_no} feeds {div_ref} at runtime?",
                ),
                "concept": (
                    f"Think of {analogy} in {theme_title}: division in {expr_ref} requires a "
                    f"non-zero divisor invariant on {div_ref} (ZeroDivisionError boundary check).",
                    f"What precondition must hold on {div_ref} before {expr_ref} runs?",
                ),
                "targeted_direction": (
                    f"Trace {div_ref} backwards from line {line_no} to its assignment{var_note}."
                    f"{multi_note}",
                    f"Where is {div_ref} bound or updated before reaching line {line_no}?",
                ),
                "micro_example": (
                    "In a tiny check like `d = 0; rate = 10 / d`, ZeroDivisionError fires on "
                    "the division statement, not the assignment.",
                    "Why does Python allow assigning zero earlier and fail only at the division?",
                ),
                "trace_table": (
                    f"Build a trace table for {expr_ref}{var_note} comparing zero and non-zero "
                    f"divisor inputs.{trace_note}",
                    f"In your trace table, which row makes {div_ref} violate the invariant?",
                ),
                "new_analogy": (
                    f"Using {analogy} from {theme_title}: splitting across zero {tv['slot_unit']}s "
                    f"triggers a {tv['gate']}.",
                    f"What should happen in your control flow when {div_ref} equals 0?",
                ),
                "smaller_question": (
                    f"Zoom solely into {div_ref} on the right side of {expr_ref} (line {line_no}).",
                    f"Can {div_ref} become 0 from input, an empty sequence, or earlier code?",
                ),
                "restate": (
                    f"In short: line {line_no} evaluates {expr_ref} without guarding the zero "
                    "boundary case.",
                    f"What condition on {div_ref} keeps line {line_no} safe when it is 0?",
                ),
            }
        else:
            table = {
                "observation": (
                    f"Using the {theme_title} analogy, on line {line_no} ({expr_ref}) Python tried "
                    f"to divide by {div_ref} when its value was {divisor_val}{var_note}.",
                    f"Look at line {line_no}: what number is inside {div_ref} right after the "
                    "division sign?",
                ),
                "concept": (
                    f"Just like {analogy} in {theme_title}, dividing by 0 causes a "
                    f"`ZeroDivisionError` — {expr_ref} fails whenever {div_ref} is 0.",
                    f"What value is stored in {div_ref} right before line {line_no} runs?",
                ),
                "targeted_direction": (
                    f"Read the lines above line {line_no} to see how {div_ref} got the value "
                    f"{divisor_val}.{multi_note}",
                    f"Which earlier line gave {div_ref} that zero value?",
                ),
                "micro_example": (
                    f"In our {theme_title} world, imagine {tv['div_example']} — Python cannot "
                    f"divide when {div_ref} is 0.",
                    f"With 0 active {tv['slot_unit']}s, what should your code do before dividing?",
                ),
                "trace_table": (
                    f"Write down each variable's value line by line until line {line_no}"
                    f"{var_note}.{trace_note}",
                    f"Right before {expr_ref} runs on line {line_no}, what are the left and right "
                    "values?",
                ),
                "new_analogy": (
                    f"Think of {analogy} in {theme_title}: a {tv['gate']} stops unsafe work before "
                    "dividing by zero.",
                    f"What check on {div_ref} should pass before line {line_no} runs?",
                ),
                "smaller_question": (
                    f"Look strictly at {div_ref} inside {expr_ref} on line {line_no}.",
                    f"When {div_ref} is zero versus non-zero, which path should your program take?",
                ),
                "restate": (
                    f"Put simply: line {line_no} stops with ZeroDivisionError because {div_ref} "
                    f"holds {divisor_val}.",
                    f"What should your program print or return when {div_ref} is 0?",
                ),
            }
        return table.get(angle, table["observation"])

    if kind == "key":
        raw_cont = expr_kv.get("container", "")
        raw_key = expr_kv.get("key_expr", "")
        cont_ref = _tok(raw_cont, "the dictionary")
        key_ref = _tok(raw_key, "that key")
        known_keys = expr_kv.get("known_keys", "existing keys")
        known_note = (
            f" (existing keys: {known_keys})" if known_keys and known_keys != "unknown" else ""
        )
        table = {
            "observation": (
                f"In this {theme_title} lookup on line {line_no}{code_paren}, checking {cont_ref} "
                f"for {key_ref} raised `KeyError` like an unlisted entry in a "
                f"{tv['key_book']}{known_note}.",
                f"Is {key_ref} stored inside {cont_ref} before line {line_no} runs?",
            ),
            "concept": (
                f"Like {analogy} in {theme_title}, bracket lookup on {cont_ref} raises `KeyError` "
                "if that exact key is missing.",
                f"What is the difference between direct bracket lookup and a safe lookup on "
                f"{cont_ref}?",
            ),
            "targeted_direction": (
                f"Compare {key_ref} on line {line_no} with the keys inside {cont_ref}{var_note}."
                f"{multi_note}",
                f"Which keys exist in {cont_ref}, and does {key_ref} match any of them?",
            ),
            "micro_example": (
                f"In {theme_title}, looking up a missing label in a small {tv['key_book']} "
                "triggers a `KeyError` right away.",
                f"How should your code respond when {cont_ref} does not have {key_ref}?",
            ),
            "trace_table": (
                f"List every key in {cont_ref} next to {key_ref} on line {line_no}.{trace_note}",
                f"In your trace, why is {key_ref} missing when line {line_no} runs?",
            ),
            "new_analogy": (
                f"Think of {analogy} in {theme_title}: asking for {key_ref} when only "
                f"{known_keys} exist finds no match.",
                f"What fallback check makes {cont_ref} safe for missing keys?",
            ),
            "smaller_question": (
                f"Look strictly at {key_ref} on line {line_no}.",
                f"Does {key_ref} belong in {cont_ref}, or does it need a default check?",
            ),
            "restate": (
                f"In short: {cont_ref} does not contain key {key_ref} on line {line_no}.",
                f"How can line {line_no} avoid crashing when {key_ref} is missing?",
            ),
        }
        return table.get(angle, table["observation"])

    if category == "indexing":
        raw_cont = expr_kv.get("container", "")
        raw_idx = expr_kv.get("index_expr", "")
        cont_ref = _tok(raw_cont, "the sequence")
        idx_ref = _tok(raw_idx, "that index")
        loop_var = expr_kv.get("loop_var", "")
        loop_iter = expr_kv.get("loop_iter", "")
        loop_note = f" inside loop `{loop_var} in {loop_iter}`" if loop_var and loop_iter else ""
        if is_inter:
            inter_table: dict[str, tuple[str, str]] = {
                "observation": (
                    f"In {theme_title}, line {line_no} ({expr_ref}) raises `IndexError` on "
                    f"{cont_ref} with offset {idx_ref}{var_note}.",
                    f"On the failing step of line {line_no}, what value does {idx_ref} reach "
                    f"relative to {cont_ref}'s length?",
                ),
                "concept": (
                    f"Like {analogy} in {theme_title}, zero-based indexing restricts {cont_ref} "
                    "offsets to 0..N-1 (`IndexError`).",
                    f"What invariant guarantees {idx_ref} stays strictly within {cont_ref}?",
                ),
                "targeted_direction": (
                    f"Trace {idx_ref} on {cont_ref}{loop_note} on the final step.{multi_note}",
                    f"When {idx_ref} reaches its max, what slot in {cont_ref} does it read?",
                ),
                "micro_example": (
                    "For a 2-item list `[10, 20]`, valid positions are 0 and 1 — reading index 2 "
                    "raises `IndexError`.",
                    "For a 2-item sequence, what is the largest valid position?",
                ),
                "trace_table": (
                    f"Track {idx_ref} against the length of {cont_ref} up to "
                    f"line {line_no}.{trace_note}",
                    f"Which step crosses the upper bound of {cont_ref}?",
                ),
                "new_analogy": (
                    f"Using {analogy} in {theme_title}: stepping to {idx_ref} reaches past the "
                    f"last {tv['slot_unit']}.",
                    f"Which index is the last safe boundary for {cont_ref} on line {line_no}?",
                ),
                "smaller_question": (
                    f"Focus solely on {idx_ref} on line {line_no}.",
                    f"Why does {idx_ref} reach or exceed the size of {cont_ref}?",
                ),
                "restate": (
                    f"In short: line {line_no} steps past the end of {cont_ref}.",
                    f"How can you keep {idx_ref}{loop_note} inside valid positions?",
                ),
            }
            return inter_table.get(angle, inter_table["observation"])
        table = {
            "observation": (
                f"In {theme_title}, line {line_no}{code_paren} raises `IndexError` because Python "
                f"tried to open {tv['slot_unit']} {idx_ref} in {cont_ref}, which does not exist"
                f"{var_note}.",
                f"How many items are in {cont_ref}, and what position number is {idx_ref} on line "
                f"{line_no}?",
            ),
            "concept": (
                f"Like {analogy} in {theme_title}, {cont_ref} positions start at 0, "
                "so a 4-item list stops at position 3 (`IndexError`).",
                f"What is the highest valid position number inside {cont_ref}?",
            ),
            "targeted_direction": (
                f"Watch what value {idx_ref} holds on line {line_no}{loop_note} on its final step."
                f"{multi_note}",
                f"What exact number does {idx_ref} turn into right when line {line_no} stops?",
            ),
            "micro_example": (
                f"Imagine {theme_title} with 2 {tv['slot_unit']}s numbered 0 and 1 — asking for "
                "position 2 steps past the end.",
                f"Comparing {cont_ref} to 2 {tv['slot_unit']}s, why is {idx_ref} too large on line "
                f"{line_no}?",
            ),
            "trace_table": (
                f"Write down {idx_ref} alongside `len({cont_ref})` at each step.{trace_note}",
                f"At which step does {idx_ref} go past the last item?",
            ),
            "new_analogy": (
                f"Think of {analogy} in {theme_title}: stepping to {idx_ref} reaches past the last "
                f"occupied {tv['slot_unit']} of {cont_ref}.",
                f"How can you stop {idx_ref} one step earlier?",
            ),
            "smaller_question": (
                f"Look only at {idx_ref} inside square brackets on line {line_no}.",
                f"What number goes too far for {cont_ref}?",
            ),
            "restate": (
                f"Put simply: line {line_no} hits `IndexError` because {idx_ref} steps past the "
                f"end of {cont_ref}.",
                f"What limit on {idx_ref} keeps every lookup inside {cont_ref}?",
            ),
        }
        return table.get(angle, table["observation"])

    if category == "syntax":
        s_detail = expr_kv.get("syntax_detail", "invalid_syntax")
        detail_msg = expr_kv.get("detail_msg", error_message or "Syntax structure invalid")
        table = {
            "observation": (
                f"In {theme_title}, Python's parser stopped at line {line_no}{code_paren} with a "
                f"`SyntaxError`: {detail_msg}.",
                f"Look closely at line {line_no}{code_paren}: what character or spacing looks "
                "missing or mismatched?",
            ),
            "concept": (
                f"Just like a {tv['gate']} rule ({analogy}) in {theme_title}, headers like `if` "
                "and `for` end with `:` and comparisons use `==` (`SyntaxError`).",
                f"Which Python syntax rule does line {line_no} break?",
            ),
            "targeted_direction": (
                f"Inspect line {line_no}{code_paren} and the line just above it for missing "
                f"punctuation or indentation.{multi_note}",
                f"Near the end or middle of line {line_no}, which symbol is incomplete?",
            ),
            "micro_example": (
                f"Like sending an unfinished signal in {theme_title}, Python cannot parse open "
                "quotes, parentheses, or headers before running.",
                f"Reading line {line_no} character by character, where does punctuation pause?",
            ),
            "trace_table": (
                f"Scan line {line_no} from left to right and match every opener with its closer.",
                "Which header keyword, quote, or bracket lacks its partner?",
            ),
            "new_analogy": (
                f"Like {analogy} in {theme_title}: a missing latch on line {line_no} halts "
                "everything before start.",
                f"What single punctuation or indentation fix makes line {line_no} valid Python?",
            ),
            "smaller_question": (
                f"Look only at line {line_no}{code_paren}.",
                f"Is `{s_detail}` pointing to a missing colon, quote, parenthesis, or indentation?",
            ),
            "restate": (
                f"Put simply: Python cannot start running until line {line_no} is grammatically "
                "closed (`SyntaxError`).",
                f"Reading line {line_no} aloud, what small mark completes it?",
            ),
        }
        return table.get(angle, table["observation"])

    if category == "scope":
        raw_missing = expr_kv.get("missing_name", "")
        miss_ref = _tok(raw_missing, "that variable name")
        suggestion = expr_kv.get("suggestion", "none")
        defined_names = expr_kv.get("defined_names", "none").replace("|", ", ")
        hint_match = (
            f" Earlier names defined in scope include: {defined_names}."
            if defined_names and defined_names != "none"
            else ""
        )
        typo_clue = (
            f" Notice how close {miss_ref} is in spelling to another defined name."
            if suggestion and suggestion != "none"
            else ""
        )
        table = {
            "observation": (
                f"In this {theme_title} run, line {line_no}{code_paren} raises `NameError` because "
                f"{miss_ref} is not listed in this scope's {tv['key_book']}.{hint_match}",
                f"Where in your program was {miss_ref} supposed to be created before line "
                f"{line_no}?",
            ),
            "concept": (
                f"Like {analogy} in {theme_title}, a name such as {miss_ref} must be spelled "
                "identically and assigned before it is used (`NameError`).",
                f"Was {miss_ref} misspelled, assigned later, or created inside a function?",
            ),
            "targeted_direction": (
                f"Compare every letter of {miss_ref} on line {line_no} with earlier assignments"
                f"{typo_clue}{multi_note}",
                f"Do your earlier variable names match {miss_ref} letter-for-letter in the same "
                "scope?",
            ),
            "micro_example": (
                "Setting `score = 10` and later reading `scroe` raises `NameError` because Python "
                "treats different spellings as separate names.",
                f"Does {miss_ref} match one of the names already defined earlier?",
            ),
            "trace_table": (
                f"List which variables exist globally vs. inside functions before line {line_no}"
                f"{trace_note}.",
                f"When execution reaches line {line_no}, where does that value live?",
            ),
            "new_analogy": (
                f"Think of {analogy} in {theme_title}: asking for {miss_ref} searches for a label "
                f"kept in a {tv['room']} or spelled differently.",
                f"Should {miss_ref} match an earlier spelling, be initialized first, or be "
                "returned from a function?",
            ),
            "smaller_question": (
                f"Check only {miss_ref} on line {line_no}.",
                f"Is {miss_ref} a spelling mismatch with earlier code or defined too late?",
            ),
            "restate": (
                f"In short: Python hits `NameError` on line {line_no} with no variable named "
                f"{miss_ref}.",
                f"How can you make {miss_ref}'s value available and matching on line {line_no}?",
            ),
        }
        return table.get(angle, table["observation"])

    if category == "type":
        left = expr_kv.get("left", "")
        left_t = expr_kv.get("left_type", "")
        right = expr_kv.get("right", "")
        right_t = expr_kv.get("right_type", "")
        op = expr_kv.get("op", "")
        target = expr_kv.get("target", "")
        target_t = expr_kv.get("target_type", "")
        attr = expr_kv.get("attr", "")
        call_func = expr_kv.get("call_func", "")
        if left and right:
            type_desc = f"`{left}` ({left_t}) `{op}` `{right}` ({right_t})"
        elif target and attr:
            type_desc = f"calling `.{attr}()` on `{target}` ({target_t})"
        elif call_func:
            type_desc = f"calling `{call_func}(...)`"
        else:
            type_desc = f"line {line_no}{code_paren}"

        if is_inter:
            inter_type_table: dict[str, tuple[str, str]] = {
                "observation": (
                    f"In {theme_title}, line {line_no}{code_paren} triggers `TypeError` in "
                    f"{type_desc}{var_note}.",
                    f"What exact Python data type does each operand hold on line {line_no}?",
                ),
                "concept": (
                    f"Like {analogy} in {theme_title}, Python checks strict type contracts on "
                    f"{code_ref} (`str`, `int`, `list`, `tuple`, `NoneType`).",
                    f"Which value in {type_desc} needs a compatible type before line {line_no} "
                    "runs?",
                ),
                "targeted_direction": (
                    f"Trace where each value in {code_ref} was assigned or returned above line "
                    f"{line_no}.{multi_note}",
                    f"In {type_desc}, which side violates the expected type contract?",
                ),
                "micro_example": (
                    "Combining incompatible types like `'A' + 1` or calling `.append()` on a "
                    "non-list object raises `TypeError` or `AttributeError`.",
                    f"Which conversion aligns the types on line {line_no}?",
                ),
                "trace_table": (
                    f"Record `(value, type(value))` for every name on line {line_no}.{trace_note}",
                    f"Which entry clashes with the operation on line {line_no}?",
                ),
                "new_analogy": (
                    f"Think of {analogy} in {theme_title}: mismatching parts triggers a "
                    f"{tv['gate']}.",
                    f"What type conversion aligns the values before line {line_no}?",
                ),
                "smaller_question": (
                    f"Focus strictly on the single operation on line {line_no}{code_paren}.",
                    "What type does Python expect there, and what type did your variable hold?",
                ),
                "restate": (
                    f"In short: line {line_no}{code_paren} fails due to a data type mismatch.",
                    "What conversion or structure change makes the types compatible?",
                ),
            }
            return inter_type_table.get(angle, inter_type_table["observation"])

        err_low = f"{error_message} {raw_line}".lower()
        mentions_tuple = "tuple" in err_low
        mentions_none = "none" in err_low
        real_term_label = (
            "ValueError"
            if "valueerror" in err_low
            else "AttributeError"
            if "attributeerror" in err_low
            else "TypeError"
        )
        plain_side_note = (
            "holds an empty value"
            if mentions_none
            else "is a fixed sequence"
            if mentions_tuple
            else "is text instead of a number (or vice versa)"
        )
        table = {
            "observation": (
                f"In {theme_title}, line {line_no}{code_paren} raised `{real_term_label}` in "
                f"{type_desc}{var_note}.",
                f"What kind of data (text or number) is stored on each side of line {line_no}?",
            ),
            "concept": (
                f"Like {analogy} in {theme_title}, Python keeps text and numbers separate — mixing "
                f"them triggers `{real_term_label}`.",
                f"Which value on line {line_no} needs converting before it runs?",
            ),
            "targeted_direction": (
                f"Look at the lines above line {line_no} to see how each value on line "
                f"{line_no}{code_paren}{var_note} was created.{multi_note}",
                f"On line {line_no}, which side {plain_side_note}?",
            ),
            "micro_example": (
                f"In {theme_title}, joining `'Score: '` directly with a number `5` causes "
                f"`{real_term_label}` unless both sides match.",
                f"How can you make both pieces on line {line_no} match the same type?",
            ),
            "trace_table": (
                f"Write down each value and whether it is text or a number right before line "
                f"{line_no}.{trace_note}",
                f"Which item on line {line_no} clashes with the rest?",
            ),
            "new_analogy": (
                f"Think of {analogy} in {theme_title}: sending mismatched parts trips the "
                f"{tv['gate']}.",
                f"What small conversion lets line {line_no} handle both sides smoothly?",
            ),
            "smaller_question": (
                f"Look strictly at line {line_no}{code_paren}.",
                "Which value needs changing between text and number?",
            ),
            "restate": (
                f"Put simply: line {line_no} hits `{real_term_label}` because the two sides do "
                "not match.",
                f"What conversion makes both sides compatible before line {line_no} runs?",
            ),
        }
        return table.get(angle, table["observation"])

    if category in {"loop", "logic"}:
        clue = expr_kv.get("logic_clue", "value_mismatch")
        raw_tvar = expr_kv.get("target_var", "")
        tvar_ref = _tok(raw_tvar, "the result")
        clue_msg = (
            f"Notice {code_ref} runs inside the loop, resetting {tvar_ref} on every turn."
            if clue == "reset_in_loop"
            else f"Notice {code_ref} exits during the loop before remaining iterations finish."
            if clue == "early_return_in_loop"
            else f"Notice line {line_no}{code_paren} evaluates without crashing yet produces a "
            "different outcome than expected."
        )
        table = {
            "observation": (
                f"Using the {theme_title} analogy, the program finishes without crashing, yet line "
                f"{line_no}{code_paren} steers the outcome off course.",
                f"What value does {tvar_ref} hold on line {line_no} compared to what you expected?",
            ),
            "concept": (
                f"Like {analogy} in {theme_title}, {clue_msg}",
                f"What state or condition around line {line_no} breaks your expected result?",
            ),
            "targeted_direction": (
                f"Compare {tvar_ref} just before versus just after line {line_no} executes"
                f"{var_note}.{multi_note}",
                f"On line {line_no}, does {tvar_ref} overwrite earlier progress or test the wrong "
                "condition?",
            ),
            "micro_example": (
                "Walking through just 2 small inputs in hand trace makes branch or loop "
                "mistakes show up quickly.",
                "With 2 tiny inputs, at which step does the result diverge from expected?",
            ),
            "trace_table": (
                f"Trace {tvar_ref} row by row through line {line_no}.{trace_note}",
                "In your trace table, which row loses or flips the intended value?",
            ),
            "new_analogy": (
                f"Think of {analogy} in {theme_title}: clearing a counter at every checkpoint "
                "erases earlier work.",
                f"Which part around line {line_no} belongs before the loop or needs another check?",
            ),
            "smaller_question": (
                f"Look only at line {line_no}{code_paren}.",
                "What does that expression compute on the second step?",
            ),
            "restate": (
                f"Put simply: line {line_no} runs without crashing, so the logic updates or tests "
                "state differently than intended.",
                "How would moving initialization or adjusting that condition fix the output?",
            ),
        }
        return table.get(angle, table["observation"])

    # Runtime / general fallback grounded cleanly without template leakage
    err_note = f" ({error_message[:70]})" if error_message else ""
    table = {
        "observation": (
            f"In {theme_title}, line {line_no}{code_paren} stopped with a runtime issue{err_note}"
            f"{var_note}.",
            f"What value on line {line_no} triggers that failure?",
        ),
        "concept": (
            f"Like {analogy} in {theme_title}, examine the rule triggered on line {line_no}"
            f"{err_note}.",
            f"Which precondition fails when line {line_no} executes?",
        ),
        "targeted_direction": (
            f"Trace variable state immediately before line {line_no}{code_paren}.{multi_note}",
            f"Which variable enters line {line_no} in an unexpected state?",
        ),
        "micro_example": (
            f"Run a minimal 2-line mental test isolating line {line_no} with small values.",
            f"Under a small input, what makes line {line_no} pass cleanly vs. fail?",
        ),
        "trace_table": (
            f"Build a step-by-step table of variables leading into line {line_no}.{trace_note}",
            f"Which row of your trace breaks right before line {line_no} fails?",
        ),
        "new_analogy": (
            f"Using {analogy} in {theme_title}: line {line_no} stops because an earlier guard "
            "is missing.",
            f"What base case or guard before line {line_no} keeps execution safe?",
        ),
        "smaller_question": (
            f"Focus solely on line {line_no}{code_paren}.",
            f"Which piece of line {line_no} evaluates right when Python stops?",
        ),
        "restate": (
            f"In short: execution reaches line {line_no} and hits a runtime boundary{err_note}.",
            f"What small check or base condition prevents line {line_no} from failing?",
        ),
    }
    return table.get(angle, table["observation"])


class DemoLLMProvider(LLMProvider):
    """Demo/local code-aware adapter: flags is_demo_replay=True only on scripted inputs."""

    provider_name = "demo"

    def __init__(self, model: str = "demo-replay-v1", is_scripted: bool = True) -> None:
        self.model = model
        self.is_scripted = is_scripted

    def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        json_mode: bool = True,
    ) -> LLMResult:
        lower = user_prompt.lower()
        level = _extract_field(user_prompt, "Learner level:", "beginner").lower()
        angle = _extract_field(user_prompt, "Hint angle:", "observation").lower()
        theme_id = _extract_field(user_prompt, "Theme id:", "cars").lower()
        theme_name = _extract_field(user_prompt, "Theme name:", "")
        analogy = _extract_field(user_prompt, "Theme analogy:", "numbered slots")
        tb_line = _extract_error_line(user_prompt)
        sandbox_err_type = _extract_field(user_prompt, "Sandbox error_type:", "none").lower()
        sandbox_err_msg = _extract_field(user_prompt, "Sandbox error_message:", "")
        line_code = _extract_field(user_prompt, "Failing line source:", "")
        expr_info = _extract_field(user_prompt, "Failing expression:", "")
        runtime_vars = _extract_field(user_prompt, "Runtime variable snapshot:", "")
        trace_summary = _extract_field(user_prompt, "Trace execution summary:", "")
        secondary_issues = _extract_field(user_prompt, "Secondary code issues:", "")
        answer_verdict = _extract_field(user_prompt, "Answer evaluation verdict:", "none").lower()
        answer_understood = _extract_field(user_prompt, "Answer understood:", "")
        answer_gap = _extract_field(user_prompt, "Answer gap:", "")
        answer_misconception = _extract_field(user_prompt, "Answer misconception:", "")
        expected_behavior = _extract_section(
            user_prompt, "Expected behaviour:\n", "\nActual execution result:"
        )
        actual_result = _extract_section(
            user_prompt, "Actual execution result:\n", "\n<<<UNTRUSTED_STUDENT_CODE>>>"
        )
        student_msg = _extract_section(
            user_prompt, "<<<UNTRUSTED_STUDENT_MESSAGE>>>", "<<<END_UNTRUSTED_STUDENT_MESSAGE>>>"
        )
        observation_facts = parse_observation_facts(user_prompt)
        line_no = tb_line or 1

        if sandbox_err_type in {"syntaxerror", "indentationerror", "taberror"}:
            category = "syntax"
            location = f"line {line_no}"
            explanation = "Python could not parse the statement structure on the flagged line."
            confidence = 0.90
            ref_fix = ""
        elif sandbox_err_type in {"zerodivisionerror", "overflowerror"}:
            category = "boundary"
            location = f"division on line {line_no}"
            explanation = (
                f"On line {line_no}, the denominator evaluates to zero before division executes."
            )
            confidence = 0.93
            ref_fix = ""
        elif sandbox_err_type == "indexerror":
            category = "indexing"
            location = "numbers[i+1]" if "numbers[i+1]" in lower else f"line {line_no}"
            explanation = "The sequence index steps past the valid range on the failing line."
            confidence = 0.94
            ref_fix = (
                "numbers = [10, 20, 30, 40]\n"
                "for i in range(len(numbers) - 1):\n"
                "    print(numbers[i+1])"
                if "numbers[i+1]" in lower and "10, 20, 30, 40" in lower
                else ""
            )
        elif sandbox_err_type == "keyerror":
            category = "indexing"
            location = f"line {line_no}"
            explanation = "A dictionary key lookup failed because that key is not present."
            confidence = 0.90
            ref_fix = ""
        elif sandbox_err_type in {"typeerror", "valueerror", "attributeerror"}:
            category = "type"
            location = f"line {line_no}"
            explanation = "An operation received an incompatible value or object type."
            confidence = 0.88
            ref_fix = ""
        elif sandbox_err_type in {"nameerror", "unboundlocalerror"}:
            category = "scope"
            location = f"line {line_no}"
            explanation = "A variable name is referenced before assignment in the current scope."
            confidence = 0.89
            ref_fix = ""
        elif sandbox_err_type != "none":
            category = "runtime"
            location = f"line {line_no}"
            explanation = f"The traceback points to an assumption mismatch on line {line_no}."
            confidence = 0.82
            ref_fix = ""
        elif "logic_clue=reset_in_loop" in expr_info or (
            "total = 0" in lower and "prices" in lower and "sum" not in sandbox_err_type
        ):
            category = "loop"
            location = f"loop reset on line {line_no}"
            explanation = (
                "An accumulator variable resets inside the loop instead of keeping "
                "a running total."
            )
            confidence = 0.91
            ref_fix = (
                "prices = [5, 10, 15]\ntotal = 0\nfor p in prices:\n    total += p\nprint(total)"
                if "total = 0" in lower and "prices" in lower
                else ""
            )
        elif "syntaxerror" in lower or "indentationerror" in lower:
            category = "syntax"
            location = f"line {line_no}"
            explanation = "Python could not parse the statement structure on the flagged line."
            confidence = 0.88
            ref_fix = ""
        elif "zerodivisionerror" in lower:
            category = "boundary"
            location = f"division on line {line_no}"
            explanation = (
                f"On line {line_no}, the denominator evaluates to zero before division executes."
            )
            confidence = 0.92
            ref_fix = ""
        elif "indexerror" in lower:
            category = "indexing"
            location = f"line {line_no}"
            explanation = "A sequence lookup exceeded valid index bounds."
            confidence = 0.90
            ref_fix = ""
        elif "keyerror" in lower:
            category = "indexing"
            location = f"line {line_no}"
            explanation = "A dictionary key lookup failed because that key is not present."
            confidence = 0.89
            ref_fix = ""
        elif "typeerror" in lower or "valueerror" in lower or "attributeerror" in lower:
            category = "type"
            location = f"line {line_no}"
            explanation = "An operation received an incompatible value or object type."
            confidence = 0.86
            ref_fix = ""
        elif "nameerror" in lower or "unboundlocalerror" in lower:
            category = "scope"
            location = f"line {line_no}"
            explanation = "A variable name is referenced before assignment in the current scope."
            confidence = 0.87
            ref_fix = ""
        elif "sandbox error_type: none" in lower:
            category = "logic"
            location = f"line {line_no}"
            explanation = (
                "The code runs without crashing, so a condition or expression produces the wrong "
                "value."
            )
            confidence = 0.82
            ref_fix = ""
        else:
            category = "runtime"
            location = f"line {line_no}"
            explanation = f"The traceback points to an assumption mismatch on line {line_no}."
            confidence = 0.78
            ref_fix = ""

        hint_core, question = _angle_pack(
            category=category,
            line_no=line_no,
            analogy=analogy,
            level=level,
            angle=angle,
            theme_id=theme_id,
            theme_name=theme_name,
            line_code=line_code,
            expr_info=expr_info,
            runtime_vars=runtime_vars,
            trace_summary=trace_summary,
            error_message=sandbox_err_msg,
            expected_behavior=expected_behavior,
            actual_result=actual_result,
            secondary_issues=secondary_issues,
            observation_facts=observation_facts,
        )
        adapt_lead = _adapt_to_learner_reply(
            student_msg=student_msg,
            line_no=line_no,
            category=category,
            verdict=answer_verdict,
            understood=answer_understood,
            gap=answer_gap,
            misconception=answer_misconception,
        )
        # Level 1 stays symptom-only: no learner-reply adaptation that could name a cause.
        full_hint = (
            f"{adapt_lead} {hint_core}".strip()
            if adapt_lead and angle != "observation"
            else hint_core
        )

        payload: dict[str, Any] = {
            "issue_category": category,
            "suspected_line": line_no,
            "suspected_location": location,
            "explanation": explanation,
            "confidence": confidence,
            "reference_fix": ref_fix,
            "hint": full_hint,
            "question": question,
        }
        raw = json.dumps(payload) if json_mode else full_hint
        return LLMResult(
            raw_text=raw,
            provider=self.provider_name,
            model=self.model,
            is_demo_replay=self.is_scripted,
        )


class GeminiLLMProvider(LLMProvider):
    """Google Gemini API adapter via REST (httpx)."""

    provider_name = "gemini"

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash") -> None:
        self.api_key = api_key
        self.model = model

    def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        json_mode: bool = True,
    ) -> LLMResult:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        )
        gen_cfg: dict[str, Any] = {"temperature": temperature}
        if json_mode:
            gen_cfg["responseMimeType"] = "application/json"
        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": gen_cfg,
        }
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(url, params={"key": self.api_key}, json=body)
            resp.raise_for_status()
            data = resp.json()
        text = (
            data.get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "")
        )
        return LLMResult(raw_text=str(text), provider=self.provider_name, model=self.model)


class OpenAILLMProvider(LLMProvider):
    """OpenAI / OpenAI-compatible chat completions adapter."""

    provider_name = "openai"

    def __init__(
        self,
        api_key: str,
        model: str = "gpt-4o-mini",
        base_url: str = "https://api.openai.com/v1",
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")

    def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        json_mode: bool = True,
    ) -> LLMResult:
        body: dict[str, Any] = {
            "model": self.model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self.api_key}"}
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(f"{self.base_url}/chat/completions", headers=headers, json=body)
            resp.raise_for_status()
            data = resp.json()
        text = data["choices"][0]["message"]["content"]
        return LLMResult(raw_text=str(text), provider=self.provider_name, model=self.model)


class AnthropicLLMProvider(LLMProvider):
    """Anthropic Messages API adapter."""

    provider_name = "anthropic"

    def __init__(self, api_key: str, model: str = "claude-3-5-haiku-latest") -> None:
        self.api_key = api_key
        self.model = model

    def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        json_mode: bool = True,
    ) -> LLMResult:
        prompt = (
            f"{user_prompt}\n\nRespond with a valid JSON object only." if json_mode else user_prompt
        )
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
        }
        body = {
            "model": self.model,
            "max_tokens": 800,
            "temperature": temperature,
            "system": system_prompt,
            "messages": [{"role": "user", "content": prompt}],
        }
        with httpx.Client(timeout=20.0) as client:
            resp = client.post("https://api.anthropic.com/v1/messages", headers=headers, json=body)
            resp.raise_for_status()
            data = resp.json()
        blocks = data.get("content", [])
        text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict))
        return LLMResult(raw_text=text, provider=self.provider_name, model=self.model)


class ResilientAIProvider(LLMProvider):
    """Calls a configured live AI model first and falls back cleanly on API errors."""

    def __init__(self, primary: LLMProvider, fallback: LLMProvider) -> None:
        self.primary = primary
        self.fallback = fallback
        self.provider_name = primary.provider_name
        self.model = getattr(primary, "model", "unknown")

    def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        json_mode: bool = True,
    ) -> LLMResult:
        try:
            return self.primary.generate(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                json_mode=json_mode,
            )
        except Exception as exc:
            res = self.fallback.generate(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                json_mode=json_mode,
            )
            return res.model_copy(
                update={"used_fallback": True, "fallback_reason": str(exc)[:180]}
            )


def get_llm_provider(settings: Settings | None = None) -> LLMProvider:
    """Instantiate the configured LLM adapter, falling back to DemoLLMProvider."""
    cfg = settings or get_settings()
    choice = cfg.llm_provider.strip().lower()
    if cfg.demo_mode or choice == "demo":
        return DemoLLMProvider(is_scripted=True)
    if choice == "gemini" and cfg.gemini_api_key:
        return GeminiLLMProvider(api_key=cfg.gemini_api_key, model=cfg.llm_model)
    if choice == "openai" and cfg.openai_api_key:
        return OpenAILLMProvider(
            api_key=cfg.openai_api_key,
            model=cfg.llm_model,
            base_url=cfg.openai_base_url,
        )
    if choice == "anthropic" and cfg.anthropic_api_key:
        return AnthropicLLMProvider(api_key=cfg.anthropic_api_key, model=cfg.llm_model)
    return DemoLLMProvider(is_scripted=False)


def _resolve_model_for_provider(choice: str, configured_model: str) -> str:
    """Resolve model name cleanly so mismatched defaults don't break OpenAI/Anthropic calls."""
    model = configured_model.strip()
    if choice == "openai":
        if not model or model.startswith("gemini") or model.startswith("claude"):
            return "gpt-4o-mini"
        return model
    if choice == "anthropic":
        if not model or model.startswith("gemini") or model.startswith("gpt"):
            return "claude-3-5-haiku-latest"
        return model
    return model or "gemini-2.5-flash"


def get_live_ai_provider(settings: Settings | None = None) -> LLMProvider | None:
    """Return configured real external AI model provider, or None if no key is configured."""
    cfg = settings or get_settings()
    choice = cfg.llm_provider.strip().lower()
    if choice == "gemini":
        if cfg.gemini_api_key:
            return GeminiLLMProvider(
                api_key=cfg.gemini_api_key,
                model=_resolve_model_for_provider("gemini", cfg.llm_model),
            )
        return None
    if choice == "openai":
        if cfg.openai_api_key:
            return OpenAILLMProvider(
                api_key=cfg.openai_api_key,
                model=_resolve_model_for_provider("openai", cfg.llm_model),
                base_url=cfg.openai_base_url,
            )
        return None
    if choice == "anthropic":
        if cfg.anthropic_api_key:
            return AnthropicLLMProvider(
                api_key=cfg.anthropic_api_key,
                model=_resolve_model_for_provider("anthropic", cfg.llm_model),
            )
        return None
    # If LLM_PROVIDER=demo (or unset) yet a live key was supplied, honor it for non-demo inputs.
    if cfg.gemini_api_key:
        return GeminiLLMProvider(
            api_key=cfg.gemini_api_key,
            model=_resolve_model_for_provider("gemini", cfg.llm_model),
        )
    if cfg.openai_api_key:
        return OpenAILLMProvider(
            api_key=cfg.openai_api_key,
            model=_resolve_model_for_provider("openai", cfg.llm_model),
            base_url=cfg.openai_base_url,
        )
    if cfg.anthropic_api_key:
        return AnthropicLLMProvider(
            api_key=cfg.anthropic_api_key,
            model=_resolve_model_for_provider("anthropic", cfg.llm_model),
        )
    return None


def describe_active_provider(settings: Settings | None = None) -> str:
    """Return concise human-readable description of the active LLM provider for startup logs."""
    cfg = settings or get_settings()
    live = get_live_ai_provider(cfg)
    if live is not None:
        return (
            f"Active LLM provider: {live.provider_name} "
            f"(model={getattr(live, 'model', 'unknown')}, demo_mode={cfg.demo_mode})"
        )
    return (
        f"Active LLM provider: local_template "
        f"(no live API key configured; configured={cfg.llm_provider}, demo_mode={cfg.demo_mode})"
    )


def get_llm_provider_for_input(
    settings: Settings | None = None,
    *,
    code: str = "",
    student_message: str = "",
) -> LLMProvider:
    """Use Demo Replay strictly on exact scripted inputs; otherwise prefer real AI model."""
    from app.services.demo_cache import is_scripted_demo_input

    cfg = settings or get_settings()
    scripted = cfg.demo_mode and is_scripted_demo_input(code, student_message)
    if scripted:
        return DemoLLMProvider(is_scripted=True)

    choice = cfg.llm_provider.strip().lower()
    primary: LLMProvider | None = None
    if choice == "gemini" and cfg.gemini_api_key:
        primary = GeminiLLMProvider(api_key=cfg.gemini_api_key, model=cfg.llm_model)
    elif choice == "openai" and cfg.openai_api_key:
        primary = OpenAILLMProvider(
            api_key=cfg.openai_api_key,
            model=cfg.llm_model,
            base_url=cfg.openai_base_url,
        )
    elif choice == "anthropic" and cfg.anthropic_api_key:
        primary = AnthropicLLMProvider(api_key=cfg.anthropic_api_key, model=cfg.llm_model)

    if primary is not None:
        return ResilientAIProvider(
            primary=primary,
            fallback=DemoLLMProvider(model="local-socratic-fallback", is_scripted=False),
        )
    return DemoLLMProvider(is_scripted=False)


LLM_CALL_STATS: dict[str, int] = {"ok": 0, "fallback": 0}
_SECRET_RE = re.compile(r"(key=|Bearer\s+|x-api-key[:=]\s*)[^\s'\"&]+", re.IGNORECASE)


def _redact(text: str) -> str:
    """Hide API keys that httpx puts into error messages (e.g. ?key=...)."""
    return _SECRET_RE.sub(r"\1[REDACTED]", text)


def reset_llm_call_stats() -> None:
    LLM_CALL_STATS["ok"] = 0
    LLM_CALL_STATS["fallback"] = 0


def generate_validated_json[TModel: BaseModel](
    provider: LLMProvider,
    schema: type[TModel],
    *,
    system_prompt: str,
    user_prompt: str,
    fallback: TModel,
    temperature: float = 0.2,
) -> tuple[TModel, LLMResult, bool]:
    """Call provider, validate against Pydantic schema, retry once, else return fallback."""
    last_result = LLMResult(
        raw_text="",
        provider=provider.provider_name,
        model=getattr(provider, "model", "unknown"),
        is_demo_replay=provider.provider_name == "demo",
    )
    for attempt in range(2):
        prompt = user_prompt
        if attempt == 1:
            prompt += "\n\nPrevious response was invalid JSON or failed schema validation. Retry."
        try:
            last_result = provider.generate(
                system_prompt=system_prompt,
                user_prompt=prompt,
                temperature=temperature,
                json_mode=True,
            )
            cleaned = last_result.raw_text.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.strip("`").removeprefix("json").strip()
            parsed = schema.model_validate_json(cleaned)
            LLM_CALL_STATS["ok"] += 1
            return parsed, last_result, False
        except Exception as exc:
            logger.warning(
                "LLM generation/validation attempt %d failed: %s", attempt + 1, _redact(str(exc))
            )
            continue
    LLM_CALL_STATS["fallback"] += 1
    return fallback, last_result, True
