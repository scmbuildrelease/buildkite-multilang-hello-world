"""Tests for the buildkite-agent wrapper's local mode, the final report, and the hooks."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import REPO_ROOT

import bk
import generate_report


class LocalModeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(bk, "LOCAL_ROOT", Path(self.tmp.name))
        self.patch.start()
        self.env = mock.patch.dict(os.environ, {"BUILDKITE": ""})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.patch.stop()
        self.tmp.cleanup()

    def test_not_in_buildkite(self):
        self.assertFalse(bk.in_buildkite())

    def test_meta_data_round_trip(self):
        self.assertIsNone(bk.meta_data_get("release-version"))
        self.assertEqual(bk.meta_data_get("release-version", "dflt"), "dflt")
        bk.meta_data_set("release-version", "1.2.3")
        self.assertEqual(bk.meta_data_get("release-version"), "1.2.3")

    def test_artifact_upload_then_download_elsewhere(self):
        with tempfile.TemporaryDirectory() as work, tempfile.TemporaryDirectory() as other:
            cwd = os.getcwd()
            try:
                os.chdir(work)
                Path("dist").mkdir()
                Path("dist/a.txt").write_text("hello")
                self.assertEqual(bk.artifact_upload("dist/*"), ["dist/a.txt"])
                os.chdir(other)
                got = bk.artifact_download("dist/*", ".")
                self.assertEqual(Path(got[0]).read_text(), "hello")
                with self.assertRaises(FileNotFoundError):
                    bk.artifact_download("nothing/*", ".")
            finally:
                os.chdir(cwd)

    def test_annotation_written_with_style(self):
        path = bk.annotate("**hi**\n", style="warning", context="ctx")
        text = path.read_text()
        self.assertIn("style=warning", text)
        self.assertIn("not sent", text)
        bk.annotate("more\n", style="warning", context="ctx", append=True)
        self.assertTrue(path.read_text().endswith("**hi**\nmore\n"))
        with self.assertRaises(ValueError):
            bk.annotate("x", style="purple")

    def test_outcomes(self):
        self.assertEqual(bk.step_outcome("build-cpp"), "unknown")
        bk.record_local_outcome("build-cpp", "passed")
        self.assertEqual(bk.step_outcome("build-cpp"), "passed")


class ReportStyleTest(unittest.TestCase):
    def data(self, **outcomes):
        base = {k: "passed" for k in generate_report.REQUIRED_STEPS + generate_report.OPTIONAL_STEPS}
        base.update(outcomes)
        return {"outcomes": base, "bazel_tests": {"//cpp:hello_test": {"cases": 1, "failures": 0}},
                "tooling_tests": {"ok": True}, "verification": {"ok": True}}

    def test_success(self):
        self.assertEqual(generate_report.decide_style(self.data())[0], "success")

    def test_required_failure_is_error(self):
        style, notes = generate_report.decide_style(self.data(**{"integration-tests": "hard_failed"}))
        self.assertEqual(style, "error")
        self.assertIn("integration-tests", notes[0])

    def test_failed_test_target_is_error(self):
        d = self.data()
        d["bazel_tests"]["//java:hello_test"] = {"cases": 1, "failures": 1}
        self.assertEqual(generate_report.decide_style(d)[0], "error")

    def test_soft_failure_is_warning(self):
        style, _ = generate_report.decide_style(self.data(**{"bazel-cache-diagnostics": "soft_failed"}))
        self.assertEqual(style, "warning")

    def test_render_contains_identity(self):
        d = self.data()
        d.update(build={"mode": "local", "pipeline": "p", "build_number": "7", "commit": "abcdef1234567",
                        "branch": "main"}, tooling_tests=None, manifest=None, verification=None,
                 simulation=None, cache=None, failure_demo=None, release_version="1.0.0")
        body = generate_report.render(d, "success", [])
        for text in ("Build passed", "**Build** 7", "`abcdef1234`", "local demo (not a Buildkite build)", "1.0.0"):
            self.assertIn(text, body)


class HookLifecycleTest(unittest.TestCase):
    def test_hooks_are_executable(self):
        for hook in ("post-checkout", "pre-command", "post-command", "pre-exit"):
            self.assertTrue(os.access(REPO_ROOT / ".buildkite" / "hooks" / hook, os.X_OK), hook)

    def test_simulated_lifecycle_pass_and_fail(self):
        for args, expected in (([], 0), (["--fail"], 0)):
            proc = subprocess.run(["scripts/simulate_job_lifecycle.sh", *args], cwd=REPO_ROOT,
                                  capture_output=True, text=True, env={**os.environ, "BUILDKITE": ""})
            self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
            self.assertIn("scratch dir removed: yes", proc.stdout)
        self.assertIn("code defect (tests failed)", proc.stdout)
        order = [proc.stdout.index(s) for s in ("environment hook", "post-checkout hook", "pre-command hook",
                                                 "[job] command", "post-command hook", "pre-exit hook")]
        self.assertEqual(order, sorted(order))


if __name__ == "__main__":
    unittest.main()
