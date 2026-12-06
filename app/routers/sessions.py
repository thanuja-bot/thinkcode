"""Session intake, tutor dialogue (HTMX + SSE), trace animation, and summary routes."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.dependencies import require_user
from app.models.entities import (
    AgentTrace,
    Attempt,
    BugCard,
    ClassEnrollment,
    Classroom,
    Diagnosis,
    DialogueTurn,
    Exercise,
    LearningRecord,
    TutorSession,
    User,
)
from app.services.auth import log_trace
from app.services.llm import get_live_ai_provider
from app.services.progress import compute_progress_event
from app.services.themes import (
    create_or_get_custom_theme,
    get_theme_config,
    list_all_themes,
    resolve_theme_analogy,
)
from app.services.tutor import (
    _normalize_code,
    evaluate_attempt,
    infer_category_from_traceback,
    localize_error_line,
    run_tutor_turn,
)

FRIENDLY_HINT_LABELS: dict[str, str] = {
    "observation": "Step 1 · What's Happening",
    "concept": "Step 2 · Core Concept",
    "targeted_direction": "Step 3 · Where to Look",
    "micro_example": "Step 4 · Mini Example",
    "trace_table": "Step 5 · Step-by-Step Trace",
    "new_analogy": "Step 6 · Theme Analogy",
    "smaller_question": "Step 7 · Quick Check",
    "restate": "Step 8 · Plain Summary",
    "learner_reply": "Your Answer",
    "code_updated": "Code Updated",
}


def _concept_example_pattern(theme_cfg: dict[str, Any], real_term: str, concept: str) -> str:
    """Build a short similar pattern in the selected theme before showing any fix."""
    t_name = str(theme_cfg.get("name", "Theme"))
    analogy = resolve_theme_analogy(theme_cfg, concept)
    term_low = (real_term or concept).lower()
    if concept == "none" or "no error" in term_low:
        return (
            f"In {t_name}, every step ran smoothly with no Python errors ({analogy}). "
            "If the result differs from what you wanted, tell the tutor what output you expected."
        )
    if "zerodivision" in term_low or concept == "boundary":
        return (
            f"Using {t_name}: dividing `share = 10 / active_units` raises "
            f"`ZeroDivisionError` whenever `active_units` is `0` ({analogy}). "
            "Check that `active_units` stays above `0` before dividing."
        )
    if "keyerror" in term_low:
        return (
            f"Using {t_name}: reading `roster['missing_id']` raises `KeyError` when "
            f"`'missing_id'` is missing from the record ({analogy})."
        )
    if "indexerror" in term_low or concept == "indexing":
        return (
            f"Using {t_name}: reading spot `3` in a 3-item list `[a, b, c]` raises "
            f"`IndexError` because valid spots end at `2` ({analogy})."
        )
    if "nameerror" in term_low or "unbound" in term_low or concept == "scope":
        return (
            f"Using {t_name}: calling `print(scroe)` after setting `score = 5` "
            f"raises `NameError` due to spelling or scope mismatch ({analogy})."
        )
    if "typeerror" in term_low or "valueerror" in term_low or concept == "type":
        return (
            f"Using {t_name}: combining `'Rank: ' + 1` raises `TypeError` because "
            f"text and numbers need compatible types first ({analogy})."
        )
    if "syntax" in term_low or "indentation" in term_low or concept == "syntax":
        return (
            f"Using {t_name}: writing `if ready == True` without a trailing `:` "
            f"stops with `SyntaxError` before running ({analogy})."
        )
    return (
        f"Using {t_name}: resetting a score counter inside a loop clears earlier "
        f"progress instead of keeping a running total ({analogy})."
    )


def _expected_behavior_for_exercise(ex: Exercise | None, problem_context: str) -> str:
    if ex is None:
        return problem_context.strip()
    parts: list[str] = []
    if ex.prompt:
        parts.append(ex.prompt.strip())
    for tc in list(ex.test_cases_json or [])[:2]:
        if isinstance(tc, dict) and tc.get("expected_stdout") is not None:
            parts.append(f"{tc.get('description', 'Test')}: expects {tc.get('expected_stdout')!r}")
    return "; ".join(parts) or problem_context.strip()


router = APIRouter(tags=["sessions"])
_TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))


class ThemeSwitchRequest(BaseModel):
    """Live theme-switch payload (D4)."""

    theme_id: str = Field(..., min_length=1, max_length=64)
    country_skin: str | None = Field(default=None, max_length=32)


class TraceCodeRequest(BaseModel):
    """Optional current editor snapshot for live trace animation."""

    code_snapshot: str | None = None


class CustomTopicRequest(BaseModel):
    """Custom topic creation payload (Part D2)."""

    topic: str = Field(..., min_length=2, max_length=60)


def _get_owned_session(db: Session, session_id: uuid.UUID, user: User) -> TutorSession:
    sess = db.scalar(select(TutorSession).where(TutorSession.id == session_id))
    if sess is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    if sess.learner_id != user.id and user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    return sess


def _is_strict_mode_for_session(db: Session, sess: TutorSession) -> bool:
    if sess.class_id is not None:
        cls = db.scalar(select(Classroom).where(Classroom.id == sess.class_id))
        if cls is not None:
            return cls.strict_mode
    return True


def _persist_trace_entries(
    db: Session,
    *,
    session_id: uuid.UUID,
    user_id: uuid.UUID,
    entries: list[dict[str, Any]],
) -> None:
    for item in entries:
        db.add(
            AgentTrace(
                session_id=session_id,
                user_id=user_id,
                step_name=str(item.get("step_name", "tutor")),
                status=str(item.get("status", "ok")),
                input_summary=str(item.get("input_summary", ""))[:500],
                output_summary=str(item.get("output_summary", ""))[:500],
                blocked_reason=(
                    str(item["blocked_reason"])[:500] if item.get("blocked_reason") else None
                ),
                duration_ms=0,
            )
        )
    db.commit()


def _upsert_learning_record(
    db: Session,
    *,
    learner_id: uuid.UUID,
    concept: str,
    mistake_pattern: str,
    attempts_delta: int = 0,
    hints_delta: int = 0,
    solved_delta: int = 0,
    evidence_note: str = "",
) -> None:
    rec = db.scalar(
        select(LearningRecord).where(
            LearningRecord.learner_id == learner_id,
            LearningRecord.concept == concept,
        )
    )
    if rec is None:
        rec = LearningRecord(
            learner_id=learner_id,
            concept=concept,
            mistake_pattern=mistake_pattern,
            attempts_count=0,
            hints_used=0,
            solved_count=0,
            mastery_evidence={"events": []},
        )
        db.add(rec)
    rec.attempts_count += attempts_delta
    rec.hints_used += hints_delta
    rec.solved_count += solved_delta
    if mistake_pattern:
        rec.mistake_pattern = mistake_pattern[:160]
    events = list((rec.mastery_evidence or {}).get("events", []))
    if evidence_note:
        events.append(evidence_note)
    rec.mastery_evidence = {"events": events[-10:]}
    rec.updated_at = datetime.now(UTC)
    db.commit()


@router.get("/setup", response_class=HTMLResponse)
def setup_page(
    request: Request,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Screen 2: language, level, theme, hint style, background, and bug intake."""
    exercises = db.scalars(select(Exercise).order_by(Exercise.title)).all()
    themes = list_all_themes(db)
    return templates.TemplateResponse(
        request=request,
        name="setup.html",
        context={
            "user": user,
            "themes": themes,
            "exercises": exercises,
            "error": None,
            "demo_mode": get_settings().demo_mode,
        },
    )


