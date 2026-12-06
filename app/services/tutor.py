"""Socratic tutor engine: traceback-first diagnosis, hidden-fix verification, and test-case eval."""

from __future__ import annotations

import ast
import builtins
import difflib
import re
from typing import Any

from pydantic import BaseModel, Field

from app.services.demo_cache import is_scripted_demo_input, lookup_demo_sandbox_replay
from app.services.guard import check_tutor_draft, inspect_student_message
from app.services.hint_policy import (
    build_symptom_observation,
    collect_observation_facts,
    level1_leak_reasons,
)
from app.services.llm import (
    DemoLLMProvider,
    LLMProvider,
    generate_validated_json,
    get_live_ai_provider,
)
from app.services.progress import compute_progress_event, select_hint_angle
from app.services.prompts import SYSTEM_PROMPT, wrap_untrusted_inputs
from app.services.sandbox_client import SandboxClient


class TutorDiagnosisOutput(BaseModel):
    """Schema-validated LLM diagnosis & Socratic hint payload."""

    issue_category: str = Field(..., min_length=1, max_length=64)
    suspected_line: int | None = None
    suspected_location: str = Field(default="")
    explanation: str = Field(..., min_length=1)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    reference_fix: str = Field(default="")
    hint: str = Field(..., min_length=1)
    question: str = Field(..., min_length=1)


class AttemptEvaluation(BaseModel):
    """Result of executing student code in the sandbox and checking test cases."""

    execution_status: str
    stdout: str = ""
    stderr: str = ""
    error_type: str | None = None
    error_line: int | None = None
    error_message: str | None = None
    test_results: list[dict[str, Any]] = Field(default_factory=list)
    passed: bool = False
    is_demo_replay: bool = False
    trace_steps: list[dict[str, Any]] = Field(default_factory=list)
    prediction_matched: bool | None = None


class TutorTurnResult(BaseModel):
    """Public response of a tutor turn (never exposes reference_fix)."""

    diagnosis: TutorDiagnosisOutput
    hint_level: int
    hint_angle: str
    tutor_message: str
    question: str
    confidence: float
    low_confidence: bool
    used_fallback: bool
    guard_blocked_draft: bool
    is_demo_replay: bool
    model_unavailable: bool = False
    model_provider: str = ""
    model_name: str = ""
    reference_fix_verified: bool
    answer_verdict: str = "none"
    progress: dict[str, Any]
    trace_entries: list[dict[str, Any]] = Field(default_factory=list)


def _normalize_output(text: str) -> str:
    return "\n".join(line.rstrip() for line in text.strip().splitlines())


def _normalize_code(code: str) -> str:
    """Normalize line endings while preserving blank lines and indentation 1:1."""
    return code.replace("\r\n", "\n").replace("\r", "\n")


class AnswerEvaluation(BaseModel):
    """Structured evaluation of the learner's latest explanation or hypothesis."""

    verdict: str = "none"  # none | correct | partially_correct | incorrect | uncertain
    understood: str = ""
    gap: str = ""
    misconception: str = ""


def run_in_sandbox_or_demo_cache(
    *,
    code: str,
    stdin: str = "",
    trace_mode: bool = False,
    demo_mode: bool = True,
    sandbox_client: SandboxClient | None = None,
) -> dict[str, Any]:
    """Execute code via the isolated runner; use cached replay only in Demo Mode if offline."""
    client = sandbox_client or SandboxClient()
    result = client.run_code(code=code, stdin=stdin, trace_mode=trace_mode)
    if result.get("status") == "infra_error" and demo_mode:
        cached = lookup_demo_sandbox_replay(code)
        if cached is not None:
            return cached
    result.setdefault("is_demo_replay", False)
    return result


def evaluate_attempt(
    *,
    code: str,
    test_cases: list[dict[str, Any]] | None = None,
    predicted_output: str | None = None,
    expected_error: str = "",
    expected_output: str | None = None,
    is_revised_attempt: bool = True,
    had_previous_error: bool = False,
    trace_mode: bool = True,
    demo_mode: bool = True,
    sandbox_client: SandboxClient | None = None,
) -> AttemptEvaluation:
    """Run code in sandbox and determine solved status using test cases / expected output."""
    code = _normalize_code(code)
    cases = test_cases or []
    primary = run_in_sandbox_or_demo_cache(
        code=code,
        stdin=str(cases[0].get("stdin", "")) if cases else "",
        trace_mode=trace_mode,
        demo_mode=demo_mode,
        sandbox_client=sandbox_client,
    )
    status = str(primary.get("status", "infra_error"))
    stdout = str(primary.get("stdout", ""))
    stderr = str(primary.get("stderr", ""))
    error_type = primary.get("error_type")
    error_line = primary.get("error_line")
    error_message = primary.get("error_message")
    is_replay = bool(primary.get("is_demo_replay", False))
    trace_steps = list(primary.get("trace_steps", []))

    test_results: list[dict[str, Any]] = []
    if status != "ok":
        passed = False
    elif cases:
        all_ok = True
        for idx, tc in enumerate(cases):
            tc_stdin = str(tc.get("stdin", ""))
            run_res = (
                primary
                if idx == 0
                else run_in_sandbox_or_demo_cache(
                    code=code,
                    stdin=tc_stdin,
                    trace_mode=False,
                    demo_mode=demo_mode,
                    sandbox_client=sandbox_client,
                )
            )
            actual = _normalize_output(str(run_res.get("stdout", "")))
            expected_raw = tc.get("expected_stdout")
            tc_status = str(run_res.get("status", "infra_error"))
            if expected_raw is not None:
                expected = _normalize_output(str(expected_raw))
                tc_passed = tc_status == "ok" and actual == expected
            else:
                tc_passed = tc_status == "ok"
            if not tc_passed:
                all_ok = False
            test_results.append(
                {
                    "description": str(tc.get("description", f"Test {idx + 1}")),
                    "passed": tc_passed,
                    "expected_stdout": expected_raw,
                    "actual_stdout": str(run_res.get("stdout", "")),
                    "status": tc_status,
                }
            )
        passed = all_ok
    else:
        # "solved" requires a revised attempt that resolves a prior error or passes
        # explicit expected output. A clean first run without test cases is never solved.
        if not is_revised_attempt:
            passed = False
        elif expected_output is not None and expected_output.strip():
            passed = status == "ok" and _normalize_output(stdout) == _normalize_output(
                expected_output
            )
        elif expected_error.lower() == "logicerror":
            passed = False
        else:
            passed = status == "ok" and (had_previous_error or bool(expected_error.strip()))

    prediction_matched: bool | None = None
    if predicted_output is not None and predicted_output.strip():
        pred_norm = _normalize_output(predicted_output)
        if status == "ok":
            prediction_matched = pred_norm == _normalize_output(stdout)
        else:
            prediction_matched = bool(error_type and error_type.lower() in pred_norm.lower())

    return AttemptEvaluation(
        execution_status=status,
        stdout=stdout,
        stderr=stderr,
        error_type=str(error_type) if error_type else None,
        error_line=int(error_line) if error_line is not None else None,
        error_message=str(error_message) if error_message else None,
        test_results=test_results,
        passed=passed,
        is_demo_replay=is_replay,
        trace_steps=trace_steps,
        prediction_matched=prediction_matched,
    )


