"""JSON authentication API endpoints with cookie sessions and role checks."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.dependencies import require_role, require_user
from app.models.entities import User
from app.services.auth import (
    PUBLIC_SIGNUP_ROLES,
    authenticate_user,
    create_user,
    create_user_session,
    delete_user_data,
    log_trace,
    revoke_session_token,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])
limiter = Limiter(key_func=get_remote_address)


class RegisterRequest(BaseModel):
    """Registration payload (public signup allows learner or instructor only)."""

    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)
    display_name: str = Field(..., min_length=2, max_length=120)
    role: str = Field(default="learner")
    level: str = Field(default="beginner")


class LoginRequest(BaseModel):
    """Email/password login payload."""

    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)


class UserProfileResponse(BaseModel):
    """Public user profile returned to the signed-in user."""

    id: str
    email: str
    display_name: str
    role: str
    level: str
    preferred_theme: str
    preferred_hint_style: str
    focus_mode: bool
    is_sample_data: bool


def _to_profile(user: User) -> UserProfileResponse:
    return UserProfileResponse(
        id=str(user.id),
        email=user.email,
        display_name=user.display_name,
        role=user.role,
        level=user.level,
        preferred_theme=user.preferred_theme,
        preferred_hint_style=user.preferred_hint_style,
        focus_mode=user.focus_mode,
        is_sample_data=user.is_sample_data,
    )


def _set_session_cookie(response: Response, raw_token: str) -> None:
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


@router.post("/register", response_model=UserProfileResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
def register(
    request: Request,
    payload: RegisterRequest,
    response: Response,
    db: Session = Depends(get_db),
) -> UserProfileResponse:
    """Register a learner or instructor account and set session cookie."""
    if payload.role not in PUBLIC_SIGNUP_ROLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Role must be learner or instructor",
        )
    if "@" not in payload.email:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid email address")

    existing = db.scalar(select(User).where(User.email == payload.email.strip().lower()))
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

    user = create_user(
        db,
        email=payload.email,
        password=payload.password,
        display_name=payload.display_name,
        role=payload.role,
        level=payload.level,
    )
    raw_token = create_user_session(db, user)
    _set_session_cookie(response, raw_token)
    log_trace(
        db,
        step_name="auth",
        status="ok",
        user_id=user.id,
        input_summary="register",
        output_summary=f"role={user.role}",
    )
    return _to_profile(user)


@router.post("/login", response_model=UserProfileResponse)
@limiter.limit("20/minute")
def login(
    request: Request,
    payload: LoginRequest,
    response: Response,
    db: Session = Depends(get_db),
) -> UserProfileResponse:
    """Authenticate credentials and issue an HttpOnly session cookie."""
    user = authenticate_user(db, email=payload.email, password=payload.password)
    if user is None:
        log_trace(
            db,
            step_name="auth",
            status="blocked",
            input_summary="login_attempt",
            blocked_reason="invalid_credentials",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    raw_token = create_user_session(db, user)
    _set_session_cookie(response, raw_token)
    log_trace(
        db,
        step_name="auth",
        status="ok",
        user_id=user.id,
        input_summary="login",
        output_summary=f"role={user.role}",
    )
    return _to_profile(user)


@router.post("/logout", status_code=status.HTTP_200_OK)
def logout(request: Request, response: Response, db: Session = Depends(get_db)) -> dict[str, str]:
    """Revoke current session and clear cookie."""
    settings = get_settings()
    raw_token = request.cookies.get(settings.session_cookie_name)
    revoke_session_token(db, raw_token)
    response.delete_cookie(key=settings.session_cookie_name, path="/")
    return {"status": "logged_out"}


@router.get("/me", response_model=UserProfileResponse)
def me(user: User = Depends(require_user)) -> UserProfileResponse:
    """Return the authenticated user's profile."""
    return _to_profile(user)


@router.get("/instructor-check")
def instructor_check(
    user: User = Depends(require_role("instructor", "admin")),
) -> dict[str, str]:
    """Verify instructor/admin role-gated access."""
    return {"status": "ok", "role": user.role}


@router.get("/admin-check")
def admin_check(user: User = Depends(require_role("admin"))) -> dict[str, str]:
    """Verify admin-only role-gated access."""
    return {"status": "ok", "role": user.role}


@router.delete("/me", status_code=status.HTTP_200_OK)
def delete_my_data(
    response: Response,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Delete personal data for the current user per A8 privacy policy."""
    log_trace(
        db,
        step_name="auth",
        status="ok",
        user_id=user.id,
        input_summary="delete_my_data",
        output_summary="user_anonymized",
    )
    delete_user_data(db, user)
    response.delete_cookie(key=get_settings().session_cookie_name, path="/")
    return {"status": "deleted"}
