# Architecture

This repository has three layers. Keeping them separate is the main design idea.

| Layer | Responsibility | Lives in |
|---|---|---|
| **Orchestration (Buildkite)** | *Which jobs run, where, in what order, with which retries/approvals, and what evidence they publish* | `.buildkite/`, `scripts/generate_pipeline.py` |
| **Build execution (Bazel)** | *How a target is built and tested*: action graph, sandboxing, caching, incremental rebuilds | `MODULE.bazel`, `BUILD.bazel` files, `.bazelrc` |
| **Application** | Deliberately trivial C++ / Java / Python programs | `cpp/`, `java/`, `python/` |

Buildkite never knows how to compile C++; Bazel never knows what an agent queue is.
Each step script is a thin adapter: *Buildkite job → one Bazel command → evidence (artifacts, meta-data, annotations)*.

## Control flow

```mermaid
flowchart TD
    subgraph BK["Buildkite (SaaS control plane)"]
        UI[Pipeline settings:<br/>buildkite-agent pipeline upload]
        Q[(Job queues<br/>linux-build / linux-test / release)]
        ART[(Artifact storage)]
        META[(Build meta-data)]
        ANN[Annotations]
    end
    subgraph Agents["Self-hosted agents (your infrastructure)"]
        A1[agent: queue=linux-build]
        A2[agent: queue=linux-test]
        A3[agent: queue=release]
    end
    UI -->|uploads| BOOT[.buildkite/pipeline.yml<br/>bootstrap]
    BOOT -->|validate-environment, wait,<br/>generate-pipeline| GEN[scripts/generate_pipeline.py]
    GEN -->|pipeline upload| Q
    Q --> A1 & A2 & A3
    A1 & A2 & A3 -->|bazel build/test| BAZEL[Bazel<br/>action graph + caches]
    A1 & A2 & A3 --> ART & META & ANN
```

## Pipeline execution flow (main branch)

```mermaid
flowchart LR
    subgraph P1[Bootstrap]
      E[validate-environment] --> W((wait)) --> G[generate-pipeline]
    end
    subgraph P2[Build: dynamic fan-out]
      BC[build-cpp]
      BJ[build-java]
      BP[build-python]
    end
    subgraph P3[Tests]
      M["test-matrix<br/>7 jobs"]
      I[integration-tests]
    end
    subgraph P4[Quality - starts immediately]
      V[validate-pipelines]
      T["tooling-tests<br/>parallelism: 2"]
      S[scheduler-simulation]
      R[retry-demo]
      C[bazel-cache-diagnostics<br/>soft_fail]
    end
    subgraph P5[Package]
      PK[package-release] --> VA[validate-artifacts]
    end
    G --> BC & BJ & BP
    G --> V & T & S & R & C
    BC & BJ & BP --> M & I
    M & I & V & T --> PK
    VA --> IN[/input: release-info/] --> BL{{block: approve-release}} --> REL[release-simulated<br/>concurrency 1] --> TR[[trigger: downstream release]]
    TR --> W2((wait<br/>continue_on_failure)) --> FR[final-report]
```

On non-default branches the generator omits `release-info` → `trigger-downstream` entirely
(compare `.buildkite/generated/pipeline.main.yml` and `pipeline.feature-branch.yml`).

## Why a bootstrap + dynamic pipeline?

* The Buildkite UI only holds one line (`buildkite-agent pipeline upload`), so the pipeline is versioned with the code.
* The generator derives build fan-out and the matrix from `BUILD.bazel` files: adding a new language package adds CI jobs without editing YAML.
* Branch-dependent structure (release gates only on `main`) is decided in code, and tested (`tests/test_pipeline_generator.py`).
* The generated YAML is validated *before* upload, and a committed snapshot makes it reviewable in pull requests.

## Repository layout

```text
.buildkite/
  pipeline.yml                 bootstrap pipeline (the only file Buildkite uploads directly)
  generated/                   committed snapshots of the generated pipeline (checked in CI)
  pipelines/
    release.yml                downstream pipeline (trigger target)
    failure-scenarios.yml      deliberate failures with scoped soft_fail + retries
    plugins.example.yml        optional pinned-plugin examples
  scripts/                     one script per step; shared helpers in lib.sh
  hooks/                       repository hooks: post-checkout, pre-command, post-command, pre-exit
examples/agent-hooks/          agent-level hook example (documentation, not active)
scripts/                       generator, validator, packaging, verification, report, demos
simulator/                     discrete-event SIMULATION of agent scheduling
failure_demo/                  Bazel targets tagged "manual" that fail on purpose
tests/                         Python unit tests (tooling) + tests/integration (Bazel py_test)
cpp/ java/ python/             application code (unchanged behaviour)
deploy/                        original optional Docker packaging
Makefile                       local entry points (make demo)
```

## Data passed between jobs

| Mechanism | Used for | Example |
|---|---|---|
| Environment variables | Static configuration known at upload time | `COMPONENT`, `SHOWCASE_COMPONENTS`, queue names |
| Build meta-data | Small values decided at runtime, read by later steps or other builds | `release-version` (input step), `release-id`, `release-candidate-version` |
| Artifacts | Files | `dist/*.tar.gz`, `SHA256SUMS`, `manifest.json`, test XML, simulation metrics |
| Annotations | Human-readable summary on the build page | `final-report`, `release`, `downstream` contexts |

See [release-process.md](release-process.md) for when to use which.
