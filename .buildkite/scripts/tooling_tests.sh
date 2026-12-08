#!/usr/bin/env bash
# Parallel test execution: Buildkite runs this step as N jobs (parallelism: N);
# each job runs only the test modules for its shard.
source "$(dirname "$0")/lib.sh"
ensure_venv
section_open ":python: Tooling tests shard $(( ${BUILDKITE_PARALLEL_JOB:-0} + 1 )) of ${BUILDKITE_PARALLEL_JOB_COUNT:-1}"
"${VENV_PY}" scripts/run_tooling_tests.py
