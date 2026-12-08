"""Tests for release packaging, checksums, manifest and verification."""

import gzip
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from tests.helpers import REPO_ROOT

import package_release
import verify_release

FILES = {
    "release_bundle/cpp/hello": (b"#!/bin/sh\necho 'Hello from C++ + Bazel!'\n", 0o755),
    "release_bundle/java/hello.jar": (b"PK\x03\x04fake-jar", 0o644),
    "release_bundle/python/hello.py": (b"from greeting import greeting\nprint(greeting())\n", 0o644),
    "release_bundle/python/greeting.py": (b"def greeting():\n    return 'Hello from Python + Bazel!'\n", 0o644),
}


def make_bundle(path: Path, files=FILES, extra=None):
    with tarfile.open(path, "w:gz") as tar:
        for name, (data, mode) in {**files, **(extra or {})}.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(data), mode, 1234567890
            tar.addfile(info, io.BytesIO(data))


class PackagingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.bundle = self.root / "bundle.tar.gz"
        make_bundle(self.bundle)
        os.environ["SOURCE_DATE_EPOCH"] = "1700000000"

    def tearDown(self):
        os.environ.pop("SOURCE_DATE_EPOCH", None)
        self.tmp.cleanup()

    def package(self, out="dist", version="2.3.4"):
        with redirect_stdout(io.StringIO()):
            rc = package_release.main(["--bundle", str(self.bundle), "--version", version,
                                       "--out", str(self.root / out), "--no-meta-data"])
        self.assertEqual(rc, 0)
        return self.root / out

    def verify(self, dist, smoke=False):
        args = ["--dist", str(dist), "--report", str(self.root / "report.json")] + (["--smoke"] if smoke else [])
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return verify_release.main(args)

    def test_outputs_checksums_and_manifest(self):
        dist = self.package()
        archive = dist / "buildkite-showcase-2.3.4.tar.gz"
        self.assertTrue(archive.is_file())
        sums = (dist / "SHA256SUMS").read_text().splitlines()
        self.assertEqual(len(sums), 2)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        self.assertIn(f"{digest}  {archive.name}", sums)
        manifest = json.loads((dist / "manifest.json").read_text())
        self.assertEqual(manifest["version"], "2.3.4")
        self.assertEqual(manifest["archive"]["sha256"], digest)
        self.assertEqual(sorted(f["path"] for f in manifest["files"]),
                         ["cpp/hello", "java/hello.jar", "python/greeting.py", "python/hello.py"])
        self.assertEqual(manifest["components"], ["cpp", "java", "python"])

    def test_archive_is_reproducible(self):
        a = self.package("a").joinpath("buildkite-showcase-2.3.4.tar.gz").read_bytes()
        b = self.package("b").joinpath("buildkite-showcase-2.3.4.tar.gz").read_bytes()
        self.assertEqual(a, b)
        with tarfile.open(fileobj=io.BytesIO(a)) as tar:
            for m in tar.getmembers():
                self.assertEqual((m.uid, m.gid, m.uname, m.gname, m.mtime), (0, 0, "", "", 1700000000))
        gz = gzip.GzipFile(fileobj=io.BytesIO(a))
        gz.read()                       # header fields are populated once reading starts
        self.assertEqual(gz.mtime, 0)

    def test_sha256sums_compatible_with_shasum(self):
        dist = self.package()
        proc = subprocess.run(["shasum", "-a", "256", "-c", "SHA256SUMS"], cwd=dist, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_verification_passes_and_extracts(self):
        dist = self.package()
        self.assertEqual(self.verify(dist), 0)
        report = json.loads((self.root / "report.json").read_text())
        self.assertTrue(report["ok"])
        self.assertIn("python/greeting.py", report["contents"])

    def test_tampered_archive_fails_with_dataerr(self):
        dist = self.package()
        archive = next(dist.glob("*.tar.gz"))
        data = bytearray(archive.read_bytes())
        data[len(data) // 2] ^= 0xFF
        archive.write_bytes(bytes(data))
        self.assertEqual(self.verify(dist), 65)
        self.assertIn("checksum mismatch", json.loads((self.root / "report.json").read_text())["error"])

    def test_tampered_manifest_fails(self):
        dist = self.package()
        manifest = json.loads((dist / "manifest.json").read_text())
        manifest["files"][0]["sha256"] = "0" * 64
        (dist / "manifest.json").write_text(json.dumps(manifest))
        self.assertEqual(self.verify(dist), 65)

    def test_missing_checksum_file_fails(self):
        dist = self.package()
        (dist / "SHA256SUMS").unlink()
        self.assertEqual(self.verify(dist), 65)

    def test_appledouble_files_rejected(self):
        make_bundle(self.bundle, extra={"release_bundle/cpp/._hello": (b"junk", 0o644)})
        self.assertEqual(self.verify(self.package()), 65)

    def test_unsafe_paths_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.tar.gz"
            with tarfile.open(bad, "w:gz") as tar:
                info = tarfile.TarInfo("../escape")
                info.size = 1
                tar.addfile(info, io.BytesIO(b"x"))
            with self.assertRaises(verify_release.VerificationError):
                verify_release.safe_extract(bad, Path(tmp) / "out")

    def test_missing_bundle_is_an_error(self):
        with redirect_stderr(io.StringIO()):
            rc = package_release.main(["--bundle", str(self.root / "nope.tar.gz"), "--version", "1",
                                       "--out", str(self.root / "d"), "--no-meta-data"])
        self.assertEqual(rc, 1)


class RealBundleTest(unittest.TestCase):
    """Uses Bazel's real //:release_bundle when it has been built (make build / make release)."""

    def test_real_bundle_round_trip_with_smoke_run(self):
        bundle = REPO_ROOT / "bazel-bin" / "release_bundle.tar.gz"
        if not bundle.exists():
            self.skipTest("bazel-bin/release_bundle.tar.gz not built")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "dist"
            with redirect_stdout(io.StringIO()):
                rc = package_release.main(["--bundle", str(bundle), "--version", "9.9.9",
                                           "--out", str(out), "--no-meta-data"])
            self.assertEqual(rc, 0)
            proc = subprocess.run([sys.executable, "scripts/verify_release.py", "--dist", str(out), "--smoke",
                                   "--report", str(Path(tmp) / "r.json")], cwd=REPO_ROOT,
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("Hello from Python + Bazel!", proc.stdout)


if __name__ == "__main__":
    unittest.main()
