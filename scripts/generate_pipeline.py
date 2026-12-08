#!/usr/bin/env python3
"""Generate the main Buildkite pipeline at runtime (dynamic pipeline).

The bootstrap step in ``.buildkite/pipeline.yml`` runs this script on an agent
and pipes the result to ``buildkite-agent pipeline upload``. Locally the same
code runs in dry-run mode and writes YAML you can inspect:

    python3 scripts/generate_pipeline.py --dry-run               # YAML to stdout
    python3 scripts/generate_pipeline.py --explain               # step graph summary
    python3 scripts/generate_pipeline.py --format json -o out/pipeline/generated.json
    python3 scripts/generate_pipeline.py --upload                # Buildkite agents only

What is dynamic here:
  * build steps fan out from components discovered in BUILD.bazel files;
  * the test matrix's ``language`` dimension is the discovered component list;
  * release steps exist only on the default branch (or FORCE_RELEASE=true);
  * the downstream trigger exists only when RELEASE_PIPELINE_SLUG is set;
  * plugins and notifications are opt-in through environment variables.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pipeline_yaml  # noqa: E402
import retry_policy  # noqa: E402
from discover_components import REPO_ROOT, Component, discover  # noqa: E402

# Pinned plugin versions (see docs/plugins.md). Never reference an unpinned plugin.
CACHE_PLUGIN = "cache#v1.12.0"
TEST_COLLECTOR_PLUGIN = "test-collector#v1.12.0"

RELEASE_CONCURRENCY_GROUP = "buildkite-showcase/release"
CACHE_DEMO_CONCURRENCY_GROUP = "buildkite-showcase/bazel-cache-diagnostics"
MATRIX_MODES = ["unit", "smoke"]
SCRIPTS = ".buildkite/scripts"


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Config:
    branch: str = "main"
    default_branch: str = "main"
    build_number: str = "0"
    force_release: bool = False
    trigger_slug: str = ""
    with_plugins: bool = False
    notify_slack_channel: str = ""
    queues: dict = field(default_factory=lambda: {
        "build": "linux-build", "test": "linux-test", "release": "release",
    })

    @property
    def release_enabled(self) -> bool:
        return self.force_release or self.branch == self.default_branch

    @property
    def default_version(self) -> str:
        number = self.build_number if self.build_number.isdigit() else "0"
        return f"1.0.{number}"

    @classmethod
    def from_args(cls, args: argparse.Namespace) -> "Config":
        env = {} if args.ignore_env else os.environ
        def pick(cli, env_name, default):
            return cli if cli is not None else env.get(env_name, default)
        return cls(
            branch=pick(args.branch, "BUILDKITE_BRANCH", "main"),
            default_branch=pick(args.default_branch, "BUILDKITE_PIPELINE_DEFAULT_BRANCH", "main"),
            build_number=pick(args.build_number, "BUILDKITE_BUILD_NUMBER", "0"),
            force_release=args.force_release or _truthy(env.get("FORCE_RELEASE")),
            trigger_slug=pick(args.trigger_slug, "RELEASE_PIPELINE_SLUG", ""),
            with_plugins=args.with_plugins or _truthy(env.get("BK_ENABLE_PLUGINS")),
            notify_slack_channel=env.get("BK_NOTIFY_SLACK_CHANNEL", ""),
            queues={
                "build": env.get("BK_QUEUE_BUILD", "linux-build"),
                "test": env.get("BK_QUEUE_TEST", "linux-test"),
                "release": env.get("BK_QUEUE_RELEASE", "release"),
            },
        )


# --- Step builders ------------------------------------------------------------

def _agents(cfg: Config, role: str) -> dict:
    return {"queue": cfg.queues[role]}


def build_group(cfg: Config, components: list[Component]) -> dict:
    steps = []
    for comp in components:
        step = {
            "label": f"{comp.emoji} Build {comp.display}",
            "key": f"build-{comp.slug}",
            "command": f"{SCRIPTS}/bazel_build.sh {comp.name}",
            "agents": _agents(cfg, "build"),
            "env": {"COMPONENT": comp.name, "COMPONENT_LANGUAGE": comp.language},
            "timeout_in_minutes": 20,
            "retry": retry_policy.standard_retry(),
            "artifact_paths": [f"out/bazel/build-{comp.name}.profile.gz"],
        }
        if cfg.with_plugins:
            # Persist Bazel's repository cache between ephemeral agents. The
            # manifest makes the cache key change whenever dependencies change.
            step["env"]["SHOWCASE_REPO_CACHE_DIR"] = ".cache/bazel-repo"
            step["plugins"] = [{CACHE_PLUGIN: {
                "path": ".cache/bazel-repo",
                "manifest": "MODULE.bazel.lock",
                "restore": "pipeline",
                "save": "file",
            }}]
        steps.append(step)
    return {
        "group": ":hammer_and_wrench: Build",
        "key": "build",
        "steps": steps,
    }


def test_group(cfg: Config, components: list[Component]) -> dict:
    names = [c.name for c in components]
    matrix_step = {
        "label": ":test_tube: {{matrix.component}} {{matrix.mode}} ({{matrix.profile}})",
        "key": "test-matrix",
        "command": f"{SCRIPTS}/run_tests.sh {{{{matrix.component}}}} {{{{matrix.mode}}}} {{{{matrix.profile}}}}",
        # Fan-in: every matrix job waits for every build job (the whole group).
        "depends_on": "build",
        "agents": _agents(cfg, "test"),
        "timeout_in_minutes": 15,
        "retry": retry_policy.standard_retry(),
        "artifact_paths": ["out/test-results/**/*"],
        "matrix": {
            "setup": {
                "component": names,          # one value per discovered component
                "mode": MATRIX_MODES,
                "profile": ["default"],
            },
            # One extra combination: rerun the first component's unit tests ignoring cached results.
            "adjustments": [
                {"with": {"component": names[0], "mode": "unit", "profile": "clean"}},
            ],
        },
    }
    if cfg.with_plugins:
        matrix_step["plugins"] = [{TEST_COLLECTOR_PLUGIN: {
            "files": "out/test-results/**/test.xml",
            "format": "junit",
        }}]
    integration = {
        "label": ":link: Cross-language integration tests",
        "key": "integration-tests",
        "command": f"{SCRIPTS}/integration_tests.sh",
        "depends_on": "build",
        "agents": _agents(cfg, "test"),
        "timeout_in_minutes": 15,
        "retry": retry_policy.standard_retry(),
        "artifact_paths": ["out/test-results/integration/**/*"],
    }
    return {
        "group": ":test_tube: Tests",
        "key": "tests",
        "steps": [matrix_step, integration],
    }


def quality_group(cfg: Config) -> dict:
    """Independent validation tasks. No depends_on: they start immediately and
    run in parallel with the build group on any free agent."""
    return {
        "group": ":mag: Quality and diagnostics",
        "key": "quality",
        "steps": [
            {
                "label": ":pipeline: Validate pipeline definitions",
                "key": "validate-pipelines",
                "command": f"{SCRIPTS}/validate_pipelines.sh",
                "agents": _agents(cfg, "build"),
                "timeout_in_minutes": 5,
                "retry": retry_policy.standard_retry(),
                "artifact_paths": ["out/pipeline/*"],
            },
            {
                "label": ":python: Tooling unit tests (shard %n of %t)",
                "key": "tooling-tests",
                "command": f"{SCRIPTS}/tooling_tests.sh",
                # Parallel *test execution*: one step split into 2 jobs; each job
                # runs the modules selected by BUILDKITE_PARALLEL_JOB.
                "parallelism": 2,
                "agents": _agents(cfg, "test"),
                "timeout_in_minutes": 10,
                "retry": retry_policy.standard_retry(),
                "artifact_paths": ["out/test-results/tooling/*"],
            },
            {
                "label": ":stopwatch: Agent scheduling simulation",
                "key": "scheduler-simulation",
                "command": f"{SCRIPTS}/simulate.sh",
                "agents": _agents(cfg, "build"),
                "timeout_in_minutes": 5,
                "artifact_paths": ["out/simulation/*"],
            },
            {
                "label": ":repeat: Transient failure + automatic retry",
                "key": "retry-demo",
                "command": f"{SCRIPTS}/transient_failure_demo.sh",
                "agents": _agents(cfg, "build"),
                "timeout_in_minutes": 5,
                # First attempt exits 75 (EX_TEMPFAIL); the retry rule re-runs it
                # and the second attempt passes. A code defect (exit 1/3) would not match.
                "retry": {"automatic": [{"exit_status": retry_policy.EXIT_TRANSIENT, "limit": 2}]},
            },
            {
                "label": ":bazel: Bazel cache diagnostics (cold / warm / incremental)",
                "key": "bazel-cache-diagnostics",
                "command": f"{SCRIPTS}/cache_diagnostics.sh",
                "agents": _agents(cfg, "build"),
                "timeout_in_minutes": 30,
                "soft_fail": True,                 # diagnostic only, never blocks a release
                "cancel_on_build_failing": True,   # stop measuring once the build is red
                "concurrency_group": CACHE_DEMO_CONCURRENCY_GROUP,
                "concurrency": 1,
                "artifact_paths": ["out/cache-demo/*"],
            },
        ],
    }


def package_group(cfg: Config) -> dict:
    return {
        "group": ":package: Package",
        "key": "package",
        # Fan-in: only package once tests and quality gates have passed.
        "depends_on": ["tests", "validate-pipelines", "tooling-tests"],
        "steps": [
            {
                "label": ":package: Build release bundle + checksums + manifest",
                "key": "package-release",
                "command": f"{SCRIPTS}/package_release.sh",
                "agents": _agents(cfg, "build"),
                "timeout_in_minutes": 15,
                "retry": retry_policy.standard_retry(),
                "artifact_paths": ["dist/*"],
            },
            {
                "label": ":white_check_mark: Download and verify artifacts",
                "key": "validate-artifacts",
                "depends_on": "package-release",
                "command": f"{SCRIPTS}/validate_artifacts.sh",
                # Deliberately a different queue: proves the artifacts travel via
                # Buildkite artifact storage, not via a shared filesystem.
                "agents": _agents(cfg, "test"),
                "timeout_in_minutes": 10,
                "retry": retry_policy.standard_retry(),
                "artifact_paths": ["out/release-verification/*"],
            },
        ],
    }


def release_steps(cfg: Config) -> list[dict]:
    condition = 'build.branch == pipeline.default_branch || build.env("FORCE_RELEASE") == "true"'
    steps: list[dict] = [
        {
            "input": ":memo: Release details",
            "key": "release-info",
            "depends_on": "validate-artifacts",
            "if": condition,
            "prompt": "Provide the version and notes for this simulated release.",
            "fields": [
                {
                    "text": "Release version",
                    "key": "release-version",
                    "default": cfg.default_version,
                    "required": True,
                    "format": r"^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.]+)?$",
                    "hint": "Semantic version, e.g. 1.2.3 or 1.2.3-rc.1",
                },
                {
                    "select": "Target environment (simulated)",
                    "key": "release-channel",
                    "default": "staging",
                    "options": [
                        {"label": "Staging (simulated)", "value": "staging"},
                        {"label": "Production (simulated)", "value": "production"},
                    ],
                },
                {
                    "text": "Release notes",
                    "key": "release-notes",
                    "required": False,
                },
            ],
        },
        {
            "block": ":rotating_light: Approve simulated release",
            "key": "approve-release",
            "depends_on": "release-info",
            "if": condition,
            "prompt": "Artifacts are verified. Approve to run the simulated release.",
            "blocked_state": "running",
        },
        {
            "label": ":rocket: Simulated release",
            "key": "release-simulated",
            "depends_on": "approve-release",
            "if": condition,
            "command": f"{SCRIPTS}/release.sh",
            "agents": _agents(cfg, "release"),
            # Only one release may run at a time across all builds of all pipelines
            # sharing this group; later builds queue in order.
            "concurrency_group": RELEASE_CONCURRENCY_GROUP,
            "concurrency": 1,
            "concurrency_method": "ordered",
            "priority": 1,
            "timeout_in_minutes": 10,
            "retry": retry_policy.release_retry(),
            "artifact_paths": ["dist/release-report.md"],
        },
    ]
    if cfg.trigger_slug:
        steps.append({
            "trigger": cfg.trigger_slug,
            "label": ":arrow_heading_down: Downstream release pipeline",
            "key": "trigger-downstream",
            "depends_on": "release-simulated",
            "if": condition,
            # async: false -> this step waits for the downstream build and fails if it fails.
            "async": False,
            "build": {
                "message": "Downstream release for ${BUILDKITE_PIPELINE_SLUG} #${BUILDKITE_BUILD_NUMBER}",
                "commit": "${BUILDKITE_COMMIT}",
                "branch": "${BUILDKITE_BRANCH}",
                "env": {
                    "UPSTREAM_BUILD_ID": "${BUILDKITE_BUILD_ID}",
                    "UPSTREAM_BUILD_NUMBER": "${BUILDKITE_BUILD_NUMBER}",
                    "UPSTREAM_PIPELINE_SLUG": "${BUILDKITE_PIPELINE_SLUG}",
                },
                "meta_data": {"upstream-build-url": "${BUILDKITE_BUILD_URL}"},
            },
        })
    return steps


def final_steps(cfg: Config) -> list[dict]:
    return [
        # continue_on_failure: the report runs even when earlier steps failed,
        # so a red build still gets a readable summary.
        {"wait": None, "continue_on_failure": True},
        {
            "label": ":clipboard: Final report and annotation",
            "key": "final-report",
            "command": f"{SCRIPTS}/final_report.sh",
            "agents": _agents(cfg, "build"),
            "timeout_in_minutes": 5,
            "artifact_paths": ["out/report/*"],
        },
    ]


def generate(cfg: Config, components: list[Component] | None = None) -> dict:
    components = discover() if components is None else components
    if not components:
        raise SystemExit("no components discovered; refusing to generate an empty pipeline")
    steps = [build_group(cfg, components), test_group(cfg, components), quality_group(cfg),
             package_group(cfg)]
    if cfg.release_enabled:
        steps.extend(release_steps(cfg))
    steps.extend(final_steps(cfg))
    pipeline: dict = {
        "env": {
            "SHOWCASE_COMPONENTS": ",".join(c.name for c in components),
            "SHOWCASE_RELEASE_ENABLED": "true" if cfg.release_enabled else "false",
        },
        "steps": steps,
    }
    if cfg.notify_slack_channel:
        pipeline["notify"] = [{
            "slack": {"channels": [cfg.notify_slack_channel]},
            "if": 'build.state == "failed"',
        }]
    return pipeline


HEADER = """\
GENERATED FILE - do not edit by hand.
Source: scripts/generate_pipeline.py  (regenerate with `make pipeline`)
On Buildkite this document is produced at runtime by the bootstrap step and
uploaded with `buildkite-agent pipeline upload`."""


def render(pipeline: dict, fmt: str, header: bool = True) -> str:
    if fmt == "json":
        return json.dumps(pipeline, indent=2) + "\n"
    return pipeline_yaml.dump(pipeline, HEADER if header else "")


def step_kind(step: dict) -> str:
    for kind in ("group", "block", "input", "trigger", "wait"):
        if kind in step:
            return kind
    return "command"


def explain(pipeline: dict) -> str:
    """Human-readable view of the step graph (keys, dependencies, queues, fan-out)."""
    lines = ["Generated pipeline structure", "=" * 28]

    def describe(step: dict, indent: str) -> None:
        kind = step_kind(step)
        name = step.get("key") or "-"
        deps = step.get("depends_on")
        deps = ", ".join(deps) if isinstance(deps, list) else (deps or "")
        extra = []
        if "matrix" in step:
            setup = step["matrix"]["setup"]
            n = 1
            for values in setup.values():
                n *= len(values)
            n += len(step["matrix"].get("adjustments", []))
            extra.append(f"matrix={n} jobs")
        if "parallelism" in step:
            extra.append(f"parallelism={step['parallelism']}")
        if "concurrency_group" in step:
            extra.append(f"concurrency={step['concurrency']}@{step['concurrency_group']}")
        if "agents" in step:
            extra.append(f"queue={step['agents']['queue']}")
        if step.get("soft_fail"):
            extra.append("soft_fail")
        if kind == "wait":
            lines.append(f"{indent}[wait] continue_on_failure={step.get('continue_on_failure', False)}")
            return
        label = step.get("label") or step.get(kind) or ""
        dep_text = f"  <- {deps}" if deps else ""
        lines.append(f"{indent}[{kind}] {name}: {label}{dep_text}"
                     + (f"  ({'; '.join(extra)})" if extra else ""))
        for child in step.get("steps", []):
            describe(child, indent + "    ")

    for step in pipeline["steps"]:
        describe(step, "  ")
    return "\n".join(lines) + "\n"


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--branch")
    p.add_argument("--default-branch")
    p.add_argument("--build-number")
    p.add_argument("--trigger-slug", help="downstream pipeline slug (env RELEASE_PIPELINE_SLUG)")
    p.add_argument("--force-release", action="store_true", help="include release steps on any branch")
    p.add_argument("--with-plugins", action="store_true", help="add pinned plugins (env BK_ENABLE_PLUGINS)")
    p.add_argument("--ignore-env", action="store_true", help="ignore BUILDKITE_* env (reproducible snapshots)")
    p.add_argument("--format", choices=["yaml", "json"], default="yaml")
    p.add_argument("-o", "--output", help="write to file instead of stdout")
    p.add_argument("--check", help="exit 1 if this file differs from the generated output")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="print the pipeline (default)")
    mode.add_argument("--upload", action="store_true", help="pipe to `buildkite-agent pipeline upload`")
    mode.add_argument("--explain", action="store_true", help="print the step graph instead of YAML")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    cfg = Config.from_args(args)
    pipeline = generate(cfg)
    text = render(pipeline, args.format)

    if args.check:
        current = Path(args.check).read_text() if Path(args.check).exists() else ""
        if current != text:
            print(f"{args.check} is out of date; run `make pipeline`", file=sys.stderr)
            return 1
        print(f"{args.check} is up to date")
        return 0
    if args.explain:
        sys.stdout.write(explain(pipeline))
        return 0
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text)
        print(f"wrote {out} (branch={cfg.branch}, release={cfg.release_enabled})", file=sys.stderr)
    if args.upload:
        agent = shutil.which("buildkite-agent")
        if not agent or "BUILDKITE_AGENT_ACCESS_TOKEN" not in os.environ:
            print("--upload requires a Buildkite job environment (buildkite-agent + job token). "
                  "Use --dry-run locally.", file=sys.stderr)
            return 2
        return subprocess.run([agent, "pipeline", "upload"], input=text, text=True).returncode
    if not args.output:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