@router.post("/sessions", response_class=HTMLResponse)
def create_tutor_session(
    request: Request,
    language: str = Form("python"),
    level: str = Form("beginner"),
    theme_id: str = Form("cars"),
    hint_style: str = Form("socratic"),
    background_mode: str = Form("themed"),
    custom_topic: str = Form(""),
    exercise_id: str = Form(""),
    class_code: str = Form(""),
    problem_context: str = Form(""),
    code_snapshot: str = Form(...),
    error_text: str = Form(""),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> Response:
    """Create a debugging session, run sandbox + traceback-first diagnosis, and redirect."""
    if not code_snapshot.strip():
        exercises = db.scalars(select(Exercise).order_by(Exercise.title)).all()
        return templates.TemplateResponse(
            request=request,
            name="setup.html",
            status_code=status.HTTP_400_BAD_REQUEST,
            context={
                "user": user,
                "themes": list_all_themes(db),
                "exercises": exercises,
                "error": "Please enter Python code to debug.",
                "demo_mode": get_settings().demo_mode,
            },
        )

    resolved_theme_id = theme_id
    if custom_topic.strip():
        cfg, err_msg = create_or_get_custom_theme(db, topic=custom_topic)
        if err_msg or cfg is None:
            exercises = db.scalars(select(Exercise).order_by(Exercise.title)).all()
            return templates.TemplateResponse(
                request=request,
                name="setup.html",
                status_code=status.HTTP_400_BAD_REQUEST,
                context={
                    "user": user,
                    "themes": list_all_themes(db),
                    "exercises": exercises,
                    "error": err_msg or "Custom topic rejected.",
                    "demo_mode": get_settings().demo_mode,
                },
            )
        resolved_theme_id = str(cfg["id"])

    linked_class_id: uuid.UUID | None = None
    if class_code.strip():
        cls = db.scalar(select(Classroom).where(Classroom.join_code == class_code.strip()))
        if cls is not None:
            linked_class_id = cls.id
            enrolled = db.scalar(
                select(ClassEnrollment).where(
                    ClassEnrollment.class_id == cls.id,
                    ClassEnrollment.learner_id == user.id,
                )
            )
            if enrolled is None:
                db.add(
                    ClassEnrollment(
                        class_id=cls.id,
                        learner_id=user.id,
                        consented_to_instructor_view=user.consent_code_share,
                    )
                )
                db.commit()

    linked_exercise: Exercise | None = None
    if exercise_id.strip():
        try:
            linked_exercise = db.scalar(
                select(Exercise).where(Exercise.id == uuid.UUID(exercise_id.strip()))
            )
        except ValueError:
            linked_exercise = None

    user.level = level if level in {"beginner", "intermediate"} else "beginner"
    user.preferred_theme = resolved_theme_id
    user.preferred_hint_style = hint_style
    if background_mode == "plain":
        user.focus_mode = True
    db.add(user)

    sess = TutorSession(
        learner_id=user.id,
        class_id=linked_class_id,
        exercise_id=linked_exercise.id if linked_exercise else None,
        language=language if language == "python" else "python",
        level=user.level,
        theme_id=resolved_theme_id,
        hint_style=hint_style,
        problem_context=problem_context.strip(),
        code_snapshot=code_snapshot,
        error_text=error_text.strip(),
        status="active",
        is_sample_data=False,
    )
    db.add(sess)
    db.commit()
    db.refresh(sess)

    theme_cfg = get_theme_config(resolved_theme_id, db)
    test_cases = list(linked_exercise.test_cases_json) if linked_exercise else []
    settings = get_settings()

    eval_res = evaluate_attempt(
        code=code_snapshot,
        test_cases=test_cases,
        expected_error=linked_exercise.expected_error if linked_exercise else "",
        is_revised_attempt=False,
        trace_mode=True,
        demo_mode=settings.demo_mode,
    )
    if not sess.error_text and eval_res.stderr:
        sess.error_text = eval_res.stderr
        db.add(sess)
    db.add(
        Attempt(
            session_id=sess.id,
            code_snapshot=code_snapshot,
            actual_stdout=eval_res.stdout,
            actual_stderr=eval_res.stderr,
            exit_code=0 if eval_res.execution_status == "ok" else 1,
            execution_status=eval_res.execution_status,
            test_results_json=eval_res.test_results,
            passed=eval_res.passed,
        )
    )
    db.commit()

    clean_no_context = (
        eval_res.execution_status == "ok"
        and not eval_res.error_type
        and not error_text.strip()
        and not sess.problem_context.strip()
        and not test_cases
    )
    init_cat = "none" if clean_no_context else infer_category_from_traceback(eval_res.error_type)
    turn = run_tutor_turn(
        code=code_snapshot,
        error_text=error_text or eval_res.stderr,
        level=sess.level,
        hint_style=sess.hint_style,
        theme_id=resolved_theme_id,
        theme_name=str(theme_cfg.get("name", resolved_theme_id)),
        theme_analogy=resolve_theme_analogy(theme_cfg, init_cat),
        problem_context=sess.problem_context,
        expected_behavior=_expected_behavior_for_exercise(linked_exercise, sess.problem_context),
        hint_level=1,
        strict_mode=_is_strict_mode_for_session(db, sess),
        test_cases=test_cases,
        sandbox_eval=eval_res,
        demo_mode=settings.demo_mode,
    )

    db.add(
        Diagnosis(
            session_id=sess.id,
            issue_category=turn.diagnosis.issue_category,
            suspected_line=turn.diagnosis.suspected_line,
            suspected_location=turn.diagnosis.suspected_location,
            explanation=turn.diagnosis.explanation,
            confidence=turn.diagnosis.confidence,
            reference_fix_hidden=turn.diagnosis.reference_fix or None,
            reference_fix_verified=turn.reference_fix_verified,
        )
    )
    db.add(
        DialogueTurn(
            session_id=sess.id,
            role="tutor",
            turn_type="hint",
            hint_level=1,
            hint_angle=turn.hint_angle,
            content=f"{turn.tutor_message}\n\nQuestion: {turn.question}",
        )
    )
    _persist_trace_entries(db, session_id=sess.id, user_id=user.id, entries=turn.trace_entries)
    _upsert_learning_record(
        db,
        learner_id=user.id,
        concept=turn.diagnosis.issue_category,
        mistake_pattern=eval_res.error_type or turn.diagnosis.issue_category,
        attempts_delta=1,
        hints_delta=1,
        evidence_note=f"Started session ({turn.diagnosis.issue_category})",
    )
    log_trace(
        db,
        step_name="save",
        status="ok",
        user_id=user.id,
        session_id=sess.id,
        input_summary="create_session",
        output_summary=f"theme={resolved_theme_id}, category={turn.diagnosis.issue_category}",
    )
    return RedirectResponse(url=f"/sessions/{sess.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/sessions/{session_id}", response_class=HTMLResponse)
def session_workspace_page(
    session_id: uuid.UUID,
    request: Request,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Screen 3 + 4 + 5: Monaco editor, separate error box, SSE tutor, animations, trace."""
    sess = _get_owned_session(db, session_id, user)
    diagnosis = db.scalar(
        select(Diagnosis)
        .where(Diagnosis.session_id == sess.id)
        .order_by(Diagnosis.created_at.desc())
    )
    turns = db.scalars(
        select(DialogueTurn)
        .where(DialogueTurn.session_id == sess.id)
        .order_by(DialogueTurn.created_at.asc())
    ).all()
    attempts = db.scalars(
        select(Attempt).where(Attempt.session_id == sess.id).order_by(Attempt.created_at.desc())
    ).all()
    traces = db.scalars(
        select(AgentTrace)
        .where(AgentTrace.session_id == sess.id)
        .order_by(AgentTrace.created_at.desc())
        .limit(20)
    ).all()
    theme_cfg = get_theme_config(sess.theme_id, db)
    themes = list_all_themes(db)

    latest_attempt = attempts[0] if attempts else None
    max_hint_level = max((t.hint_level for t in turns if t.role == "tutor"), default=1)
    diag_cat = diagnosis.issue_category if diagnosis else "none"
    prog = compute_progress_event(
        solved=sess.status == "solved",
        previous_error_type=None,
        current_error_type=(
            diag_cat if diag_cat != "none" and sess.status != "solved" else None
        ),
        hints_used=max_hint_level,
    )
    if not attempts and not any(t.role == "tutor" for t in turns):
        prog_reason = "Session started"
    elif diag_cat == "none" and sess.status != "solved":
        prog_reason = "Clean run — awaiting student expectations"
    else:
        prog_reason = prog.reason
    stdout_text = latest_attempt.actual_stdout if latest_attempt else ""
    latest_stderr = latest_attempt.actual_stderr if latest_attempt else ""
    raw_error_text = (sess.error_text or latest_stderr or "").strip()
    error_box_text = raw_error_text if raw_error_text else "No error"
    diagnosis_label = (
        "Status: No Error"
        if diag_cat == "none"
        else f"Diagnosis: {diag_cat.replace('_', ' ').title()}"
    )
    diag_trace = next((tr for tr in traces if tr.step_name == "diagnose"), None)
    no_key_configured = get_live_ai_provider() is None
    model_unavailable = False
    is_demo_replay_badge = False
    model_status_label = "Local template"
    if diag_trace:
        inp = (diag_trace.input_summary or "").lower()
        outp = (diag_trace.output_summary or "").lower()
        if (
            diag_trace.status == "unavailable"
            or "provider=local_template" in inp
            or "provider=unavailable" in inp
            or "model_unavailable=true" in outp
        ):
            model_unavailable = True
            model_status_label = "Local template"
        elif "provider=demo" in inp:
            is_demo_replay_badge = True
            model_status_label = "Demo Replay"
        elif "provider=gemini" in inp:
            model_status_label = "Live AI · Gemini"
        elif "provider=openai" in inp:
            model_status_label = "Live AI · OpenAI"
        elif "provider=anthropic" in inp:
            model_status_label = "Live AI · Anthropic"
    if not model_unavailable and not is_demo_replay_badge and no_key_configured:
        model_unavailable = True
        model_status_label = "Local template"
    return templates.TemplateResponse(
        request=request,
        name="session.html",
        context={
            "user": user,
            "session": sess,
            "diagnosis": diagnosis,
            "analogy_text": resolve_theme_analogy(theme_cfg, diag_cat),
            "friendly_hint_labels": FRIENDLY_HINT_LABELS,
            "turns": turns,
            "attempts": attempts,
            "latest_attempt": latest_attempt,
            "stdout_text": stdout_text,
            "error_box_text": error_box_text,
            "diagnosis_label": diagnosis_label,
            "model_unavailable": model_unavailable,
            "no_key_configured": no_key_configured,
            "is_demo_replay_badge": is_demo_replay_badge,
            "model_status_label": model_status_label,
            "turn_source_label": (
                "Demo Replay"
                if is_demo_replay_badge
                else ("Local template" if model_unavailable else model_status_label)
            ),
            "traces": traces,
            "theme": theme_cfg,
            "themes": themes,
            "max_hint_level": max_hint_level,
            "progress_event": {"value": prog.value, "event": prog.event, "reason": prog_reason},
            "strict_mode": _is_strict_mode_for_session(db, sess),
            "demo_mode": get_settings().demo_mode,
        },
    )


def _execute_hint_step(
    db: Session,
    *,
    sess: TutorSession,
    user: User,
    student_message: str,
) -> tuple[DialogueTurn, dict[str, Any]]:
    diagnosis = db.scalar(
        select(Diagnosis)
        .where(Diagnosis.session_id == sess.id)
        .order_by(Diagnosis.created_at.desc())
    )
    all_turns = db.scalars(
        select(DialogueTurn)
        .where(DialogueTurn.session_id == sess.id)
        .order_by(DialogueTurn.created_at.asc())
    ).all()
    reset_idx = -1
    for i, t in enumerate(all_turns):
        if t.turn_type == "context_reset":
            reset_idx = i
    active_turns = all_turns[reset_idx + 1 :] if reset_idx >= 0 else all_turns
    past_tutor_turns = [t for t in active_turns if t.role == "tutor"]
    next_level = (past_tutor_turns[-1].hint_level + 1) if past_tutor_turns else 1

    if student_message.strip():
        db.add(
            DialogueTurn(
                session_id=sess.id,
                role="learner",
                turn_type="answer",
                hint_level=next_level - 1,
                hint_angle="learner_reply",
                content=student_message.strip(),
                learner_answer=student_message.strip(),
            )
        )
        db.commit()

    theme_cfg = get_theme_config(sess.theme_id, db)
    concept_key = diagnosis.issue_category if diagnosis else "indexing"
    analogy = resolve_theme_analogy(theme_cfg, concept_key)
    latest_attempt = db.scalar(
        select(Attempt).where(Attempt.session_id == sess.id).order_by(Attempt.created_at.desc())
    )
    effective_error_text = sess.error_text or (
        latest_attempt.actual_stderr if latest_attempt else ""
    )

    prev_hints: list[str] = []
    prev_questions: list[str] = []
    for t in past_tutor_turns:
        if "\n\nQuestion:" in t.content:
            h_part, q_part = t.content.split("\n\nQuestion:", 1)
            prev_hints.append(h_part.strip())
            prev_questions.append(q_part.strip())
        else:
            prev_hints.append(t.content.strip())

    linked_exercise = (
        db.scalar(select(Exercise).where(Exercise.id == sess.exercise_id))
        if sess.exercise_id
        else None
    )
    test_cases = list(linked_exercise.test_cases_json) if linked_exercise else []
    dialogue_history = [
        {"role": t.role, "content": t.content}
        for t in active_turns
        if t.role in {"learner", "tutor"}
    ]
    turn_res = run_tutor_turn(
        code=sess.code_snapshot,
        error_text=effective_error_text,
        level=sess.level,
        hint_style=sess.hint_style,
        theme_id=sess.theme_id,
        theme_name=str(theme_cfg.get("name", sess.theme_id)),
        theme_analogy=analogy,
        problem_context=sess.problem_context,
        expected_behavior=_expected_behavior_for_exercise(linked_exercise, sess.problem_context),
        student_message=student_message,
        hint_level=next_level,
        strict_mode=_is_strict_mode_for_session(db, sess),
        previous_hints=prev_hints,
        previous_questions=prev_questions,
        dialogue_history=dialogue_history,
        test_cases=test_cases,
        demo_mode=get_settings().demo_mode,
    )

    # Hint strength rises only when the learner is stuck or asks for help: a reply judged
    # correct keeps the ladder where it was instead of escalating.
    saved_level = next_level
    if turn_res.answer_verdict == "correct" and past_tutor_turns:
        saved_level = past_tutor_turns[-1].hint_level
    saved_turn = DialogueTurn(
        session_id=sess.id,
        role="tutor",
        turn_type="hint",
        hint_level=saved_level,
        hint_angle=turn_res.hint_angle,
        content=f"{turn_res.tutor_message}\n\nQuestion: {turn_res.question}",
    )
    db.add(saved_turn)
    db.commit()
    db.refresh(saved_turn)

    _persist_trace_entries(db, session_id=sess.id, user_id=user.id, entries=turn_res.trace_entries)
    _upsert_learning_record(
        db,
        learner_id=user.id,
        concept=turn_res.diagnosis.issue_category,
        mistake_pattern=turn_res.diagnosis.issue_category,
        hints_delta=1,
    )
    no_key_configured = get_live_ai_provider() is None
    model_status_label = "Local template"
    turn_source_label = "Local template"
    if turn_res.is_demo_replay:
        model_status_label = "Demo Replay"
        turn_source_label = "Demo Replay"
    elif turn_res.model_unavailable or turn_res.model_provider == "local_template":
        model_status_label = "Local template"
        turn_source_label = "Local template"
    elif turn_res.model_provider:
        model_status_label = f"Live AI · {turn_res.model_provider.title()}"
        turn_source_label = model_status_label
    diag_cat = turn_res.diagnosis.issue_category
    diagnosis_label = (
        "Status: No Error"
        if diag_cat == "none"
        else f"Diagnosis: {diag_cat.replace('_', ' ').title()}"
    )
    payload: dict[str, Any] = {
        "turn_id": str(saved_turn.id),
        "hint_level": saved_level,
        "hint_angle": turn_res.hint_angle,
        "friendly_angle": FRIENDLY_HINT_LABELS.get(turn_res.hint_angle, turn_res.hint_angle),
        "answer_verdict": turn_res.answer_verdict,
        "content": saved_turn.content,
        "confidence": turn_res.confidence,
        "low_confidence": turn_res.low_confidence,
        "is_demo_replay": turn_res.is_demo_replay,
        "model_unavailable": turn_res.model_unavailable,
        "no_key_configured": no_key_configured,
        "model_provider": turn_res.model_provider,
        "model_name": turn_res.model_name,
        "model_status_label": model_status_label,
        "turn_source_label": turn_source_label,
        "issue_category": diag_cat,
        "diagnosis_label": diagnosis_label,
        "suspected_line": turn_res.diagnosis.suspected_line,
        "guard_blocked_draft": turn_res.guard_blocked_draft,
        "progress": turn_res.progress,
        "trace_entries": turn_res.trace_entries,
    }
    return saved_turn, payload


@router.post("/sessions/{session_id}/hint")
def post_hint(
    session_id: uuid.UUID,
    student_message: str = Form(""),
    action: str = Form("hint"),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Submit learner answer (action='answer') or get next hint (action='hint')."""
    if action == "answer" and not student_message.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Please enter your answer or reasoning before clicking Submit Answer, "
                "or click Get Next Hint."
            ),
        )
    sess = _get_owned_session(db, session_id, user)
    _saved, payload = _execute_hint_step(db, sess=sess, user=user, student_message=student_message)
    return JSONResponse(content=payload)


