# Level 15 — Measured build performance

All numbers on this page were measured with [`deploy/measure-builds.sh`](../deploy/measure-builds.sh)
on one machine. They describe this small lab repo, not Bazel in general. Rerun the
script on your own machine before quoting any of them.

| | |
|---|---|
| Machine | Apple M3, 8 cores, 8 GB RAM, macOS 15.7.3 |
| Bazel | 8.8.1 (Bzlmod) |
| Date | 2026-12-07 |
| Scope | `bazel build //...`: C++, Java, Python, Rust, TypeScript, the Starlark demo, the sharded test, the release bundle |
| Runs | 3 per scenario; median and min–max reported |

```bash
deploy/measure-builds.sh                 # needs Docker for the remote-cache scenario
RUNS=5 SKIP_REMOTE=1 deploy/measure-builds.sh
```

**"Cold"** means after `bazel clean`. Outputs and the local action cache are gone. External
repositories (toolchains, rulesets, Maven jars) are already downloaded, and the Bazel server
is still running. Downloads depend on the network, so they are left out on purpose. A
first-ever checkout (`bazel clean --expunge`, empty repository cache) is slower by however
long the downloads take.

## Results

Bazel-reported elapsed time in seconds. These are the results of the script's second full
run, which is the one that includes both incremental scenarios.

| Scenario | What changes | Median | Min–max | Median critical path | Process summary (last run) |
|---|---|---|---|---|---|
| cold | `bazel clean` | 7.33 | 6.49–7.96 | 4.46 | `225 processes: 178 internal, 41 darwin-sandbox, 6 worker` |
| serial | `bazel clean`, `--jobs=1` | 14.21 | 12.25–14.77 | 2.32 | `225 processes: 178 internal, 41 darwin-sandbox, 6 worker` |
| remote-hit | `bazel clean`, `--config=remote-cache` (pre-populated) | 2.15 | 2.04–2.45 | 0.37 | `225 processes: 47 remote cache hit, 178 internal` |
| incremental-comment | comment appended to `cpp/hello.cc` | 0.48 | 0.47–0.82 | 0.38 | `2 processes: 1 action cache hit, 1 internal, 1 darwin-sandbox` |
| incremental-code | function appended to `cpp/hello.cc` | 0.49 | 0.45–0.51 | 0.40 | `6 processes: 1 internal, 5 darwin-sandbox` |
| touch-only | `touch cpp/hello.cc` (mtime only) | 0.12 | 0.11–0.18 | 0.00 | nothing executed |
| no-op | nothing | 0.09 | 0.08–0.09 | 0.00 | nothing executed |

An earlier full run of the same script, which had a single incremental scenario, gave cold 6.70 s (5.16–6.94), serial
14.24 s (12.38–15.74), remote-hit 2.10 s (2.06–2.23), touch-only 0.14 s and no-op 0.09 s.
Cold builds vary by about ±1 s between runs, so differences smaller than that mean nothing.

## What the numbers say

**Parallel vs serial: about 2× faster, not 8×.** The default `--jobs` (auto) was 1.9–2.1×
faster than `--jobs=1` across the two runs (7.33 vs 14.21 s; 6.70 vs 14.24 s). The limits are:
- The critical path: about 4.5 s of actions that must run one after another.
- Startup costs of the Java and Rust tools.
- Only 41 sandboxed actions to spread over 8 cores.

The critical path is *shorter* in the serial build (2.3 vs 4.5 s): when only one action runs
at a time, each one gets the whole machine.

**The cold-build critical path is mostly toolchain setup, not our code.** From `bazel analyze-profile` on a profiled cold build:

```text
Critical path (4.926 s):
     713 ms   14.48%   action 'JavaToolchainCompileClasses .../platformclasspath_classes [for tool]'
    1.270 s   25.77%   action 'JavaToolchainCompileBootClasspath .../platformclasspath.jar [for tool]'
    2.211 s   44.88%   action 'Building .../rules_jvm_external/librules_jvm_external.jar (3 source files) [for tool]'
     464 ms    9.42%   action 'Stamping the manifest of @@rules_jvm_external++maven+maven// junit_junit'
     178 ms    3.61%   action 'Creating compile jar for @@rules_jvm_external++maven+maven// junit_junit'
    90.5 ms    1.84%   action 'Building java/hello_test.jar (1 source file)'
```

About 85% of the critical path is Bazel building Java *tools* (`[for tool]`): the boot
classpath and the `rules_jvm_external` helper. Our one-line `Hello.java` is under 2%. In a
repo this small, toolchain bootstrapping dominates a clean build. That is also exactly the
kind of work a shared remote cache removes for every developer and CI runner after the first.

**Remote cache hit: about 3.4× faster than cold (2.15 vs 7.33 s).** All 47 non-internal
actions were downloaded from the local `bazel-remote`. The remaining ~2 s goes to:
- Re-analysis: `bazel clean` also throws away the analysis cache.
- Downloading about 92 MiB of outputs over localhost.
- Bazel's 178 internal actions (symlinks, manifests), which never go to the cache.

Over a real network, the download part grows with latency and bandwidth.

**Incremental builds: Bazel tracks content, not timestamps.**
- *touch-only* (0.12 s): the mtime changed, so Bazel re-hashed the file, found the same
  digest and ran nothing. Make-style tools would recompile here.
- *incremental-comment* (0.48 s): `hello.cc` was recompiled, but a comment doesn't change
  the object file. The next step (the `libhello_lib.a` archive) was an **action cache hit**,
  and nothing further downstream ran. This is Bazel's change pruning.
- *incremental-code* (0.49 s): a real code change. `--explain` shows what reran: compile
  `cpp/hello.cc`, archive `libhello_lib.a`, link `cpp/hello`, link `cpp/hello_test`, and the
  `//:release_bundle` genrule. Java, Python, Rust and TypeScript actions were not touched.

**What showed no difference at this scale:** the comment edit and the code edit take the same
wall time (0.48 vs 0.49 s), even though one runs 1 action and the other 5. The extra actions
are tiny and run in parallel. The difference only shows up with expensive downstream steps
(large links, many dependents, tests that have to rerun).

**No-op: 0.09 s.** The Bazel server keeps the dependency graph in memory between commands,
so an unchanged rebuild is close to free. A fresh `bazel` server (e.g. a new CI VM) does not
get this, which is one reason CI builds are slower than local ones without a remote cache.

## Not measured here

- Remote *execution* (no cluster is provisioned; see [`remote-execution.md`](remote-execution.md)).
- Cache sharing between different machines or operating systems.
- Linux numbers. GitHub Actions runners differ in hardware and are shared, so their timings
  vary too much for comparisons like these.
- Test time. The script measures `bazel build`; see README Level 15 for test sharding timings.
