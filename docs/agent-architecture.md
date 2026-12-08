# Agents, scheduling and concurrency

## How a real Buildkite agent runs a job

Buildkite is a hybrid system: the **control plane** (buildkite.com) stores pipelines, builds,
jobs, artifacts metadata, meta-data and annotations; **agents** run on your infrastructure and
pull work.

1. An agent starts with a token and **tags**, e.g. `queue=linux-build,os=linux,arch=amd64`, and
   long-polls Buildkite for work. It makes only outbound HTTPS connections.
2. When a job becomes runnable (dependencies satisfied), Buildkite offers it to an idle agent
   whose tags satisfy the step's `agents:` query (`queue` defaults to `default`).
3. The agent accepts the job and runs the **bootstrap**: agent `environment` hook → checkout
   (or agent `checkout` hook) → repository `post-checkout` → `pre-command` → **command** (or
   plugin-provided command) → `post-command` → artifact upload (`artifact_paths`) → `pre-exit`.
4. Logs stream to Buildkite; the exit status decides pass/fail, retries and soft-fail.
5. One agent process runs one job at a time. More concurrency = more agents (or `spawn=N`).

If the agent disappears mid-job (spot instance reclaimed, host crash), Buildkite marks the job
with exit status `-1`; a `retry.automatic` rule on `-1` reschedules it on another agent.

## Queues used here

| Queue | Runs | Why separate |
|---|---|---|
| `linux-build` | bootstrap, builds, validation, packaging, report | CPU-heavy, warm Bazel caches |
| `linux-test` | matrix tests, integration, artifact verification | scale independently; verification on a *different* host proves artifacts travel via Buildkite |
| `release` | simulated release (downstream pipeline too) | small, locked-down pool; only place release credentials would exist |

Override names with `BK_QUEUE_BUILD`, `BK_QUEUE_TEST`, `BK_QUEUE_RELEASE` (pipeline env).

## Four different kinds of parallelism

| Kind | Mechanism | Scope | Here |
|---|---|---|---|
| Parallel **pipeline steps** | steps without dependencies between them | across agents | `build-cpp`, `build-java`, `build-python`; the quality group starts at t=0 |
| Parallel **test execution** | `parallelism: N` → N jobs with `BUILDKITE_PARALLEL_JOB` | across agents | `tooling-tests` split into 2 shards |
| **Bazel** action parallelism | Bazel schedules independent actions (`--jobs`) | inside one job | every `bazel build`; see critical path vs elapsed in `make cache-demo` |
| **Agent-level** concurrency | number of agents (or `spawn`) per queue | fleet | capacity sweep below |

A matrix is a fifth way to fan out: one step definition → one job per combination, each
scheduled independently (7 jobs here). Every matrix job needs its own agent slot, so a
matrix multiplies queue demand.

## Concurrency control

* `concurrency_group: buildkite-showcase/release` + `concurrency: 1` + `concurrency_method: ordered`
  on the release step: at most one release runs at a time across **all builds and pipelines**
  sharing the group name, oldest first.
* The cache-diagnostics step has its own group (`concurrency: 1`) so heavy measurements never overlap.
* `priority: 1` on the release step lets it jump ahead of ordinary jobs waiting for the same agents.
* Jobs that no connected agent can run stay *waiting* (shown as "waiting for agent") until an agent
  appears or the organisation's scheduled-job expiry cancels them.

## The scheduling simulation (🧪 simulated)

`simulator/` is a deterministic discrete-event model. It loads the **real generated pipeline**
(groups flattened, matrix and `parallelism` expanded, `wait` barriers, `depends_on`, group-key
dependencies, retry rules, concurrency groups, priorities, timeouts) and schedules it onto a
simulated fleet of tagged agents. Job durations are **model inputs** (see
`simulator/pipeline_loader.py`, overridable with `--durations`); block/input steps are approved
instantly. Everything else in the tables is computed by the simulation.

```bash
make simulate              # or: python3 -m simulator --pipeline out/pipeline/generated.json
```

Results from `make demo` (24 jobs):

**Baseline** - 2 `linux-build`, 2 `linux-test`, 1 `release` agent

| makespan | max parallel jobs | avg wait | p95 wait | retries |
|---|---|---|---|---|
| 375.0s | 4 | 29.3s | 75.0s | 0 |

```
build-agent-1   |AAAAAAABBBBBBCC                     DDDDDDDD                          EE|
build-agent-2   |FFFFFFFFFFFGGHIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIII                        |
test-agent-1    |NNN          JJJJJKKKKKLLLLMMMMMMMM         OOO                         |
test-agent-2    |TTT          PPPPPQQQQQRRRRSSSSSSSSS                                    |
release-agent-1 |                                               UUUUU                    |
A=build-cpp B=build-python F=build-java I=bazel-cache-diagnostics J..M,P..R=matrix jobs
N,T=tooling-tests shards S=integration-tests D=package-release O=validate-artifacts U=release
```

**Capacity sweep** (agents per build/test queue; 1 release agent)

| agents/queue | total agents | makespan | avg wait | p95 wait | max parallel |
|---|---|---|---|---|---|
| 1 | 3 | 547.5s | 68.9s | 155.0s | 2 |
| 2 | 5 | 375.0s | 29.3s | 75.0s | 4 |
| 4 | 9 | 315.0s | 7.4s | 25.0s | 6 |
| 8 | 17 | 290.0s | 0.0s | 0.0s | 9 |

Diminishing returns: past 4 agents per queue the critical path (build → tests → package → release)
dominates, not agent supply. Read with the model's assumptions in mind.

**Release concurrency group** (3 builds start together; 12+12+3 agents, so the group is the only limit)

| concurrency | peak running | release windows (start, end) | waits |
|---|---|---|---|
| 1 | 1 | (160,190) (190,220) (220,250) | 0, 5, 15 s |
| 3 | 2 | (160,190) (185,215) (205,235) | 0, 0, 0 s |

**Failure scenarios** (each asserted; the command exits non-zero if behaviour changes)

| scenario | observed |
|---|---|
| transient exit 75 on `build-java` attempt 1 | retried → passed (2 attempts) |
| `build-agent-1` lost at t=15s | `build-cpp` exit -1 → retried on another agent → passed |
| java unit test exits 3 | failed after 1 attempt (no retry); `package-release` broken; `final-report` still ran |
| integration tests hang 20 min | cancelled at 15 min (`timed_out`) |
| no agent on `release` queue | release job waits, then expires |

The simulator is **not** Buildkite: it models the documented semantics that matter for capacity
planning and failure design, nothing more (no agent priorities, no cluster limits, no
job-level `agents` priority tags, no network or checkout time).
