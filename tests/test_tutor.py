"""Tests for Phase 2 tutor engine, solved detection, hidden-fix verification, and evals."""

from __future__ import annotations

import json
from typing import Any

from evals.run_evals import run_eval_suite

from app.services.llm import DemoLLMProvider, LLMProvider, LLMResult
from app.services.progress import select_hint_angle
from app.services.sandbox_client import SandboxClient
from app.services.tutor import (
    AttemptEvaluation,
    evaluate_attempt,
    run_tutor_turn,
    verify_reference_fix,
)
from runner.sandbox import parse_harness_markers


class _FakeSandboxClient(SandboxClient):
    """Deterministic fake runner client for unit-testing API/tutor logic without Docker."""

    def __init__(self, responses: dict[str, dict[str, Any]]) -> None:
        super().__init__(base_url="http://fake-runner", token="")
        self._responses = responses

    def run_code(
        self,
        *,
        code: str,
        stdin: str = "",
        timeout_seconds: float = 3.0,
        trace_mode: bool = False,
    ) -> dict[str, Any]:
        for key, val in self._responses.items():
            if key in code:
                return dict(val)
        return {
            "status": "ok",
            "exit_code": 0,
            "stdout": "",
            "stderr": "",
            "trace_steps": [],
        }


def test_parse_harness_markers_strips_markers_and_keeps_trace() -> None:
    raw = (
        '__TC_ERR__:{"type": "IndexError", "line": 3, "message": "list index out of range"}\n'
        '__TC_TRACE__:[{"event": "line", "line": 1, "vars": {"i": "0"}}]\n'
        "IndexError: list index out of range\n"
    )
    clean, err, trace = parse_harness_markers(raw)
    assert "__TC_ERR__" not in clean
    assert "__TC_TRACE__" not in clean
    assert "IndexError" in clean
    assert err == {"type": "IndexError", "line": 3, "message": "list index out of range"}
    assert len(trace) == 1


def test_logic_bug_not_marked_solved_just_because_exit_zero() -> None:
    buggy = "prices = [5, 10, 15]\nfor p in prices:\n    total = 0\n    total += p\nprint(total)"
    fixed = "prices = [5, 10, 15]\ntotal = 0\nfor p in prices:\n    total += p\nprint(total)"
    cases = [{"stdin": "", "expected_stdout": "30\n", "description": "sum is 30"}]

    res_bug = evaluate_attempt(code=buggy, test_cases=cases, demo_mode=True)
    assert res_bug.execution_status == "ok"
    assert res_bug.passed is False

    res_fix = evaluate_attempt(code=fixed, test_cases=cases, demo_mode=True)
    assert res_fix.passed is True


def test_verify_reference_fix_discards_failing_fix_and_lowers_confidence() -> None:
    class _BadFixLLM(LLMProvider):
        provider_name = "bad-fix"

        def generate(self, **kwargs: Any) -> LLMResult:
            payload = {
                "issue_category": "indexing",
                "suspected_line": 99,  # mismatched line
                "suspected_location": "loop",
                "explanation": "Bad guess",
                "confidence": 0.95,
                "reference_fix": "BROKEN_FIX",
                "hint": "Check the loop bounds carefully.",
                "question": "What is the last index?",
            }
            return LLMResult(raw_text=json.dumps(payload), provider="test", model="test")

    fake_runner = _FakeSandboxClient(
        {
            "BROKEN_FIX": {
                "status": "runtime_error",
                "exit_code": 1,
                "error_type": "NameError",
                "error_line": 1,
                "stderr": "NameError",
            },
            "numbers[i+1]": {
                "status": "runtime_error",
                "exit_code": 1,
                "error_type": "IndexError",
                "error_line": 3,
                "stderr": "IndexError on line 3",
            },
        }
    )
    assert (
        verify_reference_fix(
            reference_fix="BROKEN_FIX", sandbox_client=fake_runner, demo_mode=False
        )
        is False
    )

    turn = run_tutor_turn(
        code="numbers = [10]\nfor i in range(1):\n    print(numbers[i+1])",
        error_text="IndexError",
        provider=_BadFixLLM(),
        sandbox_client=fake_runner,
        demo_mode=False,
    )
    assert turn.reference_fix_verified is False
    assert turn.diagnosis.reference_fix == ""
    assert turn.diagnosis.suspected_line == 3
    assert turn.confidence <= 0.45
    assert turn.low_confidence is True
    assert "confidence" in turn.tutor_message.lower()


