"""Intentional integration-test failure: asserts a contract the C++ binary does not meet."""
import os
import subprocess
import unittest

from python.runfiles import runfiles


class FailingIntegrationTest(unittest.TestCase):
    def test_cpp_binary_contract(self):
        rf = runfiles.Create()
        binary = rf.Rlocation("_main/cpp/hello")
        env = dict(os.environ, **rf.EnvVars())
        out = subprocess.run([binary], env=env, capture_output=True, text=True, check=True).stdout
        self.assertIn("version=", out, "integration contract requires a version banner")


if __name__ == "__main__":
    unittest.main()
