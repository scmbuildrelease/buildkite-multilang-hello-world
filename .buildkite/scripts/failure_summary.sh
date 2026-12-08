#!/usr/bin/env bash
# Summarise the failure-scenarios pipeline: was each scenario handled as designed?
source "$(dirname "$0")/lib.sh"
"${PY}" - <<'PY'
import subprocess, sys
sys.path.insert(0, "scripts")
import bk
expected = {
    "compile-failure": "soft_failed", "missing-dependency": "soft_failed",
    "unit-test-failure": "soft_failed", "integration-test-failure": "soft_failed",
    "transient-recovers": "passed", "transient-exhausted": "soft_failed",
    "job-timeout": "soft_failed", "artifact-tampered": "soft_failed",
}
rows, ok = [], True
for key, want in expected.items():
    got = bk.step_outcome(key)
    match = got == want
    ok &= match
    rows.append(f"| `{key}` | {want} | {got} | {'✅' if match else '❌'} |")
body = ("### Failure scenarios\n\nEach scenario fails for a real reason; `soft_fail` is scoped to the "
        "*expected* exit status, so any other failure would still turn the build red.\n\n"
        "| step | expected | actual | |\n|---|---|---|---|\n" + "\n".join(rows) + "\n")
bk.annotate(body, style="success" if ok else "error", context="failure-scenarios")
print(body)
sys.exit(0 if ok else 1)
PY
