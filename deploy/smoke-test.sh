#!/usr/bin/env bash
# Runs every example binary and checks that it prints the expected greeting.
# Used by GitHub Actions and Buildkite; also handy locally after `bazel build //...`.
set -euo pipefail
cd "$(dirname "$0")/.."

failures=0
check() {
  local target="$1" expected="$2" out
  # `bazel run` sends Bazel's own messages to stderr; stdout is the program's output.
  if ! out="$(bazel run "${target}" 2>/dev/null)"; then
    echo "FAIL ${target}: bazel run failed"; failures=$((failures + 1)); return
  fi
  if [[ "${out}" == *"${expected}"* ]]; then
    echo "ok   ${target}: ${out}"
  else
    echo "FAIL ${target}: expected '${expected}', got '${out}'"; failures=$((failures + 1))
  fi
}

check //cpp:hello        "Hello from C++ + Bazel!"
check //java:hello       "Hello from Java + Bazel!"
check //python:hello     "Hello from Python + Bazel!"
check //rust:hello       "Hello from Rust + Bazel!"
check //typescript:hello "Hello from TypeScript + Bazel!"
check //starlark:demo    "Hello from a custom Starlark rule + Bazel!"

if (( failures > 0 )); then
  echo "${failures} smoke test(s) failed"; exit 1
fi
echo "All smoke tests passed"
