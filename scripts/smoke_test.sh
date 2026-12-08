#!/usr/bin/env bash
# Smoke test: run every binary of a component with `bazel run` and check that it
# exits 0 and prints its greeting.  Usage: scripts/smoke_test.sh <bazel-package>
set -euo pipefail
cd "$(dirname "$0")/.."
package="${1:?usage: smoke_test.sh <bazel-package>}"
flags=()
[[ "${BUILDKITE:-}" == "true" ]] && flags+=(--config=ci)

binaries="$(python3 - "${package}" <<'PY'
import json, subprocess, sys
comps = json.loads(subprocess.check_output([sys.executable, "scripts/discover_components.py"]))
print("\n".join(b for c in comps if c["name"] == sys.argv[1] for b in c["binaries"]))
PY
)"
if [[ -z "${binaries}" ]]; then
  echo "no binaries discovered for package ${package}" >&2
  exit 1
fi
for target in ${binaries}; do
  output="$(bazel run "${flags[@]+"${flags[@]}"}" --ui_event_filters=-info,-stdout,-stderr --noshow_progress "${target}")"
  if [[ "${output}" != Hello\ from* ]]; then
    echo "SMOKE FAIL ${target}: unexpected output: ${output}" >&2
    exit 1
  fi
  echo "SMOKE PASS ${target}: ${output}"
done
