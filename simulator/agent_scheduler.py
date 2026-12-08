"""Discrete-event scheduler that mimics how Buildkite dispatches jobs to agents.

Modelled behaviour (simulation, not Buildkite itself):
  * a job becomes *ready* when all dependencies have finished; a failed
    dependency breaks the job unless failure is allowed for that dependency;
  * a ready command job is dispatched to an idle, alive agent whose tags match
    the job's ``agents`` query (``queue`` defaults to ``default``);
  * dispatch order is priority (high first), then readiness time, then creation;
  * ``concurrency_group``/``concurrency`` caps running jobs per group across
    all builds; ``ordered`` groups start jobs strictly in creation order;
  * block/input/trigger steps need no agent;
  * a job exceeding ``timeout_in_minutes`` is cancelled (timed_out);
  * an agent that disappears ends its job with exit -1 (agent lost);
  * failed attempts are retried according to the step's ``retry.automatic``
    rules, evaluated by the same function the real pipeline policy uses;
  * a job that no alive (or returning) agent can ever run expires after
    ``job_expiry`` seconds, like Buildkite's scheduled-job expiry.
"""

from __future__ import annotations

import heapq
import sys
from pathlib import Path

from .model import Agent, FailurePlan, Job

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from retry_policy import should_retry  # noqa: E402


