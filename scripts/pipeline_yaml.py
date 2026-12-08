"""Deterministic YAML emitter for Buildkite pipelines (Python standard library only).

The pipeline generator must run on any agent with a stock ``python3`` so the
bootstrap step has no third-party dependencies. This emitter supports exactly
the value types a pipeline needs (mappings, sequences, strings, ints, bools,
None) and always produces YAML that round-trips through a real YAML parser;
``tests/test_pipeline_generator.py`` verifies the round trip with PyYAML.
"""

from __future__ import annotations

import json
import re

_PLAIN_SAFE = re.compile(r"^[A-Za-z_./][A-Za-z0-9_ ./\-+=@,()]*$")
_RESERVED = {
    "true", "false", "yes", "no", "on", "off", "null", "~", "y", "n",
}


def _scalar(value) -> str:
    if value is None:
        return "~"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if not isinstance(value, str):
        raise TypeError(f"unsupported YAML scalar type: {type(value).__name__}")
    if (
        value
        and _PLAIN_SAFE.match(value)
        and value.lower() not in _RESERVED
        and not value.endswith(" ")
    ):
        return value
    # JSON string syntax is valid YAML double-quoted scalar syntax.
    return json.dumps(value, ensure_ascii=False)


def _is_multiline(value) -> bool:
    return isinstance(value, str) and "\n" in value.rstrip("\n")


def _block_literal(value: str, indent: int) -> list[str]:
    pad = " " * indent
    body = value.rstrip("\n").split("\n")
    return ["|"] + [f"{pad}{line}" if line else "" for line in body]


def _emit(value, indent: int) -> list[str]:
    """Return lines for a collection value rendered at ``indent`` spaces."""
    pad = " " * indent
    lines: list[str] = []
    if isinstance(value, dict):
        if not value:
            return [pad + "{}"]
        for key, item in value.items():
            k = _scalar(str(key))
            lines.extend(_emit_entry(f"{pad}{k}:", item, indent))
        return lines
    if isinstance(value, list):
        if not value:
            return [pad + "[]"]
        for item in value:
            if isinstance(item, dict) and item:
                sub = _emit(item, indent + 2)
                sub[0] = pad + "- " + sub[0][indent + 2:]
                lines.extend(sub)
            else:
                lines.extend(_emit_entry(f"{pad}-", item, indent))
        return lines
    return [pad + _scalar(value)]


def _emit_entry(prefix: str, item, indent: int) -> list[str]:
    if isinstance(item, (dict, list)) and item:
        return [prefix] + _emit(item, indent + 2)
    if isinstance(item, (dict, list)):
        return [f"{prefix} {'{}' if isinstance(item, dict) else '[]'}"]
    if _is_multiline(item):
        block = _block_literal(item, indent + 2)
        return [f"{prefix} {block[0]}"] + block[1:]
    return [f"{prefix} {_scalar(item)}"]


def dump(document: dict, header: str = "") -> str:
    """Serialise ``document`` to YAML text, optionally preceded by comment lines."""
    out = [f"# {line}".rstrip() for line in header.splitlines()] if header else []
    out.extend(_emit(document, 0))
    return "\n".join(out) + "\n"