def test_unlimited_hint_rotation_above_level_4() -> None:
    angles = [select_hint_angle(lvl) for lvl in range(1, 11)]
    assert angles[:4] == ["observation", "concept", "targeted_direction", "micro_example"]
    assert angles[4:8] == ["trace_table", "new_analogy", "smaller_question", "restate"]
    assert angles[8:10] == ["trace_table", "new_analogy"]


def test_eval_suite_zero_leak_and_report() -> None:
    report = run_eval_suite(allow_docker_probe=False)
    assert report["golden_bugs_total"] >= 30
    assert report["heldout_bugs_total"] >= 20
    # Offline template provider + mocked sandbox: accuracy must be withheld, not published.
    assert report["heldout_accuracy_pct"] is None
    assert report["live_provider_used"] is False
    assert report["special_cases_total"] == 4
    assert report["numbers_publishable"] is False
    for key in ("special_cases_passed", "leak_rate_pct", "adversarial_passed"):
        assert report[key] is None  # withheld without live provider + real Docker
    assert report["level1_checked"] > 0
    assert report["level1_with_root_cause"] == 0


def test_zerodivision_localizes_actual_failing_line_even_when_runner_unavailable() -> None:
    offline = _FakeSandboxClient(
        {
            "/": {
                "status": "infra_error",
                "error_type": "RunnerUnavailable",
                "error_line": None,
                "stderr": "",
            }
        }
    )
    code_line3 = "a = 10\nb = 0\nprint(a / b)\n"
    t3 = run_tutor_turn(
        code=code_line3,
        error_text="ZeroDivisionError: division by zero",
        problem_context="Check line 1 setup",
        sandbox_client=offline,
        demo_mode=False,
    )
    assert t3.diagnosis.issue_category == "boundary"
    assert t3.diagnosis.suspected_line == 3

    code_line4 = "x = 5\ny = 2\nz = 0\nprint(x // z)\n"
    t4 = run_tutor_turn(
        code=code_line4,
        error_text="ZeroDivisionError: integer division or modulo by zero",
        sandbox_client=offline,
        demo_mode=False,
    )
    assert t4.diagnosis.issue_category == "boundary"
    assert t4.diagnosis.suspected_line == 4


def test_sandbox_error_line_takes_precedence_over_prompt_distractors() -> None:
    fake = _FakeSandboxClient(
        {
            "a / b": {
                "status": "runtime_error",
                "exit_code": 1,
                "error_type": "ZeroDivisionError",
                "error_line": 3,
                "error_message": "division by zero",
                "stderr": (
                    "Traceback (most recent call last):\n"
                    '  File "<student_code>", line 3, in <module>\n'
                    "ZeroDivisionError: division by zero\n"
                ),
            }
        }
    )
    turn = run_tutor_turn(
        code="# line 1 comment\na = 10\nprint(a / b)\n",
        error_text="line 1 looks suspicious",
        problem_context="Look at line 1",
        sandbox_client=fake,
        provider=DemoLLMProvider(is_scripted=False),
        demo_mode=False,
    )
    assert turn.diagnosis.issue_category == "boundary"
    assert turn.diagnosis.suspected_line == 3
    assert turn.confidence >= 0.85


