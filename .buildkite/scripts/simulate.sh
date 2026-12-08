#!/usr/bin/env bash
# Agent-scheduling SIMULATION over the generated pipeline (no real agents involved).
source "$(dirname "$0")/lib.sh"
mkdir -p out/pipeline out/simulation
"${PY}" scripts/generate_pipeline.py --ignore-env --branch main --trigger-slug buildkite-showcase-release \
  --format json --output out/pipeline/generated.json
section_open ":stopwatch: Scheduling simulation"
"${PY}" -m simulator --pipeline out/pipeline/generated.json --out out/simulation
