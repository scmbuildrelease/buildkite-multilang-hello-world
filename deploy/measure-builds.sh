#!/usr/bin/env bash
# Measures Bazel build performance for this repo on the current machine.
#
# Scenarios (each repeated RUNS times; the median and range are reported):
#   cold          bazel clean, then build //... (default parallelism)
#   touch-only    touch cpp/hello.cc (mtime changes, content does not), rebuild
#   incremental-comment  append a comment to cpp/hello.cc, rebuild
#   incremental-code     append a new function to cpp/hello.cc, rebuild
#   no-op         rebuild with nothing changed
#   serial        bazel clean, then build //... --jobs=1
#   remote-hit    bazel clean, then build //... --config=remote-cache (pre-populated)
# Plus one profiled cold build summarised with `bazel analyze-profile`.
#
# "Cold" means after `bazel clean`: outputs and the local action cache are gone,
# but external repositories (toolchains, rulesets) are already downloaded and the
# Bazel server keeps running. Downloads are network noise, so they are excluded.
#
# Usage: deploy/measure-builds.sh            (RUNS=3 by default)
#        RUNS=5 SKIP_REMOTE=1 deploy/measure-builds.sh
# Requires Docker for the remote-hit scenario (otherwise set SKIP_REMOTE=1).
set -euo pipefail

cd "$(dirname "$0")/.."
RUNS="${RUNS:-3}"
SKIP_REMOTE="${SKIP_REMOTE:-0}"
TARGETS="//..."
EDIT_FILE="cpp/hello.cc"
OUT_DIR="$(mktemp -d)"
RESULTS="${OUT_DIR}/results.tsv"
COMPOSE=(docker compose -f deploy/docker-compose.yml)
BAZEL_FLAGS=(--color=no --curses=no)

# Always restore the edited source file, even on failure or Ctrl-C.
cp "${EDIT_FILE}" "${OUT_DIR}/edit_file.orig"
restore() { cp "${OUT_DIR}/edit_file.orig" "${EDIT_FILE}"; }
trap restore EXIT

log() { printf '%s\n' "$*" >&2; }

# build <scenario> <run> [extra bazel flags...]
# Records: scenario, run, elapsed seconds, critical path seconds, process summary.
build() {
  local scenario="$1" run="$2"; shift 2
  local logf="${OUT_DIR}/${scenario}.${run}.log"
  bazel build "${TARGETS}" "${BAZEL_FLAGS[@]}" "$@" >"${logf}" 2>&1 \
    || { cat "${logf}" >&2; exit 1; }
  local elapsed crit procs
  elapsed=$(grep -oE 'Elapsed time: [0-9.]+s' "${logf}" | grep -oE '[0-9.]+' | tail -1)
  crit=$(grep -oE 'Critical Path: [0-9.]+s' "${logf}" | grep -oE '[0-9.]+' | tail -1 || true)
  # Bazel prints no "processes:" line when nothing had to run.
  procs=$(grep -E 'processes:' "${logf}" | tail -1 | sed -E 's/.*INFO: //' || true)
  procs="${procs:-0 processes (nothing executed)}"
  crit="${crit:-0}"
  printf '%s\t%s\t%s\t%s\t%s\n' "${scenario}" "${run}" "${elapsed}" "${crit}" "${procs}" >>"${RESULTS}"
  log "  ${scenario} run ${run}: ${elapsed}s (critical path ${crit}s) | ${procs}"
}

log "Output directory: ${OUT_DIR}"
log "Warm-up: fetching external dependencies and building once (not measured)"
bazel fetch "${TARGETS}" >/dev/null 2>&1
bazel build "${TARGETS}" "${BAZEL_FLAGS[@]}" >/dev/null 2>&1