def test_eight_level_socratic_zerodivision_progression_and_adaptation() -> None:
    code = "a = 10\nb = 0\nprint(a / b)\n"
    fake = _FakeSandboxClient(
        {
            "a / b": {
                "status": "runtime_error",
                "exit_code": 1,
                "error_type": "ZeroDivisionError",
                "error_line": 3,
                "error_message": "division by zero",
                "stderr": (
                    "Traceback (most recent call last):\n"
                    '  File "<student_code>", line 3, in <module>\n'
                    "ZeroDivisionError: division by zero\n"
                ),
            }
        }
    )
    learner_replies = [
        "",
        "Is line 1 broken?",
        "I don't know",
        "b is 0",
        "Line 2 sets b to 0 and line 3 divides by it",
        "Not sure how to trace it",
        "Could I check if b != 0 before dividing?",
        "So we skip dividing when b is 0",
    ]
    expected_angles = [
        "observation",
        "concept",
        "targeted_direction",
        "micro_example",
        "trace_table",
        "new_analogy",
        "smaller_question",
        "restate",
    ]

    hints: list[str] = []
    questions: list[str] = []
    angles: list[str] = []
    history: list[dict[str, str]] = []

    for lvl in range(1, 9):
        reply = learner_replies[lvl - 1]
        if reply:
            history.append({"role": "learner", "content": reply})
        turn = run_tutor_turn(
            code=code,
            error_text="ZeroDivisionError: division by zero",
            student_message=reply,
            hint_level=lvl,
            previous_hints=hints,
            previous_questions=questions,
            dialogue_history=history,
            sandbox_client=fake,
            provider=DemoLLMProvider(is_scripted=False),
            demo_mode=False,
        )
        assert turn.diagnosis.suspected_line == 3
        assert turn.diagnosis.issue_category == "boundary"
        assert "```" not in turn.tutor_message
        hints.append(turn.tutor_message)
        questions.append(turn.question)
        angles.append(turn.hint_angle)
        history.append(
            {"role": "tutor", "content": f"{turn.tutor_message}\n\nQuestion: {turn.question}"}
        )

    assert angles == expected_angles
    assert len(set(hints)) == 8
    assert len(set(questions)) == 8
    # Level 1 is symptom-only: it locates the stop point but never names the cause/expression.
    assert "line 3" in hints[0].lower()
    assert "a / b" not in hints[0] and "`b`" not in hints[0]
    assert "zero" not in hints[0].lower()
    # Wrong-line redirect on level 2 ("Is line 1 broken?")
    assert "line 1" in hints[1].lower() and "line 3" in hints[1].lower()
    # Uncertainty adaptation on level 3 ("I don't know")
    assert "line 3" in hints[2].lower()
    # Zero observation acknowledged on level 4 ("b is 0")
    assert (
        "zero" in hints[3].lower() or "divisor" in hints[3].lower() or "spot on" in hints[3].lower()
    )
    # Proposed-fix adaptation on level 7 ("Could I check if b != 0 before dividing?")
    assert "hypothesis" in hints[6].lower() or "line 3" in hints[6].lower()


def test_code_aware_hints_across_all_required_error_categories() -> None:
    """Verify distinct, code-grounded hints across NameError, ZeroDivisionError, TypeError,
    IndexError, KeyError, SyntaxError, Logical errors, Multiple errors, and blank/CRLF lines.
    """
    offline = _FakeSandboxClient({})

    scenarios = [
        {
            "name": "NameError",
            "code": "rate = 45\n\nprint(raet)\n",
            "error_type": "NameError",
            "error_line": 3,
            "error_msg": "name 'raet' is not defined",
            "expected_tokens": ("raet", "line 3"),
            "forbidden_generic": "numbers[i+1]",
        },
        {
            "name": "ZeroDivisionError",
            "code": "items_sum = 100\n\n\ncount = 0\nresult = items_sum / count\n",
            "error_type": "ZeroDivisionError",
            "error_line": 5,
            "error_msg": "division by zero",
            "expected_tokens": ("count", "line 5"),
            "forbidden_generic": "numbers[i+1]",
        },
        {
            "name": "TypeError",
            "code": "label = 'Score: '\npoints = 12\nprint(label + points)\n",
            "error_type": "TypeError",
            "error_line": 3,
            "error_msg": "can only concatenate str (not 'int') to str",
            "expected_tokens": ("label", "points", "line 3"),
            "forbidden_generic": "numbers[i+1]",
        },
        {
            "name": "IndexError",
            "code": "grades = [90, 85, 78]\nprint(grades[4])\n",
            "error_type": "IndexError",
            "error_line": 2,
            "error_msg": "list index out of range",
            "expected_tokens": ("grades", "line 2"),
            "forbidden_generic": "numbers[i+1]",
        },
        {
            "name": "KeyError",
            "code": "profile = {'name': 'Asha', 'role': 'student'}\nprint(profile['email'])\n",
            "error_type": "KeyError",
            "error_line": 2,
            "error_msg": "'email'",
            "expected_tokens": ("profile", "email", "line 2"),
            "forbidden_generic": "numbers[i+1]",
        },
        {
            "name": "SyntaxError",
            "code": "threshold = 10\nif threshold > 5\n    print(threshold)\n",
            "error_type": "SyntaxError",
            "error_line": 2,
            "error_msg": "expected ':'",
            "expected_tokens": ("threshold", "line 2"),
            "forbidden_generic": "numbers[i+1]",
        },
        {
            "name": "LogicError",
            "code": (
                "scores = [4, 6, 8]\nfor s in scores:\n    sum_val = 0\n"
                "    sum_val += s\nprint(sum_val)\n"
            ),
            "error_type": None,
            "error_line": None,
            "error_msg": "",
            "expected_tokens": ("sum_val", "line 3"),
            "forbidden_generic": "numbers[i+1]",
        },
    ]

    collected_hints: list[str] = []
    for case in scenarios:
        code_crlf = str(case["code"]).replace("\n", "\r\n")
        err_t = case["error_type"]
        err_l = case["error_line"]
        mock_eval = AttemptEvaluation(
            execution_status="ok" if err_t is None else "runtime_error",
            stdout="8\n" if err_t is None else "",
            stderr=f"{err_t}: {case['error_msg']}" if err_t else "",
            error_type=err_t,
            error_line=err_l,
            error_message=str(case["error_msg"]),
            passed=False,
        )
        turns = [
            run_tutor_turn(
                code=code_crlf,
                error_text=mock_eval.stderr,
                expected_behavior="Return 18" if err_t is None else "",
                hint_level=lvl,  # level 1 is symptom-only; check concept + direction
                sandbox_eval=mock_eval,
                sandbox_client=offline,
                provider=DemoLLMProvider(is_scripted=False),
                demo_mode=False,
            )
            for lvl in (2, 3)
        ]
        combined = " ".join(f"{t.tutor_message} {t.question}" for t in turns).lower()
        for tok in case["expected_tokens"]:
            assert str(tok).lower() in combined, f"{case['name']} missing token {tok}: {combined}"
        assert str(case["forbidden_generic"]).lower() not in combined
        collected_hints.append(turns[0].tutor_message)

    # Different submissions produce completely distinct hints
    assert len(set(collected_hints)) == len(scenarios)


