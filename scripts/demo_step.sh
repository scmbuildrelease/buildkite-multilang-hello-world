#!/usr/bin/env bash
# Run one `make demo` stage: print a banner, time it, record the outcome under a
# pipeline step key (local-mode outcomes feed the final report), propagate failure.
#   scripts/demo_step.sh <step-key> "<title>" <command> [args...]
set -uo pipefail
key="$1" title="$2"; shift 2
printf '\n\033[1m==> %s\033[0m  (%s)\n' "${title}" "${key}"
start=$(date +%s)
"$@"
status=$?
elapsed=$(( $(date +%s) - start ))
if [[ ${status} -eq 0 ]]; then
  python3 scripts/bk.py outcome set "${key}" passed 2>/dev/null
  printf '\033[32m<== %s passed in %ss\033[0m\n' "${key}" "${elapsed}"
else
  python3 scripts/bk.py outcome set "${key}" hard_failed 2>/dev/null
  printf '\033[31m<== %s FAILED (exit %s) after %ss\033[0m\n' "${key}" "${status}" "${elapsed}"
fi
exit ${status}
