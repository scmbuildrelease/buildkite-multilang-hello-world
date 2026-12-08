#!/usr/bin/env bash
# SIMULATED release: verifies the approved artifacts again (at the point of use)
# and writes a release report. It contacts no external system.
source "$(dirname "$0")/lib.sh"
rm -rf dist
section ":arrow_down: Download approved artifacts"
bk artifact download "dist/*" .
"${PY}" scripts/verify_release.py --dist dist --report out/release-verification/pre-release.json

section_open ":rocket: Simulated release"
"${PY}" scripts/simulate_release.py
bk artifact upload "dist/release-report.md"
