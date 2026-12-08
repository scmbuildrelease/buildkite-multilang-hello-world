"""Tests for retry policy and failure classification."""

import os
import subprocess
import sys
import unittest

from tests.helpers import HAVE_YAML, REPO_ROOT

import retry_policy as rp
from generate_pipeline import Config, generate

if HAVE_YAML:
    import yaml


def command_steps(pipeline):
    for step in pipeline["steps"]:
        for s in step.get("steps", [step]):
            if isinstance(s, dict) and "command" in s:
                yield s


class RetryPolicyTest(unittest.TestCase):
    def setUp(self):
        self.std = rp.standard_retry()

    def test_transient_failures_are_retried_up_to_the_limit(self):
        for code in (rp.EXIT_TRANSIENT, rp.EXIT_AGENT_LOST):
            self.assertTrue(rp.should_retry(self.std, code, 0))
            self.assertTrue(rp.should_retry(self.std, code, 1))
            self.assertFalse(rp.should_retry(self.std, code, 2))

    def test_remote_cache_error_retried_once(self):
        self.assertTrue(rp.should_retry(self.std, rp.EXIT_BAZEL_REMOTE_ERROR, 0))
        self.assertFalse(rp.should_retry(self.std, rp.EXIT_BAZEL_REMOTE_ERROR, 1))

    def test_code_defects_are_never_retried(self):
        for code in (rp.EXIT_BAZEL_BUILD_FAILED, rp.EXIT_BAZEL_TESTS_FAILED, rp.EXIT_ARTIFACT_INVALID,
                     rp.EXIT_TIMEOUT, 2, 127):
            self.assertFalse(rp.should_retry(self.std, code, 0), code)

    def test_signal_reason_rule(self):
        self.assertTrue(rp.should_retry(self.std, 255, 0, signal_reason="agent_stop"))
        self.assertFalse(rp.should_retry(self.std, 255, 0, signal_reason="cancel"))

    def test_release_policy_is_conservative(self):
        rel = rp.release_retry()
        self.assertFalse(rp.should_retry(rel, rp.EXIT_TRANSIENT, 0))
        self.assertTrue(rp.should_retry(rel, rp.EXIT_AGENT_LOST, 0))
        self.assertFalse(rp.should_retry(rel, rp.EXIT_AGENT_LOST, 1))
        self.assertFalse(rel["manual"]["allowed"])

    def test_classification(self):
        self.assertEqual(rp.classify(1), "code-defect")
        self.assertEqual(rp.classify(3), "code-defect")
        self.assertEqual(rp.classify(75), "transient-infrastructure")
        self.assertEqual(rp.classify(65), "artifact-defect")
        self.assertEqual(rp.classify(99), "unknown-failure")

    def test_generated_pipeline_never_retries_code_defects(self):
        for step in command_steps(generate(Config(branch="main", trigger_slug="x"))):
            policy = step.get("retry") or {}
            for code in (rp.EXIT_BAZEL_BUILD_FAILED, rp.EXIT_BAZEL_TESTS_FAILED):
                self.assertFalse(rp.should_retry(policy, code, 0), step["key"])
            for rule in policy.get("automatic", []):
                self.assertLessEqual(rule["limit"], 2, step["key"])


class FlakyStepTest(unittest.TestCase):
    def run_flaky(self, retry_count, fail_attempts="1"):
        env = dict(os.environ, BUILDKITE_RETRY_COUNT=str(retry_count), FLAKY_FAIL_ATTEMPTS=fail_attempts)
        return subprocess.run([sys.executable, "scripts/flaky_step.py"], cwd=REPO_ROOT, env=env,
                              capture_output=True, text=True)

    def test_fails_then_recovers_deterministically(self):
        self.assertEqual(self.run_flaky(0).returncode, rp.EXIT_TRANSIENT)
        self.assertEqual(self.run_flaky(1).returncode, 0)
        self.assertEqual(self.run_flaky(1, fail_attempts="2").returncode, rp.EXIT_TRANSIENT)

    def test_retry_loop_with_policy(self):
        attempts = []
        while True:
            code = self.run_flaky(len(attempts)).returncode
            attempts.append(code)
            if code == 0 or not rp.should_retry(rp.standard_retry(), code, len(attempts) - 1):
                break
        self.assertEqual(attempts, [75, 0])


@unittest.skipUnless(HAVE_YAML, "PyYAML not installed (use `make test-tooling`)")
class FailureScenarioPipelineTest(unittest.TestCase):
    def setUp(self):
        doc = yaml.safe_load((REPO_ROOT / ".buildkite/pipelines/failure-scenarios.yml").read_text())
        self.steps = {s["key"]: s for g in doc["steps"] if isinstance(g, dict)
                      for s in g.get("steps", [g]) if "key" in s}

    def test_soft_fail_is_scoped_to_expected_exit_status(self):
        expected = {"compile-failure": 1, "missing-dependency": 1, "unit-test-failure": 3,
                    "integration-test-failure": 3, "artifact-tampered": 65, "transient-exhausted": 75}
        for key, code in expected.items():
            self.assertEqual(self.steps[key]["soft_fail"], [{"exit_status": code}], key)

    def test_code_defect_scenarios_only_retry_agent_loss(self):
        for key in ("compile-failure", "missing-dependency", "unit-test-failure", "integration-test-failure"):
            statuses = [r.get("exit_status") for r in self.steps[key]["retry"]["automatic"]]
            self.assertEqual(statuses, [-1], key)

    def test_failure_targets_are_manual(self):
        build = (REPO_ROOT / "failure_demo" / "BUILD.bazel").read_text()
        self.assertEqual(build.count('tags = ["manual"]'), 4)


if __name__ == "__main__":
    unittest.main()
