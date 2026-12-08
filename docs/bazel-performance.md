# Bazel performance and caching

## Buildkite orchestration vs Bazel execution

| | Buildkite | Bazel |
|---|---|---|
| Unit of work | job (one command on one agent) | action (one compiler/linker/test invocation) |
| Parallelism | across agents | across cores inside a job (`--jobs`), optionally remote executors |
| Caching | none built in (plugins / hosted cache volumes / agent disks) | action cache + output cache, local disk cache, optional remote cache |
| Decides | ordering, retries, approvals, where to run | what is out of date, what to rebuild |

A Buildkite job that runs on a fresh agent with no Bazel cache rebuilds everything, however
small the change. Fast Bazel CI therefore depends on **cache reuse across jobs**:
long-lived agents with a shared `--disk_cache` (`BAZEL_DISK_CACHE`, set by an agent hook), the
`cache` plugin for the repository cache, or a remote cache service.

## Measured locally (`make cache-demo`)

An isolated copy of the workspace, its own `--output_base` and an empty `--disk_cache` under
`$TMPDIR`; your normal Bazel cache is untouched. Numbers from one `make demo` run on an Apple
Silicon Mac (macOS 15, Bazel 8.8.1):

| phase | what changed | wall time | critical path | processes | disk cache hits |
|---|---|---|---|---|---|
| cold | fresh output base, empty disk cache | 16.82s | 4.28s | 63 | 0 |
| warm | nothing | 0.41s | 0.01s | 1 | 0 |
| incremental | comment appended to `cpp/hello.cc` | 0.86s | 0.43s | 2 | 0 |
| cache-reuse | `bazel clean`, then rebuild from disk cache | 0.81s | 0.23s | 63 | 26 |

What this shows:

* **cold** includes Bazel server start-up and analysis; the critical path (4.3 s) is much
  shorter than the elapsed time because independent actions ran in parallel.
* **warm**: 24 action-cache hits, nothing executed.
* **incremental**: only the changed C++ file was recompiled. The comment did not change the
  object file, so Bazel's early cutoff skipped the link (1 action-cache hit).
* **cache-reuse**: after `bazel clean` wiped local outputs, 26 actions were satisfied from the
  disk cache (the local equivalent of a remote cache) instead of re-executing.
* External dependencies come from Bazel's shared repository cache, so "cold" here does not
  include downloads.

Timings vary by machine and run. Re-run `make cache-demo` rather than quoting these numbers
as general results. Each run writes `out/cache-demo/metrics.json` and `cold.profile.gz`
(`bazel analyze-profile out/cache-demo/cold.profile.gz`).

## CI configuration

`.bazelrc` has a `ci` config used by every step script (`--config=ci`): no curses UI, coloured
timestamped output, progress rate limiting, `--test_output=errors`. Matrix `clean` cells add
`--nocache_test_results` to force test re-execution.

## Remote cache / remote execution (🔌 optional)

Still disabled. `.bazelrc` keeps the commented `build:remote` and `build:remote-exec` configs;
[remote-execution.md](remote-execution.md) explains what a real deployment needs. No
improvement from remote caching is claimed: none has been measured.
