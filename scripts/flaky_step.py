#!/usr/bin/env python3
"""Deterministic transient failure: fail with exit 75 (EX_TEMPFAIL) on the first
N attempts, then succeed.

Buildkite sets BUILDKITE_RETRY_COUNT to the number of times the current job has
been retried (0 on the first run), so the behaviour is identical on a real agent
and in the local failure demo. Nothing random is involved.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from retry_policy import EXIT_TRANSIENT  # noqa: E402

FAIL_ATTEMPTS = int(os.environ.get("FLAKY_FAIL_ATTEMPTS", "1"))
retry_count = int(os.environ.get("BUILDKITE_RETRY_COUNT", "0") or 0)

if retry_count < FAIL_ATTEMPTS:
    print(f"attempt {retry_count + 1}: simulated transient infrastructure failure "
          f"(artifact store returned HTTP 503); exiting {EXIT_TRANSIENT} so the retry rule matches")
    sys.exit(EXIT_TRANSIENT)
print(f"attempt {retry_count + 1}: dependency fetch succeeded; job passes")
