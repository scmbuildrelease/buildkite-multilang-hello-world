#!/usr/bin/env bash
# Bootstrap step: discover components, generate the main pipeline, validate it,
# record build meta-data, then upload it with `buildkite-agent pipeline upload`.
source "$(dirname "$0")/lib.sh"
mkdir -p out/pipeline

section ":mag: Discover components from BUILD.bazel"
"${PY}" scripts/discover_components.py | tee out/pipeline/components.json

section ":pipeline: Generate pipeline"
"${PY}" scripts/generate_pipeline.py --output out/pipeline/generated.yml
"${PY}" scripts/generate_pipeline.py --format json --output out/pipeline/generated.json
"${PY}" scripts/generate_pipeline.py --explain | tee out/pipeline/structure.txt

section ":white_check_mark: Validate generated pipeline before uploading it"
ensure_venv
"${VENV_PY}" scripts/validate_pipeline.py out/pipeline/generated.yml \
  --json-report out/pipeline/generated-validation.json

section ":label: Build meta-data"
components="$("${PY}" -c 'import json;print(",".join(c["name"] for c in json.load(open("out/pipeline/components.json"))))')"
bk meta-data set "pipeline-components" "${components}"
bk meta-data set "build-config" "ci"
bk meta-data set "test-profile" "${TEST_PROFILE:-default}"

section ":arrow_up: Upload generated pipeline"
# out/pipeline/* is uploaded by this step's artifact_paths once the command finishes.
if [[ "$(bk mode)" == "buildkite" ]]; then
  buildkite-agent pipeline upload out/pipeline/generated.yml
else
  echo "[local-mode] would run: buildkite-agent pipeline upload out/pipeline/generated.yml"
fi