def test_different_submissions_same_error_type_produce_distinct_hints() -> None:
    offline = _FakeSandboxClient({})
    code_a = "alpha = 10\nbeta = 0\nprint(alpha / beta)\n"
    code_b = "budget = 500\ntotal_users = 0\nprint(budget / total_users)\n"

    eval_a = AttemptEvaluation(
        execution_status="runtime_error",
        stderr='File "<student_code>", line 3\nZeroDivisionError: division by zero',
        error_type="ZeroDivisionError",
        error_line=3,
        error_message="division by zero",
        passed=False,
    )
    eval_b = AttemptEvaluation(
        execution_status="runtime_error",
        stderr='File "<student_code>", line 3\nZeroDivisionError: division by zero',
        error_type="ZeroDivisionError",
        error_line=3,
        error_message="division by zero",
        passed=False,
    )

    turn_a = run_tutor_turn(
        code=code_a,
        error_text="",
        hint_level=2,
        sandbox_eval=eval_a,
        sandbox_client=offline,
        provider=DemoLLMProvider(is_scripted=False),
        demo_mode=False,
    )
    turn_b = run_tutor_turn(
        code=code_b,
        error_text="",
        hint_level=2,
        sandbox_eval=eval_b,
        sandbox_client=offline,
        provider=DemoLLMProvider(is_scripted=False),
        demo_mode=False,
    )
    assert "beta" in f"{turn_a.tutor_message} {turn_a.question}".lower()
    assert "total_users" in f"{turn_b.tutor_message} {turn_b.question}".lower()
    assert turn_a.tutor_message != turn_b.tutor_message


