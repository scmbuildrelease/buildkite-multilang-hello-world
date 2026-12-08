"""Metrics computed from a finished simulation (all numbers are simulation outputs)."""

from __future__ import annotations

import statistics

from .agent_scheduler import Simulation


def summarize(sim: Simulation) -> dict:
    jobs = list(sim.jobs.values())
    finished = [j for j in jobs if j.finished_at is not None]
    makespan = max((j.finished_at for j in finished), default=0.0)
    agent_jobs = [j for j in jobs if j.needs_agent and j.started_at is not None]
    waits = sorted(j.wait_seconds for j in agent_jobs)
    states: dict[str, int] = {}
    for j in jobs:
        states[j.state] = states.get(j.state, 0) + 1
    util = {}
    for a in sim.agents.values():
        util[a.name] = {
            "queue": a.tags.get("queue", "default"),
            "jobs_run": a.jobs_run,
            "busy_seconds": round(a.busy_seconds, 1),
            "utilization": round(a.busy_seconds / makespan, 3) if makespan else 0.0,
        }
    p95 = waits[min(len(waits) - 1, int(round(0.95 * (len(waits) - 1))))] if waits else 0.0
    return {
        "jobs": len(jobs),
        "agents": len(sim.agents),
        "makespan_seconds": round(makespan, 1),
        "max_parallel_jobs": sim.max_parallel,
        "avg_wait_seconds": round(statistics.mean(waits), 1) if waits else 0.0,
        "p95_wait_seconds": round(p95, 1),
        "max_wait_seconds": round(waits[-1], 1) if waits else 0.0,
        "retries": sum(max(0, len(j.attempts) - 1) for j in jobs),
        "states": dict(sorted(states.items())),
        "concurrency_group_peak": dict(sorted(sim.max_in_group.items())),
        "agent_utilization": util,
    }


def timeline(sim: Simulation, width: int = 72) -> str:
    """ASCII Gantt chart: one row per agent, one column per time slice."""
    jobs = [j for j in sim.jobs.values() if j.attempts]
    end = max((a.get("end", a["start"]) for j in jobs for a in j.attempts), default=0.0)
    if end <= 0:
        return "(no jobs ran)"
    scale = end / width
    symbols = {}
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    rows = []
    for agent in sim.agents.values():
        cells = [" "] * width
        for j in jobs:
            for att in j.attempts:
                if att["agent"] != agent.name:
                    continue
                sym = symbols.setdefault(j.id, alphabet[len(symbols) % len(alphabet)])
                if att.get("exit") not in (0, None) or att.get("timed_out"):
                    sym = "x"
                a = int(att["start"] / scale)
                b = max(a + 1, int(att.get("end", att["start"]) / scale))
                for i in range(a, min(b, width)):
                    cells[i] = sym
        rows.append(f"{agent.name:<16}|{''.join(cells)}|")
    legend = ", ".join(f"{s}={jid.split(':', 1)[1]}" for jid, s in symbols.items())
    return "\n".join(rows + [f"{'':<16} 0s{'':>{width - 8}}{end:>6.0f}s",
                             "legend: x=failed attempt, " + legend])
