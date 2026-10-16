from __future__ import annotations

import shutil
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
GENERATED_DIR_NAMES = {
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
}
GENERATED_SUFFIXES = {".pyc", ".pyo", ".bak", ".tmp"}


def main() -> int:
    removed = 0
    for path in sorted(PROJECT_ROOT.rglob("*"), key=lambda item: len(item.parts), reverse=True):
        if path.is_dir() and path.name in GENERATED_DIR_NAMES:
            shutil.rmtree(path, ignore_errors=True)
            removed += 1
        elif path.is_file() and path.suffix.lower() in GENERATED_SUFFIXES:
            try:
                path.unlink()
                removed += 1
            except OSError:
                pass
    print(f"Generated cleanup complete: {removed} path(s) removed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
