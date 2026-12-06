"""Idempotent seed script for labelled sample themes, exercises, demo class, and users."""

from __future__ import annotations

import os

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import Base, SessionLocal, engine
from app.models.entities import ClassEnrollment, Classroom, Exercise, ThemePack, User
from app.services.auth import create_user
from app.services.themes import LAUNCH_THEMES

DEMO_PASSWORD = "ThinkCodeDemo123!"  # noqa: S105 - documented sample demo account


def seed_database(db: Session) -> dict[str, int]:
    """Insert labelled sample users, demo class, 10 launch themes, and sample exercises."""
    env_name = (os.getenv("APP_ENV") or get_settings().app_env).strip().lower()
    if env_name == "production":
        raise RuntimeError("Refusing to seed demo accounts when APP_ENV=production")
    created = {"users": 0, "themes": 0, "exercises": 0, "classes": 0}

    sample_users = [
        ("learner@thinkcode.demo", "Aarav (Sample Learner)", "learner", "beginner"),
        ("intermediate@thinkcode.demo", "Maya (Sample Learner)", "learner", "intermediate"),
        (
            "instructor@thinkcode.demo",
            "Prof. Rao (Sample Instructor)",
            "instructor",
            "intermediate",
        ),
        ("admin@thinkcode.demo", "Admin (Sample)", "admin", "intermediate"),
    ]
    user_map: dict[str, User] = {}
    for email, name, role, level in sample_users:
        existing = db.scalar(select(User).where(User.email == email))
        if existing is None:
            existing = create_user(
                db,
                email=email,
                password=DEMO_PASSWORD,
                display_name=name,
                role=role,
                level=level,
                is_sample_data=True,
            )
            created["users"] += 1
        user_map[email] = existing

    for theme_meta in LAUNCH_THEMES:
        tid = theme_meta["id"]
        if db.scalar(select(ThemePack).where(ThemePack.id == tid)) is None:
            db.add(
                ThemePack(
                    id=tid,
                    name=theme_meta["name"],
                    tier=theme_meta["tier"],
                    config_json={"id": tid, "name": theme_meta["name"], "sample": True},
                    is_sample_data=True,
                )
            )
            created["themes"] += 1
    db.commit()

    instructor = user_map["instructor@thinkcode.demo"]
    classroom = db.scalar(select(Classroom).where(Classroom.join_code == "GENESIS-PY101"))
    if classroom is None:
        classroom = Classroom(
            name="CS101 Debugging Lab (Sample Class)",
            join_code="GENESIS-PY101",
            instructor_id=instructor.id,
            strict_mode=True,
            is_sample_data=True,
        )
        db.add(classroom)
        db.commit()
        db.refresh(classroom)
        created["classes"] += 1

    for learner_email in ("learner@thinkcode.demo", "intermediate@thinkcode.demo"):
        learner = user_map[learner_email]
        enrolled = db.scalar(
            select(ClassEnrollment).where(
                ClassEnrollment.class_id == classroom.id,
                ClassEnrollment.learner_id == learner.id,
            )
        )
        if enrolled is None:
            db.add(
                ClassEnrollment(
                    class_id=classroom.id,
                    learner_id=learner.id,
                    consented_to_instructor_view=False,
                )
            )
    db.commit()

    sample_exercises = [
        {
            "slug": "demo-index-off-by-one",
            "title": "Off-by-one List Indexing (Demo Bug)",
            "prompt": (
                "Print each adjacent pair or element safely without going past the end of numbers."
            ),
            "buggy_code": (
                "numbers = [10, 20, 30, 40]\n"
                "for i in range(len(numbers)):\n"
                "    print(numbers[i+1])\n"
            ),
            "expected_error": "IndexError",
            "test_cases_json": [
                {"stdin": "", "expected_stdout": "20\n30\n40\n", "description": "no crash"}
            ],
            "concept": "indexing",
            "difficulty": "beginner",
        },
        {
            "slug": "demo-loop-accumulator",
            "title": "Resetting Loop Total",
            "prompt": "Sum all prices in the list and print the total once.",
            "buggy_code": (
                "prices = [5, 10, 15]\n"
                "for p in prices:\n"
                "    total = 0\n"
                "    total += p\n"
                "print(total)\n"
            ),
            "expected_error": "LogicError",
            "test_cases_json": [
                {"stdin": "", "expected_stdout": "30\n", "description": "sum is 30"}
            ],
            "concept": "loop",
            "difficulty": "beginner",
        },
    ]
    for ex_data in sample_exercises:
        if db.scalar(select(Exercise).where(Exercise.slug == ex_data["slug"])) is None:
            db.add(Exercise(**ex_data, is_sample_data=True))
            created["exercises"] += 1
    db.commit()
    return created


def main() -> None:
    """Create tables if needed (for local SQLite quickstart) and seed sample data."""
    env_name = (os.getenv("APP_ENV") or get_settings().app_env).strip().lower()
    if env_name == "production":
        raise SystemExit("Skipped db.seed: refusing to seed demo accounts when APP_ENV=production")
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        summary = seed_database(db)
        print(f"Seeded sample data: {summary}")


if __name__ == "__main__":
    main()
