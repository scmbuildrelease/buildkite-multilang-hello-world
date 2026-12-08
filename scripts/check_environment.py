#!/usr/bin/env python3
"""Validate that this machine (laptop or Buildkite agent) can run the pipeline.

Required tools fail the check; optional tools are reported. In a Buildkite job
the build identity is printed, and environment variable *names* (never values)
that look sensitive are listed so you can confirm secrets arrived without
leaking them into the log.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SENSITIVE = re.compile(r"(TOKEN|SECRET|PASSWORD|KEY)$")

TOOLS = [
    # name, command, required, why
    ("bazel", ["bazel", "--version"], True, "builds and tests every language"),
    ("python3", [sys.executable, "--version"], True, "pipeline generator, validator, simulator"),
    ("git", ["git", "--version"], True, "build identity and reproducible timestamps"),
    ("cc", ["cc", "--version"], True, "C++ toolchain used by Bazel's auto-configured cc toolchain"),
    ("make", ["make", "--version"], False, "local demo entry point"),
    ("java", ["java", "-version"], False, "only for smoke-running the packaged jar (Bazel brings its own JDK)"),
    ("buildkite-agent", ["buildkite-agent", "--version"], False,
     "real artifact/meta-data/annotation calls and `pipeline upload --dry-run`"),
]


def probe(cmd: list[str]) -> str | None:
    if not shutil.which(cmd[0]) and not Path(cmd[0]).is_file():
        return None
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = (proc.stdout or proc.stderr).strip().splitlines()
    return text[0][:80] if text else "present"


def main() -> int:
    rows, missing = [], []
    for name, cmd, required, why in TOOLS:
        version = probe(cmd)
        rows.append({"tool": name, "required": required, "version": version, "purpose": why})
        if required and version is None:
            missing.append(name)
    if sys.version_info < (3, 9):
        missing.append("python>=3.9")
    try:
        import yaml  # noqa: F401
        pyyaml = f"PyYAML {yaml.__version__}"
    except ImportError:
        pyyaml = None
    rows.append({"tool": "PyYAML", "required": False, "version": pyyaml,
                 "purpose": "pipeline validation (`make venv` installs it into .venv)"})

    print(f"{'tool':<16} {'required':<9} {'status':<44} purpose")
    for r in rows:
        status = r["version"] or ("MISSING" if r["required"] else "not installed (optional)")
        print(f"{r['tool']:<16} {'yes' if r['required'] else 'no':<9} {status:<44} {r['purpose']}")

    info = {"platform": sys.platform, "python": sys.version.split()[0], "tools": rows,
            "in_buildkite": os.environ.get("BUILDKITE") == "true"}
    if info["in_buildkite"]:
        for k in ("BUILDKITE_PIPELINE_SLUG", "BUILDKITE_BUILD_NUMBER", "BUILDKITE_BRANCH",
                  "BUILDKITE_COMMIT", "BUILDKITE_AGENT_NAME", "BUILDKITE_AGENT_META_DATA_QUEUE"):
            print(f"{k}={os.environ.get(k, '')}")
    sensitive = sorted(k for k in os.environ if SENSITIVE.search(k))
    if sensitive:
        print("sensitive-looking variables present (values not shown): " + ", ".join(sensitive))
    out = REPO_ROOT / "out" / "env"
    out.mkdir(parents=True, exist_ok=True)
    (out / "environment.json").write_text(json.dumps(info, indent=2))
    if missing:
        print(f"\nMISSING REQUIRED TOOLS: {', '.join(missing)}", file=sys.stderr)
        return 1
    print("\nenvironment OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
