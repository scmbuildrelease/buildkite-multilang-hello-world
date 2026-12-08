#!/usr/bin/env bash
# Collect evidence from earlier jobs (artifacts) and publish the final annotation.
source "$(dirname "$0")/lib.sh"
section ":arrow_down: Download evidence (missing items are reported, not fatal)"
for pattern in "dist/manifest.json" "out/release-verification/*" "out/simulation/metrics.json" \
               "out/cache-demo/metrics.json" "out/test-results/**/*" "out/failure-demo/results.json"; do
  bk artifact download "${pattern}" . || echo "no artifacts for ${pattern}"
done
section_open ":clipboard: Final report"
"${PY}" scripts/generate_report.py
