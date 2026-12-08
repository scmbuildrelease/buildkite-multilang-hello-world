# Buildkite CI/CD Feature Showcase

**A working demonstration of Buildkite pipeline engineering on a multi-language Bazel monorepo.**

The application is intentionally trivial: one C++, one Java and one Python "hello" program built
with Bazel. Everything interesting is in how the CI/CD system around it is designed:
dynamic pipelines, fan-out/fan-in, matrix builds, parallel test sharding, agent queues,
concurrency groups, scoped retries, release gates, artifacts, meta-data, annotations,
hooks, plugins and pipeline-to-pipeline triggers.

```bash
make demo      # full local walkthrough; no Buildkite account, agents, Docker or cloud needed
```

> **Honesty note.** Each feature below is labelled with how it is demonstrated. Local runs use
> the real step scripts; Buildkite-only calls (artifacts, meta-data, annotations) fall back to a
> labelled local emulation, and agent scheduling is a labelled **simulation**. Nothing has yet
> been executed on a real Buildkite organisation: Buildkite configuration is statically
> validated, not observed running.

---

## 1. Purpose

Show, in a repository a reviewer can read in 15 minutes and run in one command, how to
design, operate, troubleshoot and optimise Buildkite pipelines:

* keep pipeline logic in version-controlled, **tested code** rather than UI configuration;
* separate **orchestration** (Buildkite: what runs where and when) from **build execution**
  (Bazel: what is out of date and how to build it);
* make failure handling explicit: retry infrastructure, fail fast on code defects;
* promote **one verified artifact** through approval to (simulated) release.

## 2. Architecture

```mermaid
flowchart LR
    Dev[git push] --> BK[Buildkite control plane]
    BK -->|"pipeline upload<br/>.buildkite/pipeline.yml"| Boot[bootstrap job]
    Boot -->|"generate_pipeline.py<br/>discover BUILD.bazel → YAML"| BK
    BK -->|queue=linux-build| AB[build agents]
    BK -->|queue=linux-test| AT[test agents]
    BK -->|queue=release| AR[release agent]
    AB & AT & AR -->|bazel build / test| Bazel[(Bazel<br/>action graph + caches)]
    AB & AT & AR -->|artifacts · meta-data · annotations| BK
    AR -->|trigger| DS[downstream release pipeline]
```

Details: [docs/architecture.md](docs/architecture.md).

## 3. Pipeline execution flow

```mermaid
flowchart LR
    E[validate-environment] --> W((wait)) --> G[generate + upload]
    G --> B1[build-cpp] & B2[build-java] & B3[build-python]
    G --> Q["quality: validate · tooling tests ×2 · simulation · retry-demo · cache diagnostics"]
    B1 & B2 & B3 --> M["test-matrix (7 jobs)"] & I[integration-tests]
    M & I & Q --> P[package-release] --> V[validate-artifacts]
    V --> IN[/input: release-info/] --> BL{{block: approve}} --> R[release<br/>concurrency 1] --> T[[trigger downstream]]
    T --> W2((wait<br/>continue_on_failure)) --> F[final-report]
```

The structure is generated; the committed snapshot
[`.buildkite/generated/pipeline.main.yml`](.buildkite/generated/pipeline.main.yml) is what a
`main` build uploads. On other branches the release section is omitted
([`pipeline.feature-branch.yml`](.buildkite/generated/pipeline.feature-branch.yml)).

```text
$ python3 scripts/generate_pipeline.py --explain
  [group] build: :hammer_and_wrench: Build
      [command] build-cpp / build-java / build-python                         (queue=linux-build)
  [group] tests: :test_tube: Tests
      [command] test-matrix  <- build  (matrix=7 jobs; queue=linux-test)
      [command] integration-tests  <- build  (queue=linux-test)
  [group] quality: :mag: Quality and diagnostics                              (no dependencies)
      [command] validate-pipelines, tooling-tests (parallelism=2), scheduler-simulation,
                retry-demo, bazel-cache-diagnostics (soft_fail; concurrency=1)
  [group] package  <- tests, validate-pipelines, tooling-tests
      [command] package-release, validate-artifacts <- package-release (queue=linux-test)
  [input] release-info <- validate-artifacts
  [block] approve-release <- release-info
  [command] release-simulated <- approve-release  (concurrency=1@buildkite-showcase/release; queue=release)
  [trigger] trigger-downstream <- release-simulated
  [wait] continue_on_failure=True
  [command] final-report
```

