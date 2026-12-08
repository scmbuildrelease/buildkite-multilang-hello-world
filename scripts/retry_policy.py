"""Single source of truth for exit-code conventions and Buildkite retry policy.

The generated pipeline, the failure-scenario pipeline, the local failure demo
and the tests all import these definitions, so the retry rules that Buildkite
enforces are the same rules the local demo exercises.

Principle: retry only failures that a re-run can plausibly fix (lost agents,
infrastructure blips). Genuine code defects (compile errors, failing tests)
fail fast with no automatic retry so they are never hidden.
"""

from __future__ import annotations

# --- Exit-code conventions -------------------------------------------------
EXIT_OK = 0
EXIT_BAZEL_BUILD_FAILED = 1       # Bazel: build or analysis failed (code defect)
EXIT_BAZEL_TESTS_FAILED = 3       # Bazel: build OK, one or more tests failed
EXIT_BAZEL_REMOTE_ERROR = 34      # Bazel: remote cache/executor error (infrastructure)
EXIT_TRANSIENT = 75               # EX_TEMPFAIL (sysexits.h): our scripts' "retry me" code
EXIT_ARTIFACT_INVALID = 65        # EX_DATAERR: artifact/checksum validation failed
EXIT_TIMEOUT = 124                # same convention as coreutils `timeout`
EXIT_AGENT_LOST = -1              # Buildkite: the agent was lost or the job was cancelled by infra

TRANSIENT_EXIT_CODES = (EXIT_AGENT_LOST, EXIT_TRANSIENT, EXIT_BAZEL_REMOTE_ERROR)

CLASSIFICATION = {
    EXIT_OK: "success",
    EXIT_BAZEL_BUILD_FAILED: "code-defect",
    EXIT_BAZEL_TESTS_FAILED: "code-defect",
    EXIT_ARTIFACT_INVALID: "artifact-defect",
    EXIT_TIMEOUT: "timeout",
    EXIT_TRANSIENT: "transient-infrastructure",
    EXIT_BAZEL_REMOTE_ERROR: "transient-infrastructure",
    EXIT_AGENT_LOST: "transient-infrastructure",
}

# --- Buildkite `retry:` blocks ----------------------------------------------
DEFAULT_TRANSIENT_LIMIT = 2


def standard_retry(limit: int = DEFAULT_TRANSIENT_LIMIT) -> dict:
    """Retry policy for build/test jobs: automatic retries for infrastructure only."""
    return {
        "automatic": [
            {"exit_status": EXIT_AGENT_LOST, "limit": limit},
            {"signal_reason": "agent_stop", "limit": limit},
            {"exit_status": EXIT_TRANSIENT, "limit": limit},
            {"exit_status": EXIT_BAZEL_REMOTE_ERROR, "limit": 1},
        ],
        # Humans may re-run a failed job (e.g. after fixing an agent), but
        # re-running a job that already passed is pointless.
        "manual": {"permit_on_passed": False},
    }


def release_retry() -> dict:
    """Release jobs are not idempotent in real life: retry only if the agent died."""
    return {
        "automatic": [{"exit_status": EXIT_AGENT_LOST, "limit": 1}],
        "manual": {
            "allowed": False,
            "reason": "Releases are re-run from a new build so they pass the approval gate again",
        },
    }


def classify(exit_code: int) -> str:
    return CLASSIFICATION.get(exit_code, "unknown-failure")


def should_retry(policy: dict, exit_code: int, attempts_so_far: int, signal_reason: str = "") -> bool:
    """Evaluate a Buildkite `retry.automatic` block the way Buildkite does.

    ``attempts_so_far`` counts retries already made for this job (0 on the
    first failure). A rule matches on exit_status (int, list, or "*") or on
    signal_reason; the first matching rule's ``limit`` applies.
    """
    for rule in policy.get("automatic", []) or []:
        if "signal_reason" in rule:
            if not signal_reason or rule["signal_reason"] not in ("*", signal_reason):
                continue
        status = rule.get("exit_status")
        if status is not None and "signal_reason" not in rule:
            statuses = status if isinstance(status, list) else [status]
            if "*" not in statuses and exit_code not in statuses:
                continue
        return attempts_so_far < int(rule.get("limit", 1))
    return False
