"""Shared test helpers: import paths and an optional PyYAML import."""
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
for p in (REPO_ROOT, REPO_ROOT / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

try:
    import yaml  # noqa: F401
    HAVE_YAML = True
except ImportError:  # run via `make test-tooling` to get the pinned PyYAML from .venv
    HAVE_YAML = False
