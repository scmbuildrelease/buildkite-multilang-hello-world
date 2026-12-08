"""Discover buildable language components from the Bazel workspace.

A *component* is a Bazel package that declares at least one non-manual
``cc_binary``/``java_binary``/``py_binary`` rule. Discovery reads BUILD files
directly (no Bazel server needed) so the dynamic pipeline can be generated in
seconds on a fresh agent, before any Bazel cache is warm.

Run directly to print the discovered components as JSON:

    python3 scripts/discover_components.py
    python3 scripts/discover_components.py --package-of cpp    # -> cpp
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

LANGUAGES = {
    "cc": ("cpp", "C++", ":gear:"),
    "java": ("java", "Java", ":java:"),
    "py": ("python", "Python", ":python:"),
}
_RULE_START = re.compile(r"^(cc|java|py)_(binary|test)\s*\(", re.MULTILINE)
_NAME = re.compile(r"""\bname\s*=\s*["']([^"']+)["']""")
_SKIP_DIRS = {".git", ".venv", "out", "dist", "node_modules"}


@dataclass
class Component:
    name: str                # Bazel package path, e.g. "cpp"
    language: str            # cpp | java | python
    display: str             # human-readable language name
    emoji: str               # Buildkite emoji shortcode
    binaries: list[str] = field(default_factory=list)
    tests: list[str] = field(default_factory=list)

    @property
    def package(self) -> str:
        return f"//{self.name}"

    @property
    def slug(self) -> str:
        """Step-key-safe identifier, unique per component (packages are unique)."""
        return self.name.replace("/", "-").replace("_", "-")


def _rule_bodies(text: str):
    """Yield (prefix, kind, body) for every cc/java/py binary/test rule call."""
    for match in _RULE_START.finditer(text):
        depth, i = 0, match.end() - 1
        while i < len(text):
            if text[i] == "(":
                depth += 1
            elif text[i] == ")":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        yield match.group(1), match.group(2), text[match.end():i]


def _is_manual(body: str) -> bool:
    tags = re.search(r"\btags\s*=\s*\[([^\]]*)\]", body)
    return bool(tags and re.search(r"""["']manual["']""", tags.group(1)))


def discover(root: Path = REPO_ROOT) -> list[Component]:
    components: dict[str, Component] = {}
    for build_file in sorted(root.rglob("BUILD.bazel")):
        rel = build_file.parent.relative_to(root)
        if any(part in _SKIP_DIRS or part.startswith("bazel-") for part in rel.parts):
            continue
        package = rel.as_posix()
        if package == ".":
            continue
        for prefix, kind, body in _rule_bodies(build_file.read_text()):
            if _is_manual(body):
                continue
            name_match = _NAME.search(body)
            if not name_match:
                continue
            lang, display, emoji = LANGUAGES[prefix]
            comp = components.setdefault(package, Component(package, lang, display, emoji))
            label = f"//{package}:{name_match.group(1)}"
            (comp.binaries if kind == "binary" else comp.tests).append(label)
    # A component must ship a binary; packages with only tests (e.g. tests/integration)
    # are integration suites, not components.
    return [c for c in sorted(components.values(), key=lambda c: c.name) if c.binaries]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    components = discover()
    if len(argv) == 2 and argv[0] == "--package-of":
        match = [c.name for c in components if argv[1] in (c.language, c.name)]
        if not match:
            print(f"no component for {argv[1]!r}", file=sys.stderr)
            return 1
        print(match[0])
        return 0
    print(json.dumps([asdict(c) for c in components], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
