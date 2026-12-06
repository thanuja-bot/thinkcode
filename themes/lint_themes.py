"""CI lint script validating every theme pack in themes/ (Part D3 & D5)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

THEMES_DIR = Path(__file__).resolve().parent
ASSETS_DOC = THEMES_DIR.parent / "docs" / "ASSETS.md"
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
REQUIRED_LAYERS = ("bg_sky.webp", "bg_mid.webp", "bg_fg.webp", "hero.webp")
REQUIRED_EFFECTS = ("closer.json", "stuck.json", "solved.json")
MAX_WEBP_BYTES = 150 * 1024
MAX_LOTTIE_BYTES = 200 * 1024


def lint_theme_packs() -> list[str]:
    """Return a list of validation errors across all theme pack folders."""
    errors: list[str] = []
    assets_text = ASSETS_DOC.read_text(encoding="utf-8").lower() if ASSETS_DOC.exists() else ""
    pack_dirs = sorted(
        p for p in THEMES_DIR.iterdir() if p.is_dir() and (p / "theme.json").exists()
    )

    if len(pack_dirs) < 10:
        errors.append(f"Expected at least 10 launch theme packs, found {len(pack_dirs)}")

    for pack_dir in pack_dirs:
        tid = pack_dir.name
        try:
            data = json.loads((pack_dir / "theme.json").read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"{tid}: invalid theme.json ({exc})")
            continue

        for key in ("id", "name", "colors", "analogy_map"):
            if key not in data:
                errors.append(f"{tid}: missing '{key}' in theme.json")

        art_status = data.get("art_status")
        if art_status not in {"final", "partial", "placeholder"}:
            errors.append(f"{tid}: art_status must be final, partial, or placeholder")
        elif art_status != "final" and assets_text and "placeholder art" not in assets_text:
            errors.append(f"{tid}: docs/ASSETS.md must mark non-final themes as 'placeholder art'")

        analogy_map = data.get("analogy_map", {})
        for concept in REQUIRED_CONCEPTS:
            val = str(analogy_map.get(concept, ""))
            if not val:
                errors.append(f"{tid}: missing analogy_map['{concept}']")
            elif concept not in val.lower():
                errors.append(f"{tid}: analogy_map['{concept}'] must include real term '{concept}'")

        for layer in REQUIRED_LAYERS:
            lp = pack_dir / "layers" / layer
            if not lp.exists():
                errors.append(f"{tid}: missing layers/{layer}")
            elif lp.stat().st_size > MAX_WEBP_BYTES:
                errors.append(f"{tid}: layers/{layer} exceeds {MAX_WEBP_BYTES} bytes")

        for eff in REQUIRED_EFFECTS:
            ep = pack_dir / "effects" / eff
            if not ep.exists():
                errors.append(f"{tid}: missing effects/{eff}")
            elif ep.stat().st_size > MAX_LOTTIE_BYTES:
                errors.append(f"{tid}: effects/{eff} exceeds {MAX_LOTTIE_BYTES} bytes")
            else:
                try:
                    json.loads(ep.read_text(encoding="utf-8"))
                except json.JSONDecodeError as exc:
                    errors.append(f"{tid}: effects/{eff} invalid JSON ({exc})")

        if tid.lower() not in assets_text:
            errors.append(f"{tid}: missing attribution/license entry in docs/ASSETS.md")

    return errors


def main() -> int:
    errors = lint_theme_packs()
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    print("Theme lint passed: all theme packs valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
