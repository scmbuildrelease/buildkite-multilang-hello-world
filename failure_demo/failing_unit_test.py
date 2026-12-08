"""Intentional unit-test failure for the failure-handling demo."""
import unittest

from greeting import greeting


class FailingUnitTest(unittest.TestCase):
    def test_greeting_regression(self):
        # Simulates a regression: the expectation no longer matches the implementation.
        self.assertEqual(greeting(), "Hello from Python + Buildkite!")


if __name__ == "__main__":
    unittest.main()
