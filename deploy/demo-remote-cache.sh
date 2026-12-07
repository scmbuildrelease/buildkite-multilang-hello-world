#!/usr/bin/env bash
# Demonstrates a working (local) Bazel remote cache.
#
#   1. Start bazel-remote from an EMPTY cache (docker compose down -v, then up).
#   2. bazel clean; cold build with --config=remote-cache  -> actions run locally,
#      results are uploaded to the cache.
#   3. bazel clean; build again with --config=remote-cache  -> local outputs and the
#      local action cache are gone, so every hit has to come from bazel-remote.
#
# Usage: deploy/demo-remote-cache.sh [target pattern, default //...]
# Leaves the cache running; stop it with: docker compose -f deploy/docker-compose.yml down -v
set -euo pipefail

cd "$(dirname "$0")/.."
TARGETS="${1:-//...}"
COMPOSE=(docker compose -f deploy/docker-compose.yml)
STATUS_URL="http://localhost:8080/status"
LOG_DIR="$(mktemp -d)"

step() { printf '\n==== %s ====\n' "$*"; }

cache_status() {
  curl -fsS "${STATUS_URL}" | python3 -c '
import json, sys
s = json.load(sys.stdin)
print("  bazel-remote /status: files={} size={:.1f} MiB".format(
    s.get("NumFiles"), s.get("CurrSize", 0) / 2**20))'
}

# Runs one build, keeps its log, prints elapsed time and Bazel's process summary.
build() {
  local name="$1"; shift
  local start end
  start=$(python3 -c 'import time; print(time.time())')
  bazel build "${TARGETS}" --color=no --curses=no "$@" >"${LOG_DIR}/${name}.log" 2>&1 \
    || { cat "${LOG_DIR}/${name}.log"; exit 1; }
  end=$(python3 -c 'import time; print(time.time())')
  python3 -c "print('  wall clock: {:.1f}s'.format(${end} - ${start}))"
  grep -E "Elapsed time|processes:" "${LOG_DIR}/${name}.log" | sed 's/^/  /'
}

step "Start bazel-remote with an empty cache"
"${COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
"${COMPOSE[@]}" up -d
for _ in $(seq 1 30); do curl -fsS "${STATUS_URL}" >/dev/null 2>&1 && break; sleep 1; done
cache_status

# Fetch external repositories first so neither timed build includes downloads.
# (bazel clean keeps them; repository downloads are not remote-cache actions.)
step "Warm-up: fetch external dependencies (not timed)"
bazel fetch "${TARGETS}" >/dev/null 2>&1

step "Build 1: bazel clean + cold build, populating the remote cache"
bazel clean
build cold --config=remote-cache
cache_status

step "Build 2: bazel clean + rebuild from the remote cache"
bazel clean
build warm --config=remote-cache
cache_status

step "Result"
grep -E "processes:" "${LOG_DIR}/warm.log" | grep -oE "[0-9]+ remote cache hit" \
  | sed 's/^/  Build 2 served /;s/$/s from bazel-remote/' \
  || echo "  No remote cache hits in build 2 (check the log: ${LOG_DIR}/warm.log)"
echo "  Full logs: ${LOG_DIR}"
echo "  Stop the cache with: ${COMPOSE[*]} down -v"
