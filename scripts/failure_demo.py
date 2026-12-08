#!/usr/bin/env python3
"""Run every failure scenario for real and apply the pipeline's retry policy.

Each scenario executes a real command (Bazel build/test of a deliberately broken
`manual` target, a deterministic flaky script, a hung process, a tampered
artifact) and then decides whether to retry using ``retry_policy.should_retry``,
the same rules the generated Buildkite pipeline declares. The demo asserts the
expected outcome for each scenario and exits non-zero if any behaves differently,
so it also acts as a regression test for the failure-handling design.

"Agent unavailable" cannot happen without real agents; that scenario is
delegated to the scheduling simulation and is labelled as simulated.

    python3 scripts/failure_demo.py              # all scenarios
    python3 scripts/failure_demo.py --only transient_infrastructure
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import retry_policy as rp  # noqa: E402
from discover_components import REPO_ROOT  # noqa: E402

OUT = REPO_ROOT / "out" / "failure-demo"
PY = sys.executable


@dataclass
class Scenario:
    name: str
    description: str
    command: list[str] | None
    policy: dict
    expected_exit: int
    expected_attempts: int
    timeout: float | None = None
    setup: callable = None
    simulated: bool = False


def _tamper_release(workdir: Path) -> list[str]:
    """Package a real release into ``workdir``, flip one byte, return the verify command."""
    subprocess.run(["bazel", "build", "//:release_bundle"], cwd=REPO_ROOT, check=True,
                   capture_output=True)
    target = workdir / "dist"
    subprocess.run([PY, str(REPO_ROOT / "scripts" / "package_release.py"), "--version", "0.0.0-tamper-demo",
                    "--out", str(target), "--no-meta-data"], cwd=REPO_ROOT, check=True, capture_output=True)
    archive = next(target.glob("*.tar.gz"))
    data = bytearray(archive.read_bytes())
    data[len(data) // 2] ^= 0xFF          # flip one byte in the middle of the archive
    archive.write_bytes(bytes(data))
    return [PY, str(REPO_ROOT / "scripts" / "verify_release.py"), "--dist", str(target),
            "--report", str(workdir / "verification.json")]


def scenarios() -> list[Scenario]:
    std = rp.standard_retry()
    return [
        Scenario("compilation_failure", "C++ type error in //failure_demo:broken_compile",
                 ["bazel", "build", "//failure_demo:broken_compile"], std, rp.EXIT_BAZEL_BUILD_FAILED, 1),
        Scenario("missing_dependency", "//failure_demo:missing_dependency depends on a package that does not exist",
                 ["bazel", "build", "//failure_demo:missing_dependency"], std, rp.EXIT_BAZEL_BUILD_FAILED, 1),
        Scenario("unit_test_failure", "Assertion failure in //failure_demo:failing_unit_test",
                 ["bazel", "test", "//failure_demo:failing_unit_test", "--test_output=errors"],
                 std, rp.EXIT_BAZEL_TESTS_FAILED, 1),
        Scenario("integration_test_failure", "C++ binary violates the integration contract",
                 ["bazel", "test", "//failure_demo:failing_integration_test", "--test_output=errors"],
                 std, rp.EXIT_BAZEL_TESTS_FAILED, 1),
        Scenario("transient_infrastructure", "First attempt exits 75 (simulated HTTP 503); retry passes",
                 [PY, str(REPO_ROOT / "scripts" / "flaky_step.py")], std, rp.EXIT_OK, 2),
        Scenario("job_timeout", "A hung process is killed after its 2 s timeout",
                 [PY, "-c", "import time; time.sleep(60)"], std, rp.EXIT_TIMEOUT, 1, timeout=2.0),
        Scenario("artifact_validation_failure", "One byte of the release archive is flipped before verification",
                 None, std, rp.EXIT_ARTIFACT_INVALID, 1, setup=_tamper_release),
        Scenario("agent_unavailable", "No agent serves queue=release (scheduling SIMULATION)",
                 None, std, 0, 0, simulated=True),
    ]


def _key_line(output: str) -> str:
    # Most specific evidence first; generic Bazel summaries last.
    for pattern in (r".*no such package.*", r".*AssertionError.*", r".*error:.*",
                    r".*ARTIFACT VERIFICATION FAILED.*", r"attempt \d+:.*", r"timed out after.*",
                    r".*ERROR:.*", r".*FAIL.*"):
        m = re.findall(pattern, output)
        if m:
            line = re.sub(r"\x1b\[[0-9;]*m", "", m[-1]).replace(f"{REPO_ROOT}/", "")
            return line.strip()[:200]
    return ""


def run_simulated_agent_unavailable() -> dict:
    sys.path.insert(0, str(REPO_ROOT))
    from simulator import failure_injection as fi
    from simulator.__main__ import fleet, run
    from generate_pipeline import Config, generate
    pipeline = generate(Config())
    plan, expect, description = fi.agent_unavailable()
    sim = run(pipeline, fleet(2, 2, 0), None, plan)
    job = sim.jobs["b0:release-simulated"]
    return {"state": job.state, "ok": job.state == "expired",
            "detail": f"release-simulated state={job.state} after {sim.job_expiry:.0f}s expiry (simulated)"}


def execute(s: Scenario, log) -> dict:
    record = {"scenario": s.name, "description": s.description, "simulated": s.simulated, "attempts": []}
    if s.simulated:
        res = run_simulated_agent_unavailable()
        record.update(final_exit=None, classification="agent-unavailable (simulated)",
                      retried=False, as_expected=res["ok"], detail=res["detail"])
        return record
    with tempfile.TemporaryDirectory(prefix=f"{s.name}-") as tmp:
        command = s.setup(Path(tmp)) if s.setup else s.command
        attempt = 0
        while True:
            attempt += 1
            env = dict(os.environ, BUILDKITE_RETRY_COUNT=str(attempt - 1))
            start = time.monotonic()
            try:
                proc = subprocess.run(command, cwd=REPO_ROOT, env=env, capture_output=True, text=True,
                                      timeout=s.timeout)
                code, output = proc.returncode, proc.stdout + proc.stderr
            except subprocess.TimeoutExpired as exc:
                code = rp.EXIT_TIMEOUT
                output = f"timed out after {s.timeout}s: {exc.cmd}"
            elapsed = round(time.monotonic() - start, 2)
            log.write(f"\n===== {s.name} attempt {attempt}: {' '.join(command)} -> exit {code}\n{output}")
            retry = code != 0 and rp.should_retry(s.policy, code, attempt - 1)
            record["attempts"].append({"attempt": attempt, "exit": code, "seconds": elapsed,
                                       "classification": rp.classify(code), "retry": retry,
                                       "key_line": _key_line(output)})
            if not retry:
                break
    final = record["attempts"][-1]["exit"]
    record.update(final_exit=final, classification=rp.classify(final),
                  retried=len(record["attempts"]) > 1,
                  as_expected=(final == s.expected_exit and len(record["attempts"]) == s.expected_attempts),
                  detail=record["attempts"][-1]["key_line"])
    return record


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--only", action="append", help="run only the named scenario(s)")
    args = p.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    selected = [s for s in scenarios() if not args.only or s.name in args.only]
    results = []
    with (OUT / "failure-demo.log").open("w") as log:
        for s in selected:
            print(f"--- {s.name}: {s.description}", flush=True)
            r = execute(s, log)
            attempts = " -> ".join(f"exit {a['exit']}" for a in r["attempts"]) or "simulated"
            verdict = "as expected" if r["as_expected"] else "UNEXPECTED"
            print(f"    attempts: {attempts}; classification: {r['classification']}; {verdict}")
            if r.get("detail"):
                print(f"    evidence: {r['detail']}")
            results.append(r)
    (OUT / "results.json").write_text(json.dumps(results, indent=2))
    lines = ["| scenario | attempts (exit codes) | classification | retried | as expected |", "|---|---|---|---|---|"]
    for r in results:
        codes = ", ".join(str(a["exit"]) for a in r["attempts"]) or "simulated"
        lines.append(f"| {r['scenario']} | {codes} | {r['classification']} | {'yes' if r['retried'] else 'no'} | "
                     f"{'yes' if r['as_expected'] else 'NO'} |")
    (OUT / "summary.md").write_text("\n".join(lines) + "\n")
    print("\n" + "\n".join(lines))
    unexpected = [r["scenario"] for r in results if not r["as_expected"]]
    print(f"\n{len(results) - len(unexpected)}/{len(results)} failure scenarios behaved as designed "
          f"(full log: {(OUT / 'failure-demo.log').relative_to(REPO_ROOT)})")
    return 1 if unexpected else 0


if __name__ == "__main__":
    sys.exit(main())
