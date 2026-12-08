#!/usr/bin/env bash
# One matrix cell: run_tests.sh <component> <unit|smoke> <default|clean>
# <component> is a discovered component (Bazel package) or its language name.
source "$(dirname "$0")/lib.sh"
component="${1:?component}" mode="${2:?mode}" profile="${3:-default}"
package="$("${PY}" scripts/discover_components.py --package-of "${component}")"
results="out/test-results/${component//\//-}-${mode}-${profile}"
mkdir -p "${results}"

extra=()
if [[ "${profile}" == "clean" ]]; then
  # Re-execute tests even if Bazel has a cached PASS for identical inputs.
  extra+=(--nocache_test_results)
fi

case "${mode}" in
  unit)
    section_open ":test_tube: bazel test //${package}/... (${profile})"
    status=0
    bazel test "${BAZEL_CI_FLAGS[@]}" "${extra[@]+"${extra[@]}"}" "//${package}/..." || status=$?
    collect_testlogs "${package}" "${results}"
    exit "${status}"
    ;;
  smoke)
    section_open ":fire: Smoke test //${package} binaries"
    scripts/smoke_test.sh "${package}" | tee "${results}/smoke.log"
    ;;
  *)
    echo "unknown test mode: ${mode}" >&2
    exit 2
    ;;
esac