if [[ "${SKIP_REMOTE}" != "1" ]]; then
  log "Starting bazel-remote with an empty cache and populating it"
  "${COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
  "${COMPOSE[@]}" up -d >/dev/null 2>&1
  for _ in $(seq 1 30); do curl -fsS http://localhost:8080/status >/dev/null 2>&1 && break; sleep 1; done
  bazel clean >/dev/null 2>&1
  bazel build "${TARGETS}" "${BAZEL_FLAGS[@]}" --config=remote-cache >/dev/null 2>&1
fi

for run in $(seq 1 "${RUNS}"); do
  log "Run ${run}/${RUNS}"

  bazel clean >/dev/null 2>&1
  build cold "${run}"

  touch "${EDIT_FILE}"
  build touch-only "${run}"

  # Comment-only edit: the compiled object file is byte-identical, so Bazel's
  # change pruning skips everything downstream of the compile.
  printf '\n// measure-builds.sh run %s\n' "${run}" >>"${EDIT_FILE}"
  build incremental-comment "${run}"
  restore
  bazel build "${TARGETS}" "${BAZEL_FLAGS[@]}" >/dev/null 2>&1   # back to the original state

  # Code edit: a new function changes the object file, so archive, links and the
  # release bundle that depend on it rerun too.
  printf '\nint MeasureBuildsRun%s() { return %s; }\n' "${run}" "${run}" >>"${EDIT_FILE}"
  build incremental-code "${run}"
  restore
  bazel build "${TARGETS}" "${BAZEL_FLAGS[@]}" >/dev/null 2>&1

  build no-op "${run}"

  bazel clean >/dev/null 2>&1
  build serial "${run}" --jobs=1

  if [[ "${SKIP_REMOTE}" != "1" ]]; then
    bazel clean >/dev/null 2>&1
    build remote-hit "${run}" --config=remote-cache
  fi
done

log "Profiled cold build"
bazel clean >/dev/null 2>&1
bazel build "${TARGETS}" "${BAZEL_FLAGS[@]}" --profile="${OUT_DIR}/cold.profile.gz" >/dev/null 2>&1
bazel analyze-profile "${OUT_DIR}/cold.profile.gz" >"${OUT_DIR}/cold.analyze.txt" 2>&1 || true

# Summary
echo
echo "## Environment"
echo "- Date: $(date '+%Y-%m-%d')"
echo "- Bazel: $(bazel --version)"
if [[ "$(uname)" == "Darwin" ]]; then
  echo "- Machine: $(sysctl -n machdep.cpu.brand_string), $(sysctl -n hw.ncpu) cores," \
       "$(( $(sysctl -n hw.memsize) / 1073741824 )) GB RAM, macOS $(sw_vers -productVersion)"
else
  echo "- Machine: $(nproc) cores, $(uname -sr)"
fi
echo "- Runs per scenario: ${RUNS}"
echo
echo "## Results (Bazel-reported elapsed time, seconds)"
python3 - "${RESULTS}" <<'EOF'
import collections, statistics, sys
rows = collections.OrderedDict()
procs = {}
for line in open(sys.argv[1]):
    scenario, run, elapsed, crit, proc = line.rstrip("\n").split("\t")
    rows.setdefault(scenario, []).append((float(elapsed), float(crit)))
    procs[scenario] = proc  # last run's process summary
print("| Scenario | Median | Min–max | Median critical path | Process summary (last run) |")
print("|---|---|---|---|---|")
for s, vals in rows.items():
    e = [v[0] for v in vals]; c = [v[1] for v in vals]
    print(f"| {s} | {statistics.median(e):.2f} | {min(e):.2f}–{max(e):.2f} | "
          f"{statistics.median(c):.2f} | `{procs[s]}` |")
EOF
echo
echo "## bazel analyze-profile (profiled cold build)"
echo '```'
grep -vE '^\s*$' "${OUT_DIR}/cold.analyze.txt" | grep -vE 'WARNING|INFO: (Invocation|Reading)' | head -40
echo '```'
echo
echo "Raw logs and profile: ${OUT_DIR}"
