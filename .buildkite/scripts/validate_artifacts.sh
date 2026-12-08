#!/usr/bin/env bash
# Runs on a different queue than packaging: the only way the files can arrive
# here is through Buildkite artifact storage, which is exactly what we verify.
source "$(dirname "$0")/lib.sh"
rm -rf dist
section ":arrow_down: Download release artifacts"
bk artifact download "dist/*" .
ls -l dist

section_open ":white_check_mark: Verify checksums, manifest and contents"
"${PY}" scripts/verify_release.py --dist dist --smoke
bk artifact upload "out/release-verification/*"
