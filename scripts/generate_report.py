#!/usr/bin/env python3
"""Build the final report and publish it as a Buildkite annotation.

Inputs are whatever evidence exists (each is optional, and missing evidence is
reported as missing rather than assumed):
  * step outcomes        `buildkite-agent step get outcome` (or local outcomes)
  * Bazel test results   JUnit XML uploaded by test jobs into out/test-results/
  * tooling tests        out/test-results/tooling/*.json
  * release              dist/manifest.json, out/release-verification/verification.json
  * simulation           out/simulation/metrics.json
  * cache diagnostics    out/cache-demo/metrics.json
  * failure demo         out/failure-demo/results.json

Annotation style: error if a required step failed, warning if something was
soft-failed or evidence is missing, success otherwise.
"""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bk  # noqa: E402
from discover_components import REPO_ROOT, discover  # noqa: E402

REQUIRED_STEPS = [f"build-{c.slug}" for c in discover()] + ["test-matrix", "integration-tests", "validate-pipelines", "tooling-tests",
                  "package-release", "validate-artifacts"]
OPTIONAL_STEPS = ["bazel-cache-diagnostics", "scheduler-simulation", "retry-demo", "release-simulated",
                  "trigger-downstream"]
OUT = REPO_ROOT / "out" / "report"


def _load(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def bazel_test_results() -> dict:
    """Parse the JUnit XML that test jobs copied into out/test-results/ (and uploaded).

    Layout: out/test-results/<matrix-cell>/<bazel package>/<target>/test.xml. Only this
    uploaded evidence is used, never bazel-testlogs/, because the report job runs on a
    different agent in CI. Deliberate failures (failure_demo) are reported separately.
    """
    results: dict[str, dict] = {}
    root = REPO_ROOT / "out" / "test-results"
    if not root.exists():
        return results
    for xml in sorted(root.glob("*/**/test.xml")):
        parts = xml.relative_to(root).parts            # (cell, *package, target, "test.xml")
        if len(parts) < 4 or parts[1] == "failure_demo":
            continue
        label = "//" + "/".join(parts[1:-2]) + ":" + parts[-2]
        try:
            suites = list(ET.parse(xml).getroot().iter("testsuite"))
        except ET.ParseError:
            continue
        entry = results.setdefault(label, {"runs": 0, "cases": 0, "failures": 0, "cells": []})
        entry["runs"] += 1
        entry["cells"].append(parts[0])
        entry["cases"] += sum(int(x.get("tests", 0)) for x in suites)
        entry["failures"] += sum(int(x.get("failures", 0)) + int(x.get("errors", 0)) for x in suites)
    return dict(sorted(results.items()))


def tooling_results() -> dict | None:
    shards = [_load(p) for p in sorted((REPO_ROOT / "out" / "test-results" / "tooling").glob("*.json"))]
    shards = [s for s in shards if s]
    if not shards:
        return None
    return {"shards": len(shards), "tests": sum(s["tests"] for s in shards),
            "failures": sum(s["failures"] + s["errors"] for s in shards),
            "skipped": sum(s["skipped"] for s in shards), "ok": all(s["ok"] for s in shards)}


def collect() -> dict:
    outcomes = {k: bk.step_outcome(k) for k in REQUIRED_STEPS + OPTIONAL_STEPS}
    return {
        "build": bk.build_info(),
        "outcomes": outcomes,
        "bazel_tests": bazel_test_results(),
        "tooling_tests": tooling_results(),
        "manifest": _load(REPO_ROOT / "dist" / "manifest.json"),
        "verification": _load(REPO_ROOT / "out" / "release-verification" / "verification.json"),
        "simulation": _load(REPO_ROOT / "out" / "simulation" / "metrics.json"),
        "cache": _load(REPO_ROOT / "out" / "cache-demo" / "metrics.json"),
        "failure_demo": _load(REPO_ROOT / "out" / "failure-demo" / "results.json"),
        "release_version": bk.meta_data_get("release-version"),
        "release_id": bk.meta_data_get("release-id"),
    }


def decide_style(data: dict) -> tuple[str, list[str]]:
    notes = []
    failed = [k for k in REQUIRED_STEPS if data["outcomes"][k] in ("hard_failed", "errored")]
    failed += [f"{t} (test)" for t, r in data["bazel_tests"].items() if r["failures"]]
    if data["tooling_tests"] and not data["tooling_tests"]["ok"]:
        failed.append("tooling tests")
    if data["verification"] and not data["verification"].get("ok"):
        failed.append("artifact verification")
    if failed:
        return "error", [f"Failed: {', '.join(failed)}"]
    soft = [k for k in REQUIRED_STEPS + OPTIONAL_STEPS if data["outcomes"][k] == "soft_failed"]
    if soft:
        notes.append(f"Soft-failed: {', '.join(soft)}")
    missing = [k for k in REQUIRED_STEPS if data["outcomes"][k] == "unknown"]
    if missing:
        notes.append(f"No outcome recorded for: {', '.join(missing)}")
    if not data["bazel_tests"]:
        notes.append("No Bazel test results found")
    return ("warning" if notes else "success"), notes


def render(data: dict, style: str, notes: list[str]) -> str:
    b = data["build"]
    icon = {"success": "✅", "warning": "⚠️", "error": "❌"}[style]
    title = {"success": "Build passed", "warning": "Build passed with warnings", "error": "Build failed"}[style]
    mode = "Buildkite" if b["mode"] == "buildkite" else "local demo (not a Buildkite build)"
    out = [f"### {icon} {title}", "",
           f"**Pipeline** `{b['pipeline']}` · **Build** {b['build_number']} · **Branch** `{b['branch']}` · "
           f"**Commit** `{b['commit'][:10]}` · **Mode** {mode}", ""]
    out += [f"- {n}" for n in notes]
    out += ["", "#### Steps", "| step | outcome |", "|---|---|"]
    for k, v in data["outcomes"].items():
        if v != "unknown" or k in REQUIRED_STEPS:
            out.append(f"| `{k}` | {v} |")
    if data["bazel_tests"]:
        total = sum(r["cases"] for r in data["bazel_tests"].values())
        failed = sum(r["failures"] for r in data["bazel_tests"].values())
        runs = sum(r.get("runs", 1) for r in data["bazel_tests"].values())
        out += ["", f"#### Bazel tests: {len(data['bazel_tests'])} targets, {runs} target runs, "
                    f"{total} test cases executed, {failed} failures",
                "| target | runs (matrix cells) | cases | failures |", "|---|---|---|---|"]
        out += [f"| `{t}` | {r.get('runs', 1)} ({', '.join(r.get('cells', []))}) | {r['cases']} | {r['failures']} |"
                for t, r in data["bazel_tests"].items()]
    t = data["tooling_tests"]
    if t:
        out += ["", f"#### Tooling tests: {t['tests']} tests in {t['shards']} shard(s), "
                    f"{t['failures']} failures, {t['skipped']} skipped"]
    m = data["manifest"]
    if m:
        out += ["", "#### Release artifact",
                f"- **Release id** `{m['release_id']}` (version `{m['version']}`)",
                f"- **Archive** `{m['archive']['name']}` · {m['archive']['size']} bytes · "
                f"sha256 `{m['archive']['sha256'][:16]}…`",
                f"- **Contents** {', '.join(f['path'] for f in m['files'])}"]
        v = data["verification"]
        if v:
            out.append(f"- **Verification** {'passed: ' + '; '.join(v['checks']) if v.get('ok') else 'FAILED: ' + v.get('error', '')}")
        out.append("- Artifacts: `dist/manifest.json`, `dist/SHA256SUMS`, `dist/" + m["archive"]["name"] + "`")
    s = data["simulation"]
    if s:
        base = s["baseline"]
        out += ["", "#### Agent scheduling (SIMULATION, not real agents)",
                f"- {base['jobs']} jobs on {base['fleet']}: makespan {base['makespan_seconds']}s, "
                f"max {base['max_parallel_jobs']} parallel, avg wait {base['avg_wait_seconds']}s",
                "- Capacity sweep (makespan): " + ", ".join(
                    f"{r['agents_per_queue']}/queue → {r['makespan_seconds']}s" for r in s["capacity"]),
                f"- Failure scenarios as expected: {sum(r['as_expected'] for r in s['failures'])}/{len(s['failures'])}",
                "- Details: `out/simulation/report.md`"]
    c = data["cache"]
    if c:
        out += ["", "#### Bazel cache diagnostics (measured)", "| phase | wall | processes | disk cache hits |",
                "|---|---|---|---|"]
        out += [f"| {p['phase']} | {p['wall_seconds']}s | {p.get('processes', '?')} | {p.get('disk_cache_hits', 0)} |"
                for p in c["phases"]]
    f = data["failure_demo"]
    if f:
        out += ["", f"#### Failure handling demo: {sum(r['as_expected'] for r in f)}/{len(f)} scenarios behaved as designed"]
    if data.get("release_version"):
        out += ["", f"Release version (meta-data): `{data['release_version']}`"]
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--no-annotate", action="store_true")
    p.add_argument("--fail-on-error", action="store_true", help="exit 1 when the report style is error")
    args = p.parse_args(argv)
    data = collect()
    style, notes = decide_style(data)
    body = render(data, style, notes)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "final-report.md").write_text(body)
    (OUT / "final-report.json").write_text(json.dumps({"style": style, "notes": notes, **data}, indent=2,
                                                      default=str))
    if not args.no_annotate:
        bk.annotate(body, style=style, context="final-report")
    print(body)
    print(f"report style: {style}; wrote {(OUT / 'final-report.md').relative_to(REPO_ROOT)}")
    return 1 if args.fail_on_error and style == "error" else 0


if __name__ == "__main__":
    sys.exit(main())
