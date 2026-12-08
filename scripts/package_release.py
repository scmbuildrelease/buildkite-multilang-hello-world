#!/usr/bin/env python3
"""Turn Bazel's //:release_bundle into a versioned, checksummed release.

Outputs (in --out, default dist/):
    buildkite-showcase-<version>.tar.gz   deterministic archive (sorted entries,
                                          normalised owner/mtime, gzip mtime=0)
    manifest.json                         build identity + per-file SHA-256
    SHA256SUMS                            `shasum -a 256 -c` compatible

The archive is repacked from the Bazel output so the same inputs always produce
byte-identical bytes regardless of the host's tar implementation.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bk  # noqa: E402
from discover_components import REPO_ROOT, discover  # noqa: E402

PRODUCT = "buildkite-showcase"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def source_date_epoch() -> int:
    """Reproducible timestamp: SOURCE_DATE_EPOCH, else the commit time, else 0."""
    if os.environ.get("SOURCE_DATE_EPOCH", "").isdigit():
        return int(os.environ["SOURCE_DATE_EPOCH"])
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%ct"], cwd=REPO_ROOT,
                             capture_output=True, text=True, check=True).stdout.strip()
        return int(out)
    except (OSError, subprocess.CalledProcessError, ValueError):
        return 0


def read_bundle(bundle: Path) -> list[tuple[str, bytes, int]]:
    """Return (relative_path, content, mode) for every regular file in the Bazel bundle."""
    entries = []
    with tarfile.open(bundle, "r:gz") as tar:
        for m in tar.getmembers():
            if not m.isfile():
                continue
            rel = m.name.split("/", 1)[1] if "/" in m.name else m.name   # drop "release_bundle/"
            data = tar.extractfile(m).read()
            entries.append((rel, data, 0o755 if m.mode & 0o111 else 0o644))
    if not entries:
        raise SystemExit(f"{bundle} contains no files")
    return sorted(entries)


def write_archive(entries, archive: Path, top: str, mtime: int) -> None:
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        dirs = sorted({str(Path(rel).parent) for rel, _, _ in entries} - {"."})
        for d in [""] + dirs:
            info = tarfile.TarInfo(f"{top}/{d}".rstrip("/"))
            info.type, info.mode, info.mtime = tarfile.DIRTYPE, 0o755, mtime
            tar.addfile(info)
        for rel, data, mode in entries:
            info = tarfile.TarInfo(f"{top}/{rel}")
            info.size, info.mode, info.mtime = len(data), mode, mtime
            tar.addfile(info, io.BytesIO(data))
    with archive.open("wb") as fh, gzip.GzipFile(fileobj=fh, mode="wb", mtime=0, filename="") as gz:
        gz.write(raw.getvalue())


def resolve_version(explicit: str | None, commit: str) -> str:
    if explicit:
        return explicit
    from_meta = bk.meta_data_get("release-version")
    if from_meta:
        return from_meta.strip()
    if os.environ.get("RELEASE_VERSION"):
        return os.environ["RELEASE_VERSION"]
    return f"0.0.0-dev.{commit[:7]}"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--bundle", default=str(REPO_ROOT / "bazel-bin" / "release_bundle.tar.gz"))
    p.add_argument("--version")
    p.add_argument("--out", default=str(REPO_ROOT / "dist"))
    p.add_argument("--no-meta-data", action="store_true", help="do not record meta-data")
    args = p.parse_args(argv)

    bundle = Path(args.bundle)
    if not bundle.is_file() or bundle.stat().st_size == 0:
        print(f"release bundle not found or empty: {bundle} (run `bazel build //:release_bundle`)",
              file=sys.stderr)
        return 1
    info = bk.build_info()
    version = resolve_version(args.version, info["commit"])
    release_id = f"{version}+build.{info['build_number']}.{info['commit'][:7]}"
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for stale in out.glob(f"{PRODUCT}-*.tar.gz"):
        stale.unlink()

    entries = read_bundle(bundle)
    top = f"{PRODUCT}-{version}"
    archive = out / f"{top}.tar.gz"
    mtime = source_date_epoch()
    write_archive(entries, archive, top, mtime)

    manifest = {
        "schema": 1,
        "product": PRODUCT,
        "version": version,
        "release_id": release_id,
        "source": {k: info[k] for k in ("commit", "branch")},
        "build": {k: info[k] for k in ("mode", "pipeline", "build_number", "build_url")},
        "source_date_epoch": mtime,
        "bazel_version": (REPO_ROOT / ".bazelversion").read_text().strip(),
        "components": [c.name for c in discover()],
        "archive": {"name": archive.name, "sha256": sha256_file(archive), "size": archive.stat().st_size,
                    "top_level_dir": top},
        "files": [{"path": rel, "sha256": sha256_bytes(data), "size": len(data), "mode": oct(mode)}
                  for rel, data, mode in entries],
    }
    manifest_path = out / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")

    sums = [f"{sha256_file(f)}  {f.name}" for f in (archive, manifest_path)]
    (out / "SHA256SUMS").write_text("\n".join(sums) + "\n")

    if not args.no_meta_data:
        bk.meta_data_set("release-id", release_id)
        bk.meta_data_set("release-artifact", archive.name)

    print(f"Packaged {release_id}")
    for line in sums:
        print(f"  {line}")
    print(f"  {len(entries)} files in archive; manifest at {manifest_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
