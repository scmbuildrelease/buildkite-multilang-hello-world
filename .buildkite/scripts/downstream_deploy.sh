#!/usr/bin/env bash
# SIMULATED deployment. A real implementation would publish dist/ to the target
# environment using credentials injected at runtime; this one only records intent.
source "$(dirname "$0")/lib.sh"
rm -rf dist
bk artifact download "dist/*" . ${UPSTREAM_BUILD_ID:+--build "${UPSTREAM_BUILD_ID}"}
"${PY}" scripts/verify_release.py --dist dist --report out/downstream/pre-deploy.json
version="$(bk meta-data get deploy-version --default unknown)"
section_open ":rocket: Simulated deploy of ${version} to ${DEPLOY_ENVIRONMENT:-staging}"
echo "SIMULATION: would deploy $(ls dist/*.tar.gz) to ${DEPLOY_ENVIRONMENT:-staging}; no external system contacted"
