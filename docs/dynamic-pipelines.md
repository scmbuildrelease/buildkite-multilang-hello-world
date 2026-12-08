# Dynamic pipeline generation

## How it works on Buildkite

1. The pipeline's settings contain only `buildkite-agent pipeline upload`, which uploads `.buildkite/pipeline.yml`.
2. `validate-environment` checks the agent's tools; a plain `wait` stops everything if it fails.
3. `generate-pipeline` runs `.buildkite/scripts/bootstrap.sh`:
   * `scripts/discover_components.py` reads every `BUILD.bazel` and finds packages with a non-`manual` `cc_binary` / `java_binary` / `py_binary` (here: `cpp`, `java`, `python`);
   * `scripts/generate_pipeline.py` builds the pipeline as Python data and emits YAML (stdlib emitter, no dependencies on the agent);
   * `scripts/validate_pipeline.py` validates it **before** upload;
   * build meta-data `pipeline-components`, `build-config`, `test-profile` is recorded;
   * `buildkite-agent pipeline upload out/pipeline/generated.yml` inserts the steps into the running build.
4. `out/pipeline/*` (YAML, JSON, `structure.txt`, `components.json`) is attached as artifacts so you can see exactly what was uploaded.

## What the generator decides

| Decision | Input | Effect |
|---|---|---|
| Build fan-out | discovered components | one `build-<component>` step each, stable keys |
| Matrix dimension | discovered components | `matrix.setup.component` |
| Fan-in | fixed graph | `test-matrix` and `integration-tests` depend on the `build` group; `package` depends on `tests`, `validate-pipelines`, `tooling-tests` |
| Release gates | `BUILDKITE_BRANCH` vs `BUILDKITE_PIPELINE_DEFAULT_BRANCH`, `FORCE_RELEASE` | `input` + `block` + release (+ trigger) present only on the default branch; each also carries an `if:` as defence in depth |
| Downstream trigger | `RELEASE_PIPELINE_SLUG` | trigger step only when a slug is configured |
| Plugins | `BK_ENABLE_PLUGINS=true` | pinned `cache` + `test-collector` plugins |
| Notifications | `BK_NOTIFY_SLACK_CHANNEL` | top-level `notify` on failure |
| Queues | `BK_QUEUE_BUILD/TEST/RELEASE` | map to your cluster's queue names |
| Input default | `BUILDKITE_BUILD_NUMBER` | release version default `1.0.<build>` |

## Local usage (no Buildkite needed)

```bash
python3 scripts/generate_pipeline.py --dry-run                      # YAML to stdout
python3 scripts/generate_pipeline.py --explain                      # dependency/fan-out summary
python3 scripts/generate_pipeline.py --branch feature/x --explain    # release steps disappear
python3 scripts/generate_pipeline.py --with-plugins --dry-run        # opt-in plugins
make pipeline        # refresh .buildkite/generated/*.yml snapshots + out/pipeline/
make validate        # validate every pipeline file and check snapshots are current
```

`--upload` refuses to run outside a Buildkite job (it needs the agent and a job token).

## Validation layers

1. **Unit tests** (`tests/test_pipeline_generator.py`): structure, keys, fan-in, branch logic, plugin pinning, YAML round trip through PyYAML, snapshot freshness.
2. **Static validator** (`scripts/validate_pipeline.py`): per-step-type attribute whitelist, unique keys, resolvable `depends_on`, cycle detection, timeouts, bounded retries, pinned plugins, matrix placeholders, secrets.
3. **Authoritative parse** (`buildkite-agent pipeline upload --dry-run`): run automatically when the agent binary is installed; reported as *SKIPPED* otherwise. On a real agent the bootstrap upload itself is the final check.

## Gotchas handled

* **Upload-time interpolation.** `buildkite-agent pipeline upload` interpolates `$VAR` in the YAML when it uploads. Commands here call scripts instead of embedding `$VAR`; the validator warns about `$VAR` in commands (use `$$VAR` for runtime values).
* **`if` and `branches`** cannot be combined on one step; the validator rejects it.
* **Determinism.** Same inputs → byte-identical YAML (`--ignore-env` for snapshots), so snapshot diffs in pull requests show real pipeline changes only.
