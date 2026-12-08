#!/usr/bin/env bash
# Package a real release into a scratch dir, flip one byte of the archive, and
# verify it. Verification must fail with exit 65 (EX_DATAERR, never retried).
source "$(dirname "$0")/lib.sh"
scratch="$(mktemp -d)"
trap 'rm -rf "${scratch}"' EXIT
bazel build "${BAZEL_CI_FLAGS[@]}" //:release_bundle
"${PY}" scripts/package_release.py --bundle bazel-bin/release_bundle.tar.gz --version 0.0.0-tamper-demo \
  --out "${scratch}/dist" --no-meta-data
"${PY}" - "${scratch}/dist" <<'PY'
import pathlib, sys
archive = next(pathlib.Path(sys.argv[1]).glob("*.tar.gz"))
data = bytearray(archive.read_bytes()); data[len(data) // 2] ^= 0xFF; archive.write_bytes(bytes(data))
print(f"tampered with {archive.name}")
PY
section_open ":rotating_light: Verifying tampered artifact (expected to fail with exit 65)"
"${PY}" scripts/verify_release.py --dist "${scratch}/dist" --report out/failure-demo/tampered-verification.json
