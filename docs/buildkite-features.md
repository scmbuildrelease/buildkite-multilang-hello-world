# Buildkite feature coverage

**Status legend**

| Status | Meaning |
|---|---|
| ✅ **Local-tested** | Implemented; the code path runs in `make demo` / `make test` on a laptop |
| 🔧 **Configured** | Valid Buildkite configuration, statically validated; executes only on a real Buildkite pipeline with agents |
| 🧪 **Simulated** | Behaviour reproduced by a clearly labelled local simulation (`simulator/`, hook lifecycle) |
| 🔌 **External** | Optional; needs an external service or credentials |

> Nothing in this repository has yet been executed on a real Buildkite organisation.
> "Configured" means "valid and wired up", not "observed running".
> `buildkite-agent pipeline upload --dry-run` runs automatically during validation when
> the agent binary is installed; otherwise it is reported as SKIPPED.

| Area | Feature | Status | Where | How to see it |
|---|---|---|---|---|
| **A. Fundamentals** | YAML pipeline, command steps, keys, labels, emoji | 🔧 ✅ | `.buildkite/pipeline.yml`, generated pipeline | `make pipeline` |
| | `wait` (plain and `continue_on_failure`) | 🔧 | bootstrap; before `final-report` | snapshot |
| | Explicit `depends_on`, group keys as dependencies | 🔧 ✅ | generator (`build` group → tests, `package`) | `tests/test_pipeline_generator.py` |
| | Group steps | 🔧 | build / tests / quality / package | snapshot |
| | Build- and step-level `env` | 🔧 | top-level `env`, per-step `env` | snapshot |
| | Branch conditions (`if`, `branches`) | 🔧 ✅ | release steps (`if`), downstream deploy (`branches`), generator-level branch logic | feature-branch snapshot |
| | `timeout_in_minutes` on every command | 🔧 ✅ | enforced by validator | `make validate` |
| | Build meta-data | 🔧 ✅ | `scripts/bk.py` (local mode emulated) | `make release` |
| **B. Parallelism** | Parallel steps across agents | 🔧 🧪 | build fan-out, quality group without deps | simulation timeline |
| | Parallel test execution (`parallelism: 2`, sharding) | 🔧 ✅ | `tooling-tests`, `scripts/run_tooling_tests.py` | demo stage 6b |
| | Bazel internal action parallelism | ✅ | Bazel | `make cache-demo` (critical path vs elapsed) |
| **C. Dynamic pipelines** | Discovery-driven generation, stable keys, conditional release, fan-out/fan-in, `pipeline upload` | 🔧 ✅ | `scripts/generate_pipeline.py`, `.buildkite/scripts/bootstrap.sh` | `make pipeline` |
| | Local dry-run + automatic validation | ✅ | `--dry-run`, `--explain`, `--check` | `make pipeline validate` |
| **D. Matrix** | `matrix.setup` + `adjustments` (7 jobs) | 🔧 ✅ | `test-matrix` | `make matrix` |
| **E. Agents** | Queues, tags, scheduling, availability, retries, agent loss | 🧪 | `simulator/` | `make simulate` |
| **F. Concurrency** | `concurrency_group` + `concurrency` + `concurrency_method: ordered`, `priority` | 🔧 🧪 | release step, cache diagnostics | simulation "Release concurrency group" |
| **G. Failure handling** | Scoped `retry.automatic`, `retry.manual`, scoped `soft_fail`, `cancel_on_build_failing` | 🔧 ✅ | `scripts/retry_policy.py`, `failure-scenarios.yml` | `make failures` |
| **H. Approval** | `input` step with fields (text/select, regex `format`), `block` step | 🔧 | generated main pipeline | Buildkite only; emulated in `make release` |
| **I. Artifacts** | `artifact_paths`, `buildkite-agent artifact upload/download`, cross-queue download, checksum verification | 🔧 ✅ | `.buildkite/scripts/package_release.sh`, `validate_artifacts.sh` | `make release` (local store) |
| **J. Annotations** | `buildkite-agent annotate` with styles and contexts | 🔧 ✅ | `scripts/generate_report.py`, `simulate_release.py` | `out/local-buildkite/annotations/` |
| **K. Meta-data** | `meta-data set/get`, cross-build `--build` | 🔧 ✅ | release + downstream scripts | `out/local-buildkite/meta-data.json` |
| **L. Plugins** | cache, test-collector, artifacts, docker (pinned) | 🔧 🔌 | `plugins.example.yml`, generator `--with-plugins` | `make validate` |
| **M. Env & secrets** | Placeholder-only secrets, step `secrets:`, redaction, secret linting | 🔧 ✅ | validator, hooks, `examples/agent-hooks/environment` | `make validate` |
| **N. Hooks** | Repository hooks (post-checkout, pre-command, post-command, pre-exit), agent hook example | 🔧 🧪 | `.buildkite/hooks/` | `scripts/simulate_job_lifecycle.sh` |
| **O. Triggers** | `trigger` step, `async: false`, passing env + meta-data, downstream reads upstream artifacts | 🔧 | generator, `.buildkite/pipelines/release.yml` | snapshot; needs 2 pipelines |
| **P. Bazel performance** | Cold / warm / incremental / disk-cache reuse, profiles | ✅ | `scripts/bazel_cache_demo.py` | `make cache-demo` |
| | Remote cache / remote execution | 🔌 | `.bazelrc` (commented), `docs/remote-execution.md` | requires a real service |
| Notifications | Native `notify` (Slack) | 🔧 🔌 | `plugins.example.yml`, generator (`BK_NOTIFY_SLACK_CHANNEL`) | needs Slack integration |
