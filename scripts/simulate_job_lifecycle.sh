#!/usr/bin/env bash
# LOCAL SIMULATION of a Buildkite job lifecycle using this repository's real hook
# files. It reproduces the ORDER in which a real agent runs hooks and how exported
# variables flow between them. It is not a Buildkite agent: BUILDKITE is left
# unset so no hook calls `buildkite-agent`.
#
#   scripts/simulate_job_lifecycle.sh            # passing job
#   scripts/simulate_job_lifecycle.sh --fail     # job whose command exits 3
set -uo pipefail
cd "$(dirname "$0")/.."
REPO="$(pwd)"
command_exit=0
[[ "${1:-}" == "--fail" ]] && command_exit=3

run_job() (
  export SHOWCASE_SIMULATION=1
  export BUILDKITE_BUILD_CHECKOUT_PATH="${REPO}" BUILDKITE_BRANCH="$(git rev-parse --abbrev-ref HEAD)"
  export BUILDKITE_LABEL="(simulated) demo job" BUILDKITE_JOB_ID="simulated-job-1"
  export BUILDKITE_AGENT_NAME="simulated-agent-1" BUILDKITE_RETRY_COUNT=0

  phase() { printf '\n==== [%s] %s\n' "$1" "$2"; }
  phase agent "environment hook (examples/agent-hooks/environment, normally installed on the agent host)"
  source examples/agent-hooks/environment
  echo "BAZEL_DISK_CACHE=${BAZEL_DISK_CACHE}"
  phase agent "checkout (default agent behaviour: git clone/fetch + checkout BUILDKITE_COMMIT) - skipped, already checked out"
  phase repo  "post-checkout hook (.buildkite/hooks/post-checkout)"
  source .buildkite/hooks/post-checkout
  phase repo  "pre-command hook (.buildkite/hooks/pre-command)"
  source .buildkite/hooks/pre-command
  phase job   "command (the step's command runs here, with variables exported by hooks)"
  echo "SHOWCASE_JOB_TMP visible to the command: ${SHOWCASE_JOB_TMP}"
  # Hooks enable `set -e`; capture the command's status explicitly like the agent does.
  ( exit "${command_exit}" ) && rc=0 || rc=$?
  export BUILDKITE_COMMAND_EXIT_STATUS="${rc}"
  echo "command exited ${BUILDKITE_COMMAND_EXIT_STATUS}"
  phase repo  "post-command hook (.buildkite/hooks/post-command) - runs on pass AND fail"
  ( set +e; source .buildkite/hooks/post-command ) || true
  phase repo  "pre-exit hook (.buildkite/hooks/pre-exit) - always last"
  tmp="${SHOWCASE_JOB_TMP}"
  source .buildkite/hooks/pre-exit
  [[ -d "${tmp}" ]] && { echo "scratch dir was not cleaned up" >&2; exit 1; }
  echo "scratch dir removed: yes"
  exit "${BUILDKITE_COMMAND_EXIT_STATUS}"
)

echo "SIMULATED job lifecycle (no Buildkite agent involved)"
run_job
status=$?
echo
echo "simulated job exit status: ${status} (expected ${command_exit})"
[[ "${status}" == "${command_exit}" ]]
