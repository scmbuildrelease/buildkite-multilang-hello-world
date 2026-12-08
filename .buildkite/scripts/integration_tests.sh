#!/usr/bin/env bash
# Fan-in step: needs every component built. Runs the Bazel integration suite.
source "$(dirname "$0")/lib.sh"
section_open ":link: bazel test --test_tag_filters=integration //tests/..."
status=0
bazel test "${BAZEL_CI_FLAGS[@]}" --test_tag_filters=integration //tests/... || status=$?
collect_testlogs tests out/test-results/integration
exit "${status}"
