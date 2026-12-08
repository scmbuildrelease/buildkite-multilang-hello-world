#!/usr/bin/env bash
# Runs even when deployment failed (wait: continue_on_failure) and annotates the result.
source "$(dirname "$0")/lib.sh"
outcome="$("${PY}" -c 'import sys; sys.path.insert(0, "scripts"); import bk; print(bk.step_outcome("deploy-staging"))')"
version="$(bk meta-data get deploy-version --default unknown)"
case "${outcome}" in
  passed)                style="success" ;;
  hard_failed|errored)   style="error" ;;
  *)                     style="warning" ;;   # e.g. skipped by the branches filter
esac
printf '**Downstream release** version `%s` from upstream build #%s: deploy-staging **%s** (simulated)\n' \
  "${version}" "${UPSTREAM_BUILD_NUMBER:-?}" "${outcome}" | bk annotate --style "${style}" --context downstream
# A failure here propagates to the upstream trigger step (async: false).
[[ "${style}" != "error" ]]
