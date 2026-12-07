"""A test suite that cooperates with Bazel test sharding.

Bazel's sharding protocol (https://bazel.build/reference/test-encyclopedia):
  * TEST_TOTAL_SHARDS - number of shards (from shard_count or --test_sharding_strategy)
  * TEST_SHARD_INDEX  - this shard's index, 0 <= index < TEST_TOTAL_SHARDS
  * TEST_SHARD_STATUS_FILE - the test must touch this file to tell Bazel it supports
    sharding. Otherwise Bazel would assume every shard ran the whole suite.

Python's unittest knows nothing about this, so we filter the cases ourselves:
case i runs on shard (i % TEST_TOTAL_SHARDS). Each case sleeps briefly to mimic
real work, so the effect of sharding shows up in the timings.
"""
import os
import pathlib
import sys
import time
import unittest

from greeting import greeting

NUM_CASES = 8
CASE_SECONDS = 0.5


def make_case(i):
    def test(self):
        time.sleep(CASE_SECONDS)
        self.assertEqual(greeting(), "Hello from Python + Bazel!")
    test.__name__ = f"test_case_{i:02d}"
    return test


class ShardedTest(unittest.TestCase):
    pass


for _i in range(NUM_CASES):
    setattr(ShardedTest, f"test_case_{_i:02d}", make_case(_i))


def select_for_this_shard(suite_cls):
    total = int(os.environ.get("TEST_TOTAL_SHARDS", "1"))
    index = int(os.environ.get("TEST_SHARD_INDEX", "0"))
    status_file = os.environ.get("TEST_SHARD_STATUS_FILE")
    if status_file:
        pathlib.Path(status_file).touch()

    names = sorted(unittest.TestLoader().getTestCaseNames(suite_cls))
    mine = [n for i, n in enumerate(names) if i % total == index]
    print(f"shard {index + 1} of {total}: running {len(mine)}/{len(names)} cases: {mine}")
    return unittest.TestSuite(suite_cls(n) for n in mine)


if __name__ == "__main__":
    result = unittest.TextTestRunner(verbosity=2).run(select_for_this_shard(ShardedTest))
    sys.exit(0 if result.wasSuccessful() else 1)
