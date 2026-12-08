# Plugins

The core pipeline and the local demo use **no third-party plugins**: every essential
behaviour is a native Buildkite feature or a script in this repository. Plugins are added
only where they remove real work, always pinned to a release tag.

| Plugin (pinned) | Purpose here | Where | Prerequisites |
|---|---|---|---|
| `cache#v1.12.0` | Persist Bazel's repository cache (downloaded external deps) across ephemeral agents; key changes when `MODULE.bazel.lock` changes | generator `--with-plugins` (build steps), `plugins.example.yml` | a cache backend: `fs` on persistent agents, or `s3`/`gcs`/`azure` + credentials |
| `test-collector#v1.12.0` | Send Bazel JUnit XML to Buildkite Test Engine (flaky-test detection, timing trends) | generator `--with-plugins` (matrix), `plugins.example.yml` | a Test Engine suite; `BUILDKITE_ANALYTICS_TOKEN` injected via `secrets:` |
| `artifacts#v1.11.0` | Declarative artifact download before the command | `plugins.example.yml` | none beyond artifact storage |
| `docker#v5.15.0` | Run a pure-Python step in a pinned `python:3.12-slim` container | `plugins.example.yml` | Docker on the agent |

Versions were taken from each plugin's latest GitHub release when this was written. Check for
newer releases before using them.

## Evaluated and not used

| Need | Decision |
|---|---|
| Notifications | Native `notify:` (Slack, email, webhooks, GitHub commit status) needs no plugin. Example in `plugins.example.yml`; generator adds it when `BK_NOTIFY_SLACK_CHANNEL` is set |
| JUnit annotations | The final report already summarises JUnit XML without Docker; `junit-annotate` would add a Docker dependency for little gain |
| Docker for builds | Bazel already provides hermetic toolchains (remote JDK, rules_python interpreter); containerising Bazel adds cache-volume complexity. Kept as an option for the Python-only step |

## Rules enforced by the validator

* Every plugin reference must be `name#vX.Y.Z` (or a 40-char commit SHA). `docker` or
  `docker#main` is rejected: an unpinned plugin is code from the internet that can change
  under you between builds.
* Plugin configuration must not contain literal secrets.

## Enabling plugins in the generated pipeline

Set `BK_ENABLE_PLUGINS=true` in the Buildkite pipeline's environment. The build steps then
pass `--repository_cache=.cache/bazel-repo` to Bazel (via `SHOWCASE_REPO_CACHE_DIR`) so the
directory the cache plugin restores is the one Bazel actually uses.
