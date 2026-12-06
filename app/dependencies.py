"""FastAPI dependencies for authentication and role-based access control."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models.entities import User
from app.services.auth import get_user_by_session_token


def get_optional_user(
    request: Request,
    db: Session = Depends(get_db),
) -> User | None:
    """Return the signed-in user from the session cookie, or None."""
    cookie_name = get_settings().session_cookie_name
    raw_token = request.cookies.get(cookie_name)
    return get_user_by_session_token(db, raw_token)


def require_user(user: User | None = Depends(get_optional_user)) -> User:
    """Require an authenticated user."""
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return user


def require_role(*roles: str) -> Callable[[User], User]:
    """Build a FastAPI dependency requiring the user to hold one of the given roles."""
    allowed = frozenset(roles)

    def _checker(user: User = Depends(require_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient role permissions",
            )
        return user

    return _checker