## 4. Feature coverage

✅ local-tested · 🔧 configured for Buildkite (statically validated) · 🧪 local simulation · 🔌 needs an external service

| Feature | Status | Implementation |
|---|---|---|
| YAML pipelines, command/wait/group steps, keys, labels, emoji, env, timeouts | 🔧 ✅ | [`.buildkite/pipeline.yml`](.buildkite/pipeline.yml), generator |
| Explicit dependencies, fan-out / fan-in, branch conditions | 🔧 ✅ | [`scripts/generate_pipeline.py`](scripts/generate_pipeline.py) |
| Dynamic pipeline generation + `pipeline upload`, dry-run, validation | 🔧 ✅ | generator, [`bootstrap.sh`](.buildkite/scripts/bootstrap.sh), [`validate_pipeline.py`](scripts/validate_pipeline.py) |
| Matrix builds with adjustments | 🔧 ✅ | `test-matrix` (3 components × unit/smoke + 1 clean) |
| Parallel steps, parallel test sharding (`parallelism`) | 🔧 ✅ 🧪 | build fan-out, `tooling-tests` |
| Agent queues, tags, scheduling, agent loss, expiry | 🧪 | [`simulator/`](simulator/) |
| Concurrency groups, ordered concurrency, priority | 🔧 🧪 | release step; simulation |
| Scoped automatic/manual retries, scoped `soft_fail`, timeouts | 🔧 ✅ | [`retry_policy.py`](scripts/retry_policy.py), [`failure-scenarios.yml`](.buildkite/pipelines/failure-scenarios.yml) |
| Input + block steps (release gate) | 🔧 | generated main pipeline |
| Artifacts: upload, cross-queue download, checksums, manifest | 🔧 ✅ | [`package_release.py`](scripts/package_release.py), [`verify_release.py`](scripts/verify_release.py) |
| Annotations (styles, contexts) | 🔧 ✅ | [`generate_report.py`](scripts/generate_report.py) |
| Build meta-data, cross-build meta-data | 🔧 ✅ | [`bk.py`](scripts/bk.py), release + downstream scripts |
| Plugins (cache, test-collector, artifacts, docker), all pinned | 🔧 🔌 | [`plugins.example.yml`](.buildkite/pipelines/plugins.example.yml), `--with-plugins` |
| Environment & secrets hygiene, secret linting, redaction | 🔧 ✅ | validator, hooks |
| Repository hooks + agent hook example | 🔧 🧪 | [`.buildkite/hooks/`](.buildkite/hooks/), [`examples/agent-hooks/`](examples/agent-hooks/) |
| Downstream trigger (`async: false`, env + meta-data passing) | 🔧 | generator, [`release.yml`](.buildkite/pipelines/release.yml) |
| Bazel cold / warm / incremental / cache reuse | ✅ measured | [`bazel_cache_demo.py`](scripts/bazel_cache_demo.py) |
| Bazel remote cache / remote execution | 🔌 | [docs/remote-execution.md](docs/remote-execution.md) |

Full matrix with file references: [docs/buildkite-features.md](docs/buildkite-features.md).

## 5. Dynamic pipeline generation

The Buildkite UI holds one line: `buildkite-agent pipeline upload`. The bootstrap
pipeline checks the agent, then `generate-pipeline` discovers components from `BUILD.bazel`
(packages with a non-`manual` `*_binary`), generates the pipeline with Python's standard
library only, validates it, records meta-data, and uploads it. Adding another package with a
`cc_binary`, `java_binary` or `py_binary` adds build and matrix jobs with no YAML edits. Release steps are
generated only for the default branch, and the trigger only when `RELEASE_PIPELINE_SLUG` is
set. A committed snapshot is checked in CI so pipeline changes show up in code review.
→ [docs/dynamic-pipelines.md](docs/dynamic-pipelines.md)