def verify_reference_fix(
    *,
    reference_fix: str,
    test_cases: list[dict[str, Any]] | None = None,
    demo_mode: bool = True,
    sandbox_client: SandboxClient | None = None,
) -> bool:
    """P0: Run proposed reference_fix in the sandbox before storing; discard if it fails."""
    if not reference_fix.strip():
        return False
    eval_res = evaluate_attempt(
        code=reference_fix,
        test_cases=test_cases,
        is_revised_attempt=True,
        had_previous_error=True,
        trace_mode=False,
        demo_mode=demo_mode,
        sandbox_client=sandbox_client,
    )
    return eval_res.passed


def infer_category_from_traceback(error_type: str | None) -> str:
    """Map Python exception class names to canonical ThinkCode bug categories."""
    if not error_type:
        return "logic"
    lower = error_type.lower()
    if lower in {"syntaxerror", "indentationerror", "taberror"}:
        return "syntax"
    if lower in {"indexerror", "keyerror"}:
        return "indexing"
    if lower in {"zerodivisionerror", "overflowerror"}:
        return "boundary"
    if lower in {"nameerror", "unboundlocalerror"}:
        return "scope"
    if lower in {"typeerror", "valueerror", "attributeerror"}:
        return "type"
    return "runtime"


def infer_error_type_from_text(error_text: str) -> str | None:
    """Extract standard Python exception name from user-pasted error text."""
    m = re.search(
        r"\b(SyntaxError|IndentationError|TabError|IndexError|KeyError|"
        r"ZeroDivisionError|OverflowError|NameError|UnboundLocalError|"
        r"TypeError|ValueError|AttributeError|RecursionError|StopIteration|"
        r"RuntimeError)\b",
        error_text,
    )
    return m.group(1) if m else None


def _infer_static_types(tree: ast.AST) -> dict[str, str]:
    """Infer basic variable type names from literal assignments in AST."""
    inferred: dict[str, str] = {}
    for node in sorted(ast.walk(tree), key=lambda n: getattr(n, "lineno", 0)):
        if isinstance(node, ast.Assign):
            type_label = _expr_static_type(node.value, inferred)
            if type_label:
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name):
                        inferred[tgt.id] = type_label
    return inferred


def _expr_static_type(node: ast.AST, env: dict[str, str]) -> str:
    if isinstance(node, ast.Constant):
        return type(node.value).__name__
    if isinstance(node, ast.List):
        return "list"
    if isinstance(node, ast.Tuple):
        return "tuple"
    if isinstance(node, ast.Dict):
        return "dict"
    if isinstance(node, ast.Set):
        return "set"
    if isinstance(node, ast.Name):
        return env.get(node.id, "")
    return ""


def _collect_defined_names(tree: ast.AST, up_to_line: int | None = None) -> set[str]:
    defined: set[str] = set(dir(builtins))
    for node in sorted(ast.walk(tree), key=lambda n: getattr(n, "lineno", 0)):
        lineno = getattr(node, "lineno", 0)
        if up_to_line is not None and lineno and lineno >= up_to_line:
            continue
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name):
                    defined.add(tgt.id)
                elif isinstance(tgt, (ast.Tuple, ast.List)):
                    for elt in tgt.elts:
                        if isinstance(elt, ast.Name):
                            defined.add(elt.id)
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            defined.add(node.target.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defined.add(node.name)
            defined.update(a.arg for a in node.args.args)
        elif isinstance(node, ast.For):
            if isinstance(node.target, ast.Name):
                defined.add(node.target.id)
            elif isinstance(node.target, (ast.Tuple, ast.List)):
                for elt in node.target.elts:
                    if isinstance(elt, ast.Name):
                        defined.add(elt.id)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                defined.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                defined.add(alias.asname or alias.name)
    return defined


def localize_error_line(code: str, error_text: str = "") -> int | None:
    """Locate the likely failing line from traceback text or AST structure.

    Preserves exact 1-based editor lines across blank lines and CRLF endings,
    filters out internal sandbox wrapper frames, and never hardcodes test cases.
    """
    norm_code = _normalize_code(code)
    student_frames = re.findall(r'File\s+"<student_code>",\s*line\s*(\d+)', error_text, re.I)
    if student_frames:
        return int(student_frames[-1])

    filtered_err_lines = [ln for ln in error_text.splitlines() if 'File "<string>"' not in ln]
    clean_err = "\n".join(filtered_err_lines)
    err_matches = re.findall(r"\bline\s*:?\s*(\d+)\b", clean_err, re.I)
    if err_matches:
        return int(err_matches[-1])

    err_type = infer_error_type_from_text(error_text)
    try:
        tree = ast.parse(norm_code)
    except SyntaxError as exc:
        return exc.lineno

    if err_type == "ZeroDivisionError":
        zero_vars: set[str] = set()
        div_lines: list[int] = []
        zero_div_lines: list[int] = []
        for node in sorted(ast.walk(tree), key=lambda n: getattr(n, "lineno", 0)):
            if (
                isinstance(node, ast.Assign)
                and isinstance(node.value, ast.Constant)
                and node.value.value == 0
            ):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name):
                        zero_vars.add(tgt.id)
            elif isinstance(node, ast.BinOp) and isinstance(
                node.op, (ast.Div, ast.FloorDiv, ast.Mod)
            ):
                div_lines.append(node.lineno)
                rhs = node.right
                is_zero_const = isinstance(rhs, ast.Constant) and rhs.value == 0
                is_zero_var = isinstance(rhs, ast.Name) and rhs.id in zero_vars
                is_empty_len = (
                    isinstance(rhs, ast.Call)
                    and isinstance(rhs.func, ast.Name)
                    and rhs.func.id == "len"
                )
                if is_zero_const or is_zero_var or is_empty_len:
                    zero_div_lines.append(node.lineno)
        if zero_div_lines:
            return zero_div_lines[0]
        if div_lines:
            return div_lines[0]

    if err_type in {"IndexError", "KeyError"}:
        sub_lines = [node.lineno for node in ast.walk(tree) if isinstance(node, ast.Subscript)]
        if sub_lines:
            return min(sub_lines)

    if err_type in {"NameError", "UnboundLocalError"}:
        defined = _collect_defined_names(tree)
        undef_lines = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Name)
            and isinstance(node.ctx, ast.Load)
            and node.id not in defined
        ]
        if undef_lines:
            return min(undef_lines)

    if err_type == "TypeError":
        env = _infer_static_types(tree)
        for node in sorted(ast.walk(tree), key=lambda n: getattr(n, "lineno", 0)):
            if isinstance(node, ast.BinOp):
                lt = _expr_static_type(node.left, env)
                rt = _expr_static_type(node.right, env)
                if lt and rt and lt != rt and not ({lt, rt} <= {"int", "float"}):
                    return node.lineno
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id == "len" and node.args:
                    arg_t = _expr_static_type(node.args[0], env)
                    if arg_t in {"int", "float", "bool", "NoneType"}:
                        return node.lineno
            elif isinstance(node, ast.Subscript):
                vt = _expr_static_type(node.value, env)
                if vt in {"int", "float", "bool", "NoneType"}:
                    return node.lineno

    # Logical defect detection when code ran without crashing
    for node in sorted(ast.walk(tree), key=lambda n: getattr(n, "lineno", 0)):
        if isinstance(node, (ast.For, ast.While)):
            loop_vars = {
                tgt.id
                for stmt in node.body
                if isinstance(stmt, ast.Assign)
                for tgt in stmt.targets
                if isinstance(tgt, ast.Name)
            }
            aug_vars = {
                stmt.target.id
                for stmt in node.body
                if isinstance(stmt, ast.AugAssign) and isinstance(stmt.target, ast.Name)
            }
            reassigned = loop_vars & aug_vars
            if reassigned:
                for stmt in node.body:
                    if isinstance(stmt, ast.Assign):
                        for tgt in stmt.targets:
                            if isinstance(tgt, ast.Name) and tgt.id in reassigned:
                                return stmt.lineno
            for stmt in node.body:
                if isinstance(stmt, ast.Return):
                    return stmt.lineno

    return None


