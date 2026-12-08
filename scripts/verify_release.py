#!/usr/bin/env python3
"""Verify a release produced by package_release.py.

Checks, in order (any failure exits 65 / EX_DATAERR, a non-retryable code):
  1. every entry in SHA256SUMS exists and matches;
  2. manifest.json agrees with the archive's checksum and size;
  3. the archive extracts safely (no absolute paths, no `..`, no links);
  4. every file listed in the manifest is present with the recorded SHA-256;
  5. required members exist and executables keep their exec bit;
  6. optional smoke run of the packaged programs (--smoke), skipping any
     runtime that is not installed rather than failing.

Writes a JSON report to --report (default out/release-verification/verification.json).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from discover_components import REPO_ROOT  # noqa: E402
from retry_policy import EXIT_ARTIFACT_INVALID  # noqa: E402

REQUIRED = {"cpp/hello": True, "java/hello.jar": False, "python/hello.py": False,
            "python/greeting.py": False}  # path -> must be executable
EXPECTED_OUTPUT = {
    "cpp": "Hello from C++ + Bazel!",
    "java": "Hello from Java + Bazel!",
    "python": "Hello from Python + Bazel!",
}


class VerificationError(Exception):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_checksums(dist: Path) -> list[str]:
    sums = dist / "SHA256SUMS"
    if not sums.is_file():
        raise VerificationError("SHA256SUMS is missing")
    checked = []
    for line in sums.read_text().splitlines():
        if not line.strip():
            continue
        digest, name = line.split(maxsplit=1)
        name = name.lstrip("*")
        target = dist / name
        if not target.is_file():
            raise VerificationError(f"{name} listed in SHA256SUMS is missing")
        actual = sha256_file(target)
        if actual != digest:
            raise VerificationError(f"checksum mismatch for {name}: expected {digest[:12]}…, got {actual[:12]}…")
        checked.append(name)
    if not checked:
        raise VerificationError("SHA256SUMS is empty")
    return checked


def safe_extract(archive: Path, dest: Path) -> None:
    with tarfile.open(archive, "r:gz") as tar:
        for m in tar.getmembers():
            p = Path(m.name)
            if p.is_absolute() or ".." in p.parts:
                raise VerificationError(f"unsafe path in archive: {m.name}")
            if m.issym() or m.islnk() or m.isdev():
                raise VerificationError(f"links/devices are not allowed in the release: {m.name}")
        tar.extractall(dest, filter="data") if hasattr(tarfile, "data_filter") else tar.extractall(dest)


def smoke(root: Path) -> dict:
    results = {}
    candidates = {
        "cpp": [str(root / "cpp" / "hello")],
        "python": [sys.executable, str(root / "python" / "hello.py")],
        "java": [shutil.which("java") or "", "-jar", str(root / "java" / "hello.jar")],
    }
    for lang, cmd in candidates.items():
        if not cmd[0]:
            results[lang] = "skipped (runtime not installed)"
            continue
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        except OSError as exc:   # e.g. Linux binary on macOS: exec format error
            results[lang] = f"skipped (cannot execute on {platform.system()}: {exc.strerror})"
            continue
        out = proc.stdout.strip()
        if proc.returncode != 0 or out != EXPECTED_OUTPUT[lang]:
            raise VerificationError(f"{lang} smoke run failed (exit {proc.returncode}): {out or proc.stderr[:200]}")
        results[lang] = f"passed: {out}"
    return results


def verify(dist: Path, run_smoke: bool) -> dict:
    report: dict = {"dist": str(dist), "checks": []}
    report["checksummed_files"] = verify_checksums(dist)
    report["checks"].append("SHA256SUMS verified")

    manifest = json.loads((dist / "manifest.json").read_text())
    archive = dist / manifest["archive"]["name"]
    if sha256_file(archive) != manifest["archive"]["sha256"] or archive.stat().st_size != manifest["archive"]["size"]:
        raise VerificationError("manifest archive checksum/size does not match the archive")
    report["checks"].append("manifest matches archive")
    report["release_id"] = manifest["release_id"]
    report["version"] = manifest["version"]

    with tempfile.TemporaryDirectory(prefix="release-verify-") as tmp:
        safe_extract(archive, Path(tmp))
        report["checks"].append("archive extracted safely")
        root = Path(tmp) / manifest["archive"]["top_level_dir"]
        if not root.is_dir():
            raise VerificationError(f"archive does not contain {manifest['archive']['top_level_dir']}/")
        for entry in manifest["files"]:
            f = root / entry["path"]
            if not f.is_file():
                raise VerificationError(f"{entry['path']} listed in manifest is missing from archive")
            if sha256_file(f) != entry["sha256"]:
                raise VerificationError(f"{entry['path']} does not match its manifest checksum")
        report["checks"].append(f"{len(manifest['files'])} files match manifest checksums")
        for rel, executable in REQUIRED.items():
            f = root / rel
            if not f.is_file():
                raise VerificationError(f"required file {rel} is missing")
            if executable and not f.stat().st_mode & 0o111:
                raise VerificationError(f"{rel} must be executable")
        junk = [str(p.relative_to(root)) for p in root.rglob("._*")]
        if junk:
            raise VerificationError(f"unexpected AppleDouble metadata files in archive: {junk}")
        report["checks"].append("required members present with correct permissions")
        report["contents"] = sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())
        if run_smoke:
            report["smoke"] = smoke(root)
            report["checks"].append("smoke run of packaged programs")
    return report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dist", default=str(REPO_ROOT / "dist"))
    p.add_argument("--smoke", action="store_true", help="execute the packaged programs")
    p.add_argument("--report", default=str(REPO_ROOT / "out" / "release-verification" / "verification.json"))
    args = p.parse_args(argv)
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        report = verify(Path(args.dist), args.smoke)
    except (VerificationError, FileNotFoundError, KeyError, json.JSONDecodeError, tarfile.TarError) as exc:
        report_path.write_text(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        print(f"ARTIFACT VERIFICATION FAILED: {exc}", file=sys.stderr)
        return EXIT_ARTIFACT_INVALID
    report["ok"] = True
    report_path.write_text(json.dumps(report, indent=2))
    print(f"Release {report['release_id']} verified:")
    for c in report["checks"]:
        print(f"  ✓ {c}")
    for lang, result in report.get("smoke", {}).items():
        print(f"    {lang:<7} {result}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
