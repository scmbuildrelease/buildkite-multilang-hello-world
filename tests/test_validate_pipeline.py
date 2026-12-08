"""Tests for the static pipeline validator: every rule must catch its defect."""

import copy
import tempfile
import unittest
from pathlib import Path

from tests.helpers import HAVE_YAML, REPO_ROOT

if HAVE_YAML:
    import yaml
    from validate_pipeline import Validator, validate_file

GOOD = {
    "agents": {"queue": "linux-build"},
    "steps": [
        {"label": "build", "key": "build", "command": "make build", "timeout_in_minutes": 5},
        {"group": "tests", "key": "tests", "depends_on": "build", "steps": [
            {"label": "t {{matrix.lang}}", "key": "t", "command": "make test", "timeout_in_minutes": 5,
             "matrix": {"setup": {"lang": ["a", "b"]}}},
        ]},
        {"block": "approve", "key": "approve", "depends_on": "tests"},
        {"wait": None, "continue_on_failure": True},
        {"label": "report", "key": "report", "command": "make report", "timeout_in_minutes": 5,
         "plugins": [{"docker#v5.15.0": {"image": "python:3.12"}}]},
    ],
}


@unittest.skipUnless(HAVE_YAML, "PyYAML not installed (use `make test-tooling`)")
class ValidatorTest(unittest.TestCase):
    def check(self, doc):
        return Validator("test", doc, set()).run()

    def mutate(self, fn):
        doc = copy.deepcopy(GOOD)
        fn(doc)
        return self.check(doc)

    def assertError(self, result, fragment):
        self.assertTrue(any(fragment in e for e in result.errors),
                        f"expected error containing {fragment!r}, got {result.errors}")

    def test_good_pipeline_passes(self):
        r = self.check(GOOD)
        self.assertEqual(r.errors, [])
        self.assertEqual(r.stats["matrix_jobs"], 2)

    def test_duplicate_key(self):
        self.assertError(self.mutate(lambda d: d["steps"][4].update(key="build")), "duplicate key")

    def test_unknown_dependency(self):
        self.assertError(self.mutate(lambda d: d["steps"][2].update(depends_on="nope")), "does not match")

    def test_dependency_cycle(self):
        self.assertError(self.mutate(lambda d: d["steps"][0].update(depends_on="approve")), "cycle")

    def test_unpinned_plugin(self):
        r = self.mutate(lambda d: d["steps"][4].update(plugins=[{"docker": {"image": "x"}}]))
        self.assertError(r, "not pinned")
        r = self.mutate(lambda d: d["steps"][4].update(plugins=[{"docker#main": {}}]))
        self.assertError(r, "not pinned")

    def test_missing_timeout(self):
        self.assertError(self.mutate(lambda d: d["steps"][0].pop("timeout_in_minutes")), "timeout_in_minutes")

    def test_unbounded_retries_rejected(self):
        r = self.mutate(lambda d: d["steps"][0].update(retry={"automatic": True}))
        self.assertError(r, "retries every failure")
        r = self.mutate(lambda d: d["steps"][0].update(retry={"automatic": [{"exit_status": "*", "limit": 3}]}))
        self.assertError(r, "wildcard")
        r = self.mutate(lambda d: d["steps"][0].update(retry={"automatic": [{"exit_status": 75, "limit": 11}]}))
        self.assertError(r, "retry limit")

    def test_concurrency_requires_group(self):
        self.assertError(self.mutate(lambda d: d["steps"][0].update(concurrency=1)), "set together")

    def test_matrix_placeholder_must_match_dimension(self):
        def bad(d):
            d["steps"][1]["steps"][0]["label"] = "{{matrix.os}}"
        self.assertError(self.mutate(bad), "no matching dimension")

    def test_matrix_adjustment_dimensions(self):
        def bad(d):
            d["steps"][1]["steps"][0]["matrix"]["adjustments"] = [{"with": {"os": "linux"}}]
        self.assertError(self.mutate(bad), "undeclared dimensions")

    def test_literal_secret_in_env(self):
        r = self.mutate(lambda d: d["steps"][0].update(env={"API_TOKEN": "abc123"}))
        self.assertError(r, "looks like a secret")
        ok = self.mutate(lambda d: d["steps"][0].update(env={"API_TOKEN": "${API_TOKEN}"}))
        self.assertEqual(ok.errors, [])

    def test_unknown_attribute_typo(self):
        self.assertError(self.mutate(lambda d: d["steps"][0].update(timout_in_minutes=5)), "not valid")

    def test_nested_group(self):
        def bad(d):
            d["steps"][1]["steps"].append({"group": "inner", "steps": [{"command": "x", "timeout_in_minutes": 1}]})
        self.assertError(self.mutate(bad), "nested")

    def test_branches_and_if_conflict(self):
        r = self.mutate(lambda d: d["steps"][0].update({"branches": "main", "if": "build.branch == 'main'"}))
        self.assertError(r, "cannot be combined")

    def test_block_fields_need_keys(self):
        r = self.mutate(lambda d: d["steps"][2].update(fields=[{"text": "Version"}]))
        self.assertError(r, "needs a `key`")

    def test_secret_patterns_in_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.yml"
            doc = copy.deepcopy(GOOD)
            doc["steps"][0]["command"] = "echo AKIA" + "ABCDEFGHIJKLMNOP"
            path.write_text(yaml.safe_dump(doc))
            r = validate_file(str(path), set())
            self.assertTrue(any("AWS access key" in e for e in r.errors))

    def test_yaml_syntax_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.yml"
            path.write_text("steps:\n  - command: [unclosed\n")
            self.assertTrue(any("YAML parse error" in e for e in validate_file(str(path), set()).errors))

    def test_agent_dry_run_is_reported_as_skipped_without_agent(self):
        import validate_pipeline
        if validate_pipeline.shutil.which("buildkite-agent"):
            self.skipTest("buildkite-agent installed; dry run is real here")
        r = validate_file(str(REPO_ROOT / ".buildkite/pipeline.yml"), set(), run_agent=True)
        self.assertTrue(r.agent_dry_run.startswith("SKIPPED"))
        self.assertTrue(r.ok)

    def test_repository_pipelines_are_valid(self):
        files = [REPO_ROOT / ".buildkite/pipeline.yml", *sorted((REPO_ROOT / ".buildkite/pipelines").glob("*.yml")),
                 *sorted((REPO_ROOT / ".buildkite/generated").glob("*.yml"))]
        self.assertGreaterEqual(len(files), 6)
        for f in files:
            r = validate_file(str(f), set())
            self.assertEqual(r.errors, [], f"{f.name}: {r.errors}")


if __name__ == "__main__":
    unittest.main()
