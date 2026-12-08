"""Integration test: execute every language binary and inspect the release bundle.

Runs inside the Bazel test sandbox; binaries are located through runfiles so the
test never depends on bazel-bin symlinks or the caller's working directory.
"""

import os
import subprocess
import tarfile
import unittest

from python.runfiles import runfiles

EXPECTED = {
    "_main/cpp/hello": "Hello from C++ + Bazel!",
    "_main/java/hello": "Hello from Java + Bazel!",
    "_main/python/hello": "Hello from Python + Bazel!",
}

BUNDLE_MEMBERS = {
    "release_bundle/cpp/hello",
    "release_bundle/java/hello.jar",
    "release_bundle/python/hello.py",
    "release_bundle/python/greeting.py",
}


class IntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rf = runfiles.Create()
        cls.env = dict(os.environ)
        cls.env.update(cls.rf.EnvVars())

    def test_binaries_print_expected_greeting(self):
        for path, greeting in EXPECTED.items():
            with self.subTest(binary=path):
                binary = self.rf.Rlocation(path)
                self.assertTrue(binary and os.path.exists(binary), f"missing {path}")
                out = subprocess.run(
                    [binary], env=self.env, capture_output=True, text=True, timeout=120, check=True
                ).stdout.strip()
                self.assertEqual(out, greeting)

    def test_release_bundle_layout(self):
        bundle = self.rf.Rlocation("_main/release_bundle.tar.gz")
        self.assertTrue(os.path.getsize(bundle) > 0)
        with tarfile.open(bundle, "r:gz") as tar:
            files = {m.name for m in tar.getmembers() if m.isfile()}
            self.assertTrue(BUNDLE_MEMBERS.issubset(files), f"missing: {BUNDLE_MEMBERS - files}")
            cpp = tar.getmember("release_bundle/cpp/hello")
            self.assertTrue(cpp.mode & 0o111, "C++ binary must be executable")


if __name__ == "__main__":
    unittest.main()
