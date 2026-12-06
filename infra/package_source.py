"""Safe source archive packager that never ships .env or runtime artifacts."""

from __future__ import annotations

import pathlib
import zipfile

EXCLUDED_DIRS = frozenset(
    {
        ".venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".git",
        "htmlcov",
        "test-results",
        "playwright-report",
    }
)
EXCLUDED_SUFFIXES = frozenset({".db", ".sqlite3", ".pyc", ".pyo", ".zip"})


def is_excluded_archive_path(rel_path: pathlib.Path) -> bool:
    """Return True if rel_path must be excluded from any shipped source archive."""
    if set(rel_path.parts) & EXCLUDED_DIRS:
        return True
    name = rel_path.name
    if name == ".env" or name.endswith(".local.env"):
        return True
    if rel_path.suffix in EXCLUDED_SUFFIXES:
        return True
    return False


def package_project_zip(root_dir: pathlib.Path, out_zip: pathlib.Path) -> list[str]:
    """Create a clean project source zip at out_zip without .env or temporary artifacts."""
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    included: list[str] = []
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(root_dir.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(root_dir)
            if is_excluded_archive_path(rel):
                continue
            zf.write(path, rel)
            included.append(rel.as_posix())
    return included


if __name__ == "__main__":
    project_root = pathlib.Path(__file__).resolve().parent.parent
    target_zip = project_root.parent / "thinkcode-total-code.zip"
    files = package_project_zip(project_root, target_zip)
    print(f"Packaged {len(files)} files into {target_zip} (.env excluded)")