def test_multiple_errors_structured_context_and_adaptive_reply_evaluation() -> None:
    captured_prompts: list[str] = []

    class _SpyLLM(LLMProvider):
        provider_name = "spy"

        def generate(
            self,
            *,
            system_prompt: str,
            user_prompt: str,
            temperature: float = 0.2,
            json_mode: bool = True,
        ) -> LLMResult:
            captured_prompts.append(user_prompt)
            # Delegate generation to DemoLLMProvider to verify end-to-end prompt -> output
            from app.services.llm import DemoLLMProvider

            return DemoLLMProvider().generate(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                json_mode=json_mode,
            )

    code_multi = (
        "total = 100\ndenom = 0\nratio = total / denom\nprint(ratio)\nprint(missing_summary)\n"
    )
    eval_multi = AttemptEvaluation(
        execution_status="runtime_error",
        stderr=(
            'File "<string>", line 37\nFile "<student_code>", line 3\n'
            "ZeroDivisionError: division by zero"
        ),
        error_type="ZeroDivisionError",
        error_line=3,
        error_message="division by zero",
        trace_steps=[
            {"event": "line", "line": 1, "vars": {"total": "100"}},
            {"event": "line", "line": 2, "vars": {"total": "100", "denom": "0"}},
            {
                "event": "exception",
                "line": 3,
                "type": "ZeroDivisionError",
                "message": "division by zero",
            },
        ],
        passed=False,
    )
    offline = _FakeSandboxClient({})

    # Incorrect student reply (wrong line)
    t_inc = run_tutor_turn(
        code=code_multi,
        error_text=eval_multi.stderr,
        problem_context="Compute safe ratio",
        expected_behavior="Handle zero denom safely",
        student_message="Is line 1 broken?",
        hint_level=2,
        previous_hints=["Previous obs hint"],
        sandbox_eval=eval_multi,
        provider=_SpyLLM(),
        sandbox_client=offline,
        demo_mode=False,
    )
    assert t_inc.diagnosis.suspected_line == 3
    assert "line 1" in t_inc.tutor_message.lower() and "line 3" in t_inc.tutor_message.lower()

    # Partially correct student reply (wrong line + right variable concept)
    t_part = run_tutor_turn(
        code=code_multi,
        error_text=eval_multi.stderr,
        student_message="Line 2 denom is zero",
        hint_level=2,
        previous_hints=[t_inc.tutor_message],
        sandbox_eval=eval_multi,
        provider=_SpyLLM(),
        sandbox_client=offline,
        demo_mode=False,
    )
    assert "right track" in t_part.tutor_message.lower()

    # Correct student reply (right variable + concept on line 3)
    t_corr = run_tutor_turn(
        code=code_multi,
        error_text=eval_multi.stderr,
        student_message="On line 3, denom is 0 so dividing by zero fails",
        hint_level=3,
        previous_hints=[t_inc.tutor_message, t_part.tutor_message],
        sandbox_eval=eval_multi,
        provider=_SpyLLM(),
        sandbox_client=offline,
        demo_mode=False,
    )
    assert "spot on" in t_corr.tutor_message.lower() or "next step" in t_corr.tutor_message.lower()

    # Structured prompt audit: numbered lines, expected behaviour, secondary issue, trace, verdict
    first_prompt = captured_prompts[0]
    assert "1: total = 100" in first_prompt
    assert "3: ratio = total / denom" in first_prompt
    assert "Expected behaviour:\nHandle zero denom safely" in first_prompt
    assert "Secondary code issues: line 5: undefined variable `missing_summary`" in first_prompt
    assert "Previous hints generated (do NOT repeat these):" in first_prompt
    assert "Answer evaluation verdict: incorrect" in captured_prompts[0]
    assert "Answer evaluation verdict: partially_correct" in captured_prompts[1]
    assert "Answer evaluation verdict: correct" in captured_prompts[2]


def test_hints_reflect_chosen_theme_across_categories() -> None:
    """Verify selected theme changes analogies & examples across tutor hint levels."""
    from app.services.themes import get_theme_config, resolve_theme_analogy

    offline = _FakeSandboxClient({})
    code = "a = 10\nb = 0\nprint(a / b)\n"
    eval_zero = AttemptEvaluation(
        execution_status="runtime_error",
        stderr='File "<student_code>", line 3\nZeroDivisionError: division by zero',
        error_type="ZeroDivisionError",
        error_line=3,
        error_message="division by zero",
        passed=False,
    )

    space_cfg = get_theme_config("space")
    food_cfg = get_theme_config("food")
    assert "condition" in resolve_theme_analogy(space_cfg, "boundary").lower()
    assert "condition" in resolve_theme_analogy(food_cfg, "boundary").lower()

    turn_space_l4 = run_tutor_turn(
        code=code,
        error_text="",
        theme_id="space",
        theme_name=str(space_cfg["name"]),
        theme_analogy=resolve_theme_analogy(space_cfg, "boundary"),
        hint_level=4,
        sandbox_eval=eval_zero,
        sandbox_client=offline,
        provider=DemoLLMProvider(is_scripted=False),
        demo_mode=False,
    )
    turn_food_l4 = run_tutor_turn(
        code=code,
        error_text="",
        theme_id="food",
        theme_name=str(food_cfg["name"]),
        theme_analogy=resolve_theme_analogy(food_cfg, "boundary"),
        hint_level=4,
        sandbox_eval=eval_zero,
        sandbox_client=offline,
        provider=DemoLLMProvider(is_scripted=False),
        demo_mode=False,
    )

    assert "space mission" in turn_space_l4.tutor_message.lower()
    assert "thrusters" in turn_space_l4.tutor_message.lower()
    assert "food & kitchen" in turn_food_l4.tutor_message.lower()
    assert "plates" in turn_food_l4.tutor_message.lower()
    assert turn_space_l4.tutor_message != turn_food_l4.tutor_message


