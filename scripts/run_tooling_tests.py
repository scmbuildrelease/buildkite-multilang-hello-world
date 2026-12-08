#!/usr/bin/env python3
"""Run the Python unit tests under tests/, optionally as one shard of many.

Buildkite `parallelism: N` creates N jobs from one step and sets
BUILDKITE_PARALLEL_JOB (0-based) and BUILDKITE_PARALLEL_JOB_COUNT in each.
Test modules are assigned to shards round-robin in sorted order, so every
module runs exactly once across the shards and the split is deterministic.

    python3 scripts/run_tooling_tests.py                  # all tests
    BUILDKITE_PARALLEL_JOB=0 BUILDKITE_PARALLEL_JOB_COUNT=2 python3 scripts/run_tooling_tests.py
"""

from __future__ import annotations

import json
import os
import sys
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))


def shard_modules(modules: list[str], index: int, count: int) -> list[str]:
    return [m for i, m in enumerate(sorted(modules)) if i % count == index]


def main() -> int:
    index = int(os.environ.get("BUILDKITE_PARALLEL_JOB", "0"))
    count = int(os.environ.get("BUILDKITE_PARALLEL_JOB_COUNT", "1"))
    modules = [f"tests.{p.stem}" for p in (REPO_ROOT / "tests").glob("test_*.py")]
    selected = shard_modules(modules, index, count)
    print(f"shard {index + 1}/{count}: {', '.join(selected) or '(none)'}")
    suite = unittest.defaultTestLoader.loadTestsFromNames(selected)
    start = time.monotonic()
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    summary = {
        "shard": index + 1, "shards": count, "modules": selected,
        "tests": result.testsRun, "failures": len(result.failures), "errors": len(result.errors),
        "skipped": len(result.skipped), "seconds": round(time.monotonic() - start, 2),
        "ok": result.wasSuccessful(),
    }
    out = REPO_ROOT / "out" / "test-results" / "tooling"
    out.mkdir(parents=True, exist_ok=True)
    for stale in out.glob("shard-*-of-*.json"):     # results from a different split
        if not stale.name.endswith(f"-of-{count}.json"):
            stale.unlink()
    (out / f"shard-{index + 1}-of-{count}.json").write_text(json.dumps(summary, indent=2))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
