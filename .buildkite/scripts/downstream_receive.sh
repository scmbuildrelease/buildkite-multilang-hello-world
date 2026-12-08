#!/usr/bin/env bash
# Downstream pipeline: pull the release artifacts and meta-data from the upstream
# build that triggered us, then verify them before doing anything with them.
source "$(dirname "$0")/lib.sh"
upstream="${UPSTREAM_BUILD_ID:-}"
if [[ -z "${upstream}" && "$(bk mode)" == "buildkite" ]]; then
  echo "UPSTREAM_BUILD_ID is not set: this pipeline must be triggered by the main pipeline" >&2
  exit 1
fi
build_args=()
[[ -n "${upstream}" ]] && build_args=(--build "${upstream}")

section ":arrow_down: Artifacts from upstream build ${UPSTREAM_PIPELINE_SLUG:-?} #${UPSTREAM_BUILD_NUMBER:-?}"
rm -rf dist
bk artifact download "dist/*" . "${build_args[@]+"${build_args[@]}"}"

section_open ":white_check_mark: Verify before deploy"
"${PY}" scripts/verify_release.py --dist dist --report out/downstream/verification.json
version="$(bk meta-data get release-version --default "" "${build_args[@]+"${build_args[@]}"}")"
echo "upstream approved version: ${version:-<none recorded>}"
bk meta-data set "deploy-version" "${version:-unknown}"
