# Troubleshooting

## Local

| Symptom | Cause / fix |
|---|---|
| `PyYAML is required` | run `make venv` (or use `make` targets, which create `.venv`) |
| `MISSING REQUIRED TOOLS` from `check_environment.py` | install the listed tool; `brew install bazelisk` for Bazel |
| `... is out of date; run make pipeline` | the generator changed but `.buildkite/generated/*.yml` was not refreshed: `make pipeline` and commit |
| `buildkite-agent dry-run: SKIPPED` | expected without the agent binary; install it (e.g. `brew install buildkite/buildkite/buildkite-agent`) for the extra check |
| `no local artifacts match 'dist/*'` | run `make release` (or the `package-release` stage) first; local artifacts live in `out/local-buildkite/artifacts/` |
| `java ... skipped (runtime not installed)` in verification | harmless: the jar is still checksum-verified; install a JDK to smoke-run it |
| Failure demo reports `UNEXPECTED` | a deliberately broken target started passing or failed differently; read `out/failure-demo/failure-demo.log` |
| Cache demo slow on first run | its isolated output base has to extract external repositories once |
| Tooling tests show many skips | you ran them with a Python lacking PyYAML; use `make test-tooling` |

## On Buildkite

| Symptom | Cause / fix |
|---|---|
| Jobs stuck *waiting for agent* | no connected agent matches `agents:` (queue/tags). Check queue names (`BK_QUEUE_*`) and agent tags |
| Bootstrap fails at `pipeline upload` | read the validator output in the same job; run `make validate` locally |
| `$VAR` empty in a command | interpolated at upload time; use `$$VAR` or move logic into a script |
| Release steps missing | not on the default branch; set `FORCE_RELEASE=true` on a manual build |
| Trigger step fails immediately | `RELEASE_PIPELINE_SLUG` does not name a pipeline this build may trigger |
| Downstream cannot download artifacts | it must pass `--build "$UPSTREAM_BUILD_ID"`; make sure the trigger sets that env |
| Retries hide a flaky test | they cannot: only exit 75 / -1 / 34 / `agent_stop` are retried; a failing test exits 3 |
| Hooks did not run | agent started with `no-local-hooks`, or hook file not executable |
| Release waits although agents are idle | another build holds the `buildkite-showcase/release` concurrency group |
