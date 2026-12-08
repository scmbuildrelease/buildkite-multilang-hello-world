#!/usr/bin/env python3
"""Measure Bazel cold, warm, incremental and cache-reuse builds.

Runs in an isolated copy of the workspace with its own --output_base and
--disk_cache (under $TMPDIR by default) so it never disturbs your normal Bazel
cache. Every number reported is measured on this machine in this run; nothing
is estimated. Bazel's shared *repository* cache (downloaded external
dependencies) is reused, so "cold" means "empty action cache and outputs",
not "no network downloads".

Phases:
  1. cold         fresh output base + empty disk cache
  2. warm         same command again, nothing changed
  3. incremental  a comment is appended to cpp/hello.cc in the copy
  4. cache-reuse  `bazel clean` wipes local outputs, then rebuild: actions are
                  served from the disk cache (the local analogue of a remote cache)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from discover_components import REPO_ROOT  # noqa: E402

OUT = REPO_ROOT / "out" / "cache-demo"
IGNORE = shutil.ignore_patterns(".git", "bazel-*", "out", "dist", ".venv", "__pycache__", "*.pyc")
TARGETS = ["//..."]


def parse_bazel_output(text: str) -> dict:
    clean = re.sub(r"\x1b\[[0-9;]*m", "", text)
    result: dict = {}
    m = re.search(r"INFO: (\d+) process(?:es)?(?:: ([^\n]*?))?\.?\n", clean)
    if m:
        result["processes"] = int(m.group(1))
        result["process_breakdown"] = (m.group(2) or "").strip()
        hits = re.search(r"(\d+) disk cache hit", m.group(2) or "")
        result["disk_cache_hits"] = int(hits.group(1)) if hits else 0
    m = re.search(r"Elapsed time: ([\d.]+)s, Critical Path: ([\d.]+)s", clean)
    if m:
        result["bazel_elapsed_seconds"] = float(m.group(1))
        result["critical_path_seconds"] = float(m.group(2))
    m = re.search(r"(\d+) total actions?", clean)
    if m:
        result["total_actions"] = int(m.group(1))
    return result


def bazel(output_base: Path, workspace: Path, *args: str, log=None) -> tuple[int, str, float]:
    cmd = ["bazel", f"--output_base={output_base}", *args]
    start = time.monotonic()
    proc = subprocess.run(cmd, cwd=workspace, capture_output=True, text=True)
    elapsed = time.monotonic() - start
    if log:
        log.write(f"\n$ {' '.join(cmd)}\n{proc.stdout}{proc.stderr}")
    return proc.returncode, proc.stdout + proc.stderr, elapsed


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--workdir", default=os.environ.get(
        "CACHE_DEMO_DIR", str(Path(tempfile.gettempdir()) / "buildkite-showcase-cache-demo")))
    p.add_argument("--keep", action="store_true", help="keep the scratch workspace and caches")
    args = p.parse_args(argv)

    work = Path(args.workdir)
    workspace, output_base, disk_cache = work / "workspace", work / "output_base", work / "disk_cache"
    if work.exists():
        subprocess.run(["bazel", f"--output_base={output_base}", "shutdown"], cwd=workspace if workspace.exists()
                       else work, capture_output=True)
        shutil.rmtree(work, ignore_errors=True)
    shutil.copytree(REPO_ROOT, workspace, ignore=IGNORE)
    disk_cache.mkdir(parents=True)
    OUT.mkdir(parents=True, exist_ok=True)

    common = ["build", *TARGETS, f"--disk_cache={disk_cache}", "--color=no", "--curses=no"]
    phases = []
    ok = True
    with (OUT / "bazel-cache-demo.log").open("w") as log:
        def phase(name: str, description: str, extra=()):
            nonlocal ok
            code, out, wall = bazel(output_base, workspace, *common, *extra, log=log)
            info = {"phase": name, "description": description, "exit": code,
                    "wall_seconds": round(wall, 2), **parse_bazel_output(out)}
            phases.append(info)
            ok &= code == 0
            print(f"  {name:<12} exit={code} wall={wall:6.2f}s "
                  f"bazel={info.get('bazel_elapsed_seconds', '?')}s processes={info.get('processes', '?')} "
                  f"({info.get('process_breakdown', '')})", flush=True)

        print("Bazel cache demonstration (measured on this machine)")
        phase("cold", "fresh output base, empty disk cache",
              [f"--profile={OUT / 'cold.profile.gz'}"])
        phase("warm", "no changes since the previous build")
        hello = workspace / "cpp" / "hello.cc"
        hello.write_text(hello.read_text() + "\n// cache demo: comment-only change\n")
        phase("incremental", "comment appended to cpp/hello.cc")
        code, _, _ = bazel(output_base, workspace, "clean", log=log)
        ok &= code == 0
        phase("cache-reuse", "after `bazel clean`, outputs restored from the disk cache")
        bazel(output_base, workspace, "shutdown", log=log)

    if not args.keep:
        shutil.rmtree(work, ignore_errors=True)

    result = {"targets": TARGETS, "host": {"platform": sys.platform},
              "bazel_version": (REPO_ROOT / ".bazelversion").read_text().strip(),
              "phases": phases, "notes": [
                  "All values measured in this run; wall_seconds includes Bazel server start-up for 'cold'.",
                  "processes counts executed actions; 'internal' are Bazel bookkeeping actions.",
                  "The repository cache for external dependencies is shared with your normal Bazel use.",
              ]}
    (OUT / "metrics.json").write_text(json.dumps(result, indent=2))
    lines = ["| phase | what changed | wall time | Bazel elapsed | critical path | processes | disk cache hits |",
             "|---|---|---|---|---|---|---|"]
    for ph in phases:
        lines.append(f"| {ph['phase']} | {ph['description']} | {ph['wall_seconds']}s | "
                     f"{ph.get('bazel_elapsed_seconds', '?')}s | {ph.get('critical_path_seconds', '?')}s | "
                     f"{ph.get('processes', '?')} | {ph.get('disk_cache_hits', 0)} |")
    (OUT / "summary.md").write_text("\n".join(lines) + "\n")
    print("\n" + "\n".join(lines))
    print(f"\nwrote {(OUT / 'metrics.json').relative_to(REPO_ROOT)}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
