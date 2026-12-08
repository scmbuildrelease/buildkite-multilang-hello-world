# Local demo

Requirements: macOS or Linux with Bazelisk (`bazel`), Python ≥ 3.9, a C++ compiler, git, make.
Optional: `java` (only to smoke-run the packaged jar), `buildkite-agent` (adds the real
`pipeline upload --dry-run` check). No Buildkite account, credentials, Docker or cloud resources.
The first run creates `.venv` with pinned PyYAML (network access to PyPI).

```bash
make demo
```

`make demo` runs, in pipeline order, **the same step scripts that Buildkite agents run**
(`.buildkite/scripts/*.sh`). Buildkite-only calls (artifact upload/download, meta-data,
annotations) go to `out/local-buildkite/` and are printed as `[local-mode]`. Any failing stage
stops the demo with a non-zero exit code.

| # | Stage | Step key | Real or simulated |
|---|---|---|---|
| 1 | Environment validation | `validate-environment` | real |
| 2 | Bazel build per discovered component | `build-cpp/java/python` | real |
| 3 | `bazel test //...` | - | real |
| 4 | Integration + smoke tests | `integration-tests` | real |
| 5 | Dynamic pipeline generation (dry run) + validation + meta-data | `generate-pipeline` | real (upload skipped) |
| 6 | Validate all pipeline files, snapshots current; tooling tests in 2 shards | `validate-pipelines`, `tooling-tests` | real |
| 7 | Matrix expansion; all 7 cells executed | `test-matrix` | real |
| 8 | Agent scheduling + hook lifecycle | `scheduler-simulation` | **simulation** |
| 9 | Failure scenarios with retry decisions | `retry-demo` | real (agent-unavailable: simulated) |
| 10 | Bazel cold/warm/incremental/disk-cache | `bazel-cache-diagnostics` | real, measured |
| 11 | Release packaging, artifact "upload" | `package-release` | real (local artifact store) |
| 12 | Artifact "download", checksum + content verification, smoke run of packaged programs | `validate-artifacts` | real |
| 12b | Approval emulated via meta-data; simulated release | `release-simulated` | simulated release |
| 13 | Final report | `final-report` | real (annotation written locally) |

Typical duration with a warm Bazel server: ~30-40 s. The first run on a new machine also
downloads Bazel and dependencies.

## Focused targets

```bash
make help          # list targets
make build         # bazel build //...
make test          # Bazel tests (4 targets) + tooling tests (97)
make pipeline      # generate pipeline, refresh snapshots, print structure
make validate      # validate all pipeline files
make matrix        # expand + run matrix cells
make simulate      # scheduling + hook lifecycle simulations
make failures      # failure scenarios
make cache-demo    # Bazel cache measurements
make release       # package → verify → emulated approval → simulated release
make report        # final report from existing evidence
make clean         # remove out/, dist/, .cache/ and bazel outputs (keeps .venv)
```

## Outputs

| Path | Content |
|---|---|
| `out/report/final-report.md` | final annotation body (also `.json`) |
| `out/local-buildkite/` | local emulation: `meta-data.json`, `artifacts/`, `annotations/`, `outcomes.json` |
| `out/pipeline/` | generated pipeline (YAML/JSON), structure, components, validation report |
| `out/test-results/` | per-matrix-cell JUnit XML and logs, tooling test shard summaries |
| `out/simulation/` | `metrics.json`, `report.md` |
| `out/failure-demo/` | `results.json`, `summary.md`, full log |
| `out/cache-demo/` | `metrics.json`, `summary.md`, `cold.profile.gz`, log |
| `out/release-verification/` | verification reports |
| `dist/` | release archive, `manifest.json`, `SHA256SUMS`, `release-report.md` |

Inspect the release:

```bash
(cd dist && shasum -a 256 -c SHA256SUMS)
tar -tzvf dist/buildkite-showcase-1.0.0.tar.gz
```
