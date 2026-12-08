#!/usr/bin/env bash
# Measured Bazel cold / warm / incremental / disk-cache-reuse builds.
source "$(dirname "$0")/lib.sh"
section_open ":bazel: Bazel cache diagnostics"
"${PY}" scripts/bazel_cache_demo.py