@router.get("/sessions/{session_id}/hint/stream")
def stream_hint(
    session_id: uuid.UUID,
    student_message: str = "",
    action: str = "hint",
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Server-Sent Events stream for submitting an answer or getting the next hint."""
    if action == "answer" and not student_message.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Please enter your answer or reasoning before clicking Submit Answer, "
                "or click Get Next Hint."
            ),
        )
    sess = _get_owned_session(db, session_id, user)
    _saved, payload = _execute_hint_step(db, sess=sess, user=user, student_message=student_message)

    def _event_generator() -> Iterator[str]:
        meta = json.dumps(
            {
                "hint_level": payload["hint_level"],
                "hint_angle": payload["hint_angle"],
                "friendly_angle": payload["friendly_angle"],
            }
        )
        yield f"event: meta\ndata: {meta}\n\n"
        words = str(payload["content"]).split(" ")
        for idx in range(0, len(words), 4):
            chunk = " ".join(words[idx : idx + 4]) + " "
            yield f"event: chunk\ndata: {json.dumps({'text': chunk})}\n\n"
        yield f"event: done\ndata: {json.dumps(payload)}\n\n"

    return StreamingResponse(_event_generator(), media_type="text/event-stream")


@router.post("/sessions/{session_id}/attempt")
def submit_attempt(
    session_id: uuid.UUID,
    code_snapshot: str = Form(...),
    predicted_output: str = Form(""),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Predict-then-run & resubmit revised code in the isolated sandbox."""
    if not code_snapshot.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please enter Python code before clicking Run & Check Attempt.",
        )

    sess = _get_owned_session(db, session_id, user)
    code_changed = _normalize_code(code_snapshot) != _normalize_code(sess.code_snapshot)
    sess.code_snapshot = code_snapshot
    db.add(sess)

    prev_attempt = db.scalar(
        select(Attempt).where(Attempt.session_id == sess.id).order_by(Attempt.created_at.desc())
    )
    prev_error_type = "Error" if prev_attempt and prev_attempt.execution_status != "ok" else None
    prev_stderr = prev_attempt.actual_stderr.strip() if prev_attempt else ""
    had_prev_error = bool(prev_error_type or sess.error_text.strip() or prev_stderr)

    ex = (
        db.scalar(select(Exercise).where(Exercise.id == sess.exercise_id))
        if sess.exercise_id
        else None
    )
    test_cases = list(ex.test_cases_json) if ex else []
    eval_res = evaluate_attempt(
        code=code_snapshot,
        test_cases=test_cases,
        predicted_output=predicted_output,
        expected_error=ex.expected_error if ex else "",
        is_revised_attempt=True,
        had_previous_error=had_prev_error,
        trace_mode=True,
        demo_mode=get_settings().demo_mode,
    )
    if eval_res.stderr:
        sess.error_text = eval_res.stderr
    elif code_changed or eval_res.passed:
        sess.error_text = ""
    db.add(sess)

    attempt = Attempt(
        session_id=sess.id,
        code_snapshot=code_snapshot,
        predicted_output=predicted_output.strip() or None,
        actual_stdout=eval_res.stdout,
        actual_stderr=eval_res.stderr,
        exit_code=0 if eval_res.execution_status == "ok" else 1,
        execution_status=eval_res.execution_status,
        test_results_json=eval_res.test_results,
        passed=eval_res.passed,
    )
    db.add(attempt)
    db.commit()

    tutor_turns_count = len(
        db.scalars(
            select(DialogueTurn).where(
                DialogueTurn.session_id == sess.id, DialogueTurn.role == "tutor"
            )
        ).all()
    )
    attempts_count = len(db.scalars(select(Attempt).where(Attempt.session_id == sess.id)).all())

    diagnosis = db.scalar(
        select(Diagnosis)
        .where(Diagnosis.session_id == sess.id)
        .order_by(Diagnosis.created_at.desc())
    )
    concept = diagnosis.issue_category if diagnosis else "debugging"

    bug_card_awarded = False
    if eval_res.passed:
        if sess.status != "solved":
            sess.status = "solved"
            sess.completed_at = datetime.now(UTC)
            db.add(sess)
        _upsert_learning_record(
            db,
            learner_id=user.id,
            concept=concept,
            mistake_pattern=eval_res.error_type or concept,
            attempts_delta=1,
            solved_delta=1,
            evidence_note=f"Solved in {attempts_count} attempt(s) with {tutor_turns_count} hint(s)",
        )
        # Evidence-based Bug Card: solved with <= 3 hints (P1)
        if tutor_turns_count <= 3:
            existing_card = db.scalar(select(BugCard).where(BugCard.session_id == sess.id))
            if existing_card is None:
                db.add(
                    BugCard(
                        learner_id=user.id,
                        session_id=sess.id,
                        title=f"{concept.title()} Detective",
                        concept=concept,
                        evidence_summary=(
                            f"Verified in sandbox across {attempts_count} attempt(s) "
                            f"using {tutor_turns_count} hint(s)."
                        ),
                        hints_used=tutor_turns_count,
                        attempts_count=attempts_count,
                    )
                )
                bug_card_awarded = True
        db.commit()
    else:
        if sess.status == "solved" and code_changed:
            sess.status = "active"
            sess.completed_at = None
            db.add(sess)
            db.commit()
        _upsert_learning_record(
            db,
            learner_id=user.id,
            concept=concept,
            mistake_pattern=eval_res.error_type or concept,
            attempts_delta=1,
        )

    tests_passed = sum(1 for t in eval_res.test_results if t.get("passed"))
    prog = compute_progress_event(
        solved=eval_res.passed,
        previous_error_type=prev_error_type,
        current_error_type=eval_res.error_type,
        hints_used=tutor_turns_count,
        tests_passed_count=tests_passed,
        tests_total_count=len(eval_res.test_results),
    )

    trace_payload = [
        {
            "step_name": "sandbox_run",
            "status": "ok" if eval_res.execution_status != "infra_error" else "error",
            "input_summary": "attempt_submit" + (" (code edited)" if code_changed else ""),
            "output_summary": f"passed={eval_res.passed}, status={eval_res.execution_status}",
        },
        {
            "step_name": "progress",
            "status": "ok",
            "input_summary": f"attempts={attempts_count}",
            "output_summary": f"value={prog.value}, event={prog.event}",
        },
    ]
    _persist_trace_entries(db, session_id=sess.id, user_id=user.id, entries=trace_payload)

    theme_cfg = get_theme_config(sess.theme_id, db)
    has_expectations = bool(
        test_cases or (ex and ex.expected_error) or sess.problem_context.strip()
    )
    clean_no_bug_attempt = (
        eval_res.execution_status == "ok"
        and eval_res.error_type is None
        and not eval_res.stderr.strip()
        and not sess.error_text.strip()
        and not has_expectations
    )
    if clean_no_bug_attempt:
        new_concept = "none"
        resolved_line = None
        fresh_conf = 0.85
    else:
        new_concept = (
            "logic"
            if not eval_res.passed and eval_res.execution_status == "ok"
            else (
                infer_category_from_traceback(eval_res.error_type)
                if eval_res.error_type
                else ("verified" if eval_res.passed else concept)
            )
        )
        resolved_line = (
            eval_res.error_line
            if eval_res.error_line is not None
            else localize_error_line(code_snapshot, eval_res.stderr or "")
        )
        fresh_conf = (
            0.95
            if eval_res.passed and eval_res.execution_status == "ok"
            else (0.91 if eval_res.error_line is not None else 0.50)
        )
    if code_changed:
        db.add(
            DialogueTurn(
                session_id=sess.id,
                role="system",
                turn_type="context_reset",
                hint_level=0,
                hint_angle="code_updated",
                content=(
                    "Code updated — cleared outdated errors and hints; running fresh diagnostics."
                ),
            )
        )
        db.add(
            Diagnosis(
                session_id=sess.id,
                issue_category=new_concept,
                suspected_line=resolved_line,
                suspected_location=(
                    "No error detected"
                    if clean_no_bug_attempt
                    else (f"line {resolved_line}" if resolved_line else "verified code")
                ),
                explanation=(
                    "The program ran cleanly with no errors or failing test assertions."
                    if clean_no_bug_attempt
                    else (
                        "All sandbox checks passed cleanly."
                        if eval_res.passed
                        else (
                            eval_res.error_message
                            or f"{eval_res.error_type or 'Logic'} on line {resolved_line or 1}"
                        )
                    )
                ),
                confidence=fresh_conf,
                reference_fix_hidden=diagnosis.reference_fix_hidden if diagnosis else None,
                reference_fix_verified=bool(eval_res.passed and eval_res.execution_status == "ok"),
            )
        )
        db.commit()
    elif (
        resolved_line is not None
        and diagnosis is not None
        and (diagnosis.suspected_line != resolved_line or diagnosis.issue_category != new_concept)
    ):
        db.add(
            Diagnosis(
                session_id=sess.id,
                issue_category=new_concept,
                suspected_line=resolved_line,
                suspected_location=f"line {resolved_line}",
                explanation=eval_res.error_message
                or f"{eval_res.error_type or 'Issue'} on line {resolved_line}",
                confidence=fresh_conf,
                reference_fix_hidden=diagnosis.reference_fix_hidden,
                reference_fix_verified=diagnosis.reference_fix_verified,
            )
        )
        db.commit()

    real_term = (
        "No Error Detected"
        if clean_no_bug_attempt
        else (
            eval_res.error_type
            or ("Execution Trace (Verified)" if eval_res.passed else "LogicError")
        )
    )
    diagnosis_label = (
        "Status: No Error"
        if new_concept == "none"
        else f"Diagnosis: {new_concept.replace('_', ' ').title()}"
    )
    return JSONResponse(
        content={
            "passed": eval_res.passed,
            "execution_status": eval_res.execution_status,
            "stdout": eval_res.stdout,
            "stderr": eval_res.stderr,
            "error_text": sess.error_text,
            "error_box_text": sess.error_text.strip() or "No error",
            "error_type": eval_res.error_type,
            "error_line": resolved_line,
            "diagnosis_label": diagnosis_label,
            "predicted_output": predicted_output,
            "prediction_matched": eval_res.prediction_matched,
            "prediction_skipped": not bool(predicted_output.strip()),
            "code_changed": code_changed,
            "cleared_outdated_hints": code_changed,
            "confidence": fresh_conf,
            "test_results": eval_res.test_results,
            "is_demo_replay": eval_res.is_demo_replay,
            "bug_card_awarded": bug_card_awarded,
            "summary_url": f"/sessions/{sess.id}/summary",
            "progress": {"value": prog.value, "event": prog.event, "reason": prog.reason},
            "steps": eval_res.trace_steps[:200],
            "concept": new_concept,
            "real_term": real_term,
            "example_pattern": _concept_example_pattern(theme_cfg, real_term, new_concept),
            "theme_id": sess.theme_id,
            "theme_skins": theme_cfg.get("concept_skins", {}),
            "analogy_text": resolve_theme_analogy(theme_cfg, new_concept),
            "trace_entries": trace_payload,
        }
    )