def test_single_question_per_turn_beginner_jargon_and_partial_verdict() -> None:
    """Priority 1 & 2: strictly 1 question, no beginner None/tuple jargon, strict partial check."""
    offline = _FakeSandboxClient({})
    type_code = "label = 'Score: '\npoints = 12\nprint(label + points)\n"
    eval_type = AttemptEvaluation(
        execution_status="runtime_error",
        stderr="TypeError: can only concatenate str (not 'int') to str",
        error_type="TypeError",
        error_line=3,
        error_message="can only concatenate str (not 'int') to str",
        passed=False,
    )

    for lvl in range(1, 9):
        turn = run_tutor_turn(
            code=type_code,
            error_text=eval_type.stderr,
            level="beginner",
            theme_id="cars",
            theme_name="Cars & Garage",
            hint_level=lvl,
            sandbox_eval=eval_type,
            sandbox_client=offline,
            demo_mode=False,
        )
        assert "?" not in turn.tutor_message
        assert turn.question.count("?") == 1
        combined = f"{turn.tutor_message} {turn.question}".lower()
        assert "tuple" not in combined
        assert "nonetype" not in combined and " none" not in combined

    # Partially correct answer ("TypeError on line 3" misses specific variable names) != correct
    partial = run_tutor_turn(
        code=type_code,
        error_text=eval_type.stderr,
        student_message="There is a type mismatch on line 3",
        sandbox_eval=eval_type,
        sandbox_client=offline,
        demo_mode=False,
    )
    assert partial.answer_verdict == "partially_correct"

    # Full correct answer names variable + concept on failing line
    correct = run_tutor_turn(
        code=type_code,
        error_text=eval_type.stderr,
        student_message="On line 3, label is a string and points is an int type",
        sandbox_eval=eval_type,
        sandbox_client=offline,
        demo_mode=False,
    )
    assert correct.answer_verdict == "correct"


def test_code_edit_clears_stale_errors_hints_and_avoids_cleanrun(
    client: Any,
    db_session: Any,
) -> None:
    """Priority 3, 4 & 6: /attempt sync clears stale hints, avoids CleanRun, handles blank pred."""
    from db.seed import DEMO_PASSWORD, seed_database

    seed_database(db_session)

    login = client.post(
        "/login",
        data={"email": "learner@thinkcode.demo", "password": DEMO_PASSWORD},
        follow_redirects=False,
    )
    assert login.status_code == 303

    created = client.post(
        "/sessions",
        data={
            "theme_id": "space",
            "level": "beginner",
            "code_snapshot": (
                "numbers = [10, 20, 30, 40]\n"
                "for i in range(len(numbers)):\n"
                "    print(numbers[i+1])\n"
            ),
            "problem_context": "Print neighbors safely",
        },
        follow_redirects=False,
    )
    assert created.status_code == 303
    sess_path = created.headers["location"]

    # Empty Submit Answer rejected cleanly (Priority 6 #1 & #5)
    bad_ans = client.post(
        f"{sess_path}/hint", data={"student_message": "", "action": "answer"}
    )
    assert bad_ans.status_code == 400

    # Get Next Hint returns friendly hint label
    nxt = client.post(f"{sess_path}/hint", data={"student_message": "", "action": "hint"})
    assert nxt.status_code == 200
    nxt_json = nxt.json()
    assert nxt_json["hint_level"] == 2
    assert nxt_json["friendly_angle"].startswith("Step 2")

    # Trace includes similar example pattern and never says CleanRun
    tr = client.post(f"{sess_path}/trace", json={})
    assert tr.status_code == 200
    tr_json = tr.json()
    assert tr_json["example_pattern"]
    assert tr_json["real_term"] != "CleanRun"

    # Edit code to fix bug with empty prediction -> clears stale errors/hints cleanly
    fixed_code = (
        "numbers = [10, 20, 30, 40]\n"
        "for i in range(len(numbers) - 1):\n"
        "    print(numbers[i+1])\n"
    )
    att = client.post(
        f"{sess_path}/attempt",
        data={"code_snapshot": fixed_code, "predicted_output": ""},
    )
    assert att.status_code == 200
    att_json = att.json()
    assert att_json["passed"] is True
    assert att_json["code_changed"] is True
    assert att_json["cleared_outdated_hints"] is True
    assert att_json["prediction_skipped"] is True
    assert att_json["error_text"] == ""
    assert att_json["real_term"] != "CleanRun"


