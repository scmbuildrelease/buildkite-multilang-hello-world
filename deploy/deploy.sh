#!/usr/bin/env bash
# Builds //cpp:hello and packages it into a Linux container image (deploy/Dockerfile).
#
# The image is Linux, so the binary must be a Linux binary:
#   - On a Linux host, Bazel builds it directly.
#   - On any other host (e.g. macOS), Bazel builds it inside a debian:bookworm container,
#     matching the debian:bookworm-slim runtime image (same glibc/libstdc++), for the
#     host's CPU architecture. A named Docker volume keeps that container's Bazel cache.
set -euo pipefail

cd "$(dirname "$0")/.."
IMAGE_NAME="${IMAGE_NAME:-bazel-hello}"
IMAGE_TAG="${IMAGE_TAG:-local}"
BUILDER_IMAGE="debian:bookworm"
BAZELISK_VERSION="v1.26.0"
BUILDER_CACHE_VOLUME="bazel-hello-linux-builder-cache"

STAGING_DIR="$(mktemp -d)"
trap 'rm -rf "${STAGING_DIR}"' EXIT

if [[ "$(uname -s)" == "Linux" ]]; then
  bazel build //cpp:hello
  install -m 0755 "$(bazel cquery --output=files //cpp:hello)" "${STAGING_DIR}/hello"
else
  echo "Host is $(uname -s): building //cpp:hello for Linux inside ${BUILDER_IMAGE}"
  # Source is mounted read-only. --symlink_prefix=/ skips the bazel-* convenience
  # symlinks and --lockfile_mode=off skips MODULE.bazel.lock updates, so Bazel
  # never writes to the source tree.
  docker run --rm \
    -v "${PWD}:/src:ro" \
    -v "${STAGING_DIR}:/out" \
    -v "${BUILDER_CACHE_VOLUME}:/root/.cache" \
    -e BAZELISK_VERSION="${BAZELISK_VERSION}" \
    -w /src \
    "${BUILDER_IMAGE}" bash -euo pipefail -c '
      apt-get update -qq
      DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
        build-essential ca-certificates curl git python3 >/dev/null
      arch="$(dpkg --print-architecture)"
      curl -fsSL -o /usr/local/bin/bazel \
        "https://github.com/bazelbuild/bazelisk/releases/download/${BAZELISK_VERSION}/bazelisk-linux-${arch}"
      chmod +x /usr/local/bin/bazel
      flags=(--symlink_prefix=/ --lockfile_mode=off --color=no --curses=no)
      bazel build "${flags[@]}" //cpp:hello
      install -m 0755 "$(bazel info "${flags[@]}" bazel-bin)/cpp/hello" /out/hello
    '
fi

docker build -f deploy/Dockerfile -t "${IMAGE_NAME}:${IMAGE_TAG}" "${STAGING_DIR}"
echo "Built ${IMAGE_NAME}:${IMAGE_TAG}"
echo "Run with: docker run --rm ${IMAGE_NAME}:${IMAGE_TAG}"
