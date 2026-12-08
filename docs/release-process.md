# Release process: artifacts, approval gates, meta-data and triggers

## Flow ("build once, promote the same bytes")

```mermaid
sequenceDiagram
    participant P as package-release (linux-build)
    participant S as Buildkite artifact storage
    participant V as validate-artifacts (linux-test)
    participant H as Human
    participant R as release-simulated (release)
    participant D as downstream pipeline
    P->>P: bazel build //:release_bundle
    P->>P: package_release.py → tar.gz + manifest.json + SHA256SUMS
    P->>S: buildkite-agent artifact upload "dist/*"
    P->>P: meta-data set release-id, release-candidate-version
    V->>S: buildkite-agent artifact download "dist/*"
    V->>V: verify checksums, manifest, safe extract, smoke-run
    H->>R: input step: release-version, channel, notes (→ meta-data)
    H->>R: block step: approve
    R->>S: download again, verify again (at point of use)
    R->>R: simulated release → dist/release-report.md, annotation
    R->>D: trigger (async: false) with UPSTREAM_BUILD_ID
    D->>S: artifact download --build UPSTREAM_BUILD_ID
    D->>D: verify, simulated staging deploy (branches: main, concurrency 1)
```

The artifact is built **once**. The version a human types into the input step labels and
promotes those exact bytes; nothing is rebuilt after approval.

## Release artifacts

| File | Content |
|---|---|
| `buildkite-showcase-<version>.tar.gz` | C++ binary, Java deploy jar, Python sources. Repacked deterministically: sorted entries, uid/gid 0, mtime = commit time (`SOURCE_DATE_EPOCH`), gzip mtime 0. Same inputs → same SHA-256 |
| `manifest.json` | version, `release_id` (`<version>+build.<n>.<sha7>`), commit, branch, build number/URL, Bazel version, components, per-file SHA-256/size/mode |
| `SHA256SUMS` | `shasum -a 256 -c` compatible |
| `release-report.md` | written by the simulated release |

Verification (`scripts/verify_release.py`) fails with exit 65 on any mismatch, unsafe path
(absolute, `..`, links), missing required file, missing exec bit, or macOS AppleDouble
`._*` files. That last check caught a real defect in the original `//:release_bundle` genrule on
macOS (bsdtar added `._*` entries), fixed with `COPYFILE_DISABLE=1`. The original bundle also
omitted `python/greeting.py`, so the packaged Python program could not run; fixed as well.

### Retention considerations

* Buildkite stores artifacts per build, retained for the organisation's retention period; they
  are for moving files between jobs and for inspection, **not** a release repository.
* A real release step would publish to a durable store (artifact registry, object storage
  with versioning/object lock) and record the immutable location in meta-data.
* Large/many artifacts cost storage and upload time: upload only what downstream steps or
  humans need (test XML, not whole `bazel-out`).
* Self-hosted agents can use your own S3/GCS/Azure bucket as the artifact store
  (`BUILDKITE_ARTIFACT_UPLOAD_DESTINATION`) to control retention and data residency.

## Approval gates

* **`input` step `release-info`**: collects `release-version` (required, regex-validated
  semantic version, default `1.0.<build number>` computed by the generator), `release-channel`
  (select), `release-notes` (optional). Field values are stored as build meta-data under the
  field keys.
* **`block` step `approve-release`** with `blocked_state: running`: the build shows as running
  (not passed) while waiting. In a real organisation add `allowed_teams` so only release
  managers can unblock.
* Both carry `if: build.branch == pipeline.default_branch || build.env("FORCE_RELEASE") == "true"`
  in addition to the generator only emitting them on the default branch.
* Jobs after a block step are created but not scheduled until someone unblocks it; no agent
  is held while waiting.

Locally, `make release` / `make demo` emulate the gate by writing the meta-data the input step
would have produced (clearly printed as `[local-mode]`).

## Environment variables vs meta-data vs artifacts

| Use | When | Size | Example here |
|---|---|---|---|
| **Environment variables** | known when the pipeline is uploaded; configuration | tiny | queue names, `COMPONENT`, `TEST_PROFILE` |
| **Meta-data** | decided at runtime by one step, read by later steps or other builds | small strings (keep to IDs/versions) | `release-version`, `release-id`, `deploy-version` |
| **Artifacts** | files | any | archives, manifests, JUnit XML, metrics JSON |

Never put file contents in meta-data and never pass secrets through any of them.

## Downstream pipeline (trigger)

The generated `trigger-downstream` step (present when `RELEASE_PIPELINE_SLUG` is set):

```yaml
- trigger: buildkite-showcase-release
  async: false            # wait for the downstream build; fail this step if it fails
  build:
    commit: "${BUILDKITE_COMMIT}"
    branch: "${BUILDKITE_BRANCH}"
    env:
      UPSTREAM_BUILD_ID: "${BUILDKITE_BUILD_ID}"
    meta_data:
      upstream-build-url: "${BUILDKITE_BUILD_URL}"
```

`${...}` is interpolated at upload time on the agent, so the downstream build receives the
upstream identifiers. `.buildkite/pipelines/release.yml` then uses
`buildkite-agent artifact download "dist/*" . --build "$UPSTREAM_BUILD_ID"` and
`buildkite-agent meta-data get release-version --build "$UPSTREAM_BUILD_ID"` to consume the
approved artifacts, verifies them again, and runs a simulated deployment.

**Failure handling:** with `async: false` a failing downstream build fails the trigger step,
which fails the upstream build, and `final-report` (after `wait: continue_on_failure`) reports
it. Use `async: true` for fire-and-forget notifications, or `soft_fail: true` on the trigger
if a downstream failure must never block the upstream build.

Local validation checks the trigger step's structure (slug format, allowed `build` keys, env
secrets) and the downstream pipeline file; running it needs two real pipelines
(see [buildkite-setup.md](buildkite-setup.md)).