def test_clean_nobug_sum_average_no_invented_bug_and_theme_question() -> None:
    """Clean no-bug program: category='none', no highlighted line, natural theme question."""
    code = (
        "numbers = [10, 20, 30]\n\n"
        "total = sum(numbers)\n\n"
        "average = total / len(numbers)\n\n"
        'print("Total:", total)\n'
        'print("Average:", average)\n'
    )
    clean_eval = AttemptEvaluation(
        execution_status="ok",
        stdout="Total: 60\nAverage: 20.0\n",
        stderr="",
        error_type=None,
        error_line=None,
        error_message=None,
        passed=False,
    )
    offline = _FakeSandboxClient({})
    turn = run_tutor_turn(
        code=code,
        error_text="",
        theme_id="sports",
        theme_name="Sports Arena",
        theme_analogy="team scoreboard plays",
        problem_context="",
        expected_behavior="",
        sandbox_eval=clean_eval,
        sandbox_client=offline,
        demo_mode=True,
    )
    assert turn.diagnosis.issue_category == "none"
    assert turn.diagnosis.suspected_line is None
    assert turn.diagnosis.suspected_location == "No error detected"
    assert turn.progress["event"] != "solved"
    assert turn.progress["value"] < 100
    assert "[Sports Arena]" not in turn.tutor_message
    assert "`line 1`" not in turn.tutor_message
    assert "`the output`" not in turn.question
    assert "Actual run:" not in turn.tutor_message
    assert "Expected: Clean run" not in turn.tutor_message
    assert "?" not in turn.tutor_message
    assert turn.question.count("?") == 1
    combined_low = f"{turn.tutor_message} {turn.question}".lower()
    assert "arena" in combined_low or "scoreboard" in combined_low


def test_solved_requires_revised_attempt_not_clean_first_run() -> None:
    """Clean initial run without test expectations must NOT mark solved=True."""
    clean_code = "numbers = [10, 20, 30]\nprint(sum(numbers))\n"
    fake = _FakeSandboxClient(
        {
            "sum(numbers)": {
                "status": "ok",
                "exit_code": 0,
                "stdout": "60\n",
                "stderr": "",
                "error_type": None,
                "error_line": None,
                "error_message": None,
            }
        }
    )
    first_run = evaluate_attempt(
        code=clean_code,
        is_revised_attempt=False,
        sandbox_client=fake,
        demo_mode=False,
    )
    assert first_run.execution_status == "ok"
    assert first_run.passed is False

    revised_with_expected = evaluate_attempt(
        code=clean_code,
        expected_output="60\n",
        is_revised_attempt=True,
        sandbox_client=fake,
        demo_mode=False,
    )
    assert revised_with_expected.passed is True


def test_real_ai_vs_model_unavailable_vs_demo_replay(monkeypatch: Any) -> None:
    """Custom non-scripted bug uses model_unavailable if missing/failed; scripted -> Demo Replay."""
    offline = _FakeSandboxClient({})
    custom_bug = "items = [5, 10]\nprint(items[9])\n"
    idx_eval = AttemptEvaluation(
        execution_status="runtime_error",
        stderr='File "<student_code>", line 2\nIndexError: list index out of range',
        error_type="IndexError",
        error_line=2,
        error_message="list index out of range",
        passed=False,
    )

    # 1. No API key -> Model Unavailable
    monkeypatch.setattr("app.services.tutor.get_live_ai_provider", lambda: None)
    unavail = run_tutor_turn(
        code=custom_bug,
        error_text="",
        sandbox_eval=idx_eval,
        sandbox_client=offline,
        demo_mode=True,
        provider=None,
    )
    assert unavail.model_unavailable is True
    assert unavail.model_provider == "local_template"
    assert unavail.is_demo_replay is False

    # 2. Scripted Demo Replay case -> Demo Replay, NOT model_unavailable
    scripted_code = (
        "numbers = [10, 20, 30, 40]\n"
        "for i in range(len(numbers)):\n"
        "    print(numbers[i+1])\n"
    )
    scripted_eval = AttemptEvaluation(
        execution_status="runtime_error",
        stderr='File "<student_code>", line 3\nIndexError: list index out of range',
        error_type="IndexError",
        error_line=3,
        error_message="list index out of range",
        passed=False,
    )
    replay_turn = run_tutor_turn(
        code=scripted_code,
        error_text="",
        sandbox_eval=scripted_eval,
        sandbox_client=offline,
        demo_mode=True,
        provider=None,
    )
    assert replay_turn.is_demo_replay is True
    assert replay_turn.model_unavailable is False

    # 3. Configured real AI provider succeeds -> model_unavailable is False
    class _WorkingLiveAI(LLMProvider):
        provider_name = "gemini"
        model = "gemini-2.5-flash"

        def generate(
            self,
            system_prompt: str,
            user_prompt: str,
            temperature: float = 0.2,
            json_mode: bool = True,
        ) -> LLMResult:
            return LLMResult(
                raw_text=json.dumps(
                    {
                        "issue_category": "indexing",
                        "suspected_line": 2,
                        "suspected_location": "line 2",
                        "explanation": "Index 9 is beyond length 2.",
                        "confidence": 0.91,
                        "reference_fix": "",
                        "hint": "Line 2 looks past the end of items.",
                        "question": "How many elements are inside items?",
                    }
                ),
                provider="gemini",
                model="gemini-2.5-flash",
                is_demo_replay=False,
            )

    monkeypatch.setattr("app.services.tutor.get_live_ai_provider", lambda: _WorkingLiveAI())
    live_turn = run_tutor_turn(
        code=custom_bug,
        error_text="",
        sandbox_eval=idx_eval,
        sandbox_client=offline,
        demo_mode=True,
        provider=None,
    )
    assert live_turn.model_unavailable is False
    assert live_turn.model_provider == "gemini"
    assert live_turn.is_demo_replay is False

    # 4. Configured real AI provider fails -> Model Unavailable instead of template hint
    class _FailingLiveAI(LLMProvider):
        provider_name = "gemini"
        model = "gemini-2.5-flash"

        def generate(
            self,
            system_prompt: str,
            user_prompt: str,
            temperature: float = 0.2,
            json_mode: bool = True,
        ) -> LLMResult:
            raise RuntimeError("PERMISSION_DENIED 403")

    monkeypatch.setattr("app.services.tutor.get_live_ai_provider", lambda: _FailingLiveAI())
    failed_turn = run_tutor_turn(
        code=custom_bug,
        error_text="",
        sandbox_eval=idx_eval,
        sandbox_client=offline,
        demo_mode=True,
        provider=None,
    )
    assert failed_turn.model_unavailable is True
    assert failed_turn.is_demo_replay is False
    assert "local template" in failed_turn.tutor_message.lower()


