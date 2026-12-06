"""Tests for authentication, role checks, data deletion, health, and seed data."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
from app.services.auth import create_user
from db.seed import DEMO_PASSWORD, seed_database


def test_health_endpoint_and_security_headers(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"


def test_request_size_limit_and_production_secret_guard(client: TestClient) -> None:
    huge = "x" * 70000
    resp = client.post("/api/auth/login", content=huge)
    assert resp.status_code == 413

    with pytest.raises(ValueError):
        Settings(app_env="production", app_secret_key="change-me").validate_production_safety()
    with pytest.raises(ValueError):
        Settings(
            app_env="production",
            app_secret_key="a" * 40,
            runner_internal_token="r" * 24,
            cookie_secure=False,
        ).validate_production_safety()
    Settings(
        app_env="production",
        app_secret_key="a" * 40,
        runner_internal_token="r" * 24,
        cookie_secure=True,
    ).validate_production_safety()


def test_register_login_role_and_delete(client: TestClient, db_session: Session) -> None:
    # Public signup cannot create admin
    bad = client.post(
        "/api/auth/register",
        json={
            "email": "boss@example.com",
            "password": "StrongPassword123!",
            "display_name": "Boss",
            "role": "admin",
        },
    )
    assert bad.status_code == 400

    # Register learner
    reg = client.post(
        "/api/auth/register",
        json={
            "email": "student@example.com",
            "password": "StrongPassword123!",
            "display_name": "Student One",
            "role": "learner",
        },
    )
    assert reg.status_code == 201
    assert reg.json()["role"] == "learner"

    # Learner cannot access instructor endpoint
    forbidden = client.get("/api/auth/instructor-check")
    assert forbidden.status_code == 403

    # Logout & re-login
    out = client.post("/api/auth/logout")
    assert out.status_code == 200
    assert client.get("/api/auth/me").status_code == 401

    login = client.post(
        "/api/auth/login",
        json={"email": "student@example.com", "password": "StrongPassword123!"},
    )
    assert login.status_code == 200
    assert login.json()["email"] == "student@example.com"

    # Delete own data
    deleted = client.delete("/api/auth/me")
    assert deleted.status_code == 200
    assert client.get("/api/auth/me").status_code == 401


def test_instructor_and_admin_roles(client: TestClient, db_session: Session) -> None:
    create_user(
        db_session,
        email="inst@example.com",
        password="StrongPassword123!",
        display_name="Instructor",
        role="instructor",
    )
    create_user(
        db_session,
        email="adm@example.com",
        password="StrongPassword123!",
        display_name="Admin",
        role="admin",
    )

    assert (
        client.post(
            "/api/auth/login",
            json={"email": "inst@example.com", "password": "StrongPassword123!"},
        ).status_code
        == 200
    )
    assert client.get("/api/auth/instructor-check").status_code == 200
    assert client.get("/api/auth/admin-check").status_code == 403

    assert (
        client.post(
            "/api/auth/login",
            json={"email": "adm@example.com", "password": "StrongPassword123!"},
        ).status_code
        == 200
    )
    assert client.get("/api/auth/admin-check").status_code == 200


def test_seed_database_idempotent_and_login(client: TestClient, db_session: Session) -> None:
    first = seed_database(db_session)
    second = seed_database(db_session)
    assert first["users"] == 4
    assert first["themes"] == 10
    assert first["exercises"] == 2
    assert second == {"users": 0, "themes": 0, "exercises": 0, "classes": 0}

    login = client.post(
        "/api/auth/login",
        json={"email": "learner@thinkcode.demo", "password": DEMO_PASSWORD},
    )
    assert login.status_code == 200
    assert login.json()["is_sample_data"] is True
