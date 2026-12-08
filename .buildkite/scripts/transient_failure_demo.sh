#!/usr/bin/env bash
# Fails with exit 75 on the first attempt only (driven by BUILDKITE_RETRY_COUNT).
# The step's retry rule (exit_status: 75) re-runs it and the retry passes.
source "$(dirname "$0")/lib.sh"
section_open ":repeat: Attempt $(( ${BUILDKITE_RETRY_COUNT:-0} + 1 ))"
"${PY}" scripts/flaky_step.py