class Simulation:
    def __init__(self, jobs: list[Job], agents: list[Agent], failures: FailurePlan | None = None,
                 job_expiry: float = 900.0, build_offsets: dict[int, float] | None = None):
        self.jobs = {j.id: j for j in jobs}
        self.order = sorted(jobs, key=lambda j: (j.build, j.seq))
        self.agents = {a.name: a for a in agents}
        self.failures = failures or FailurePlan()
        self.job_expiry = job_expiry
        self.build_offsets = build_offsets or {}
        self.now = 0.0
        self.events: list = []
        self._eseq = 0
        self.log: list[dict] = []
        self.running_in_group: dict[str, int] = {}
        self.max_in_group: dict[str, int] = {}
        self.max_parallel = 0
        self.running: dict[str, dict] = {}   # job id -> attempt info
        self.expiry_scheduled: set[str] = set()

    # -- event plumbing ----------------------------------------------------------
    def _push(self, t: float, kind: str, payload) -> None:
        self._eseq += 1
        heapq.heappush(self.events, (t, self._eseq, kind, payload))

    def _record(self, event: str, **data) -> None:
        self.log.append({"t": round(self.now, 3), "event": event, **data})

    # -- main loop ---------------------------------------------------------------
    def run(self) -> "Simulation":
        for af in self.failures.agents:
            self._push(af.at, "agent_lost", af)
            if af.rejoin_at is not None:
                self._push(af.rejoin_at, "agent_join", af.agent)
        for build, offset in sorted(self.build_offsets.items()):
            self._push(offset, "build_start", build)
        if not self.build_offsets:
            self._push(0.0, "build_start", None)
        started_builds: set = set()
        while self.events:
            t, _, kind, payload = heapq.heappop(self.events)
            self.now = t
            if kind == "build_start":
                started_builds.add(payload)
                self._record("build_started", build=payload)
            elif kind == "finish":
                self._finish(*payload)
            elif kind == "agent_lost":
                self._agent_lost(payload)
            elif kind == "agent_join":
                self.agents[payload].alive = True
                self._record("agent_joined", agent=payload)
            elif kind == "expire":
                job = self.jobs[payload]
                if job.state == "ready":
                    job.state, job.finished_at = "expired", self.now
                    self._record("job_expired", job=job.id, reason="no agent matched the query")
            if self.events and self.events[0][0] == t:
                continue   # process all events at this instant before dispatching
            self._promote(started_builds)
            self._dispatch()
        for job in self.order:   # anything left could never run
            if not job.terminal:
                job.state = "broken"
        return self

    # -- state transitions -------------------------------------------------------
    def _promote(self, started_builds: set) -> None:
        changed = True
        while changed:
            changed = False
            for job in self.order:
                if job.state != "pending":
                    continue
                if self.build_offsets and job.build not in started_builds:
                    continue
                deps = [(self.jobs[d.job_id], d.allow_failure) for d in job.deps]
                if not all(dep.terminal for dep, _ in deps):
                    continue
                if all(dep.ok or allowed or job.allow_dependency_failure for dep, allowed in deps):
                    job.state, job.ready_at = "ready", self.now
                    self._record("job_ready", job=job.id)
                else:
                    job.state, job.finished_at = "broken", self.now
                    self._record("job_broken", job=job.id, reason="dependency failed")
                changed = True

    def _group_allows(self, job: Job) -> bool:
        group = job.concurrency_group
        if not group:
            return True
        if self.running_in_group.get(group, 0) >= (job.concurrency or 1):
            return False
        if job.concurrency_method == "ordered":
            # FIFO among scheduled jobs: an older *ready* job of the same group that has
            # not started yet blocks younger ones (jobs still waiting on dependencies do not).
            for other in self.order:
                if other is job:
                    break
                if other.concurrency_group == group and other.state == "ready":
                    return False
        return True

    def _dispatch(self) -> None:
        ready = sorted((j for j in self.jobs.values() if j.state == "ready"),
                       key=lambda j: (-j.priority, j.ready_at, j.build, j.seq))
        for job in ready:
            if not self._group_allows(job):
                continue
            if not job.needs_agent:
                self._start(job, None)
                continue
            agent = next((a for a in self.agents.values()
                          if a.alive and a.busy_with is None and a.matches(job.agents)), None)
            if agent:
                self._start(job, agent)
            elif not self._could_ever_run(job) and job.id not in self.expiry_scheduled:
                self.expiry_scheduled.add(job.id)
                self._push(job.ready_at + self.job_expiry, "expire", job.id)
                self._record("job_waiting_no_agents", job=job.id, query=job.agents)

    def _could_ever_run(self, job: Job) -> bool:
        returning = {af.agent for af in self.failures.agents
                     if af.rejoin_at is not None and af.rejoin_at > self.now}
        return any(a.matches(job.agents) and (a.alive or a.name in returning) for a in self.agents.values())

    def _start(self, job: Job, agent: Agent | None) -> None:
        attempt = len(job.attempts) + 1
        if attempt == 1:
            job.started_at = self.now
            job.wait_seconds = self.now - job.ready_at
        job.state = "running"
        job.agent = agent.name if agent else None
        duration, exit_code = job.duration, 0
        for f in self.failures.jobs:
            if f.applies(job.id, attempt):
                duration, exit_code = job.duration * f.at_fraction, f.exit_code
                break
        timed_out = job.timeout is not None and duration > job.timeout
        if timed_out:
            duration, exit_code = job.timeout, None
        info = {"attempt": attempt, "agent": job.agent, "start": self.now, "exit": exit_code,
                "timed_out": timed_out}
        job.attempts.append(info)
        self.running[job.id] = info
        if agent:
            agent.busy_with = job.id
        if job.concurrency_group:
            g = job.concurrency_group
            self.running_in_group[g] = self.running_in_group.get(g, 0) + 1
            self.max_in_group[g] = max(self.max_in_group.get(g, 0), self.running_in_group[g])
        self.max_parallel = max(self.max_parallel,
                                sum(1 for a in self.agents.values() if a.busy_with))
        self._record("job_started", job=job.id, agent=job.agent, attempt=attempt)
        self._push(self.now + duration, "finish", (job.id, attempt))

    def _release(self, job: Job, info: dict) -> None:
        if job.agent and job.agent in self.agents and self.agents[job.agent].busy_with == job.id:
            agent = self.agents[job.agent]
            agent.busy_with = None
            agent.busy_seconds += self.now - info["start"]
            agent.jobs_run += 1
        if job.concurrency_group:
            self.running_in_group[job.concurrency_group] -= 1
        self.running.pop(job.id, None)

    def _finish(self, job_id: str, attempt: int, forced_exit: int | None = None) -> None:
        job = self.jobs[job_id]
        info = self.running.get(job_id)
        if info is None or info["attempt"] != attempt:
            return   # stale event (attempt already ended by agent loss)
        exit_code = forced_exit if forced_exit is not None else info["exit"]
        info["end"], info["exit"] = self.now, exit_code
        self._release(job, info)
        if info["timed_out"] and forced_exit is None:
            job.state, job.finished_at = "timed_out", self.now
            self._record("job_timed_out", job=job_id, attempt=attempt)
            return
        if exit_code == 0:
            job.state, job.finished_at = "passed", self.now
            self._record("job_passed", job=job_id, attempt=attempt)
            return
        signal = "agent_lost" if exit_code == -1 else ""
        if should_retry(job.retry, exit_code, attempt - 1, signal):
            job.state = "ready"
            self._record("job_retried", job=job_id, attempt=attempt, exit=exit_code)
            return
        job.state = "soft_failed" if job.soft_fail else "failed"
        job.finished_at = self.now
        self._record("job_failed", job=job_id, attempt=attempt, exit=exit_code, soft=job.soft_fail)

    def _agent_lost(self, af) -> None:
        agent = self.agents[af.agent]
        agent.alive = False
        self._record("agent_lost", agent=agent.name)
        if agent.busy_with:
            job_id = agent.busy_with
            attempt = self.running[job_id]["attempt"]
            self._finish(job_id, attempt, forced_exit=-1)
        agent.busy_with = None
