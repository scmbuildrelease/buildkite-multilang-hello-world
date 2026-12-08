"""Run the agent-scheduling SIMULATION against a generated pipeline.

    python3 -m simulator --pipeline out/pipeline/generated.json --out out/simulation

All numbers printed are outputs of this deterministic simulation, computed from
the generated pipeline's real structure (keys, depends_on, matrix, parallelism,
queues, concurrency groups, retry rules) and a table of *assumed* job durations
(simulator/pipeline_loader.py DEFAULT_DURATIONS, overridable with --durations).
They are not measurements of Buildkite.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

from . import failure_injection as fi
from .agent_scheduler import Simulation
from .metrics import summarize, timeline
from .model import Agent
from .pipeline_loader import DEFAULT_DURATIONS, load_pipeline

BANNER = "SIMULATION - simulated agents and clock; no Buildkite API or real agent is involved"


def fleet(build: int, test: int, release: int) -> list[Agent]:
    agents = []
    for queue, count in (("linux-build", build), ("linux-test", test), ("release", release)):
        role = queue.split("-")[-1]
        for i in range(1, count + 1):
            agents.append(Agent(f"{role}-agent-{i}", {"queue": queue, "os": "linux", "arch": "amd64"}))
    return agents


def run(pipeline: dict, agents, durations=None, failures=None, builds=1, spacing=10.0,
        overrides=None) -> Simulation:
    jobs = []
    for b in range(builds):
        jobs.extend(load_pipeline(copy.deepcopy(pipeline), durations, build=b))
    for job in jobs:
        for key, attrs in (overrides or {}).items():
            if job.step_key == key:
                for k, v in attrs.items():
                    setattr(job, k, v)
    offsets = {b: b * spacing for b in range(builds)} if builds > 1 else None
    return Simulation(jobs, agents, failures, build_offsets=offsets).run()


def scenario_baseline(pipeline, durations):
    sim = run(pipeline, fleet(2, 2, 1), durations)
    return {"fleet": "linux-build x2, linux-test x2, release x1", **summarize(sim)}, timeline(sim)


def scenario_capacity(pipeline, durations):
    rows = []
    for n in (1, 2, 4, 8):
        s = summarize(run(pipeline, fleet(n, n, 1), durations))
        rows.append({"agents_per_queue": n, "total_agents": s["agents"],
                     "makespan_seconds": s["makespan_seconds"], "avg_wait_seconds": s["avg_wait_seconds"],
                     "p95_wait_seconds": s["p95_wait_seconds"], "max_parallel_jobs": s["max_parallel_jobs"]})
    return rows


def scenario_concurrency(pipeline, durations):
    """Three builds started together (e.g. three merges) on a fleet large enough that the
    concurrency group, not agent supply, is the only thing limiting releases."""
    rows = []
    for limit in (1, 3):
        sim = run(pipeline, fleet(12, 12, 3), durations, builds=3, spacing=0.0,
                  overrides={"release-simulated": {"concurrency": limit}})
        releases = sorted((j for j in sim.jobs.values() if j.step_key == "release-simulated"),
                          key=lambda j: j.started_at or 0)
        rows.append({
            "release_concurrency": limit,
            "peak_running_in_release_group": sim.max_in_group.get("buildkite-showcase/release", 0),
            "release_windows": [(round(j.started_at, 1), round(j.finished_at, 1)) for j in releases],
            "release_wait_seconds": [round(j.wait_seconds, 1) for j in releases],
            "makespan_seconds": summarize(sim)["makespan_seconds"],
        })
    return rows


def scenario_failures(pipeline, durations):
    results = []
    cases = [fi.transient_infrastructure, fi.agent_lost, fi.genuine_test_failure, fi.job_timeout,
             fi.agent_unavailable]
    for case in cases:
        out = case()
        plan, expect, description = out[:3]
        extra_durations = {**(durations or {}), **(out[3] if len(out) > 3 else {})}
        agents = fleet(2, 2, 0) if case is fi.agent_unavailable else fleet(2, 2, 1)
        sim = run(pipeline, agents, extra_durations, plan)
        observed, ok = {}, True
        for key, (state, attempts) in expect.items():
            job = sim.jobs[f"b0:{key}"]
            observed[key] = (job.state, len(job.attempts))
            ok &= observed[key] == (state, attempts)
        s = summarize(sim)
        results.append({"scenario": case.__name__, "description": description, "as_expected": ok,
                        "expected": {k: list(v) for k, v in expect.items()},
                        "observed": {k: list(v) for k, v in observed.items()},
                        "retries": s["retries"], "states": s["states"],
                        "makespan_seconds": s["makespan_seconds"]})
    return results


def render_markdown(data: dict) -> str:
    b = data["baseline"]
    lines = [f"# Agent scheduling simulation\n\n> {BANNER}\n",
             f"Pipeline: `{data['pipeline']}` - {b['jobs']} jobs after expanding groups, matrix and parallelism.\n",
             "## Baseline (" + b["fleet"] + ")\n",
             f"| makespan | max parallel jobs | avg wait | p95 wait | retries |\n|---|---|---|---|---|\n"
             f"| {b['makespan_seconds']}s | {b['max_parallel_jobs']} | {b['avg_wait_seconds']}s | "
             f"{b['p95_wait_seconds']}s | {b['retries']} |\n",
             "```\n" + data["timeline"] + "\n```\n",
             "## Capacity sweep (agents per build/test queue)\n",
             "| agents/queue | total agents | makespan | avg wait | p95 wait | max parallel |",
             "|---|---|---|---|---|---|"]
    for r in data["capacity"]:
        lines.append(f"| {r['agents_per_queue']} | {r['total_agents']} | {r['makespan_seconds']}s | "
                     f"{r['avg_wait_seconds']}s | {r['p95_wait_seconds']}s | {r['max_parallel_jobs']} |")
    lines += ["\n## Release concurrency group (3 simultaneous builds, 12+12+3 agents)\n",
              "| concurrency | peak running | release windows (start, end) | release waits |", "|---|---|---|---|"]
    for r in data["concurrency"]:
        lines.append(f"| {r['release_concurrency']} | {r['peak_running_in_release_group']} | "
                     f"{r['release_windows']} | {r['release_wait_seconds']} |")
    lines += ["\n## Failure scenarios\n", "| scenario | behaviour | observed (state, attempts) | as expected |",
              "|---|---|---|---|"]
    for r in data["failures"]:
        obs = "; ".join(f"{k}={tuple(v)}" for k, v in r["observed"].items())
        lines.append(f"| {r['scenario']} | {r['description']} | {obs} | {'yes' if r['as_expected'] else 'NO'} |")
    lines.append("\nDurations are model inputs: " + json.dumps(data["durations"], sort_keys=True))
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--pipeline", required=True, help="generated pipeline as JSON")
    p.add_argument("--durations", help="JSON object of step key -> seconds (overrides defaults)")
    p.add_argument("--out", default="out/simulation")
    args = p.parse_args(argv)

    pipeline = json.loads(Path(args.pipeline).read_text())
    durations = json.loads(Path(args.durations).read_text()) if args.durations else {}
    baseline, tl = scenario_baseline(pipeline, durations)
    data = {
        "banner": BANNER,
        "pipeline": args.pipeline,
        "durations": {**DEFAULT_DURATIONS, **durations},
        "baseline": baseline,
        "timeline": tl,
        "capacity": scenario_capacity(pipeline, durations),
        "concurrency": scenario_concurrency(pipeline, durations),
        "failures": scenario_failures(pipeline, durations),
    }
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "metrics.json").write_text(json.dumps(data, indent=2))
    md = render_markdown(data)
    (out / "report.md").write_text(md)
    print(md)
    bad = [r["scenario"] for r in data["failures"] if not r["as_expected"]]
    peak = {r["release_concurrency"]: r["peak_running_in_release_group"] for r in data["concurrency"]}
    if peak.get(1, 0) > 1:
        bad.append("release concurrency limit violated")
    if bad:
        print(f"UNEXPECTED SIMULATION RESULTS: {bad}", file=sys.stderr)
        return 1
    print(f"wrote {out / 'metrics.json'} and {out / 'report.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