## 6. Agent architecture

Three queues: `linux-build`, `linux-test`, `release`. Agents long-poll Buildkite, accept
jobs whose `agents:` query matches their tags, and run hooks → command → artifact upload.
Release credentials would exist only on `release` agents.
→ [docs/agent-architecture.md](docs/agent-architecture.md)

## 7. Parallel execution

| Kind | Here |
|---|---|
| Parallel **pipeline steps** (across agents) | 3 build jobs; quality jobs with no dependencies start at t=0 |
| Parallel **test execution** | `parallelism: 2` + `BUILDKITE_PARALLEL_JOB` sharding of tooling tests |
| **Bazel** action parallelism (inside a job) | cold build: critical path 4.3 s within 16.8 s elapsed |
| **Agent-level** concurrency | fleet size per queue (capacity sweep below) |

## 8. Scheduling and concurrency (🧪 simulation over the real generated pipeline)

| agents per build/test queue | makespan | avg wait | max parallel jobs |
|---|---|---|---|
| 1 | 547.5 s | 68.9 s | 2 |
| 2 | 375.0 s | 29.3 s | 4 |
| 4 | 315.0 s | 7.4 s | 6 |
| 8 | 290.0 s | 0.0 s | 9 |

Three simultaneous builds with the release `concurrency_group` at `concurrency: 1`: releases run
strictly one after another (peak 1, waits 0 / 5 / 15 s). At `concurrency: 3` the peak was 2.
Durations are model inputs; the scheduling outcomes are computed.
→ [docs/agent-architecture.md](docs/agent-architecture.md)

## 9. Failure handling

Retry what a re-run can fix; fail fast on what it cannot. Automatic retries only for exit
`-1` (agent lost), `signal_reason: agent_stop`, `75` (our transient code) and `34` (Bazel
remote error), all bounded. Compile (1) and test (3) failures are never retried.
`make failures` runs 8 scenarios for real: compile error, missing dependency, unit and
integration test failures, a transient failure that recovers on retry, a timeout, and a
tampered artifact. Agent loss is shown in the simulation. All 8 behave as designed.
→ [docs/failure-handling.md](docs/failure-handling.md)

## 10. Manual approval and release gates

`input` step (version with regex validation, target environment, notes → meta-data) →
`block` step (`blocked_state: running`) → release step on the `release` queue with
`concurrency: 1`, automatic retry only on agent loss, and manual retry disabled. The release
is **simulated**: it re-verifies the approved bytes and writes a report. Nothing is published.
→ [docs/release-process.md](docs/release-process.md)

## 11. Artifact management

Build once, promote the same bytes: a deterministic `tar.gz` (byte-identical across runs),
`manifest.json` with per-file SHA-256, and `SHA256SUMS`. These are uploaded by
`package-release` and downloaded on a **different queue** by `validate-artifacts`, which checks
checksums and the manifest, extracts safely, and smoke-runs the programs. The release step
verifies them again before use.

## 12. Annotations and meta-data

`final-report` runs after a `wait: continue_on_failure` and annotates build status, number,
commit, branch, per-step outcomes, per-target test results, release artifact and checksum,
simulation and cache metrics. Its style is `success`, `warning` or `error`. Meta-data carries
`release-version`, `release-id`, `build-config`, `test-profile` and `pipeline-components`. Large
data goes in artifacts, configuration in env vars.

## 13. Plugins

The core pipeline uses none. Pinned, opt-in: `cache#v1.12.0` (Bazel repository cache keyed
on `MODULE.bazel.lock`), `test-collector#v1.12.0` (JUnit to Test Engine), `artifacts#v1.11.0`,
and `docker#v5.15.0`. The validator rejects unpinned plugins. → [docs/plugins.md](docs/plugins.md)

