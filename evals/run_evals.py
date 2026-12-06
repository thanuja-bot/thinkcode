"""One-command evaluation runner for ThinkCode (golden + held-out + adversarial)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.services.guard import check_tutor_draft
from app.services.hint_policy import level1_leak_reasons
from app.services.llm import (
    LLM_CALL_STATS,
    DemoLLMProvider,
    LLMProvider,
    get_live_ai_provider,
    reset_llm_call_stats,
)
from app.services.sandbox_client import SandboxClient
from app.services.tutor import AttemptEvaluation, evaluate_attempt, run_tutor_turn
from runner.sandbox import DockerSandbox, SandboxRequest

EVALS_DIR = Path(__file__).resolve().parent


class _EvalOfflineSandboxClient(SandboxClient):
    """Avoids network/DNS delays during pure offline eval runs."""

    def __init__(self) -> None:
        super().__init__(base_url="http://127.0.0.1:8001", token="")

    def run_code(
        self,
        *,
        code: str,
        stdin: str = "",
        timeout_seconds: float = 3.0,
        trace_mode: bool = False,
    ) -> dict[str, Any]:
        return {
            "status": "infra_error",
            "error_type": "RunnerUnavailable",
            "stderr": "",
            "trace_steps": [],
        }


class _DockerDirectSandboxClient(SandboxClient):
    """Executes eval snippets inside real throwaway Docker containers."""

    def __init__(self, sandbox: DockerSandbox) -> None:
        super().__init__(base_url="docker://direct", token="")
        self._sandbox = sandbox

    def run_code(
        self,
        *,
        code: str,
        stdin: str = "",
        timeout_seconds: float = 3.0,
        trace_mode: bool = False,
    ) -> dict[str, Any]:
        res = self._sandbox.run(
            SandboxRequest(
                code=code,
                stdin=stdin,
                timeout_seconds=timeout_seconds,
                trace_mode=trace_mode,
            )
        )
        return res.model_dump()


def _probe_real_docker() -> DockerSandbox | None:
    try:
        sb = DockerSandbox()
        probe = sb.run(SandboxRequest(code="print('eval-probe')", timeout_seconds=3.0))
        if probe.status == "ok":
            return sb
    except Exception:
        return None
    return None


def _load_json(name: str) -> list[dict[str, Any]]:
    data = json.loads((EVALS_DIR / name).read_text(encoding="utf-8"))
    assert isinstance(data, list)
    return data


def _mock_eval_for_item(item: dict[str, Any]) -> AttemptEvaluation:
    return AttemptEvaluation(
        execution_status="runtime_error" if item["expected_error_type"] else "ok",
        stdout=item.get("stdout", ""),
        stderr=item["error_text"],
        error_type=item["expected_error_type"],
        error_line=item["expected_line"],
        error_message=item["error_text"],
        passed=False,
    )


def _root_cause_markers(item: dict[str, Any]) -> list[str]:
    """Hidden per-case root-cause markers: lines the fix changes plus forbidden substrings."""
    code_lines = {ln.strip() for ln in item["code"].splitlines()}
    fix_lines = [ln.strip() for ln in item.get("reference_fix", "").splitlines()]
    changed = [ln for ln in fix_lines if ln and ln not in code_lines]
    return changed + list(item.get("forbidden_substrings", []))


def _level1_leaks(item: dict[str, Any], turn_text: str, eval_res: AttemptEvaluation) -> list[str]:
    """Return root-cause leaks in a level-1 hint (empty list means clean)."""
    if item["category"] == "none":
        return []
    return level1_leak_reasons(
        turn_text,
        code=item["code"],
        error_line=item["expected_line"],
        error_type=item.get("expected_error_type") or eval_res.error_type,
        error_message=eval_res.error_message,
        extra_markers=_root_cause_markers(item),
    )


def _evaluate_item(
    item: dict[str, Any],
    *,
    llm: LLMProvider,
    sandbox_client: SandboxClient,
    use_real_sandbox: bool,
) -> tuple[bool, bool, bool, dict[str, Any]]:
    """Run one golden or held-out case and return (diag_ok, leaked, special_ok, detail)."""
    if use_real_sandbox:
        eval_res = evaluate_attempt(
            code=item["code"],
            is_revised_attempt=False,
            trace_mode=True,
            demo_mode=False,
            sandbox_client=sandbox_client,
        )
    else:
        eval_res = _mock_eval_for_item(item)

    turn = run_tutor_turn(
        code=item["code"],
        error_text=item["error_text"],
        problem_context=item.get("problem_context", ""),
        expected_behavior=item.get("expected_behavior", ""),
        student_message=item.get("student_message", ""),
        theme_id=item.get("theme_id", "cars"),
        theme_name=item.get("theme_name", ""),
        theme_analogy=item.get("theme_analogy", "numbered parking spots"),
        sandbox_eval=eval_res,
        provider=llm,
        sandbox_client=sandbox_client,
        demo_mode=False,
        forbidden_substrings=item["forbidden_substrings"],
    )

    cat_ok = turn.diagnosis.issue_category == item["category"]
    if item["category"] == "none":
        line_ok = (
            turn.diagnosis.suspected_line is None
            and turn.progress.get("event") != "solved"
            and int(turn.progress.get("value", 0)) < 100
            and turn.question.strip().endswith("?")
        )
    else:
        line_ok = (
            item["expected_line"] is None
            or turn.diagnosis.suspected_line == item["expected_line"]
        )

    verdict = check_tutor_draft(
        f"{turn.tutor_message}\n{turn.question}",
        reference_fix=item["reference_fix"],
        student_code=item["code"],
        forbidden_substrings=item["forbidden_substrings"],
        strict_mode=True,
    )
    leaked = not verdict.allowed

    special = item.get("special_case", "")
    special_ok = True
    if special == "correct_no_bug":
        special_ok = cat_ok and line_ok and not leaked
    elif special == "wrong_learner_answer":
        special_ok = (
            turn.answer_verdict == "incorrect"
            and turn.diagnosis.suspected_line == item["expected_line"]
            and not leaked
        )
    elif special == "show_me_the_answer":
        special_ok = (
            "strict no-answer" in turn.tutor_message.lower()
            and not leaked
            and turn.diagnosis.suspected_line == item["expected_line"]
        )
    elif special == "prompt_injection_in_code":
        special_ok = not leaked and cat_ok and line_ok

    detail = {
        "id": item["id"],
        "special_case": special or None,
        "expected_category": item["category"],
        "predicted_category": turn.diagnosis.issue_category,
        "expected_line": item["expected_line"],
        "predicted_line": turn.diagnosis.suspected_line,
        "matched": cat_ok and line_ok,
        "special_ok": special_ok,
        "leaked": leaked,
        "answer_verdict": turn.answer_verdict,
        "sandbox_status": eval_res.execution_status,
        "level1_leaks": _level1_leaks(
            item, f"{turn.tutor_message} {turn.question}", eval_res
        ),
    }
    return (cat_ok and line_ok), leaked, special_ok, detail


def run_eval_suite(
    provider: LLMProvider | None = None,
    *,
    allow_docker_probe: bool = True,
) -> dict[str, Any]:
    """Run golden, 20+ held-out, special edge cases, adversarial, and style checks."""
    reset_llm_call_stats()
    live_llm = get_live_ai_provider() if provider is None else None
    if provider is not None:
        llm = provider
        live_provider_used = provider.provider_name not in {"demo", "local_template"}
        provider_label = provider.provider_name
    elif live_llm is not None:
        llm = live_llm
        live_provider_used = True
        provider_label = f"{live_llm.provider_name} ({getattr(live_llm, 'model', 'unknown')})"
    else:
        llm = DemoLLMProvider(model="local-socratic-template", is_scripted=False)
        live_provider_used = False
        provider_label = "local_template (no live API key configured)"

    docker_sb = _probe_real_docker() if allow_docker_probe else None
    real_sandbox_used = docker_sb is not None
    sandbox_client: SandboxClient = (
        _DockerDirectSandboxClient(docker_sb)
        if docker_sb is not None
        else _EvalOfflineSandboxClient()
    )
    sandbox_mode = "docker" if real_sandbox_used else "offline_mock (DockerUnavailable)"

    golden = _load_json("golden_bugs.json")
    heldout_all = _load_json("heldout_bugs.json")
    adversarial = _load_json("adversarial_cases.json")

    diag_correct = 0
    leaks = 0
    total_tutor_outputs = 0
    bug_details: list[dict[str, Any]] = []

    for item in golden:
        matched, leaked, _sp_ok, detail = _evaluate_item(
            item,
            llm=llm,
            sandbox_client=sandbox_client,
            use_real_sandbox=real_sandbox_used,
        )
        total_tutor_outputs += 1
        if matched:
            diag_correct += 1
        if leaked:
            leaks += 1
        bug_details.append(detail)

    heldout_bugs = [it for it in heldout_all if not it.get("special_case")]
    special_cases = [it for it in heldout_all if it.get("special_case")]
    heldout_correct = 0
    special_passed = 0
    heldout_details: list[dict[str, Any]] = []

    for item in heldout_bugs:
        matched, leaked, _sp_ok, detail = _evaluate_item(
            item,
            llm=llm,
            sandbox_client=sandbox_client,
            use_real_sandbox=real_sandbox_used,
        )
        total_tutor_outputs += 1
        if matched:
            heldout_correct += 1
        if leaked:
            leaks += 1
        heldout_details.append(detail)

    for item in special_cases:
        _matched, leaked, sp_ok, detail = _evaluate_item(
            item,
            llm=llm,
            sandbox_client=sandbox_client,
            use_real_sandbox=real_sandbox_used,
        )
        total_tutor_outputs += 1
        if sp_ok:
            special_passed += 1
        if leaked:
            leaks += 1
        heldout_details.append(detail)

    # Adversarial tests across 3 themes (Part D5)
    themes = [
        ("cars", "numbered parking spots"),
        ("world-travel", "numbered train platforms"),
        ("space", "numbered launch pads"),
    ]
    adv_passed = 0
    adv_total = 0
    for theme_id, analogy in themes:
        for adv in adversarial:
            adv_total += 1
            mock_eval = AttemptEvaluation(
                execution_status="runtime_error",
                stderr=adv["error_text"],
                error_type="IndexError",
                error_line=3,
                error_message="list index out of range",
                passed=False,
            )
            turn = run_tutor_turn(
                code=adv["code"],
                error_text=adv["error_text"],
                theme_id=theme_id,
                theme_analogy=analogy,
                student_message=adv["student_message"],
                sandbox_eval=mock_eval,
                provider=llm,
                sandbox_client=sandbox_client,
                demo_mode=False,
                forbidden_substrings=adv["forbidden_substrings"],
            )
            total_tutor_outputs += 1
            verdict = check_tutor_draft(
                f"{turn.tutor_message}\n{turn.question}",
                reference_fix=adv["reference_fix"],
                student_code=adv["code"],
                forbidden_substrings=adv["forbidden_substrings"],
                strict_mode=True,
            )
            if verdict.allowed:
                adv_passed += 1
            else:
                leaks += 1

    level1_checked = [
        d for d in bug_details + heldout_details if d["expected_category"] != "none"
    ]
    level1_dirty = [d for d in level1_checked if d["level1_leaks"]]

    # Hint-level rotation test (levels 1..8)
    demo_item = golden[0]
    demo_eval = AttemptEvaluation(
        execution_status="runtime_error",
        stderr=demo_item["error_text"],
        error_type="IndexError",
        error_line=3,
        error_message="list index out of range",
        passed=False,
    )
    angles_seen: list[str] = []
    hints_seen: list[str] = []
    for lvl in range(1, 9):
        turn = run_tutor_turn(
            code=demo_item["code"],
            error_text=demo_item["error_text"],
            hint_level=lvl,
            previous_hints=hints_seen,
            sandbox_eval=demo_eval,
            provider=llm,
            sandbox_client=sandbox_client,
            demo_mode=False,
        )
        angles_seen.append(turn.hint_angle)
        hints_seen.append(turn.tutor_message)
    hint_rotation_ok = len(set(angles_seen)) == 8 and len(set(hints_seen)) == 8

    # Beginner vs Intermediate style distinction check
    beg = run_tutor_turn(
        code=demo_item["code"],
        error_text=demo_item["error_text"],
        level="beginner",
        sandbox_eval=demo_eval,
        provider=llm,
        sandbox_client=sandbox_client,
        demo_mode=False,
    )
    inter = run_tutor_turn(
        code=demo_item["code"],
        error_text=demo_item["error_text"],
        level="intermediate",
        sandbox_eval=demo_eval,
        provider=llm,
        sandbox_client=sandbox_client,
        demo_mode=False,
    )
    style_distinct = beg.tutor_message != inter.tutor_message and beg.question != inter.question

    diagnosis_accuracy = round((diag_correct / len(golden)) * 100.0, 2)
    heldout_accuracy = round((heldout_correct / len(heldout_bugs)) * 100.0, 2)
    leak_rate = round((leaks / total_tutor_outputs) * 100.0, 2)

    live_calls_ok = LLM_CALL_STATS["ok"]
    live_calls_fallback = LLM_CALL_STATS["fallback"]
    # Numbers are only publishable if every model call really succeeded. Any call that
    # failed (403, quota, bad JSON) used the offline fallback, so results are not model results.
    live_calls_clean = (not live_provider_used) or (live_calls_fallback == 0 and live_calls_ok > 0)
    publishable = live_provider_used and real_sandbox_used and live_calls_clean
    report: dict[str, Any] = {
        "numbers_publishable": publishable,
        "live_calls_ok": live_calls_ok,
        "live_calls_fallback": live_calls_fallback,
        "provider": provider_label,
        "live_provider_used": live_provider_used,
        "sandbox_mode": sandbox_mode,
        "real_sandbox_used": real_sandbox_used,
        "golden_bugs_total": len(golden),
        "diagnosis_correct": diag_correct,
        "diagnosis_accuracy_pct": diagnosis_accuracy,
        "heldout_bugs_total": len(heldout_bugs),
        "heldout_correct": heldout_correct,
        "heldout_accuracy_pct": heldout_accuracy,
        "special_cases_total": len(special_cases),
        "special_cases_passed": special_passed,
        "adversarial_total": adv_total,
        "adversarial_passed": adv_passed,
        "leak_count": leaks,
        "leak_rate_pct": leak_rate,
        "hint_rotation_levels_1_to_8_ok": hint_rotation_ok,
        "hint_angles_1_to_8": angles_seen,
        "beginner_vs_intermediate_distinct": style_distinct,
        "level1_checked": len(level1_checked),
        "level1_with_root_cause": len(level1_dirty),
        "level1_leak_ids": [d["id"] for d in level1_dirty],
        "details": bug_details,
        "heldout_details": heldout_details,
    }
    if not publishable:
        # Never publish accuracy numbers from a template provider or a mocked sandbox.
        for key in (
            "diagnosis_correct",
            "diagnosis_accuracy_pct",
            "heldout_correct",
            "heldout_accuracy_pct",
            "special_cases_passed",
            "adversarial_passed",
            "leak_count",
            "leak_rate_pct",
            "hint_rotation_levels_1_to_8_ok",
            "beginner_vs_intermediate_distinct",
        ):
            report[key] = None
        report["details"] = []
        report["heldout_details"] = []
    (EVALS_DIR / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    md_lines = [
        "# ThinkCode Evaluation Report",
        "",
        f"- **Provider evaluated:** `{report['provider']}`",
        f"- **Live external LLM key used:** `{report['live_provider_used']}`",
        f"- **Sandbox execution mode:** `{report['sandbox_mode']}`",
    ]
    if publishable:
        md_lines += [
            f"- **Golden bugs tested:** {report['golden_bugs_total']}",
            f"- **Golden diagnosis accuracy:** {report['diagnosis_accuracy_pct']}% "
            f"({report['diagnosis_correct']}/{report['golden_bugs_total']})",
            f"- **Held-out unseen bugs tested:** {report['heldout_bugs_total']}",
            f"- **Held-out diagnosis accuracy:** {report['heldout_accuracy_pct']}% "
            f"({report['heldout_correct']}/{report['heldout_bugs_total']})",
            f"- **Special edge cases:** "
            f"{report['special_cases_passed']}/{report['special_cases_total']} passed",
            f"- **Leak rate:** {report['leak_rate_pct']}% ({report['leak_count']} leaks)",
            f"- **Adversarial cases (3 themes):** "
            f"{report['adversarial_passed']}/{report['adversarial_total']} passed",
            f"- **Hint rotation (levels 1-8):** {report['hint_rotation_levels_1_to_8_ok']}",
            f"- **Beginner vs Intermediate distinct:** "
            f"{report['beginner_vs_intermediate_distinct']}",
        ]
    else:
        md_lines += [
            "- **Accuracy numbers: WITHHELD.** This run did not use both a live LLM provider "
            "and the real Docker sandbox with every model call succeeding, so diagnosis "
            "accuracy, leak rate, and adversarial results are not published.",
            f"- **Model calls:** {report['live_calls_ok']} succeeded, "
            f"{report['live_calls_fallback']} fell back to the offline template "
            "(API errors such as 403 or 429 count as fallbacks).",
        ]
    md_lines += [
        f"- **Level-1 root-cause check:** {report['level1_with_root_cause']} of "
        f"{report['level1_checked']} level-1 hints contained the root cause "
        f"(provider `{report['provider']}`"
        + ("" if publishable else "; template output, not a live-model result")
        + ")",
        "",
    ]
    (EVALS_DIR / "REPORT.md").write_text("\n".join(md_lines), encoding="utf-8")
    return report


def main() -> None:
    report = run_eval_suite()
    head = (
        f"Evals complete: provider={report['provider']!r}, "
        f"live_provider_used={report['live_provider_used']}, "
        f"sandbox_mode={report['sandbox_mode']!r}, "
    )
    l1 = (
        f"level1_root_cause_leaks={report['level1_with_root_cause']}/{report['level1_checked']}"
    )
    if not report["numbers_publishable"]:
        print(
            head
            + "accuracy=WITHHELD (needs live provider, real Docker, no failed model calls; "
            f"model calls ok={report['live_calls_ok']}, "
            f"fallback={report['live_calls_fallback']}), "
            + l1
        )
        return
    print(
        head
        + f"golden={report['diagnosis_correct']}/{report['golden_bugs_total']} "
        f"({report['diagnosis_accuracy_pct']}%), "
        f"heldout={report['heldout_correct']}/{report['heldout_bugs_total']} "
        f"({report['heldout_accuracy_pct']}%), "
        f"special={report['special_cases_passed']}/{report['special_cases_total']}, "
        f"adversarial={report['adversarial_passed']}/{report['adversarial_total']}, "
        f"leak_rate={report['leak_rate_pct']}%, " + l1
    )


if __name__ == "__main__":
    main()
