"""Theme engine: discovers theme packs from themes/ and builds safe custom-topic themes."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import ThemePack
from app.services.guard import filter_custom_theme_topic
from app.services.llm import LLMProvider, generate_validated_json, get_llm_provider

THEMES_ROOT = Path(__file__).resolve().parent.parent.parent / "themes"

LAUNCH_THEMES: tuple[dict[str, str], ...] = (
    {"id": "cars", "name": "Cars & Garage", "tier": "A"},
    {"id": "world-travel", "name": "World Travel", "tier": "A"},
    {"id": "film-set", "name": "Film Set", "tier": "A"},
    {"id": "games", "name": "Games", "tier": "A"},
    {"id": "tech-company", "name": "Tech Company", "tier": "B"},
    {"id": "food", "name": "Food & Kitchen", "tier": "B"},
    {"id": "space", "name": "Space Mission", "tier": "B"},
    {"id": "sports", "name": "Sports Arena", "tier": "B"},
    {"id": "music-studio", "name": "Music Studio", "tier": "B"},
    {"id": "nature", "name": "Nature Trail", "tier": "B"},
)

REQUIRED_CONCEPTS = (
    "indexing",
    "loop",
    "variable",
    "scope",
    "condition",
    "function",
    "list",
    "string",
)


class CustomThemeSchema(BaseModel):
    """Schema-validated analogy map for custom student-entered topics (Part D2)."""

    accent: str = Field(default="#38bdf8", pattern=r"^#[0-9a-fA-F]{6}$")
    accent_secondary: str = Field(default="#f59e0b", pattern=r"^#[0-9a-fA-F]{6}$")
    analogy_map: dict[str, str]


def list_filesystem_themes() -> list[dict[str, Any]]:
    """Load all valid theme packs from themes/<id>/theme.json (no code change to add themes)."""
    packs: list[dict[str, Any]] = []
    if not THEMES_ROOT.exists():
        return packs
    for folder in sorted(THEMES_ROOT.iterdir()):
        cfg_file = folder / "theme.json"
        if folder.is_dir() and cfg_file.exists():
            try:
                data = json.loads(cfg_file.read_text(encoding="utf-8"))
                if isinstance(data, dict) and "id" in data:
                    packs.append(data)
            except json.JSONDecodeError:
                continue
    return packs


def get_theme_config(theme_id: str, db: Session | None = None) -> dict[str, Any]:
    """Return full theme config from filesystem packs or DB custom themes."""
    for pack in list_filesystem_themes():
        if pack.get("id") == theme_id:
            return pack
    if db is not None:
        row = db.scalar(select(ThemePack).where(ThemePack.id == theme_id))
        if row is not None and isinstance(row.config_json, dict):
            return row.config_json
    for pack in list_filesystem_themes():
        if pack.get("id") == "cars":
            return pack
    return {
        "id": "cars",
        "name": "Cars & Garage",
        "tier": "A",
        "colors": {
            "bg": "#0f172a",
            "surface": "#1e293b",
            "accent": "#38bdf8",
            "accent_secondary": "#f59e0b",
            "text": "#f8fafc",
        },
        "analogy_map": {c: f"concept slot ({c})" for c in REQUIRED_CONCEPTS},
        "concept_skins": {
            "index": "Parking Spots",
            "loop": "Track Laps",
            "variable": "Dashboard Gauge",
            "scope": "Garage Bay",
            "condition": "Traffic Light",
        },
    }


def list_all_themes(db: Session | None = None) -> list[dict[str, Any]]:
    """Return all filesystem packs plus any cached custom themes from DB."""
    packs = list_filesystem_themes()
    seen = {str(p["id"]) for p in packs}
    if db is not None:
        for row in db.scalars(select(ThemePack).order_by(ThemePack.created_at)).all():
            if row.id not in seen and isinstance(row.config_json, dict):
                packs.append(row.config_json)
                seen.add(row.id)
    return packs


def create_or_get_custom_theme(
    db: Session,
    *,
    topic: str,
    provider: LLMProvider | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Validate topic safety, generate or reuse cached custom analogy map, and persist."""
    allowed, reason = filter_custom_theme_topic(topic)
    if not allowed:
        return None, reason

    slug = "custom-" + re.sub(r"[^a-z0-9]+", "-", topic.strip().lower()).strip("-")[:48]
    existing = db.scalar(select(ThemePack).where(ThemePack.id == slug))
    if existing is not None and isinstance(existing.config_json, dict):
        return existing.config_json, None

    clean_topic = topic.strip()
    fallback = CustomThemeSchema(
        accent="#38bdf8",
        accent_secondary="#fbbf24",
        analogy_map={
            "indexing": f"numbered {clean_topic} positions (indexing)",
            "loop": f"repeated {clean_topic} rounds (loop)",
            "variable": f"a labeled {clean_topic} counter (variable)",
            "scope": f"a local {clean_topic} station vs. whole arena (scope)",
            "condition": f"a {clean_topic} rule check (condition)",
            "function": f"a reusable {clean_topic} play (function)",
            "list": f"an ordered row of {clean_topic} items (list)",
            "string": f"letters on a {clean_topic} label (string)",
        },
    )

    llm = provider or get_llm_provider()
    if llm.provider_name == "demo":
        generated = fallback
    else:
        prompt = (
            f"Create an educational Python debugging analogy map for topic '{clean_topic}'. "
            f"Keys must include: {', '.join(REQUIRED_CONCEPTS)}. "
            "Each value must include the real programming term in parentheses. "
            "No brands, copyrighted characters, or real people."
        )
        generated, _res, _fb = generate_validated_json(
            llm,
            CustomThemeSchema,
            system_prompt="Output valid JSON matching CustomThemeSchema.",
            user_prompt=prompt,
            fallback=fallback,
        )

    # Ensure every required concept exists and always names the real term (Part D2 & D5)
    analogy_map: dict[str, str] = {}
    for concept in REQUIRED_CONCEPTS:
        val = str(generated.analogy_map.get(concept) or fallback.analogy_map[concept]).strip()
        if concept not in val.lower():
            val = f"{val} ({concept})"
        analogy_map[concept] = val

    config: dict[str, Any] = {
        "id": slug,
        "name": f"Custom: {clean_topic}",
        "tier": "C",
        "tagline": f"Custom topic analogies for {clean_topic}",
        "asset_pack_id": "games",  # Generic scene layers with custom colors (Part D2)
        "colors": {
            "bg": "#0f172a",
            "surface": "#1e293b",
            "accent": generated.accent,
            "accent_secondary": generated.accent_secondary,
            "text": "#f8fafc",
        },
        "analogy_map": analogy_map,
        "concept_skins": {
            "index": f"{clean_topic} Slots",
            "loop": f"{clean_topic} Rounds",
            "variable": f"{clean_topic} Counter",
            "scope": f"{clean_topic} Zone",
            "condition": f"{clean_topic} Check",
        },
    }
    db.add(
        ThemePack(
            id=slug,
            name=config["name"],
            tier="C",
            config_json=config,
            is_sample_data=False,
        )
    )
    db.commit()
    return config, None


_CATEGORY_TO_ANALOGY_KEY: dict[str, tuple[str, ...]] = {
    "indexing": ("indexing", "list"),
    "key": ("indexing", "list"),
    "boundary": ("condition", "indexing", "variable"),
    "syntax": ("function", "condition", "indexing"),
    "scope": ("scope", "function", "variable"),
    "type": ("variable", "string", "list"),
    "loop": ("loop", "indexing"),
    "logic": ("condition", "loop", "variable"),
    "runtime": ("function", "condition", "variable"),
}


def resolve_theme_analogy(theme_cfg: dict[str, Any], category: str) -> str:
    """Resolve the best matching theme analogy string for any ThinkCode bug category."""
    analogy_map = theme_cfg.get("analogy_map")
    if not isinstance(analogy_map, dict) or not analogy_map:
        return "step-by-step checkpoint"
    candidates = _CATEGORY_TO_ANALOGY_KEY.get(category.lower(), (category.lower(), "condition"))
    for key in candidates:
        val = analogy_map.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return str(next(iter(analogy_map.values())))
