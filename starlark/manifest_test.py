"""Checks the manifest written by greeting_manifest from the GreetingInfo provider."""
import pathlib
import unittest

MANIFEST = pathlib.Path("starlark/greeting_manifest.txt")


class ManifestTest(unittest.TestCase):
    def test_manifest_contents(self):
        fields = dict(
            line.split("=", 1) for line in MANIFEST.read_text().splitlines() if line
        )
        self.assertEqual(fields["function"], "StarlarkGreeting")
        self.assertEqual(fields["greeting"], "Hello from a custom Starlark rule + Bazel!")
        self.assertEqual(fields["header"], "starlark/generated_greeting.h")


if __name__ == "__main__":
    unittest.main()
