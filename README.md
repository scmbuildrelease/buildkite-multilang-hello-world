# Bazel Multi-Language Hello World — CI/CD Portfolio

A hands-on CI/CD engineering project demonstrating how to build, test, and package a multi-language codebase with **Bazel**, **GitHub Actions**, and **Buildkite**.

The repository contains C++, Java, and Python examples in one Bazel workspace. It explores build graphs, automated testing, incremental builds, caching, CI pipelines, release artifacts, container packaging, and remote execution architecture.

**Project goals**
- Build and test multiple languages with a unified build system.
- Automate validation on code changes with CI pipelines.
- Produce a reproducible release bundle.
- Explore CI/CD portability across GitHub Actions and Buildkite.
- Document the difference between local caching and production remote build infrastructure.

## Project status

| Capability | Status |
|---|---|
| Bazel multi-language build | Implemented |
| Automated tests | Implemented |
| GitHub Actions CI | Configured |
| Release bundle target | Implemented |
| Buildkite pipeline | Requires a non-empty pipeline configuration and Buildkite setup |
| Remote cache | Runs locally: `bazel-remote` in Docker, opt-in via `--config=remote-cache` |
| Remote execution | Architecture documented only; no execution cluster is provisioned |

> **Note:** A committed pipeline configuration is not proof that the pipeline has run successfully. Buildkite status should be reported only after a real build has completed.

## Technology stack

- **Build system:** Bazel / Bazelisk
- **Languages:** C++, Java, Python
- **CI/CD:** GitHub Actions, Buildkite
- **Packaging:** Bazel release bundle, optional Docker workflow
- **Configuration:** Starlark, YAML, Bazel module configuration
- **Build engineering topics:** dependency graphs, automated tests, incremental builds, caching, artifact validation

## Repository structure

```text
.
├── .buildkite/
│   └── pipeline.yml          # Buildkite pipeline definition
├── .github/
│   └── workflows/
│       └── bazel.yml         # GitHub Actions CI
├── cpp/                      # C++ example and tests
├── java/                     # Java example
├── python/                   # Python example
├── deploy/                    # Container/deployment scripts
├── docs/
│   └── remote-execution.md   # Remote execution architecture
├── .bazelversion              # Bazel version selected by Bazelisk
├── .bazelrc                   # Bazel build configuration
├── MODULE.bazel               # Bazel module dependencies
└── BUILD.bazel                # Root build and release bundle targets
```

## Quick start

### Prerequisites

Install the following tools:

- Git
- Bazelisk
- A supported C++ compiler and build tools
- JDK 17 for the Java target
- Python 3

On macOS, you can install Bazelisk with Homebrew:

```bash
brew install bazelisk
bazel --version
java -version
python3 --version
```

Install any missing compiler or JDK dependencies for your operating system.

### Build, test, and run

Run these commands from the repository root:

```bash
# Build all targets
bazel build //...

# Run all tests
bazel test //... --test_output=errors

# Run the language examples
bazel run //cpp:hello
bazel run //java:hello
bazel run //python:hello

# Build the release bundle
bazel build //:release_bundle
```

The examples print greetings from C++, Java, and Python. Bazelisk reads `.bazelversion` and downloads the corresponding Bazel version when necessary.

## CI/CD pipelines

### GitHub Actions

The workflow is defined in `.github/workflows/bazel.yml`.

It is configured to run on:
- Pushes to branches
- Pull requests
- Manual workflow dispatch

The workflow uses Ubuntu and macOS runners to build all targets, run tests, and smoke-test the three language examples. If a job fails, available Bazel test logs are uploaded as workflow artifacts.

To inspect results, open the repository's **Actions** tab on GitHub.

### Buildkite

The Buildkite pipeline definition belongs in `.buildkite/pipeline.yml` in this repository. The file is version-controlled in GitHub, but **Buildkite executes it** after a Buildkite pipeline has been connected and configured to upload that file.

The intended pipeline validates the same project through the following steps:

