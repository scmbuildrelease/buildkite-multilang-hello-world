# Failure handling and retries

## Principle

> Retry what a re-run can fix. Fail fast on what it cannot.

A retry is cheap for an infrastructure blip and expensive for a real bug: it doubles feedback
time and, with unlimited retries, hides flaky or broken code. So every retry rule here is
**scoped to specific exit statuses** and **bounded**.

## Exit-code contract (`scripts/retry_policy.py`)

| Exit | Meaning | Classification | Automatic retry |
|---|---|---|---|
| 0 | success | - | - |
| 1 | Bazel build/analysis failed | code defect | **no** |
| 3 | Bazel: tests failed | code defect | **no** |
| 34 | Bazel remote cache/executor error | infrastructure | once |
| 65 | artifact/checksum validation failed (`EX_DATAERR`) | artifact defect | **no** |
| 75 | our scripts' "transient, retry me" (`EX_TEMPFAIL`) | infrastructure | up to 2 |
| 124 | timeout (local demo convention) | timeout | **no** |
| -1 | agent lost (set by Buildkite) | infrastructure | up to 2 |
| `signal_reason: agent_stop` | agent stopped (e.g. scale-in) | infrastructure | up to 2 |

The same module generates the `retry:` blocks in the pipeline, drives the local failure demo,
and is used by the simulator, so the policy that is tested is the policy that runs.

```yaml
retry:
  automatic:
    - exit_status: -1        # agent lost
      limit: 2
    - signal_reason: agent_stop
      limit: 2
    - exit_status: 75        # transient infrastructure
      limit: 2
    - exit_status: 34        # Bazel remote error
      limit: 1
  manual:
    permit_on_passed: false  # no point re-running a green job
```

The release step is stricter: automatic retry **only** on agent loss, and manual retry disabled
(`allowed: false` with a reason), because a release must pass the approval gate again.

## Three things that look alike but are not

| | Example | What happens |
|---|---|---|
| **Retrying a job** (manual) | a person clicks *Retry* after fixing an agent | allowed for failed jobs; disabled for releases |
| **Retrying a transient infrastructure failure** (automatic) | exit 75 from a 503, agent lost | rule matches → job re-queued, possibly on another agent; bounded by `limit` |
| **Failing on a genuine code defect** | exit 1 (compile) or 3 (test) | no rule matches → job fails immediately → dependents do not run → `final-report` still runs (`wait: continue_on_failure`) |

## Scenarios

Run them for real locally:

```bash
make failures          # = python3 scripts/failure_demo.py
```

| scenario | real command | attempts (exit codes) | classification | retried |
|---|---|---|---|---|
| compilation failure | `bazel build //failure_demo:broken_compile` | 1 | code defect | no |
| missing dependency | `bazel build //failure_demo:missing_dependency` | 1 | code defect | no |
| unit test failure | `bazel test //failure_demo:failing_unit_test` | 3 | code defect | no |
| integration test failure | `bazel test //failure_demo:failing_integration_test` | 3 | code defect | no |
| transient infrastructure | `scripts/flaky_step.py` | 75, 0 | recovered | yes |
| job timeout | hung process, 2 s timeout | 124 | timeout | no |
| artifact validation | real release with one flipped byte → `verify_release.py` | 65 | artifact defect | no |
| agent unavailable | (cannot happen without agents) → scheduling **simulation** | expired | - | - |

All `failure_demo` targets are tagged `manual`, so `bazel build //...` and `bazel test //...`
never touch them and the default pipeline stays green.

On Buildkite, `.buildkite/pipelines/failure-scenarios.yml` runs the same failures as real jobs.
`soft_fail` there is **scoped to the expected exit status** (`soft_fail: [{exit_status: 3}]`),
so a scenario that fails in an unexpected way still turns the build red; a summary step
annotates expected vs actual outcome per scenario.

The main pipeline also contains one benign live example, `retry-demo`: attempt 1 exits 75
(driven by `BUILDKITE_RETRY_COUNT`), the retry rule re-runs it, attempt 2 passes. The build stays
green and the retry is visible in the UI.

## Timeouts

Every command step must declare `timeout_in_minutes` (enforced by the validator). A hung job
is cancelled by the agent rather than holding an agent for the organisation's default maximum.

## Diagnostics on failure

* `post-command` hook prints the classification of the exit status and saves Bazel's
  `command_log` to `out/diagnostics/` (uploaded as an artifact) when a command fails.
* Test jobs copy `test.xml` / `test.log` per target into `out/test-results/` before exiting,
  even on failure, so logs survive ephemeral agents.
* `final-report` runs after failures and turns red (`error` style) naming the failed steps.
