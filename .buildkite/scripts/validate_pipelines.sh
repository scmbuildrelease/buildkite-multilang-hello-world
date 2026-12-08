#!/usr/bin/env bash
# Static validation of every pipeline file plus freshly generated variants.
source "$(dirname "$0")/lib.sh"
ensure_venv
mkdir -p out/pipeline

section ":pipeline: Generate pipeline variants"
"${PY}" scripts/generate_pipeline.py --ignore-env --branch main --trigger-slug buildkite-showcase-release \
  --output out/pipeline/variant-main.yml
"${PY}" scripts/generate_pipeline.py --ignore-env --branch feature/example --output out/pipeline/variant-feature.yml
"${PY}" scripts/generate_pipeline.py --ignore-env --branch main --with-plugins --output out/pipeline/variant-plugins.yml

section ":mag: Committed snapshots are up to date"
"${PY}" scripts/generate_pipeline.py --ignore-env --branch main --trigger-slug buildkite-showcase-release \
  --check .buildkite/generated/pipeline.main.yml
"${PY}" scripts/generate_pipeline.py --ignore-env --branch feature/example \
  --check .buildkite/generated/pipeline.feature-branch.yml

section_open ":white_check_mark: Validate pipeline definitions"
"${VENV_PY}" scripts/validate_pipeline.py --agent-dry-run \
  --json-report out/pipeline/validation.json \
  .buildkite/pipeline.yml \
  .buildkite/pipelines/*.yml \
  .buildkite/generated/*.yml \
  out/pipeline/variant-*.yml
