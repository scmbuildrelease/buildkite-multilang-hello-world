#!/usr/bin/env bash
# Build the release bundle once; later steps verify and promote these exact bytes.
source "$(dirname "$0")/lib.sh"
version="${RELEASE_CANDIDATE_VERSION:-1.0.${BUILDKITE_BUILD_NUMBER:-0}}"

section ":bazel: bazel build //:release_bundle"
bazel build "${BAZEL_CI_FLAGS[@]}" //:release_bundle
bundle="$(bazel cquery "${BAZEL_CI_FLAGS[@]}" --output=files //:release_bundle 2>/dev/null)"

section_open ":package: Package ${version}"
rm -rf dist
"${PY}" scripts/package_release.py --bundle "${bundle}" --version "${version}"
bk meta-data set "release-candidate-version" "${version}"

section ":arrow_up: Upload release artifacts"
bk artifact upload "dist/*"