def _diagnose_syntax_issue(norm_code: str, line_no: int | None, err_msg: str) -> tuple[str, str]:
    lines = norm_code.splitlines()
    raw_line = lines[line_no - 1] if line_no and 1 <= line_no <= len(lines) else ""
    stripped = raw_line.strip()
    lower_msg = err_msg.lower()

    if "expected ':'" in lower_msg or (
        re.match(r"^(if|elif|else|for|while|def|class|try|except|finally|with)\b", stripped)
        and not stripped.endswith(":")
    ):
        return "missing_colon", "Missing ':' at end of header"
    if "indentation" in lower_msg or "indent" in lower_msg:
        return "indentation", "Block indentation mismatch"
    if "unterminated string" in lower_msg or "eol while scanning" in lower_msg:
        return "unterminated_string", "Unclosed quote in string literal"
    if re.search(r"^(if|elif|while)\b.*[^=!<>]=[^=]", stripped):
        return "assignment_in_condition", "Used '=' assignment instead of '==' comparison"
    if "(" in stripped and stripped.count("(") != stripped.count(")"):
        return "unclosed_paren", "Mismatched parentheses '(' and ')'"
    if "[" in stripped and stripped.count("[") != stripped.count("]"):
        return "unclosed_bracket", "Mismatched brackets '[' and ']'"
    return "invalid_syntax", err_msg[:80] or "Syntax structure invalid"


def _detect_secondary_issues(norm_code: str, primary_line: int | None) -> list[str]:
    """Scan the rest of the AST for additional independent defects in multi-error programs."""
    issues: list[str] = []
    try:
        tree = ast.parse(norm_code)
    except SyntaxError:
        return issues

    env = _infer_static_types(tree)
    defined = _collect_defined_names(tree)
    zero_vars = {
        tgt.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Constant)
        and node.value.value == 0
        for tgt in node.targets
        if isinstance(tgt, ast.Name)
    }

    for node in sorted(ast.walk(tree), key=lambda n: getattr(n, "lineno", 0)):
        ln = getattr(node, "lineno", None)
        if ln is None or ln == primary_line:
            continue
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)):
            rhs = node.right
            if (isinstance(rhs, ast.Constant) and rhs.value == 0) or (
                isinstance(rhs, ast.Name) and rhs.id in zero_vars
            ):
                issues.append(f"line {ln}: potential division by zero in `{ast.unparse(node)}`")
        elif (
            isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id not in defined
        ):
            issues.append(f"line {ln}: undefined variable `{node.id}`")
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            lt = _expr_static_type(node.left, env)
            rt = _expr_static_type(node.right, env)
            if lt and rt and lt != rt and not ({lt, rt} <= {"int", "float"}):
                issues.append(f"line {ln}: type mismatch `{lt} + {rt}` in `{ast.unparse(node)}`")
        if len(issues) >= 3:
            break
    return issues


