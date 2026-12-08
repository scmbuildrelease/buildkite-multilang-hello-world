"""Expand a Buildkite pipeline document into simulated jobs.

Implements the Buildkite semantics that matter for scheduling:
  * groups are flattened; a group's depends_on applies to its children and a
    dependency on a group key means "every job in the group";
  * ``matrix`` steps expand to one job per combination (setup product plus
    adjustments, minus skipped combinations);
  * ``parallelism: N`` expands to N jobs;
  * a ``wait`` step makes every later step depend on every earlier step
    (with ``continue_on_failure`` the dependency tolerates failure);
  * steps with neither depends_on nor a preceding wait start immediately.
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path

from .model import Dep, Job

# Model inputs (assumed durations, seconds). These are *inputs* to the simulation,
# not measurements; override them with --durations to use measured values.
DEFAULT_DURATIONS = {
    "build-cpp": 40, "build-java": 60, "build-python": 30,
    "test-matrix": 25, "integration-tests": 45,
    "validate-pipelines": 10, "tooling-tests": 20, "scheduler-simulation": 10,
    "retry-demo": 5, "bazel-cache-diagnostics": 180,
    "package-release": 40, "validate-artifacts": 15,
    "release-info": 0, "approve-release": 0,       # block/input: simulated instant approval
    "release-simulated": 30, "trigger-downstream": 90, "final-report": 10,
}
FALLBACK_DURATION = 20


def _list(v):
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _matrix_combinations(matrix) -> list[dict]:
    if isinstance(matrix, list):
        return [{"": v} for v in matrix]
    setup = matrix.get("setup", {})
    if isinstance(setup, list):
        combos = [{"": v} for v in setup]
    else:
        names = list(setup)
        combos = [dict(zip(names, values)) for values in itertools.product(*(setup[n] for n in names))]
    for adj in matrix.get("adjustments", []) or []:
        w = adj.get("with", {})
        if adj.get("skip"):
            combos = [c for c in combos if c != w]
        elif w not in combos:
            combos.append(dict(w))
    return combos


def _step_kind(step) -> str:
    if isinstance(step, str):
        return step
    for k in ("group", "block", "input", "trigger", "wait"):
        if k in step:
            return k
    return "command"


class Loader:
    def __init__(self, durations: dict | None = None, build: int = 0):
        self.durations = {**DEFAULT_DURATIONS, **(durations or {})}
        self.build = build
        self.jobs: list[Job] = []
        self.by_key: dict[str, list[str]] = {}
        self.barrier: list[Dep] = []
        self._seq = 0

    def _jid(self, raw: str) -> str:
        return f"b{self.build}:{raw}"

    def _duration(self, key: str, combo: dict | None) -> float:
        base = float(self.durations.get(key, FALLBACK_DURATION))
        if combo and combo.get("profile") == "clean":
            base *= 1.5      # model: ignoring cached test results costs extra
        return base

    def load(self, pipeline: dict) -> list[Job]:
        steps = pipeline["steps"] if isinstance(pipeline, dict) else pipeline
        for step in steps:
            self._top_level(step)
        # Resolve step/group keys into concrete job ids. Barrier deps are already
        # job ids ("b<build>:..."); keys never contain ":" so the two cannot collide.
        known = {j.id for j in self.jobs}
        for job in self.jobs:
            resolved = []
            for dep in job.deps:
                if dep.job_id in self.by_key:
                    targets = self.by_key[dep.job_id]
                elif dep.job_id in known:
                    targets = [dep.job_id]
                else:
                    raise ValueError(f"{job.id} depends on unknown step {dep.job_id!r}")
                resolved.extend(Dep(t, dep.allow_failure) for t in targets if t != job.id)
            job.deps = resolved
        return self.jobs

    def _top_level(self, step) -> None:
        kind = _step_kind(step)
        if kind == "wait":
            cont = isinstance(step, dict) and bool(step.get("continue_on_failure"))
            self.barrier = [Dep(j.id, allow_failure=cont) for j in self.jobs]
            return
        if kind == "group":
            group_deps = _list(step.get("depends_on"))
            members: list[str] = []
            for child in step["steps"]:
                members.extend(self._add(child, extra_deps=group_deps,
                                         allow_dep_failure=step.get("allow_dependency_failure", False)))
            if step.get("key"):
                self.by_key[step["key"]] = members
            return
        self._add(step)

    def _add(self, step, extra_deps=(), allow_dep_failure=False) -> list[str]:
        kind = _step_kind(step)
        if kind == "wait":
            return []
        key = step.get("key") or f"step{self._seq}"
        deps = []
        for d in list(extra_deps) + _list(step.get("depends_on")):
            if isinstance(d, dict):
                deps.append(Dep(d["step"], bool(d.get("allow_failure"))))
            else:
                deps.append(Dep(str(d)))
        instances: list[tuple[str, dict | None]]
        if "matrix" in step:
            instances = [(f"{key}({','.join(map(str, c.values()))})", c)
                         for c in _matrix_combinations(step["matrix"])]
        elif step.get("parallelism", 1) > 1:
            instances = [(f"{key}#{i + 1}", None) for i in range(step["parallelism"])]
        else:
            instances = [(key, None)]
        ids = []
        timeout = step.get("timeout_in_minutes")
        for raw, combo in instances:
            self._seq += 1
            job = Job(
                id=self._jid(raw), step_key=key,
                label=str(step.get("label") or step.get(kind) or key),
                kind=kind, duration=self._duration(key, combo),
                agents=dict(step.get("agents") or {}),
                deps=[*self.barrier, *deps],
                priority=int(step.get("priority", 0)),
                concurrency_group=step.get("concurrency_group"),
                concurrency=step.get("concurrency"),
                concurrency_method=step.get("concurrency_method", "ordered"),
                retry=step.get("retry") or {},
                soft_fail=bool(step.get("soft_fail")),
                timeout=float(timeout) * 60 if timeout else None,
                allow_dependency_failure=allow_dep_failure or bool(step.get("allow_dependency_failure")),
                build=self.build, seq=self._seq,
            )
            self.jobs.append(job)
            ids.append(job.id)
        self.by_key[key] = ids
        return ids


def load_pipeline(source, durations: dict | None = None, build: int = 0) -> list[Job]:
    if isinstance(source, (str, Path)):
        pipeline = json.loads(Path(source).read_text())
    else:
        pipeline = source
    return Loader(durations, build).load(pipeline)