1. Prepare the build environment and install required dependencies.
2. Install or invoke Bazelisk.
3. Build all Bazel targets.
4. Run automated tests.
5. Smoke-test the C++, Java, and Python examples.
6. Build and inspect `bazel-bin/release_bundle.tar.gz`.
7. Upload test logs and the release bundle as Buildkite artifacts, where available.

To enable Buildkite CI:

1. Ensure `.buildkite/pipeline.yml` contains the actual pipeline configuration and is committed to the `main` branch.
2. Connect `scmbuildrelease/buildkite-multilang-hello-world` to Buildkite.
3. Configure the pipeline to upload steps from `.buildkite/pipeline.yml`.
4. Confirm that the configured agent queue and execution environment match the pipeline.
5. Trigger a build and review the logs and artifacts.

GitHub Actions and Buildkite are independent CI systems. A successful GitHub Actions run does not establish that Buildkite is configured or passing.

## Learning path: Levels 1–10

### Level 1 — Hello World

Learn the basic Bazel workspace and target structure.

Key concepts: `MODULE.bazel`, `BUILD.bazel`, labels, rules, and `bazel run`.

### Level 2 — Dependency graph

Explore targets and dependencies:

```bash
bazel query //...
bazel query 'deps(//cpp:hello)'
bazel cquery //...
bazel aquery //cpp:hello
```

These commands expose different views of the build graph, configured targets, and actions.

### Level 3 — Automated testing

```bash
bazel test //...
bazel test //cpp:hello_test --test_output=all
```

Use test results and failure output to investigate regressions.

### Level 4 — Parallel builds

Bazel schedules independent build actions concurrently.

```bash
bazel clean
bazel build //... --jobs=1 --profile=/tmp/serial.profile

bazel clean
bazel build //... --jobs=auto --profile=/tmp/parallel.profile

bazel analyze-profile /tmp/parallel.profile
```

Build times depend on hardware, dependencies, and cache state. A small project may not show a meaningful parallel-build speedup.

### Level 5 — Incremental builds and local caching

```bash
bazel build //...
bazel build //...
```

Repeat the build, then modify a source file and build again. Observe which actions Bazel can reuse and which need to run again.

Local caching is available without a separate remote caching service.

### Level 6 — Remote caching