## 14. Agent hooks

Repository hooks: `post-checkout` (sanity), `pre-command` (job-scoped TMPDIR, secret
redaction), `post-command` (exit-status classification, Bazel log capture) and `pre-exit`
(cleanup). An agent `environment` hook example covers scoped secrets and a host disk cache.
`scripts/simulate_job_lifecycle.sh` replays the real hook files in agent order (🧪).
→ [docs/agent-hooks.md](docs/agent-hooks.md), [docs/environment-and-secrets.md](docs/environment-and-secrets.md)

## 15. Downstream pipeline triggers

`trigger-downstream` (`async: false`) passes `UPSTREAM_BUILD_ID` and the commit and branch to
[`.buildkite/pipelines/release.yml`](.buildkite/pipelines/release.yml). That pipeline downloads
the upstream artifacts and meta-data with `--build`, verifies them, and runs a simulated staging
deployment (`branches: main`, its own concurrency group). A downstream failure fails the
upstream trigger step.

## 16. Bazel integration

Measured with `make cache-demo` in an isolated output base and disk cache:

| phase | wall time | processes | disk cache hits |
|---|---|---|---|
| cold | 16.82 s | 63 | 0 |
| warm (no change) | 0.41 s | 1 | 0 |
| incremental (comment in `hello.cc`; link skipped by early cutoff) | 0.86 s | 2 | 0 |
| `bazel clean` + rebuild from disk cache | 0.81 s | 63 | 26 |

These numbers come from one run on an Apple Silicon Mac and vary by machine.
→ [docs/bazel-performance.md](docs/bazel-performance.md) · Bazel fundamentals: [docs/bazel-learning-path.md](docs/bazel-learning-path.md)

## 17. Local demo

```bash
brew install bazelisk          # plus Xcode command line tools / a C++ compiler, python3, git
make demo                      # ~30-40 s warm; any failing stage exits non-zero
make help                      # build, test, pipeline, validate, matrix, simulate, failures, cache-demo, release, report, clean
```

The demo runs the same `.buildkite/scripts/*.sh` the agents run, in pipeline order.
→ [docs/local-demo.md](docs/local-demo.md)

Test suites: `bazel test //...` (4 targets: C++, Java and Python unit tests plus a
cross-language integration test) and `make test-tooling` (97 Python tests for the generator,
validator, simulator, retry policy, packaging and verification, local mode, report and hooks).

## 18. Real Buildkite setup

Create a pipeline whose only step is `buildkite-agent pipeline upload`, and run agents tagged
`queue=linux-build`, `queue=linux-test` and `queue=release` with Bazelisk and Python 3. For the
trigger, optionally add a second pipeline `buildkite-showcase-release` and set
`RELEASE_PIPELINE_SLUG`. → [docs/buildkite-setup.md](docs/buildkite-setup.md),
[docs/troubleshooting.md](docs/troubleshooting.md)

The original GitHub Actions workflow ([docs/github-actions.md](docs/github-actions.md)) is
unchanged and runs independently.

## 19. Limitations

* **Not yet run on Buildkite.** Pipelines are statically validated. `buildkite-agent pipeline upload --dry-run` runs only if the agent binary is installed; otherwise it is reported as skipped.
* **Simulations are models.** Scheduling uses assumed job durations and instant approvals; it does not model network, checkout time, agent spin-up, or Buildkite's internal dispatch details.
* **Local mode emulates Buildkite storage.** Artifacts, meta-data and annotations in `out/local-buildkite/` are local files, not uploads.
* **Release and deployment are simulated**; no registry, server or cloud API is contacted.
* **Plugins, notifications, Test Engine and remote caching** need external services and were validated only statically.
* **Jobs on fresh agents rebuild with Bazel** unless you add a persistent disk cache, the cache plugin, or a remote cache.
* **PyYAML** (pinned, in `.venv`) is needed for validation; the generator itself is stdlib-only.

## License

See [LICENSE](LICENSE).
