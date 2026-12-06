"""Authentication, session cookies, and data-deletion helpers using argon2-cffi."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.entities import AgentTrace, User, UserSession

VALID_ROLES = frozenset({"learner", "instructor", "admin"})
PUBLIC_SIGNUP_ROLES = frozenset({"learner", "instructor"})
_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    try:
        return bool(_hasher.verify(password_hash, password))
    except VerifyMismatchError:
        return False


def hash_session_token(raw_token: str) -> str:
    """Derive a SHA-256 hex digest for storing session tokens."""
    secret = get_settings().app_secret_key.encode("utf-8")
    return hashlib.sha256(secret + raw_token.encode("utf-8")).hexdigest()


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


def log_trace(
    db: Session,
    *,
    step_name: str,
    status: str,
    user_id: uuid.UUID | None = None,
    session_id: uuid.UUID | None = None,
    input_summary: str = "",
    output_summary: str = "",
    blocked_reason: str | None = None,
    duration_ms: int = 0,
) -> None:
    """Record an auditable event in agent_trace without storing secrets."""
    entry = AgentTrace(
        user_id=user_id,
        session_id=session_id,
        step_name=step_name,
        status=status,
        input_summary=input_summary[:500],
        output_summary=output_summary[:500],
        blocked_reason=blocked_reason[:500] if blocked_reason else None,
        duration_ms=duration_ms,
    )
    db.add(entry)
    db.commit()


def create_user(
    db: Session,
    *,
    email: str,
    password: str,
    display_name: str,
    role: str = "learner",
    level: str = "beginner",
    is_sample_data: bool = False,
) -> User:
    """Create a new user record with Argon2 password hashing."""
    normalized_email = email.strip().lower()
    if role not in VALID_ROLES:
        raise ValueError(f"Invalid role: {role}")
    user = User(
        email=normalized_email,
        password_hash=hash_password(password),
        display_name=display_name.strip(),
        role=role,
        level=level if level in {"beginner", "intermediate"} else "beginner",
        is_sample_data=is_sample_data,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def authenticate_user(db: Session, *, email: str, password: str) -> User | None:
    """Return User if credentials match an active non-deleted account, else None."""
    normalized_email = email.strip().lower()
    stmt = select(User).where(User.email == normalized_email, User.deleted_at.is_(None))
    user = db.scalar(stmt)
    if user is None:
        return None
    if not verify_password(user.password_hash, password):
        return None
    return user


def create_user_session(db: Session, user: User) -> str:
    """Create a server-side session and return the raw cookie token."""
    raw_token = secrets.token_urlsafe(32)
    ttl = timedelta(hours=get_settings().session_ttl_hours)
    sess = UserSession(
        user_id=user.id,
        token_hash=hash_session_token(raw_token),
        expires_at=datetime.now(UTC) + ttl,
    )
    db.add(sess)
    db.commit()
    return raw_token


def get_user_by_session_token(db: Session, raw_token: str | None) -> User | None:
    """Resolve an active User from a raw session cookie value."""
    if not raw_token:
        return None
    token_digest = hash_session_token(raw_token)
    sess = db.scalar(select(UserSession).where(UserSession.token_hash == token_digest))
    if sess is None:
        return None
    if _ensure_utc(sess.expires_at) <= datetime.now(UTC):
        db.delete(sess)
        db.commit()
        return None
    user = db.scalar(select(User).where(User.id == sess.user_id, User.deleted_at.is_(None)))
    return user


def revoke_session_token(db: Session, raw_token: str | None) -> None:
    """Delete a single session by raw token."""
    if not raw_token:
        return
    token_digest = hash_session_token(raw_token)
    db.execute(delete(UserSession).where(UserSession.token_hash == token_digest))
    db.commit()


def delete_user_data(db: Session, user: User) -> None:
    """Anonymize personal user fields, mark deleted_at, and revoke all active sessions."""
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    user.email = f"deleted-{user.id}@deleted.local"
    user.display_name = "Deleted User"
    user.password_hash = hash_password(secrets.token_urlsafe(24))
    user.consent_code_share = False
    user.deleted_at = datetime.now(UTC)
    db.add(user)
    db.commit()
