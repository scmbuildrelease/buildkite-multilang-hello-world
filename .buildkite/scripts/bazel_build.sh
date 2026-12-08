#!/usr/bin/env bash
# Build one component's Bazel package. Bazel parallelises the actions inside
# this job; Buildkite parallelises this job against the other components.
source "$(dirname "$0")/lib.sh"
package="${1:?usage: bazel_build.sh <bazel-package>}"
mkdir -p out/bazel

section_open ":bazel: bazel build //${package}/..."
bazel build "${BAZEL_CI_FLAGS[@]}" "//${package}/..." \
  --profile="out/bazel/build-${package}.profile.gz"
