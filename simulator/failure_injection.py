"""Deterministic failure scenarios for the scheduling simulation.

Each scenario returns (FailurePlan, expectations). Expectations are checked
after the run so the demo fails loudly if scheduling/retry behaviour regresses.
"""

from __future__ import annotations

from .model import AgentFailure, FailurePlan, JobFailure

# Exit codes mirror scripts/retry_policy.py.
TRANSIENT, TEST_FAILURE = 75, 3


def transient_infrastructure():
    plan = FailurePlan(jobs=[JobFailure("build-java", TRANSIENT, attempts=(1,))])
    expect = {"build-java": ("passed", 2)}          # state, attempts
    return plan, expect, "build-java exits 75 on attempt 1 -> automatic retry -> passes"


def agent_lost():
    plan = FailurePlan(agents=[AgentFailure("build-agent-1", at=15.0, rejoin_at=400.0)])
    expect = {"build-cpp": ("passed", 2)}
    return plan, expect, "build-agent-1 disappears mid-job at t=15s -> exit -1 -> retried on another agent"


def genuine_test_failure():
    plan = FailurePlan(jobs=[JobFailure("test-matrix(java,unit,default)", TEST_FAILURE,
                                        attempts=(1, 2, 3))])
    expect = {
        "test-matrix(java,unit,default)": ("failed", 1),   # no retry for a code defect
        "package-release": ("broken", 0),                   # downstream never runs
        "final-report": ("passed", 1),                      # wait: continue_on_failure
    }
    return plan, expect, "java unit test exits 3 -> NOT retried -> packaging skipped, report still runs"


def job_timeout():
    plan = FailurePlan()
    expect = {"integration-tests": ("timed_out", 1)}
    durations = {"integration-tests": 20 * 60}           # exceeds timeout_in_minutes: 15
    return plan, expect, "integration tests hang for 20 min -> cancelled at the 15 min timeout", durations


def agent_unavailable():
    plan = FailurePlan()
    expect = {"release-simulated": ("expired", 0)}
    return plan, expect, "no agent serves queue=release -> release job waits, then expires"