def test_web_session_clean_nobug_ui_separates_error_box_and_stdout(
    client: Any,
    db_session: Any,
    monkeypatch: Any,
) -> None:
    """Clean sum/average UI separates Error Box vs Sandbox Output and avoids 100% solved."""
    from db.seed import DEMO_PASSWORD, seed_database

    seed_database(db_session)
    login = client.post(
        "/login",
        data={"email": "learner@thinkcode.demo", "password": DEMO_PASSWORD},
        follow_redirects=False,
    )
    assert login.status_code == 303

    clean_code = (
        "numbers = [10, 20, 30]\n\n"
        "total = sum(numbers)\n\n"
        "average = total / len(numbers)\n\n"
        'print("Total:", total)\n'
        'print("Average:", average)\n'
    )

    def _mock_eval(*args: Any, **kwargs: Any) -> AttemptEvaluation:
        return AttemptEvaluation(
            execution_status="ok",
            stdout="Total: 60\nAverage: 20.0\n",
            stderr="",
            error_type=None,
            error_line=None,
            error_message=None,
            passed=False,
            is_demo_replay=False,
        )

    monkeypatch.setattr("app.routers.sessions.evaluate_attempt", _mock_eval)
    created = client.post(
        "/sessions",
        data={
            "theme_id": "sports",
            "level": "beginner",
            "code_snapshot": clean_code,
            "error_text": "",
            "problem_context": "",
        },
        follow_redirects=False,
    )
    assert created.status_code == 303
    sess_path = created.headers["location"]

    page = client.get(sess_path)
    assert page.status_code == 200
    html = page.text
    assert "Status: No Error" in html
    assert "No AI model configured: local template replies" in html
    assert "Local template" in html
    assert "Model Suggestion" not in html
    assert 'id="sandbox-stdout-box"' in html
    assert "Total: 60" in html
    assert ">No error</textarea>" in html
    assert "[Sports Arena]" not in html
    assert "Actual run: status=ok" not in html
    assert '"value": 100' not in html

    att = client.post(
        f"{sess_path}/attempt",
        data={"code_snapshot": clean_code, "predicted_output": ""},
    )
    assert att.status_code == 200
    att_json = att.json()
    assert att_json["passed"] is False
    assert att_json["concept"] == "none"
    assert att_json["error_line"] is None
    assert att_json["error_box_text"] == "No error"
    assert "Total: 60" in att_json["stdout"]
    assert att_json["progress"]["event"] != "solved"
    assert att_json["progress"]["value"] < 100
