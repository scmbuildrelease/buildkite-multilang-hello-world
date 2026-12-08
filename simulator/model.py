"""Data model for the scheduling simulation."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field


@dataclass
class Agent:
    """A simulated agent. Like a real `buildkite-agent` process it runs one job at a time
    and advertises tags (``queue=linux-build``, ``os=linux`` ...)."""
    name: str
    tags: dict
    alive: bool = True
    busy_with: str | None = None
    busy_seconds: float = 0.0
    jobs_run: int = 0

    def matches(self, query: dict) -> bool:
        wanted = dict(query) if query else {}
        wanted.setdefault("queue", "default")
        return all(v == "*" or self.tags.get(k) == v for k, v in wanted.items())


@dataclass
class Dep:
    job_id: str
    allow_failure: bool = False


@dataclass
class Job:
    id: str
    step_key: str
    label: str
    kind: str                       # command | block | input | trigger
    duration: float
    agents: dict = field(default_factory=dict)
    deps: list[Dep] = field(default_factory=list)
    priority: int = 0
    concurrency_group: str | None = None
    concurrency: int | None = None
    concurrency_method: str = "ordered"
    retry: dict = field(default_factory=dict)
    soft_fail: bool = False
    timeout: float | None = None
    allow_dependency_failure: bool = False
    build: int = 0
    seq: int = 0
    # runtime state
    state: str = "pending"          # pending|ready|running|passed|soft_failed|failed|broken|expired|timed_out
    ready_at: float | None = None
    started_at: float | None = None
    finished_at: float | None = None
    agent: str | None = None
    attempts: list[dict] = field(default_factory=list)
    wait_seconds: float = 0.0

    @property
    def needs_agent(self) -> bool:
        return self.kind == "command"

    @property
    def terminal(self) -> bool:
        return self.state in ("passed", "soft_failed", "failed", "broken", "expired", "timed_out")

    @property
    def ok(self) -> bool:
        return self.state in ("passed", "soft_failed")


@dataclass
class JobFailure:
    """Deterministic failure injection: make matching job attempts exit with ``exit_code``
    after ``at_fraction`` of their duration."""
    pattern: str
    exit_code: int
    attempts: tuple[int, ...] = (1,)
    at_fraction: float = 0.5

    def applies(self, job_id: str, attempt: int) -> bool:
        base = job_id.split(":", 1)[-1]
        return attempt in self.attempts and (fnmatch.fnmatch(job_id, self.pattern)
                                             or fnmatch.fnmatch(base, self.pattern))


@dataclass
class AgentFailure:
    """The named agent disappears at ``at`` seconds (its running job exits -1) and
    optionally rejoins the pool at ``rejoin_at``."""
    agent: str
    at: float
    rejoin_at: float | None = None


@dataclass
class FailurePlan:
    jobs: list[JobFailure] = field(default_factory=list)
    agents: list[AgentFailure] = field(default_factory=list)