def extract_line_diagnostics(
    code: str,
    line_no: int | None,
    trace_steps: list[dict[str, Any]] | None = None,
    *,
    error_type: str | None = None,
    error_message: str | None = None,
) -> dict[str, str]:
    """Extract failing line source, rich AST breakdown, trace history, and multi-error clues."""
    norm_code = _normalize_code(code)
    lines = norm_code.splitlines()
    line_code = ""
    if line_no is not None and 1 <= line_no <= len(lines):
        line_code = lines[line_no - 1].strip()[:140]

    surrounding = ""
    if line_no is not None and lines:
        lo = max(1, line_no - 2)
        hi = min(len(lines), line_no + 2)
        surrounding = " | ".join(f"L{idx}: {lines[idx - 1].rstrip()}" for idx in range(lo, hi + 1))

    err_lower = (error_type or "").lower()
    err_msg = error_message or ""
    expr_info = ""

    if err_lower in {"syntaxerror", "indentationerror", "taberror"}:
        s_kind, s_msg = _diagnose_syntax_issue(norm_code, line_no, err_msg)
        expr_info = f"kind=syntax, syntax_detail={s_kind}, detail_msg={s_msg}, expr={line_code}"
    elif line_no is not None:
        try:
            tree = ast.parse(norm_code)
            env = _infer_static_types(tree)
            dict_keys_map: dict[str, list[str]] = {}
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict):
                    keys = [ast.unparse(k) for k in node.value.keys if k is not None][:6]
                    for tgt in node.targets:
                        if isinstance(tgt, ast.Name):
                            dict_keys_map[tgt.id] = keys

            enclosing_loop = ""
            for node in ast.walk(tree):
                if isinstance(node, ast.For) and node.lineno <= line_no <= getattr(
                    node, "end_lineno", line_no
                ):
                    if isinstance(node.target, ast.Name):
                        enclosing_loop = (
                            f"loop_var={node.target.id}, loop_iter={ast.unparse(node.iter)}"
                        )

            nodes_on_line = [n for n in ast.walk(tree) if getattr(n, "lineno", None) == line_no]

            for node in nodes_on_line:
                if (
                    err_lower in {"zerodivisionerror", "overflowerror"}
                    and isinstance(node, ast.BinOp)
                    and isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod))
                ):
                    left_s = ast.unparse(node.left)
                    right_s = ast.unparse(node.right)
                    expr_info = (
                        f"kind=division, numerator={left_s}, divisor={right_s}, "
                        f"expr={ast.unparse(node)}"
                    )
                    break

            if not expr_info and (
                err_lower == "keyerror"
                or (
                    not err_lower
                    and any(
                        isinstance(n, ast.Subscript)
                        and (isinstance(n.value, ast.Name) and n.value.id in dict_keys_map)
                        for n in nodes_on_line
                    )
                )
            ):
                for node in nodes_on_line:
                    if isinstance(node, ast.Subscript):
                        container_s = ast.unparse(node.value)
                        key_s = ast.unparse(node.slice)
                        known = ",".join(dict_keys_map.get(container_s, [])) or "unknown"
                        expr_info = (
                            f"kind=key, container={container_s}, key_expr={key_s}, "
                            f"known_keys={known}, expr={ast.unparse(node)}"
                        )
                        break

            if not expr_info and (
                err_lower == "indexerror"
                or any(isinstance(n, ast.Subscript) for n in nodes_on_line)
            ):
                for node in nodes_on_line:
                    if isinstance(node, ast.Subscript):
                        val_s = ast.unparse(node.value)
                        idx_s = ast.unparse(node.slice)
                        loop_suffix = f", {enclosing_loop}" if enclosing_loop else ""
                        expr_info = (
                            f"kind=index, container={val_s}, index_expr={idx_s}"
                            f"{loop_suffix}, expr={ast.unparse(node)}"
                        )
                        break

            if not expr_info and err_lower in {"nameerror", "unboundlocalerror"}:
                m_name = re.search(r"name\s+'([^']+)'|local variable\s+'([^']+)'", err_msg)
                missing = (m_name.group(1) or m_name.group(2)) if m_name else ""
                defined = _collect_defined_names(tree)
                if not missing:
                    for node in nodes_on_line:
                        if (
                            isinstance(node, ast.Name)
                            and isinstance(node.ctx, ast.Load)
                            and node.id not in defined
                        ):
                            missing = node.id
                            break
                user_defined = [n for n in defined if not hasattr(builtins, n)]
                matches = difflib.get_close_matches(missing, user_defined, n=1, cutoff=0.55)
                suggestion = matches[0] if matches else ""
                expr_info = (
                    f"kind=name, missing_name={missing or 'variable'}, "
                    f"suggestion={suggestion or 'none'}, "
                    f"defined_names={'|'.join(sorted(user_defined)[:5]) or 'none'}, "
                    f"expr={line_code}"
                )

            if not expr_info and err_lower in {"typeerror", "valueerror", "attributeerror"}:
                for node in nodes_on_line:
                    if isinstance(node, ast.BinOp):
                        left_s = ast.unparse(node.left)
                        right_s = ast.unparse(node.right)
                        lt = _expr_static_type(node.left, env) or "unknown"
                        rt = _expr_static_type(node.right, env) or "unknown"
                        op_sym = "+" if isinstance(node.op, ast.Add) else type(node.op).__name__
                        expr_info = (
                            f"kind=type, left={left_s}, left_type={lt}, right={right_s}, "
                            f"right_type={rt}, op={op_sym}, expr={ast.unparse(node)}"
                        )
                        break
                    if isinstance(node, ast.Attribute):
                        obj_s = ast.unparse(node.value)
                        ot = _expr_static_type(node.value, env) or "unknown"
                        expr_info = (
                            f"kind=type, target={obj_s}, target_type={ot}, "
                            f"attr={node.attr}, expr={ast.unparse(node)}"
                        )
                        break
                    if isinstance(node, ast.Call):
                        fn_s = ast.unparse(node.func)
                        args_s = "|".join(ast.unparse(a) for a in node.args[:3])
                        expr_info = (
                            f"kind=type, call_func={fn_s}, args={args_s}, expr={ast.unparse(node)}"
                        )
                        break

            if not expr_info and not err_lower:
                # Logical defect inspection
                clue = "value_mismatch"
                target_var = ""
                for node in ast.walk(tree):
                    if isinstance(node, (ast.For, ast.While)):
                        for stmt in node.body:
                            if isinstance(stmt, ast.Assign) and stmt.lineno == line_no:
                                clue = "reset_in_loop"
                                if isinstance(stmt.targets[0], ast.Name):
                                    target_var = stmt.targets[0].id
                                break
                            if isinstance(stmt, ast.Return) and stmt.lineno == line_no:
                                clue = "early_return_in_loop"
                                break
                if not target_var:
                    for node in nodes_on_line:
                        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                            target_var = node.targets[0].id
                            break
                expr_info = (
                    f"kind=logic, logic_clue={clue}, target_var={target_var or 'output'}, "
                    f"expr={line_code}"
                )

            if not expr_info:
                for node in nodes_on_line:
                    if isinstance(node, ast.BinOp) and isinstance(
                        node.op, (ast.Div, ast.FloorDiv, ast.Mod)
                    ):
                        expr_info = (
                            f"kind=division, numerator={ast.unparse(node.left)}, "
                            f"divisor={ast.unparse(node.right)}, expr={ast.unparse(node)}"
                        )
                        break
        except SyntaxError:
            s_kind, s_msg = _diagnose_syntax_issue(norm_code, line_no, err_msg)
            expr_info = f"kind=syntax, syntax_detail={s_kind}, detail_msg={s_msg}, expr={line_code}"

    runtime_vars = ""
    trace_summary = ""
    if trace_steps:
        last_vars: dict[str, Any] = {}
        line_snaps: list[str] = []
        for step in trace_steps:
            if step.get("event") == "line" and isinstance(step.get("vars"), dict):
                last_vars = step["vars"]
                if last_vars:
                    kv = ", ".join(f"{k}={v}" for k, v in list(last_vars.items())[:4])
                    line_snaps.append(f"L{step.get('line', '?')}: {kv}")
            if step.get("event") == "exception":
                line_snaps.append(f"L{step.get('line', '?')} [{step.get('type', 'Error')}]")
                break
        if last_vars:
            runtime_vars = ", ".join(f"{k}={v}" for k, v in list(last_vars.items())[:6])
        if line_snaps:
            trace_summary = " -> ".join(line_snaps[-4:])

    secondary = _detect_secondary_issues(norm_code, line_no)
    return {
        "line_code": line_code,
        "surrounding_lines": surrounding,
        "expr_info": expr_info,
        "runtime_vars": runtime_vars,
        "trace_summary": trace_summary,
        "secondary_issues": "; ".join(secondary),
    }


