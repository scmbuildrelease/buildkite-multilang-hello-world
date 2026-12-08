<!-- Moved from the original README so the Bazel fundamentals stay available.
     The Buildkite showcase builds on these levels; see ../README.md. -->

# Bazel learning path: Levels 1–10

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

The repository includes example remote-cache settings in `.bazelrc`. They remain disabled until a compatible service is configured.

A typical configuration may look like this:

```text
# Example only — replace with a real endpoint.
# build:remote --remote_cache=grpcs://YOUR_CACHE_ENDPOINT
# build:remote --remote_upload_local_results
```

A production setup also requires appropriate authentication, access controls, and service configuration. Do not commit credentials or tokens.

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

Read [`remote-execution.md`](remote-execution.md).

Production remote execution requires a compatible Remote Execution API service, workers, toolchains, platform properties, storage, monitoring, and access controls. This repository documents the concepts; it does not claim that a remote execution cluster is provisioned.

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
- **Remote caching or execution fails:** Confirm the endpoint, credentials, and remote service configuration. These features are not enabled automatically by this demo.
