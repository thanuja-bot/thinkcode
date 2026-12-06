"""Server-rendered HTML pages for Phase 1 landing, sign-in, and authenticated shell."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Form, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.dependencies import get_optional_user
from app.models.entities import Exercise, TutorSession, User
from app.services.auth import (
    PUBLIC_SIGNUP_ROLES,
    authenticate_user,
    create_user,
    create_user_session,
    revoke_session_token,
)
from app.services.themes import list_all_themes

router = APIRouter(tags=["pages"])
_TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))


def _set_cookie(response: Response, raw_token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=settings.session_ttl_hours * 3600,
        path="/",
    )


@router.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    """Return empty 204 so browser requests do not log 404 errors."""
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/", response_class=HTMLResponse)
def landing_page(
    request: Request,
    user: User | None = Depends(get_optional_user),
) -> Response:
    """Render landing and sign-in screen (redirects signed-in users to dashboard)."""
    if user is not None:
        return RedirectResponse(url="/dashboard", status_code=status.HTTP_303_SEE_OTHER)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={
            "error": None,
            "success": None,
            "demo_mode": get_settings().demo_mode,
        },
    )


@router.post("/login", response_class=HTMLResponse)
def login_form(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
) -> Response:
    """Handle HTML sign-in form submission."""
    user = authenticate_user(db, email=email, password=password)
    if user is None:
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            status_code=status.HTTP_401_UNAUTHORIZED,
            context={
                "error": "Invalid email or password.",
                "success": None,
                "demo_mode": get_settings().demo_mode,
            },
        )
    raw_token = create_user_session(db, user)
    redirect = RedirectResponse(url="/dashboard", status_code=status.HTTP_303_SEE_OTHER)
    _set_cookie(redirect, raw_token)
    return redirect


@router.post("/register", response_class=HTMLResponse)
def register_form(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    display_name: str = Form(...),
    role: str = Form("learner"),
    level: str = Form("beginner"),
    db: Session = Depends(get_db),
) -> Response:
    """Handle HTML registration form submission."""
    if role not in PUBLIC_SIGNUP_ROLES:
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            status_code=status.HTTP_400_BAD_REQUEST,
            context={
                "error": "Choose Learner or Instructor role.",
                "success": None,
                "demo_mode": get_settings().demo_mode,
            },
        )
    if len(password) < 8:
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            status_code=status.HTTP_400_BAD_REQUEST,
            context={
                "error": "Password must be at least 8 characters.",
                "success": None,
                "demo_mode": get_settings().demo_mode,
            },
        )
    existing = db.scalar(select(User).where(User.email == email.strip().lower()))
    if existing is not None:
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            status_code=status.HTTP_409_CONFLICT,
            context={
                "error": "That email is already registered.",
                "success": None,
                "demo_mode": get_settings().demo_mode,
            },
        )
    user = create_user(
        db,
        email=email,
        password=password,
        display_name=display_name,
        role=role,
        level=level,
    )
    raw_token = create_user_session(db, user)
    redirect = RedirectResponse(url="/dashboard", status_code=status.HTTP_303_SEE_OTHER)
    _set_cookie(redirect, raw_token)
    return redirect


@router.post("/logout")
def logout_form(request: Request, db: Session = Depends(get_db)) -> RedirectResponse:
    """Log out via HTML form and redirect to landing page."""
    settings = get_settings()
    raw_token = request.cookies.get(settings.session_cookie_name)
    revoke_session_token(db, raw_token)
    redirect = RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    redirect.delete_cookie(key=settings.session_cookie_name, path="/")
    return redirect


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard_page(
    request: Request,
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> Response:
    """Render authenticated dashboard shell with quick launch to setup, profile, and classes."""
    if user is None:
        return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    themes = list_all_themes(db)
    exercises = db.scalars(select(Exercise).order_by(Exercise.title)).all()
    recent_sessions = db.scalars(
        select(TutorSession)
        .where(TutorSession.learner_id == user.id)
        .order_by(TutorSession.started_at.desc())
        .limit(5)
    ).all()
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "user": user,
            "themes": themes,
            "exercises": exercises,
            "recent_sessions": recent_sessions,
            "demo_mode": get_settings().demo_mode,
        },
    )