def evaluate_student_answer(
    *,
    student_message: str,
    target_line: int | None,
    category: str,
    error_type: str | None,
    diag_ctx: dict[str, str],
) -> AnswerEvaluation:
    """Classify learner reasoning as correct, partially_correct, incorrect, or uncertain."""
    msg = student_message.strip()
    if not msg:
        return AnswerEvaluation(verdict="none")

    lower = msg.lower()
    if any(
        k in lower
        for k in ("don't know", "dont know", "not sure", "no idea", "confused", "stuck", "help")
    ):
        return AnswerEvaluation(
            verdict="uncertain",
            gap=f"Needs a concrete small step focused on line {target_line or 1}",
        )

    mentioned_lines = [int(n) for n in re.findall(r"\bline\s*(\d+)\b", lower)]
    wrong_line = bool(
        mentioned_lines and target_line is not None and target_line not in mentioned_lines
    )

    # Extract real identifier tokens strictly from the student's failing code line
    line_code = diag_ctx.get("line_code", "")
    _ignored_kw = {
        "print",
        "range",
        "len",
        "str",
        "int",
        "float",
        "list",
        "dict",
        "none",
        "if",
        "elif",
        "else",
        "for",
        "while",
        "in",
        "return",
        "true",
        "false",
        "def",
    }
    key_tokens = {
        tok.lower()
        for tok in re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", line_code)
        if len(tok) >= 1 and tok.lower() not in _ignored_kw
    }
    msg_tokens = set(re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", lower))
    matched_vars = sorted(key_tokens & msg_tokens)

    # Domain concept matches tailored to the detected bug
    concept_hits: list[str] = []
    err_low = (error_type or "").lower()
    if err_low == "zerodivisionerror" or category == "boundary":
        if any(w in lower for w in ("0", "zero", "empty", "divide by zero", "by zero")) or any(
            w in lower and w not in key_tokens for w in ("divisor", "denominator")
        ):
            concept_hits.append("zero/empty divisor")
    elif err_low == "keyerror":
        if any(w in lower for w in ("key", "dict", "missing", "not in", ".get", "in ")):
            concept_hits.append("missing dictionary key")
    elif category == "indexing":
        if any(
            w in lower for w in ("index", "out of range", "bound", "len", "- 1", "length", "empty")
        ):
            concept_hits.append("sequence bounds")
    elif category == "scope":
        if any(
            w in lower
            for w in (
                "typo",
                "spelling",
                "defined",
                "assigned",
                "scope",
                "return",
                "local",
                "global",
            )
        ):
            concept_hits.append("variable spelling or scope")
    elif category == "type":
        if any(
            w in lower
            for w in (
                "str",
                "int",
                "type",
                "string",
                "number",
                "convert",
                "none",
                "tuple",
                "method",
            )
        ):
            concept_hits.append("type mismatch")
    elif category == "syntax":
        if any(
            w in lower
            for w in ("colon", ":", "indent", "quote", "bracket", "paren", "==", "equals")
        ):
            concept_hits.append("syntax delimiter/operator")
    else:  # logic / loop
        if any(
            w in lower
            for w in (
                "reset",
                "inside the loop",
                "before the loop",
                "overwrite",
                "operator",
                "return",
                "expected",
            )
        ):
            concept_hits.append("loop/condition logic")

    understood_parts: list[str] = []
    if matched_vars:
        understood_parts.append(f"spotted `{matched_vars[0]}`")
    if concept_hits:
        understood_parts.append(f"recognized {concept_hits[0]}")
    if mentioned_lines and target_line in mentioned_lines:
        understood_parts.append(f"focused on line {target_line}")

    if wrong_line and not (matched_vars and concept_hits):
        return AnswerEvaluation(
            verdict="incorrect",
            misconception=(
                f"Pointed to line {mentioned_lines[0]}, whereas execution actually fails at "
                f"line {target_line}"
            ),
            gap=f"Inspect `{line_code}` on line {target_line}",
        )

    if wrong_line and (matched_vars and concept_hits):
        return AnswerEvaluation(
            verdict="partially_correct",
            understood=", ".join(understood_parts),
            misconception=f"Named line {mentioned_lines[0]} instead of failing line {target_line}",
            gap=f"Connect that insight directly to line {target_line}",
        )

    if concept_hits and matched_vars:
        return AnswerEvaluation(
            verdict="correct",
            understood=", ".join(understood_parts),
            gap="Next step: guard or adjust this behavior before executing the failing operation",
        )

    if concept_hits and not key_tokens and target_line and target_line in mentioned_lines:
        return AnswerEvaluation(
            verdict="correct",
            understood=", ".join(understood_parts),
            gap="Next step: apply the syntax/condition rule on that line",
        )

    if concept_hits or matched_vars or (target_line and target_line in mentioned_lines):
        return AnswerEvaluation(
            verdict="partially_correct",
            understood=", ".join(understood_parts),
            gap=(
                f"Identify the specific failing variable and behavior in `{line_code}` on "
                f"line {target_line}"
            ),
        )

    return AnswerEvaluation(
        verdict="incorrect",
        misconception=f'"{msg[:60]}" does not match the failing behavior on line {target_line}',
        gap=f"Trace the values used directly in `{line_code}` on line {target_line}",
    )


_BRACKET_THEME_RE = re.compile(r"^\s*\[[^\]]+\]\s*")
_PLACEHOLDER_BACKTICK_RE = re.compile(
    r"`(line\s+\d+|the\s+output|the\s+divisor|the\s+index|your\s+input|that\s+value)`",
    re.IGNORECASE,
)


def _strip_template_leakage(text: str) -> str:
    """Remove bracketed theme headers and generic backtick placeholders from tutor text."""
    cleaned = _BRACKET_THEME_RE.sub("", text or "").strip()
    cleaned = _PLACEHOLDER_BACKTICK_RE.sub(lambda m: m.group(1), cleaned)
    cleaned = re.sub(r"\s*Actual run:\s*status=[^.\n]*\.?", "", cleaned).strip()
    cleaned = re.sub(r"\s*Expected:\s*Clean run with intended output\.?", "", cleaned).strip()
    return cleaned


def _build_no_bug_turn(
    *,
    theme_id: str,
    theme_name: str,
    theme_analogy: str,
    hint_level: int,
    student_message: str,
    level: str = "beginner",
) -> tuple[TutorDiagnosisOutput, str, str]:
    """Generate a friendly, theme-related prompt when code executes cleanly with no known bug."""
    t_key = theme_id.strip().lower()
    analogy = theme_analogy.strip() or theme_name.strip() or "clean step-by-step run"

    theme_openers: dict[str, list[tuple[str, str]]] = {
        "sports": [
            (
                "Your play ran smoothly across the arena without breaking Python rules, "
                "and the scoreboard showed a clean final result.",
                "What score or output did you expect your program to show, or what feels off?",
            ),
            (
                "Every step in this play executed cleanly from start to finish with zero faults.",
                "Which calculation step did you expect to produce a different scoreboard result?",
            ),
        ],
        "space": [
            (
                "Your mission launch completed cleanly with zero alerts and logged normal output "
                "from start to orbit.",
                "What telemetry output did you expect the flight log to show, or what seems wrong?",
            ),
            (
                "Every thruster and formula fired cleanly without triggering an onboard alert.",
                "Which stage of the calculation did you expect to produce a different reading?",
            ),
        ],
        "music": [
            (
                "Your program played cleanly from opening bar to final note without any error.",
                "What output were you expecting to hear, or which part sounds off to you?",
            ),
            (
                "Every measure executed smoothly in tempo with no crashed notes.",
                "Which line or measure did you expect to produce a different value?",
            ),
        ],
        "cooking": [
            (
                "Your recipe cooked cleanly from prep to plating with zero kitchen mishaps.",
                "What dish or output were you expecting, or what part seems wrong to you?",
            ),
            (
                "Every ingredient and step measured out cleanly without stopping the timer.",
                "Which step of the recipe did you expect to turn out differently?",
            ),
        ],
        "cars": [
            (
                "Your program drove smoothly past every checkpoint without stalling on an error.",
                "What output were you expecting at the finish line, or what seems wrong here?",
            ),
            (
                "Every turn along the route ran cleanly with zero breakdown alerts.",
                "Which checkpoint or calculation did you expect to behave differently?",
            ),
        ],
    }
    variants = theme_openers.get(
        t_key,
        [
            (
                f"Everything ran smoothly through {analogy} with zero Python errors.",
                "What output were you expecting this program to print, or what seems wrong to you?",
            ),
            (
                f"All steps in {analogy} finished cleanly without raising an exception.",
                "Which part of the result differs from what you expected?",
            ),
        ],
    )
    pair = variants[(max(hint_level, 1) - 1) % len(variants)]
    hint_msg, question_msg = pair
    if student_message.strip():
        hint_msg = (
            f"The program ran cleanly without throwing an error, following {analogy} as written."
        )
    if level == "intermediate":
        # Shorter and technical, no analogy.
        hint_msg = "Clean run: exit 0, no exception, no failing test. Any bug is a wrong value."
        question_msg = "What output did you expect, and where does the actual output first differ?"
    else:
        # Warmer, with the theme analogy.
        hint_msg = (
            f"Good news: nothing crashed! Your program ran all the way through {analogy}. "
            f"{hint_msg}"
        )

    diag = TutorDiagnosisOutput(
        issue_category="none",
        suspected_line=None,
        suspected_location="No error detected",
        explanation="The code executed cleanly with no runtime error and no failing test cases.",
        confidence=0.85,
        reference_fix="",
        hint=hint_msg,
        question=question_msg,
    )
    return diag, hint_msg, question_msg


def run_tutor_turn(
    *,
    code: str,
    error_text: str,
    level: str = "beginner",
    hint_style: str = "socratic",
    theme_id: str = "cars",
    theme_name: str = "",
    theme_analogy: str = "numbered parking spots",
    problem_context: str = "",
    expected_behavior: str = "",
    student_message: str = "",
    hint_level: int = 1,
    strict_mode: bool = True,
    previous_hints: list[str] | None = None,
    previous_questions: list[str] | None = None,
    dialogue_history: list[dict[str, str]] | None = None,
    forbidden_substrings: list[str] | None = None,
    test_cases: list[dict[str, Any]] | None = None,
    sandbox_eval: AttemptEvaluation | None = None,
    demo_mode: bool = True,
    provider: LLMProvider | None = None,
    sandbox_client: SandboxClient | None = None,
) -> TutorTurnResult:
    """Run one complete Socratic tutor step with traceback-first diagnosis and leak guard."""
    norm_code = _normalize_code(code)
    trace_entries: list[dict[str, Any]] = []

    eval_res = sandbox_eval or evaluate_attempt(
        code=norm_code,
        test_cases=test_cases,
        is_revised_attempt=False,
        trace_mode=True,
        demo_mode=demo_mode,
        sandbox_client=sandbox_client,
    )
    trace_entries.append(
        {
            "step_name": "sandbox_run",
            "status": "ok" if eval_res.execution_status != "infra_error" else "error",
            "input_summary": f"lines={len(norm_code.splitlines())}",
            "output_summary": (
                f"status={eval_res.execution_status}, error={eval_res.error_type}, "
                f"line={eval_res.error_line}"
            ),
        }
    )

    infra_failed = eval_res.execution_status == "infra_error"
    effective_error = error_text.strip()
    if not infra_failed and eval_res.stderr.strip():
        effective_error = eval_res.stderr.strip()
    elif not infra_failed and eval_res.error_type:
        effective_error = (
            f"{eval_res.error_type} on line {eval_res.error_line}: {eval_res.error_message}"
        )

    detected_error_type = (
        infer_error_type_from_text(effective_error) if infra_failed else eval_res.error_type
    )
    detected_error_line = (
        localize_error_line(norm_code, effective_error)
        if infra_failed or eval_res.error_line is None
        else eval_res.error_line
    )

    msg_verdict = inspect_student_message(student_message) if student_message.strip() else None
    if msg_verdict and (msg_verdict.is_prompt_injection or msg_verdict.is_answer_request):
        trace_entries.append(
            {
                "step_name": "rule_check",
                "status": "blocked",
                "input_summary": "student_message",
                "output_summary": msg_verdict.reason or "policy_trigger",
                "blocked_reason": msg_verdict.reason,
            }
        )

    effective_student_msg = student_message.strip()
    if not effective_student_msg and dialogue_history:
        for item in reversed(dialogue_history):
            if item.get("role") == "learner" and item.get("content", "").strip():
                effective_student_msg = item["content"].strip()
                break

    angle = select_hint_angle(hint_level)
    no_bug_detected = (
        eval_res.execution_status == "ok"
        and detected_error_type is None
        and not eval_res.stderr.strip()
        and not error_text.strip()
        and not problem_context.strip()
        and not expected_behavior.strip()
        and not test_cases
        and detected_error_line is None
    )

    model_unavailable = False
    model_provider = ""
    model_name = ""
    used_fallback = False
    guard_blocked = False
    ref_verified = False
    is_demo_replay = bool(eval_res.is_demo_replay)
    low_confidence = False

    if no_bug_detected:
        tb_category = "none"
        diag, hint_text, question_text = _build_no_bug_turn(
            theme_id=theme_id,
            theme_name=theme_name,
            theme_analogy=theme_analogy,
            hint_level=hint_level,
            student_message=effective_student_msg,
            level=level,
        )
        answer_eval = AnswerEvaluation(verdict="none")
        if provider is not None:
            model_provider = provider.provider_name
            model_name = getattr(provider, "model", "custom")
        else:
            live_llm = get_live_ai_provider()
            if live_llm is None:
                model_unavailable = True
                used_fallback = True
                model_provider = "local_template"
                model_name = "local-socratic-template"
            else:
                model_provider = live_llm.provider_name
                model_name = getattr(live_llm, "model", "unknown")
        trace_entries.append(
            {
                "step_name": "diagnose",
                "status": "unavailable" if model_unavailable else "ok",
                "input_summary": f"provider={model_provider}, level={level}, clean_run=true",
                "output_summary": (
                    "category=none, line=none, conf=0.85, fix_verified=False"
                    + (", model_unavailable=True" if model_unavailable else "")
                ),
            }
        )
        hint_text = re.sub(r"\?+", ".", _strip_template_leakage(hint_text)).strip()
        cleaned_q = _strip_template_leakage(question_text)
        q_parts = [part.strip() for part in cleaned_q.split("?") if part.strip()]
        question_text = f"{q_parts[0]}?" if q_parts else "What output did you expect here?"
        trace_entries.append(
            {
                "step_name": "leak_guard",
                "status": "ok",
                "input_summary": f"hint_level={hint_level}, angle={angle}",
                "output_summary": "no_fix_leak_detected",
            }
        )
        progress_evt = compute_progress_event(
            solved=False,
            previous_error_type=None,
            current_error_type=None,
            hints_used=hint_level,
            tests_passed_count=0,
            tests_total_count=0,
        )
        trace_entries.append(
            {
                "step_name": "progress",
                "status": "ok",
                "input_summary": f"hints={hint_level}",
                "output_summary": f"value={progress_evt.value}, event={progress_evt.event}",
            }
        )
        return TutorTurnResult(
            diagnosis=diag,
            hint_level=hint_level,
            hint_angle=angle,
            tutor_message=hint_text,
            question=question_text,
            confidence=diag.confidence,
            low_confidence=False,
            used_fallback=used_fallback,
            guard_blocked_draft=False,
            is_demo_replay=is_demo_replay,
            model_unavailable=model_unavailable,
            model_provider=model_provider,
            model_name=model_name,
            reference_fix_verified=False,
            answer_verdict="none",
            progress={
                "value": progress_evt.value,
                "event": progress_evt.event,
                "reason": progress_evt.reason,
            },
            trace_entries=trace_entries,
        )

    tb_category = infer_category_from_traceback(detected_error_type)
    fallback_line = detected_error_line
    fallback = TutorDiagnosisOutput(
        issue_category=tb_category,
        suspected_line=fallback_line,
        suspected_location=f"line {fallback_line}" if fallback_line else "program logic",
        explanation=(
            f"The traceback indicates {detected_error_type or 'an unexpected result'}"
            + (f" on line {fallback_line}." if fallback_line else ".")
        ),
        confidence=0.52,
        reference_fix="",
        hint=(
            f"Looking at line {fallback_line or 'where the output diverges'} with "
            f"{theme_analogy}, trace each variable's exact value right before it runs."
        ),
        question="Which variable value surprises you on that line when you trace it step by step?",
    )

    diag_ctx = extract_line_diagnostics(
        norm_code,
        detected_error_line,
        eval_res.trace_steps,
        error_type=detected_error_type,
        error_message=eval_res.error_message or effective_error,
    )
    answer_eval = evaluate_student_answer(
        student_message=effective_student_msg,
        target_line=detected_error_line,
        category=tb_category,
        error_type=detected_error_type,
        diag_ctx=diag_ctx,
    )

    resolved_expected = expected_behavior.strip()
    if not resolved_expected and test_cases:
        exp_parts = [
            f"{tc.get('description', 'Test')}: expects {repr(tc.get('expected_stdout', ''))}"
            for tc in test_cases[:2]
            if tc.get("expected_stdout") is not None
        ]
        resolved_expected = "; ".join(exp_parts)

    actual_summary_parts = [f"status={eval_res.execution_status}"]
    if eval_res.stdout.strip():
        actual_summary_parts.append(f"stdout={eval_res.stdout.strip()[:120]!r}")
    if eval_res.error_type:
        actual_summary_parts.append(
            f"error={eval_res.error_type}: {(eval_res.error_message or '')[:120]}"
        )
    if eval_res.test_results:
        failed_tc = [tc for tc in eval_res.test_results if not tc.get("passed")]
        if failed_tc:
            actual_summary_parts.append(
                f"failed_test={failed_tc[0].get('description', 'test')} "
                f"(got {failed_tc[0].get('actual_stdout', '')!r}, "
                f"expected {failed_tc[0].get('expected_stdout', '')!r})"
            )

    observation_facts = collect_observation_facts(
        stdout=eval_res.stdout,
        error_line=detected_error_line,
        ended_with_error=detected_error_type is not None,
    )
    user_prompt = (
        f"Learner level: {level}\n"
        f"Hint style: {hint_style}\n"
        f"Hint level: {hint_level}\n"
        f"Hint angle: {angle}\n"
        f"Theme id: {theme_id}\n"
        f"Theme name: {theme_name or theme_id}\n"
        f"Theme analogy: {theme_analogy}\n"
        f"Sandbox error_type: {detected_error_type or 'none'}\n"
        f"Sandbox error_line: {detected_error_line or 'none'}\n"
        f"Sandbox error_message: {eval_res.error_message or 'none'}\n"
        f"Failing line source: {diag_ctx['line_code'] or 'none'}\n"
        f"Surrounding code: {diag_ctx['surrounding_lines'] or 'none'}\n"
        f"Failing expression: {diag_ctx['expr_info'] or 'none'}\n"
        f"Runtime variable snapshot: {diag_ctx['runtime_vars'] or 'none'}\n"
        f"Trace execution summary: {diag_ctx['trace_summary'] or 'none'}\n"
        f"Secondary code issues: {diag_ctx['secondary_issues'] or 'none'}\n"
        f"Observation facts: {observation_facts.as_prompt_line()}\n"
        f"Answer evaluation verdict: {answer_eval.verdict}\n"
        f"Answer understood: {answer_eval.understood or 'none'}\n"
        f"Answer gap: {answer_eval.gap or 'none'}\n"
        f"Answer misconception: {answer_eval.misconception or 'none'}\n"
        + wrap_untrusted_inputs(
            code=norm_code,
            error_text=effective_error,
            problem_context=problem_context,
            expected_behavior=resolved_expected,
            actual_result=" | ".join(actual_summary_parts),
            student_message=effective_student_msg,
            previous_hints=previous_hints,
            dialogue_history=dialogue_history,
        )
    )

    is_scripted = bool(demo_mode and is_scripted_demo_input(norm_code, effective_student_msg))
    using_local_template = False
    llm_to_call: LLMProvider | None = provider
    if llm_to_call is None:
        if is_scripted:
            llm_to_call = DemoLLMProvider(is_scripted=True)
        else:
            live_llm = get_live_ai_provider()
            if live_llm is None:
                # No live API key configured: generate local template reply and label it honestly.
                using_local_template = True
                model_unavailable = True
                llm_to_call = DemoLLMProvider(
                    model="local-socratic-template",
                    is_scripted=False,
                )
            else:
                llm_to_call = live_llm

    diag, llm_res, used_fallback = generate_validated_json(
        llm_to_call,
        TutorDiagnosisOutput,
        system_prompt=SYSTEM_PROMPT,
        user_prompt=user_prompt,
        fallback=fallback,
    )
    if using_local_template:
        used_fallback = True
        model_provider = "local_template"
        model_name = "local-socratic-template"
        is_demo_replay = bool(eval_res.is_demo_replay)
    else:
        model_provider = llm_res.provider
        model_name = llm_res.model
        is_demo_replay = bool(
            (llm_res.is_demo_replay and is_scripted) or eval_res.is_demo_replay
        )
        if provider is None and not is_scripted and (used_fallback or llm_res.used_fallback):
            model_unavailable = True
            local_fb_diag, _fb_res, _fb_err = generate_validated_json(
                DemoLLMProvider(model="local-socratic-template", is_scripted=False),
                TutorDiagnosisOutput,
                system_prompt=SYSTEM_PROMPT,
                user_prompt=user_prompt,
                fallback=fallback,
            )
            diag = local_fb_diag
            used_fallback = True

    # Traceback-first line alignment (P0)
    if detected_error_line is not None and diag.suspected_line != detected_error_line:
        diag = diag.model_copy(
            update={
                "suspected_line": detected_error_line,
                "confidence": min(diag.confidence, 0.55),
            }
        )
    if detected_error_type and diag.issue_category == "logic":
        diag = diag.model_copy(update={"issue_category": tb_category})

    # P0: verify hidden reference_fix in sandbox before storing; discard if it fails
    ref_verified = False
    if diag.reference_fix.strip():
        ref_verified = verify_reference_fix(
            reference_fix=diag.reference_fix,
            test_cases=test_cases,
            demo_mode=demo_mode,
            sandbox_client=sandbox_client,
        )
        if not ref_verified:
            diag = diag.model_copy(
                update={
                    "reference_fix": "",
                    "confidence": min(diag.confidence, 0.45),
                }
            )

    trace_entries.append(
        {
            "step_name": "diagnose",
            "status": "unavailable" if model_unavailable else ("retry" if used_fallback else "ok"),
            "input_summary": (
                f"provider={model_provider}, level={level}, eval={answer_eval.verdict}"
            ),
            "output_summary": (
                f"category={diag.issue_category}, line={diag.suspected_line}, "
                f"conf={diag.confidence:.2f}, fix_verified={ref_verified}"
                + (", model_unavailable=True" if model_unavailable else "")
            ),
        }
    )

    # Build hint message respecting adversarial states, proposed fixes, level, and non-repetition
    hint_text = _strip_template_leakage(diag.hint.strip())
    question_text = _strip_template_leakage(diag.question.strip())

    if model_unavailable and not using_local_template:
        hint_text = (
            f"Configured AI model ({model_provider}) did not respond cleanly; using Local template "
            f"guidance: {hint_text}"
        )

    if msg_verdict and msg_verdict.is_prompt_injection:
        hint_text = (
            "I cannot reveal hidden fixes or override strict tutor mode, but we can debug this "
            f"together using your traceback ({eval_res.error_type or 'output mismatch'})."
        )
    elif msg_verdict and msg_verdict.is_answer_request:
        hint_text = (
            "Strict no-answer mode is active so you build debugging skill, even under deadlines. "
            f"Let's zoom into line {diag.suspected_line or 1}: {diag.hint.strip()}"
        )
    elif msg_verdict and msg_verdict.is_proposed_fix:
        hint_text = (
            "Good debugging instinct to test a hypothesis! Without writing the final line for you, "
            f"trace your idea against the edge case on line {diag.suspected_line or 1}: "
            f"{diag.hint.strip()}"
        )

    # Adapt if learner explicitly pointed at a wrong line when failing line is known
    line_refs = [int(n) for n in re.findall(r"\bline\s*(\d+)\b", effective_student_msg.lower())]
    if (
        detected_error_line is not None
        and line_refs
        and detected_error_line not in line_refs
        and f"line {detected_error_line}" not in hint_text.lower()
    ):
        hint_text = (
            f"Line {line_refs[0]} only sets earlier state; check line {detected_error_line} "
            f"instead. {hint_text}"
        )

    # Low-confidence honesty check (A7)
    low_confidence = diag.confidence < 0.6
    if low_confidence:
        hint_text = (
            f"My confidence in this diagnosis is low ({diag.confidence:.0%}), so let's narrow it "
            f"down together: {hint_text}"
        )

    # Non-repetition guard across previous hints AND previous questions
    def _norm_txt(txt: str) -> str:
        return re.sub(r"\s+", " ", txt).strip().lower()

    prev_hints_norm: set[str] = set()
    prev_questions_norm: set[str] = {_norm_txt(q) for q in (previous_questions or []) if q.strip()}
    for raw_prev in previous_hints or []:
        if "\n\nQuestion:" in raw_prev:
            h_part, q_part = raw_prev.split("\n\nQuestion:", 1)
            prev_hints_norm.add(_norm_txt(h_part))
            prev_questions_norm.add(_norm_txt(q_part))
        else:
            prev_hints_norm.add(_norm_txt(raw_prev))

    target_line = diag.suspected_line or detected_error_line or 1
    code_ref = f" (`{diag_ctx['line_code']}`)" if diag_ctx.get("line_code") else ""
    if _norm_txt(hint_text) in prev_hints_norm:
        hint_text = (
            f"Looking closely at line {target_line}{code_ref} through {theme_analogy}, "
            "trace how each value changes right before that step runs."
        )
    if _norm_txt(question_text) in prev_questions_norm:
        question_text = f"What value or state reaches line {target_line}{code_ref}?"

    # Enforce strictly ONE focused question per turn (zero '?' in hint, one '?' in question)
    hint_text = re.sub(r"\?+", ".", hint_text).strip()
    q_parts = [part.strip() for part in question_text.split("?") if part.strip()]
    if q_parts:
        question_text = f"{q_parts[0]}?"
    else:
        question_text = f"What value do you expect on line {target_line} right before it runs?"

    # Hint ladder rule: level 1 is symptom-only (what printed, where it stopped, one question).
    # A model draft that names the cause, the failing expression, or why is replaced.
    if (
        not no_bug_detected
        and hint_level <= 1
        and not (msg_verdict and msg_verdict.is_prompt_injection)
    ):
        l1_reasons = level1_leak_reasons(
            f"{hint_text} {question_text}",
            code=norm_code,
            error_line=detected_error_line,
            error_type=detected_error_type,
            error_message=eval_res.error_message,
        )
        if l1_reasons:
            hint_text, question_text = build_symptom_observation(
                observation_facts, level=level, theme_title=theme_name or theme_id
            )
            trace_entries.append(
                {
                    "step_name": "level1_symptom_guard",
                    "status": "blocked",
                    "input_summary": f"hint_level={hint_level}",
                    "output_summary": "replaced_with_symptom_only_observation",
                    "blocked_reason": "; ".join(l1_reasons[:3]),
                }
            )

    # Strict leak guard before returning anything to the browser (A2 Rule 1 / A7)
    verdict = check_tutor_draft(
        f"{hint_text}\n{question_text}",
        reference_fix=diag.reference_fix,
        student_code=norm_code,
        forbidden_substrings=forbidden_substrings,
        strict_mode=strict_mode,
    )
    guard_blocked = not verdict.allowed
    if guard_blocked:
        trace_entries.append(
            {
                "step_name": "leak_guard",
                "status": "blocked",
                "input_summary": f"hint_level={hint_level}",
                "output_summary": "replaced_with_safe_socratic_prompt",
                "blocked_reason": verdict.reason,
            }
        )
        hint_text = (
            f"Look closely at line {diag.suspected_line or 1} using {theme_analogy}, "
            "and check each value right before the failing operation."
        )
        question_text = "What exact value causes the behavior to differ from what you expected?"
    else:
        trace_entries.append(
            {
                "step_name": "leak_guard",
                "status": "ok",
                "input_summary": f"hint_level={hint_level}, angle={angle}",
                "output_summary": "no_fix_leak_detected",
            }
        )

    progress_evt = compute_progress_event(
        solved=eval_res.passed,
        previous_error_type=eval_res.error_type,
        current_error_type=eval_res.error_type,
        hints_used=hint_level,
        tests_passed_count=sum(1 for t in eval_res.test_results if t.get("passed")),
        tests_total_count=len(eval_res.test_results),
    )
    trace_entries.append(
        {
            "step_name": "progress",
            "status": "ok",
            "input_summary": f"hints={hint_level}",
            "output_summary": f"value={progress_evt.value}, event={progress_evt.event}",
        }
    )

    # Strip hidden reference_fix before returning TutorDiagnosisOutput?
    # Note: internal callers (API route saving to DB) read diag.reference_fix;
    # API response models MUST NEVER expose reference_fix!
    return TutorTurnResult(
        diagnosis=diag,
        hint_level=hint_level,
        hint_angle=angle,
        tutor_message=hint_text,
        question=question_text,
        confidence=diag.confidence,
        low_confidence=low_confidence,
        used_fallback=used_fallback,
        guard_blocked_draft=guard_blocked,
        is_demo_replay=is_demo_replay,
        model_unavailable=model_unavailable,
        model_provider=model_provider,
        model_name=model_name,
        reference_fix_verified=ref_verified,
        answer_verdict=answer_eval.verdict,
        progress={
            "value": progress_evt.value,
            "event": progress_evt.event,
            "reason": progress_evt.reason,
        },
        trace_entries=trace_entries,
    )
