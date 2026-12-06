"""Learner profile, Instructor strict-mode dashboard, and Settings routes (Screens 7-9)."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.dependencies import require_role, require_user
from app.models.entities import (
    BugCard,
    ClassEnrollment,
    Classroom,
    DialogueTurn,
    LearningRecord,
    TutorSession,
    User,
)
from app.services.auth import delete_user_data, log_trace
from app.services.themes import list_all_themes

router = APIRouter(tags=["dashboard"])
_TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))


@router.get("/profile", response_class=HTMLResponse)
def learner_profile_page(
    request: Request,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Screen 7: Learner misconception map, recurring errors, hint dependency, and Bug Cards."""
    records = db.scalars(
        select(LearningRecord)
        .where(LearningRecord.learner_id == user.id)
        .order_by(LearningRecord.updated_at.desc())
    ).all()
    bug_cards = db.scalars(
        select(BugCard).where(BugCard.learner_id == user.id).order_by(BugCard.awarded_at.desc())
    ).all()
    sessions = db.scalars(
        select(TutorSession)
        .where(TutorSession.learner_id == user.id)
        .order_by(TutorSession.started_at.desc())
        .limit(10)
    ).all()

    total_hints = sum(r.hints_used for r in records)
    total_attempts = sum(r.attempts_count for r in records)
    hint_dependency = round(total_hints / total_attempts, 2) if total_attempts else 0.0

    return templates.TemplateResponse(
        request=request,
        name="profile.html",
        context={
            "user": user,
            "records": records,
            "bug_cards": bug_cards,
            "sessions": sessions,
            "total_hints": total_hints,
            "total_attempts": total_attempts,
            "hint_dependency": hint_dependency,
            "demo_mode": get_settings().demo_mode,
        },
    )


@router.get("/instructor", response_class=HTMLResponse)
def instructor_dashboard_page(
    request: Request,
    user: User = Depends(require_role("instructor", "admin")),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Screen 8: Class misconceptions, hints per learner, check-in list, and strict mode."""
    if user.role == "admin":
        classes = db.scalars(select(Classroom).order_by(Classroom.created_at)).all()
    else:
        classes = db.scalars(
            select(Classroom)
            .where(Classroom.instructor_id == user.id)
            .order_by(Classroom.created_at)
        ).all()

    # Aggregate counts and patterns only — never expose student code unless consented (A8)
    learners_summary: list[dict[str, Any]] = []
    misconception_counts: dict[str, int] = {}

    for cls in classes:
        enrollments = db.scalars(
            select(ClassEnrollment).where(ClassEnrollment.class_id == cls.id)
        ).all()
        for enr in enrollments:
            learner = db.scalar(select(User).where(User.id == enr.learner_id))
            if learner is None:
                continue
            recs = db.scalars(
                select(LearningRecord).where(LearningRecord.learner_id == learner.id)
            ).all()
            hints = sum(r.hints_used for r in recs)
            solved = sum(r.solved_count for r in recs)
            for r in recs:
                misconception_counts[r.concept] = misconception_counts.get(r.concept, 0) + 1
            needs_check_in = hints >= 3 and solved == 0

            # Only fetch recent code snippet if explicit consent granted
            consented_snippet: str | None = None
            if enr.consented_to_instructor_view or learner.consent_code_share:
                latest_sess = db.scalar(
                    select(TutorSession)
                    .where(TutorSession.learner_id == learner.id)
                    .order_by(TutorSession.started_at.desc())
                )
                if latest_sess is not None:
                    consented_snippet = latest_sess.code_snapshot[:200]

            learners_summary.append(
                {
                    "class_name": cls.name,
                    "display_name": learner.display_name,
                    "is_sample_data": learner.is_sample_data or cls.is_sample_data,
                    "hints_used": hints,
                    "solved_count": solved,
                    "needs_check_in": needs_check_in,
                    "consented": enr.consented_to_instructor_view or learner.consent_code_share,
                    "consented_snippet": consented_snippet,
                }
            )

    flagged_turns = db.scalars(
        select(DialogueTurn).where(DialogueTurn.flagged_wrong.is_(True)).limit(10)
    ).all()

    return templates.TemplateResponse(
        request=request,
        name="instructor.html",
        context={
            "user": user,
            "classes": classes,
            "learners_summary": learners_summary,
            "misconception_counts": misconception_counts,
            "flagged_turns": flagged_turns,
            "demo_mode": get_settings().demo_mode,
        },
    )


@router.post("/instructor/classes/{class_id}/strict-mode")
def toggle_class_strict_mode(
    class_id: uuid.UUID,
    strict_mode: str = Form("true"),
    user: User = Depends(require_role("instructor", "admin")),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    """Allow instructors to toggle strict no-answer mode per class (A2 Rule 1)."""
    cls = db.scalar(select(Classroom).where(Classroom.id == class_id))
    if cls is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class not found")
    if cls.instructor_id != user.id and user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    cls.strict_mode = strict_mode.lower() in {"true", "1", "on", "yes"}
    db.add(cls)
    db.commit()
    log_trace(
        db,
        step_name="instructor_setting",
        status="ok",
        user_id=user.id,
        input_summary=f"class_id={cls.id}",
        output_summary=f"strict_mode={cls.strict_mode}",
    )
    return RedirectResponse(url="/instructor", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/settings", response_class=HTMLResponse)
def settings_page(
    request: Request,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Screen 9: Theme, background, Focus mode, consent, and data deletion."""
    return templates.TemplateResponse(
        request=request,
        name="settings.html",
        context={
            "user": user,
            "themes": list_all_themes(db),
            "retention_days": get_settings().data_retention_days,
            "saved": False,
            "demo_mode": get_settings().demo_mode,
        },
    )


@router.post("/settings", response_class=HTMLResponse)
def update_settings_form(
    request: Request,
    preferred_theme: str = Form("cars"),
    preferred_hint_style: str = Form("socratic"),
    focus_mode: str = Form("off"),
    consent_code_share: str = Form("off"),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Persist user preferences and explicit code-sharing consent."""
    user.preferred_theme = preferred_theme
    user.preferred_hint_style = preferred_hint_style
    user.focus_mode = focus_mode in {"on", "true", "1"}
    user.consent_code_share = consent_code_share in {"on", "true", "1"}
    db.add(user)
    enrollments = db.scalars(
        select(ClassEnrollment).where(ClassEnrollment.learner_id == user.id)
    ).all()
    for enr in enrollments:
        enr.consented_to_instructor_view = user.consent_code_share
        db.add(enr)
    db.commit()
    return templates.TemplateResponse(
        request=request,
        name="settings.html",
        context={
            "user": user,
            "themes": list_all_themes(db),
            "retention_days": get_settings().data_retention_days,
            "saved": True,
            "demo_mode": get_settings().demo_mode,
        },
    )


@router.post("/settings/delete-data")
def delete_data_form(
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> Response:
    """Delete personal user data and redirect to landing page."""
    log_trace(
        db,
        step_name="privacy_delete",
        status="ok",
        user_id=user.id,
        input_summary="settings_delete",
        output_summary="user_anonymized",
    )
    delete_user_data(db, user)
    redirect = RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    redirect.delete_cookie(key=get_settings().session_cookie_name, path="/")
    return redirect
