# Running this on a real Buildkite organisation

Everything below needs a Buildkite account. None of it is required for `make demo`.

## 1. Agents

Run self-hosted agents (any Linux or macOS host / VM / Kubernetes via agent-stack-k8s) with:

| Queue tag | Needs |
|---|---|
| `queue=linux-build` | git, bash, python3 ≥ 3.9 with `venv`, a C/C++ compiler, Bazelisk installed as `bazel`, network access to the Bazel Central Registry and PyPI |
| `queue=linux-test` | same as above (tests build what they need) |
| `queue=release` | python3, git; this is where real release credentials would be scoped |

Example agent configuration (`buildkite-agent.cfg`):

```ini
token="<agent token from the cluster - never commit it>"
tags="queue=linux-build,os=linux,arch=amd64"
hooks-path="/etc/buildkite-agent/hooks"   # put examples/agent-hooks/environment here if wanted
```

If you use Buildkite hosted agents instead, set `BK_QUEUE_BUILD`, `BK_QUEUE_TEST` and
`BK_QUEUE_RELEASE` to your hosted queue name and use an image with Bazelisk and a JDK
(the repository's original pipeline used `maven:3.9-eclipse-temurin-17` plus an apt install).

## 2. Main pipeline

1. *New pipeline* → repository `scmbuildrelease/buildkite-multilang-hello-world`.
2. Steps: the default `buildkite-agent pipeline upload` (uploads `.buildkite/pipeline.yml`).
3. Pipeline environment variables (optional):
   * `RELEASE_PIPELINE_SLUG=buildkite-showcase-release` to enable the downstream trigger;
   * `BK_QUEUE_*` to rename queues; `BK_ENABLE_PLUGINS=true`; `BK_NOTIFY_SLACK_CHANNEL=#...`.
4. Default branch `main`. Builds on `main` include the input + block + release steps; other
   branches stop after packaging and verification. `FORCE_RELEASE=true` on a manual build
   enables release steps on any branch.

## 3. Downstream release pipeline (optional)

Create a second pipeline for the same repository, slug `buildkite-showcase-release`, whose
steps are:

```yaml
steps:
  - command: buildkite-agent pipeline upload .buildkite/pipelines/release.yml
```

It must be triggerable by the main pipeline (same organisation; the main pipeline's
build creator needs permission to build it).

## 4. Failure-scenarios and plugin pipelines (optional)

Same pattern, uploading `.buildkite/pipelines/failure-scenarios.yml` or
`.buildkite/pipelines/plugins.example.yml`. The plugin pipeline needs a cache backend, a Test
Engine suite with `BUILDKITE_ANALYTICS_TOKEN` in Buildkite Secrets, and Docker on the agent.

## 5. Validate before pushing

```bash
make validate                       # static validation of every pipeline file
# with the agent binary installed this also runs, per file:
buildkite-agent pipeline upload --dry-run .buildkite/pipeline.yml
```

## 6. What to expect in the UI

* Bootstrap: 2 steps, then ~20 uploaded steps grouped as Build / Tests / Quality / Package.
* `retry-demo` shows one failed attempt (exit 75) followed by an automatic retry that passes.
* `bazel-cache-diagnostics` is `soft_fail` and may be yellow without failing the build.
* On `main`: *Release details* form → *Approve simulated release* → release → trigger.
* Annotations: `final-report` (success/warning/error), `release`, and `downstream` in the
  downstream build.
* Artifacts: `out/pipeline/*`, `dist/*`, `out/test-results/**`, `out/simulation/*`,
  `out/cache-demo/*`, `out/release-verification/*`, `out/report/*`.
