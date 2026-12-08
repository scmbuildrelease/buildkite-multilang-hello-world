# Environment and secrets

## Environment layers

Step-level `env` overrides build-level `env` for the same name, and variables exported by
hooks are applied when the hook runs, so they are seen by everything after it.

| Layer | Set where | Example here |
|---|---|---|
| Agent environment | agent config / `environment` agent hook | `BAZEL_DISK_CACHE` (example hook) |
| Pipeline settings env | Buildkite UI | `BK_QUEUE_BUILD`, `RELEASE_PIPELINE_SLUG`, `BK_ENABLE_PLUGINS` |
| Build-level `env:` | top of an uploaded pipeline | `PYTHONDONTWRITEBYTECODE`, `SHOWCASE_COMPONENTS`, `SHOWCASE_RELEASE_ENABLED` |
| Step-level `env:` | on one step | `COMPONENT`, `FLAKY_FAIL_ATTEMPTS` |
| Buildkite-provided | the agent | `BUILDKITE_BRANCH`, `BUILDKITE_BUILD_NUMBER`, `BUILDKITE_RETRY_COUNT`, `BUILDKITE_PARALLEL_JOB` |
| Hook exports | `pre-command` | `SHOWCASE_JOB_TMP`, `TMPDIR` |

## Secrets: rules followed here

1. **No secret values in Git.** Only placeholder *names* appear (`ARTIFACT_REGISTRY_TOKEN`,
   `BUILDKITE_ANALYTICS_TOKEN`). `.env` is git-ignored.
2. **No secrets in pipeline YAML.** Uploaded pipelines are visible in the UI and stored with
   the build. The validator fails if an env var whose name looks secret (`*TOKEN*`, `*SECRET*`,
   `*PASSWORD*`, `*API_KEY*`, ...) has a literal value, and scans every file for AWS keys,
   private keys, Slack/GitHub/Buildkite tokens.
3. **Inject at runtime, scoped to who needs them.**
   * Buildkite Secrets: step-level `secrets: [BUILDKITE_ANALYTICS_TOKEN]`
     (`plugins.example.yml`) or `buildkite-agent secret get NAME` in an agent hook
     (`examples/agent-hooks/environment`, only for the release pipeline).
   * Alternatives: a cloud secrets manager read from the `environment` agent hook using the
     agent's instance identity (no static credentials on disk), or an OIDC token
     (`buildkite-agent oidc request-token`) exchanged for short-lived cloud credentials.
4. **Keep them out of logs.** The agent redacts values of variables matching
   `BUILDKITE_REDACTED_VARS` (defaults include `*_TOKEN`, `*_SECRET`, `*_PASSWORD`, ...). The
   `pre-command` hook additionally registers such values with `buildkite-agent redactor add`.
   Scripts never `set -x` around secrets, and `check_environment.py` prints only the *names*
   of sensitive-looking variables.
5. **Do not pass secrets through meta-data, artifacts or trigger `env`**: they are stored with
   the build and visible to anyone who can view it.
6. **Isolate release credentials** on the `release` queue's agents only; build/test agents
   never hold them, so a malicious pull request cannot exfiltrate them.

## Local development

Nothing in the local demo needs credentials. If you experiment with real services, export
variables in your shell or a git-ignored `.env`; never commit them.