A remote cache stores action results (keyed by action digest) so that *another* build can download them instead of rerunning them. This repository runs a real one locally: [`bazel-remote`](https://github.com/buchgr/bazel-remote) in Docker, defined in `deploy/docker-compose.yml`.

```bash
# One-shot demo: empty cache -> clean cold build (uploads) -> clean rebuild (downloads)
deploy/demo-remote-cache.sh

# Or by hand
docker compose -f deploy/docker-compose.yml up -d
bazel build //... --config=remote-cache
docker compose -f deploy/docker-compose.yml down -v   # stop and delete cached data
```

The `remote-cache` config in `.bazelrc` is **opt-in**: a plain `bazel build //...` never contacts the cache. With the config set, the cache has to be running; otherwise Bazel fails with `Failed to query remote execution capabilities`.

Result of the demo on this machine (Apple Silicon Mac, Bazel 8.8.1, 2026-12-07, `//...`):

| Build | Elapsed (run 1 / run 2) | Bazel process summary |
|---|---|---|
| 1: `bazel clean`, empty cache | 9.9 s / 10.7 s | `221 processes: 174 internal, 41 darwin-sandbox, 6 worker` |
| 2: `bazel clean`, cache populated | 2.5 s / 2.9 s | `221 processes: 47 remote cache hit, 174 internal` |

All 47 actions that ran locally in build 1 were downloaded in build 2. "Internal" processes are bookkeeping Bazel does itself (symlinks, manifests) and are never cached remotely. External dependencies were fetched beforehand and are not counted in either build. Exact numbers vary between runs; see Level 15 for repeated measurements.

What this does **not** show: sharing between machines. Cache hits require identical action keys, so a Linux CI runner and a macOS laptop (different toolchains) mostly will not share C++/Rust results. A shared production cache also needs TLS, authentication, access control, sizing/eviction policy, and monitoring; see [`docs/remote-execution.md`](docs/remote-execution.md). The `build:remote` lines in `.bazelrc` remain commented placeholders for such a service. Do not commit credentials or tokens.

### Level 7 — CI automation

Use `.github/workflows/bazel.yml` to validate changes automatically with GitHub Actions. Use `.buildkite/pipeline.yml` for the separately configured Buildkite pipeline.

Compare the two systems' pipeline configuration, logs, job environments, failure handling, and artifact collection.

### Level 8 — Release artifact

```bash
bazel build //:release_bundle
```

The target is intended to produce:

```text
bazel-bin/release_bundle.tar.gz
```

Inspect the archive:

```bash
test -s bazel-bin/release_bundle.tar.gz
tar -tzf bazel-bin/release_bundle.tar.gz
```

The bundle includes outputs for the example applications, including the Java deploy JAR. Verify its contents after building rather than assuming the artifact exists.

### Level 9 — Docker and container packaging

Docker Desktop is optional for local container workflows.

```bash
bazel build //cpp:hello
./deploy/deploy.sh
docker run --rm bazel-hello:local
```

Container publishing is a separate operation from building the release bundle. If using GitHub Container Registry, verify the publishing workflow, repository permissions, and image tags before relying on a published image.

### Level 10 — Remote execution architecture

Read [`docs/remote-execution.md`](docs/remote-execution.md).

Production remote execution requires a compatible Remote Execution API service, workers, toolchains, platform properties, storage, monitoring, and access controls. This repository documents the concepts; it does not claim that a remote execution cluster is provisioned.

### Level 15 — Test sharding and build performance

#### Test sharding

Sharding splits **one test target** into N processes that Bazel can run in parallel. Bazel already runs *different* test targets in parallel, so sharding is only for a single slow target. `//sharding:sharded_test` has 8 cases of 0.5 s each and `shard_count = 4`:

```bash
bazel test //sharding:sharded_test
cat bazel-testlogs/sharding/sharded_test/shard_*_of_4/test.log | grep '^shard'
# shard 1 of 4: running 2/8 cases: ['test_case_00', 'test_case_04']
# shard 2 of 4: running 2/8 cases: ['test_case_01', 'test_case_05']
# ...
```

**The test has to cooperate.** Bazel only sets environment variables. It is up to the test runner to act on them:

- `TEST_TOTAL_SHARDS` / `TEST_SHARD_INDEX`: run only "your" slice of the cases. `sharding/sharded_test.py` runs case *i* when `i % TEST_TOTAL_SHARDS == TEST_SHARD_INDEX`.
- `TEST_SHARD_STATUS_FILE`: touch it to tell Bazel the runner supports sharding. If a runner ignores these variables, every shard runs the full suite, which costs N times the time for nothing. Python's `unittest` ignores them, so this test filters its own cases. GoogleTest and JUnit through Bazel's test runner do it automatically.

**`--test_sharding_strategy`** decides how many shards are actually used:

| Strategy | Meaning | `//sharding:sharded_test` |
|---|---|---|
| `explicit` (default) | Use `shard_count` from the BUILD file | 4 shards |
| `disabled` | Ignore `shard_count`; run each test as one process | 1 process, 8/8 cases |
| `forced=k` | Use k shards, overriding `shard_count` | k shards |

Measured on an Apple M3 (8 cores, 8 GB RAM, macOS 15.7.3), Bazel 8.8.1, 2026-12-07. Each strategy ran twice with `--nocache_test_results`; Bazel's reported elapsed time:

| Command | Shards | Elapsed (run 1 / run 2) |
|---|---|---|
| `--test_sharding_strategy=disabled` | 1 | 4.38 s / 4.35 s |
| `--test_sharding_strategy=forced=2` | 2 | 2.44 s / 2.41 s |
| default (`explicit`, `shard_count = 4`) | 4 | 1.42 s / 1.35 s |
| `--test_sharding_strategy=forced=8` | 8 | 1.19 s / 1.02 s |
| `--local_test_jobs=1 --test_sharding_strategy=disabled` | 1 | 4.38 s / 4.33 s |
| `--local_test_jobs=1` (4 shards, run one after another) | 4 | 5.19 s / 5.04 s |

**When it helps:** one test target dominates the wall-clock time, its cases are independent, and idle cores exist (locally) or many executors exist (remote execution / CI). Here, 4 shards cut 4.4 s to 1.4 s.

**When it hurts:**
- *Each shard pays the fixed startup cost.* `--test_summary=detailed` with 8 shards shows each taking about 0.8 s for 0.5 s of work: about 0.3 s is Python interpreter and test setup, repeated in every shard. Going from 4 to 8 shards saved about 0.3 s of wall time while adding about 1.2 s of total process time.
- *No free capacity.* With one test slot (`--local_test_jobs=1`) the shards run in sequence, and sharding is **slower** than not sharding (5.0–5.2 s vs 4.3–4.4 s).
- *Uneven or shared work.* Wall time is set by the slowest shard, so a lopsided split wastes the others. Cases that share an expensive fixture rebuild it in every shard.
- *The runner doesn't cooperate.* Every shard runs everything.

Rule of thumb: shard a test only when it is the long pole, and pick `shard_count` from measurements, not from the core count.

#### Measured build performance

[`deploy/measure-builds.sh`](deploy/measure-builds.sh) times cold, incremental, no-op, serial (`--jobs=1`) and remote-cache-hit builds, and profiles a cold build with `bazel analyze-profile`. Full results and analysis: [`docs/performance.md`](docs/performance.md).

Medians of 3 runs on an Apple M3 (8 cores, 8 GB RAM), Bazel 8.8.1, 2026-12-07, `bazel build //...` with dependencies already downloaded:

| Scenario | Median |
|---|---|
| Cold (after `bazel clean`), default parallelism | 7.33 s |
| Cold, `--jobs=1` | 14.21 s |
| Cold, served from the local remote cache | 2.15 s |
| One C++ source edited | 0.49 s |
| `touch` only / no change | 0.12 s / 0.09 s |

Parallelism gives about 2×, not 8×: the critical path is mostly Bazel building Java toolchain helpers, not this repo's code. A comment-only edit and a real code edit cost the same wall time here (0.48 vs 0.49 s), because the extra downstream actions are tiny. At this scale, many optimisations simply don't show up.

## Troubleshooting and diagnostics

```bash
# Inspect Bazel environment and output directories
bazel info

# Run tests with failure details
bazel test //... --test_output=errors

# Explain build decisions
bazel build //... --explain=/tmp/bazel-explain.log

# Capture execution details
bazel build //... --execution_log_json_file=/tmp/bazel-execution.json
```

Common issues:

- **First build is slow:** Bazel may need to download dependencies.
- **Java build fails:** Check that JDK 17 is installed and available to the build.
- **C++ build fails:** Check that the compiler and required build tools are installed.
- **Buildkite does not start:** Confirm the pipeline is connected to the correct repository, the YAML file is committed, and the pipeline is configured to upload it.
- **Buildkite cannot run a job:** Check the configured queue and whether an eligible agent or hosted execution environment is available.
- **Release archive is missing:** Run `bazel build //:release_bundle` and inspect the build output.
- **`--config=remote-cache` fails with `Failed to query remote execution capabilities`:** the local cache is not running. Start it with `docker compose -f deploy/docker-compose.yml up -d`, or build without the config.
- **Remote execution fails:** Confirm the endpoint, credentials, and remote service configuration. Remote execution is not provisioned by this repository.

## Engineering takeaways

This project demonstrates several practical build and release engineering principles:

- One build system can manage targets across multiple languages.
- Build and test commands should be repeatable locally and in CI.
- CI configuration should be version-controlled alongside the source code.
- A green build should be supported by actual test results and artifact validation.
- Local caching, remote caching, and remote execution are different capabilities and should be documented accurately.
- Release artifacts should be verified before being handed to downstream consumers.

## License

See the repository's `LICENSE` file.
