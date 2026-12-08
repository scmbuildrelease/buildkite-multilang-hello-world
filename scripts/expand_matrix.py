#!/usr/bin/env python3
"""Show how the generated `test-matrix` step expands into jobs, and optionally run them.

Buildkite expands a matrix step into one independent job per combination when
the pipeline is uploaded; each job is scheduled on its own agent. This script
applies the same expansion (setup product + adjustments) to the generated
pipeline and, with --run, executes every cell locally through the same step
script the agents use (.buildkite/scripts/run_tests.sh), one after another.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from generate_pipeline import Config, generate  # noqa: E402
from simulator.pipeline_loader import _matrix_combinations  # noqa: E402


def find_matrix_step(pipeline: dict) -> dict:
    for step in pipeline["steps"]:
        for child in step.get("steps", [step]):
            if "matrix" in child:
                return child
    raise SystemExit("no matrix step in the generated pipeline")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run", action="store_true", help="execute every matrix cell locally")
    args = p.parse_args(argv)
    step = find_matrix_step(generate(Config()))
    setup = step["matrix"]["setup"]
    combos = _matrix_combinations(step["matrix"])
    product = 1
    for values in setup.values():
        product *= len(values)
    print(f"matrix step '{step['key']}': " + " x ".join(f"{k}{v}" for k, v in setup.items()))
    print(f"  {product} combinations from setup + {len(combos) - product} from adjustments "
          f"= {len(combos)} jobs on queue '{step['agents']['queue']}'")
    print(f"  each job needs one agent: up to {len(combos)} agents can run them simultaneously\n")
    results = []
    for i, c in enumerate(combos, 1):
        label = step["label"]
        for k, v in c.items():
            label = label.replace("{{matrix.%s}}" % k, str(v))
        line = f"  job {i}: {label.split(' ', 1)[1]}"
        if not args.run:
            print(line)
            continue
        start = time.monotonic()
        proc = subprocess.run([str(REPO_ROOT / ".buildkite/scripts/run_tests.sh"), c["component"], c["mode"],
                               c["profile"]], cwd=REPO_ROOT, capture_output=True, text=True)
        secs = time.monotonic() - start
        status = "passed" if proc.returncode == 0 else f"FAILED (exit {proc.returncode})"
        print(f"{line:<40} {status:<10} {secs:5.1f}s")
        if proc.returncode:
            print(proc.stdout[-2000:] + proc.stderr[-2000:])
        results.append({"cell": c, "exit": proc.returncode, "seconds": round(secs, 2)})
    if args.run:
        out = REPO_ROOT / "out" / "test-results"
        out.mkdir(parents=True, exist_ok=True)
        (out / "matrix-summary.json").write_text(json.dumps(results, indent=2))
        failed = [r for r in results if r["exit"]]
        print(f"\n{len(results) - len(failed)}/{len(results)} matrix jobs passed")
        return 1 if failed else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
