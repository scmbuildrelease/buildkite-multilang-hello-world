# Agent hooks and the job lifecycle

## Order of execution for one job

| # | Phase | Runs on | Defined by | In this repo |
|---|---|---|---|---|
| 1 | `environment` | agent | agent hook (`hooks-path` on the host) | `examples/agent-hooks/environment` (example only) |
| 2 | `pre-checkout` / `checkout` / `post-checkout` | agent | agent hooks; `post-checkout` may also be a repository hook | `.buildkite/hooks/post-checkout` |
| 3 | `pre-command` | agent, in the job's environment | agent / repository / plugin hooks | `.buildkite/hooks/pre-command` |
| 4 | **command** | agent, inside the job | the step's `command` (or a plugin `command` hook) | `.buildkite/scripts/*.sh` |
| 5 | `post-command` | agent | agent / repository / plugin hooks | `.buildkite/hooks/post-command` |
| 6 | artifact upload | agent | `artifact_paths` (`pre-artifact`/`post-artifact` hooks optional) | every step |
| 7 | `pre-exit` | agent, always last | agent / repository hooks | `.buildkite/hooks/pre-exit` |

Everything runs on the agent host. The distinction is **who controls it**:

* **Agent hooks** are installed by whoever operates the agent fleet. They run for every job
  on that agent, before the repository is checked out, so they are the place for secrets,
  host caches and security policy.
* **Repository hooks** (`.buildkite/hooks/`) come from the code being built, so they run only
  after checkout and are as trustworthy as the branch. Agents can refuse them
  (`no-local-hooks`) when building untrusted code.
* **The command** is the step itself; hooks run around it in the same environment.
  Variables exported by `environment` and `pre-command` are visible to the command.

## What the repository hooks do

| Hook | Behaviour | Why |
|---|---|---|
| `post-checkout` | prints commit/branch; fails if a step script lost its executable bit | catch a common cross-platform mistake before wasting a build |
| `pre-command` | creates a job-scoped `TMPDIR`, prints job/retry/shard identity, registers secret-looking values with `buildkite-agent redactor add` | isolation on shared agents; log hygiene |
| `post-command` | classifies `BUILDKITE_COMMAND_EXIT_STATUS` (code defect vs transient); on failure saves Bazel's `command_log` as an artifact | faster triage |
| `pre-exit` | removes the job's scratch dir | persistent agents do not accumulate state |

They are idempotent, write only inside the checkout or a temp dir they created, and never
install software or change host configuration.

## Local lifecycle simulation (🧪)

```bash
scripts/simulate_job_lifecycle.sh          # passing command
scripts/simulate_job_lifecycle.sh --fail   # command exits 3: post-command and pre-exit still run
```

It sources the real hook files in the agent's order with placeholder `BUILDKITE_*` values,
shows variables flowing from hooks into the command, and verifies cleanup. `BUILDKITE` is
left unset, so no hook calls `buildkite-agent`. It is a simulation of ordering, not an agent.