@router.post("/sessions/{session_id}/trace")
def trace_session_code(
    session_id: uuid.UUID,
    payload: TraceCodeRequest | None = None,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Run sandbox sys.settrace tracer and return concept-animation steps (A6)."""
    sess = _get_owned_session(db, session_id, user)
    code_to_trace = (
        payload.code_snapshot
        if payload and payload.code_snapshot and payload.code_snapshot.strip()
        else sess.code_snapshot
    )
    if _normalize_code(code_to_trace) != _normalize_code(sess.code_snapshot):
        sess.code_snapshot = code_to_trace
        db.add(sess)
        db.commit()
    ex = (
        db.scalar(select(Exercise).where(Exercise.id == sess.exercise_id))
        if sess.exercise_id
        else None
    )
    diagnosis = db.scalar(
        select(Diagnosis)
        .where(Diagnosis.session_id == sess.id)
        .order_by(Diagnosis.created_at.desc())
    )
    eval_res = evaluate_attempt(
        code=code_to_trace,
        test_cases=list(ex.test_cases_json) if ex else None,
        expected_error=ex.expected_error if ex else "",
        is_revised_attempt=False,
        trace_mode=True,
        demo_mode=get_settings().demo_mode,
    )
    theme_cfg = get_theme_config(sess.theme_id, db)
    concept = (
        infer_category_from_traceback(eval_res.error_type)
        if eval_res.error_type
        else (diagnosis.issue_category if diagnosis else "none")
    )
    real_term = (
        "No Error Detected"
        if concept == "none"
        else (
            eval_res.error_type
            or ("Execution Trace (Verified)" if eval_res.passed else "LogicError")
        )
    )
    return JSONResponse(
        content={
            "steps": eval_res.trace_steps[:200],
            "concept": concept,
            "real_term": real_term,
            "passed": eval_res.passed and eval_res.execution_status == "ok",
            "example_pattern": _concept_example_pattern(theme_cfg, real_term, concept),
            "theme_id": sess.theme_id,
            "theme_skins": theme_cfg.get("concept_skins", {}),
            "analogy_text": resolve_theme_analogy(theme_cfg, concept),
            "is_demo_replay": eval_res.is_demo_replay,
        }
    )


@router.post("/sessions/{session_id}/turns/{turn_id}/flag")
def flag_wrong_hint(
    session_id: uuid.UUID,
    turn_id: uuid.UUID,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Flag a tutor hint for instructor/eval review (P1)."""
    sess = _get_owned_session(db, session_id, user)
    turn = db.scalar(
        select(DialogueTurn).where(DialogueTurn.id == turn_id, DialogueTurn.session_id == sess.id)
    )
    if turn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Turn not found")
    turn.flagged_wrong = True
    db.add(turn)
    db.commit()
    log_trace(
        db,
        step_name="flag_hint",
        status="ok",
        user_id=user.id,
        session_id=sess.id,
        input_summary=f"turn_id={turn.id}",
        output_summary="flagged_for_review",
    )
    return JSONResponse(content={"status": "flagged", "turn_id": str(turn.id)})


@router.get("/sessions/{session_id}/summary", response_class=HTMLResponse)
def session_summary_page(
    session_id: uuid.UUID,
    request: Request,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Screen 6: Session summary with Bug Card and one follow-up exercise (evidence-only)."""
    sess = _get_owned_session(db, session_id, user)
    diagnosis = db.scalar(
        select(Diagnosis)
        .where(Diagnosis.session_id == sess.id)
        .order_by(Diagnosis.created_at.desc())
    )
    attempts = db.scalars(select(Attempt).where(Attempt.session_id == sess.id)).all()
    tutor_turns = db.scalars(
        select(DialogueTurn).where(DialogueTurn.session_id == sess.id, DialogueTurn.role == "tutor")
    ).all()
    bug_card = db.scalar(select(BugCard).where(BugCard.session_id == sess.id))
    concept = diagnosis.issue_category if diagnosis else "debugging"

    # Practice is recommended only once the issue is resolved, and prefers the same concept.
    follow_up = None
    if sess.status == "solved":
        base = select(Exercise).where(Exercise.id != sess.exercise_id)
        follow_up = db.scalar(
            base.where(Exercise.concept == concept).order_by(Exercise.created_at)
        ) or db.scalar(base.order_by(Exercise.created_at))
    return templates.TemplateResponse(
        request=request,
        name="summary.html",
        context={
            "user": user,
            "session": sess,
            "diagnosis": diagnosis,
            "concept": concept,
            "attempts_count": len(attempts),
            "hints_used": len(tutor_turns),
            "bug_card": bug_card,
            "follow_up": follow_up,
            "demo_mode": get_settings().demo_mode,
        },
    )


@router.post("/api/sessions/{session_id}/theme")
def switch_session_theme(
    session_id: uuid.UUID,
    payload: ThemeSwitchRequest,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Switch theme without reloading the session page (Part D4 & D6)."""
    sess = _get_owned_session(db, session_id, user)
    theme_cfg = get_theme_config(payload.theme_id, db)
    sess.theme_id = str(theme_cfg["id"])
    user.preferred_theme = sess.theme_id
    db.add(sess)
    db.add(user)
    db.commit()
    diagnosis = db.scalar(
        select(Diagnosis)
        .where(Diagnosis.session_id == sess.id)
        .order_by(Diagnosis.created_at.desc())
    )
    diag_cat = diagnosis.issue_category if diagnosis else "indexing"
    return JSONResponse(
        content={
            "theme": theme_cfg,
            "analogy_text": resolve_theme_analogy(theme_cfg, diag_cat),
            "country_skin": payload.country_skin,
        }
    )


@router.post("/api/themes/custom")
def create_custom_theme_endpoint(
    payload: CustomTopicRequest,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Generate and cache a safety-filtered custom topic theme (Part D2)."""
    cfg, err = create_or_get_custom_theme(db, topic=payload.topic)
    if err or cfg is None:
        log_trace(
            db,
            step_name="custom_theme",
            status="blocked",
            user_id=user.id,
            input_summary=payload.topic,
            blocked_reason=err,
        )
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=err or "Invalid topic")
    return JSONResponse(content={"theme": cfg})
