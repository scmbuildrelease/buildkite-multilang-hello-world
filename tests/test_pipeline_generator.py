"""Tests for component discovery, the dynamic pipeline generator and the YAML emitter."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.helpers import HAVE_YAML, REPO_ROOT

import pipeline_yaml
from discover_components import discover
from generate_pipeline import Config, explain, generate, render

if HAVE_YAML:
    import yaml


def all_steps(pipeline):
    for step in pipeline["steps"]:
        yield step
        yield from step.get("steps", [])


def by_key(pipeline):
    return {s["key"]: s for s in all_steps(pipeline) if isinstance(s, dict) and "key" in s}


class DiscoveryTest(unittest.TestCase):
    def test_discovers_three_language_components(self):
        comps = {c.name: c for c in discover()}
        self.assertEqual(sorted(comps), ["cpp", "java", "python"])
        self.assertEqual(comps["cpp"].binaries, ["//cpp:hello"])
        self.assertEqual(comps["java"].tests, ["//java:hello_test"])
        self.assertEqual(comps["python"].language, "python")

    def test_manual_and_test_only_packages_are_not_components(self):
        names = {c.name for c in discover()}
        self.assertNotIn("failure_demo", names)          # every target tagged manual
        self.assertNotIn("tests/integration", names)     # tests only, no binary

    def test_discovery_on_synthetic_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "svc" / "api").mkdir(parents=True)
            (root / "svc" / "api" / "BUILD.bazel").write_text(
                'py_binary(\n    name = "server",\n    srcs = ["s.py"],\n)\npy_test(name = "t", srcs = ["t.py"])\n')
            (root / "tools").mkdir()
            (root / "tools" / "BUILD.bazel").write_text('cc_binary(name = "x", tags = ["manual"], srcs = [])\n')
            comps = discover(root)
            self.assertEqual([c.name for c in comps], ["svc/api"])
            self.assertEqual(comps[0].binaries, ["//svc/api:server"])
            self.assertEqual(comps[0].slug, "svc-api")

    def test_package_of_cli(self):
        out = subprocess.run([sys.executable, "scripts/discover_components.py", "--package-of", "java"],
                             cwd=REPO_ROOT, capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), "java")


class GeneratorTest(unittest.TestCase):
    def setUp(self):
        self.main = generate(Config(branch="main", trigger_slug="downstream-release"))
        self.feature = generate(Config(branch="feature/x"))

    def test_build_fan_out_has_one_step_per_component(self):
        build = next(s for s in self.main["steps"] if s.get("key") == "build")
        self.assertEqual([s["key"] for s in build["steps"]], ["build-cpp", "build-java", "build-python"])
        for step in build["steps"]:
            self.assertEqual(step["agents"]["queue"], "linux-build")
            self.assertIn("timeout_in_minutes", step)

    def test_keys_unique_and_dependencies_resolve(self):
        keys = [s["key"] for s in all_steps(self.main) if isinstance(s, dict) and "key" in s]
        self.assertEqual(len(keys), len(set(keys)))
        for step in all_steps(self.main):
            deps = step.get("depends_on") or []
            for dep in deps if isinstance(deps, list) else [deps]:
                self.assertIn(dep, keys, f"{step.get('key')} depends on unknown {dep}")

    def test_fan_in_structure(self):
        k = by_key(self.main)
        self.assertEqual(k["test-matrix"]["depends_on"], "build")
        self.assertEqual(k["integration-tests"]["depends_on"], "build")
        self.assertEqual(k["package"]["depends_on"], ["tests", "validate-pipelines", "tooling-tests"])
        self.assertEqual(k["validate-artifacts"]["depends_on"], "package-release")

    def test_independent_quality_steps_do_not_wait_for_builds(self):
        quality = by_key(self.main)["quality"]
        for step in quality["steps"]:
            self.assertNotIn("depends_on", step, step["key"])
        self.assertNotIn("depends_on", quality)

    def test_matrix_dimensions_come_from_discovery(self):
        matrix = by_key(self.main)["test-matrix"]["matrix"]
        self.assertEqual(matrix["setup"]["component"], ["cpp", "java", "python"])
        self.assertEqual(matrix["setup"]["mode"], ["unit", "smoke"])
        self.assertEqual(len(matrix["adjustments"]), 1)

    def test_parallelism_on_tooling_tests(self):
        self.assertEqual(by_key(self.main)["tooling-tests"]["parallelism"], 2)

    def test_release_steps_only_on_default_branch(self):
        self.assertIn("approve-release", by_key(self.main))
        self.assertIn("release-info", by_key(self.main))
        for key in ("approve-release", "release-info", "release-simulated", "trigger-downstream"):
            self.assertNotIn(key, by_key(self.feature))
        forced = generate(Config(branch="feature/x", force_release=True))
        self.assertIn("release-simulated", by_key(forced))

    def test_release_gate_ordering_and_concurrency(self):
        k = by_key(self.main)
        self.assertEqual(k["release-info"]["depends_on"], "validate-artifacts")
        self.assertEqual(k["approve-release"]["depends_on"], "release-info")
        release = k["release-simulated"]
        self.assertEqual(release["depends_on"], "approve-release")
        self.assertEqual((release["concurrency"], release["concurrency_method"]), (1, "ordered"))
        self.assertEqual(release["agents"]["queue"], "release")
        self.assertFalse(release["retry"]["manual"]["allowed"])

    def test_input_default_version_uses_build_number(self):
        cfg = Config(branch="main", build_number="57")
        field = by_key(generate(cfg))["release-info"]["fields"][0]
        self.assertEqual(field["default"], "1.0.57")

    def test_trigger_only_with_slug(self):
        trigger = by_key(self.main)["trigger-downstream"]
        self.assertEqual(trigger["trigger"], "downstream-release")
        self.assertIs(trigger["async"], False)
        self.assertIn("UPSTREAM_BUILD_ID", trigger["build"]["env"])
        self.assertNotIn("trigger-downstream", by_key(generate(Config(branch="main"))))

    def test_plugins_are_opt_in_and_pinned(self):
        self.assertNotIn("plugins", render(self.main, "json"))
        with_plugins = generate(Config(branch="main", with_plugins=True))
        refs = [ref for s in all_steps(with_plugins) for p in s.get("plugins", []) for ref in p]
        self.assertTrue(refs)
        for ref in refs:
            self.assertRegex(ref, r"#v\d+\.\d+\.\d+$")

    def test_notify_is_opt_in(self):
        self.assertNotIn("notify", self.main)
        cfg = Config(branch="main", notify_slack_channel="#ci")
        self.assertEqual(generate(cfg)["notify"][0]["slack"]["channels"], ["#ci"])

    def test_final_report_runs_after_failures(self):
        steps = self.main["steps"]
        self.assertEqual(steps[-2], {"wait": None, "continue_on_failure": True})
        self.assertEqual(steps[-1]["key"], "final-report")

    def test_generation_is_deterministic(self):
        a = render(generate(Config(branch="main")), "yaml")
        b = render(generate(Config(branch="main")), "yaml")
        self.assertEqual(a, b)

    def test_explain_summarises_matrix_and_parallelism(self):
        text = explain(self.main)
        self.assertIn("matrix=7 jobs", text)
        self.assertIn("parallelism=2", text)
        self.assertIn("concurrency=1@buildkite-showcase/release", text)

    def test_committed_snapshots_are_current(self):
        cases = [
            (".buildkite/generated/pipeline.main.yml",
             ["--branch", "main", "--trigger-slug", "buildkite-showcase-release"]),
            (".buildkite/generated/pipeline.feature-branch.yml", ["--branch", "feature/example"]),
        ]
        for path, args in cases:
            proc = subprocess.run([sys.executable, "scripts/generate_pipeline.py", "--ignore-env", *args,
                                   "--check", path], cwd=REPO_ROOT, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_upload_refuses_outside_buildkite(self):
        env = {"PATH": "/usr/bin:/bin"}
        proc = subprocess.run([sys.executable, "scripts/generate_pipeline.py", "--upload"], cwd=REPO_ROOT,
                              capture_output=True, text=True, env=env)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("--dry-run", proc.stderr)


@unittest.skipUnless(HAVE_YAML, "PyYAML not installed (use `make test-tooling`)")
class YamlRoundTripTest(unittest.TestCase):
    def test_generated_pipelines_round_trip(self):
        for cfg in (Config(branch="main", trigger_slug="x"), Config(branch="dev"),
                    Config(branch="main", with_plugins=True, notify_slack_channel="#c")):
            pipeline = generate(cfg)
            self.assertEqual(yaml.safe_load(render(pipeline, "yaml")), pipeline)

    def test_emitter_quotes_ambiguous_scalars(self):
        doc = {"values": ["true", "no", "1.0", "42", ":emoji: label", "a: b", "#hash", "", "x ", "~",
                          "line1\nline2\n", "plain-value", "${VAR:-default}", "{{matrix.x}}"],
               "nested": {"empty_list": [], "empty_map": {}, "none": None, "flag": False, "n": 3},
               "list_of_maps": [{"a": 1, "b": [1, 2]}, {"c": {"d": "e"}}]}
        self.assertEqual(yaml.safe_load(pipeline_yaml.dump(doc, "header\nline")), doc)


if __name__ == "__main__":
    unittest.main()
