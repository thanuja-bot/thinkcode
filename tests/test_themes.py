"""Tests for the 10 launch theme packs, theme lint CI script, and custom topics (Part D)."""

from __future__ import annotations

from sqlalchemy.orm import Session
from themes.lint_themes import lint_theme_packs

from app.services.themes import (
    REQUIRED_CONCEPTS,
    create_or_get_custom_theme,
    list_filesystem_themes,
)


def test_theme_lint_passes_for_all_10_launch_packs() -> None:
    errors = lint_theme_packs()
    assert errors == []
    packs = list_filesystem_themes()
    ids = {p["id"] for p in packs}
    assert {
        "cars",
        "world-travel",
        "film-set",
        "tech-company",
        "games",
        "food",
        "space",
        "sports",
        "music-studio",
        "nature",
    }.issubset(ids)


def test_every_theme_analogy_includes_real_programming_term() -> None:
    for pack in list_filesystem_themes():
        amap = pack["analogy_map"]
        for concept in REQUIRED_CONCEPTS:
            assert concept in amap[concept].lower()


def test_custom_topic_safety_filter_and_caching(db_session: Session) -> None:
    blocked, reason = create_or_get_custom_theme(db_session, topic="Ferrari Racing")
    assert blocked is None
    assert reason is not None

    cfg, err = create_or_get_custom_theme(db_session, topic="cricket")
    assert err is None
    assert cfg is not None
    assert cfg["tier"] == "C"
    for concept in REQUIRED_CONCEPTS:
        assert concept in cfg["analogy_map"][concept].lower()

    # Cached on second request
    cfg2, err2 = create_or_get_custom_theme(db_session, topic="cricket")
    assert err2 is None
    assert cfg2 is not None
    assert cfg2["id"] == cfg["id"]
