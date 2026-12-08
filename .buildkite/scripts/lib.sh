#!/usr/bin/env bash
# Shared helpers for step scripts. Source it; do not execute it.
#   --- title   collapsed log group in the Buildkite UI
#   +++ title   expanded log group (use for the part people need to read)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "${REPO_ROOT}"
PY="${PYTHON:-python3}"
export PYTHONDONTWRITEBYTECODE=1

section()      { echo "--- $*"; }
section_open() { echo "+++ $*"; }
bk()           { "${PY}" scripts/bk.py "$@"; }

# Bazel flags shared by every CI invocation (see the `ci` config in .bazelrc).
BAZEL_CI_FLAGS=(--config=ci)
if [[ -n "${BAZEL_DISK_CACHE:-}" ]]; then
  # Persistent agents can share action outputs between jobs (set by an agent hook).
  BAZEL_CI_FLAGS+=("--disk_cache=${BAZEL_DISK_CACHE}")
fi

if [[ -n "${SHOWCASE_REPO_CACHE_DIR:-}" ]]; then
  # Repository cache restored/saved by the cache plugin (generator --with-plugins).
  BAZEL_CI_FLAGS+=("--repository_cache=${REPO_ROOT}/${SHOWCASE_REPO_CACHE_DIR}")
fi

# PyYAML is only needed for validation; keep it in a project-local virtualenv.
ensure_venv() {
  if [[ ! -x .venv/bin/python ]] || ! .venv/bin/python -c 'import yaml' 2>/dev/null; then
    section ":python: Preparing .venv (requirements-dev.txt)"
    "${PY}" -m venv .venv
    .venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements-dev.txt
  fi
  VENV_PY="${REPO_ROOT}/.venv/bin/python"
}

# Copy Bazel's per-target test logs/XML for a package so they can be uploaded
# as artifacts (bazel-testlogs is a symlink into the output base).
collect_testlogs() {
  local package="$1" dest="$2"
  mkdir -p "${dest}"
  if [[ -d "bazel-testlogs/${package}" ]]; then
    (cd bazel-testlogs && find "${package}" \( -name test.xml -o -name test.log \) -print0 |
      xargs -0 -I{} sh -c 'mkdir -p "$1/$(dirname "$2")" && cp -L "$2" "$1/$2"' _ "${REPO_ROOT}/${dest}" {})
  fi
}
