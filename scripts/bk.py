#!/usr/bin/env python3
"""Thin wrapper around `buildkite-agent` with an explicit local fallback.

Inside a Buildkite job (BUILDKITE=true and `buildkite-agent` on PATH) every call
goes to the real agent: meta-data, artifacts, annotations and step outcomes are
stored by Buildkite.

Outside Buildkite the same calls use a *local emulation* rooted at
``out/local-buildkite/`` so the scripts are runnable on a laptop. Every local
operation prints a ``[local-mode]`` line; nothing is sent anywhere, and local
mode must never be described as a real Buildkite upload.

CLI (used by the shell step scripts):
    bk.py meta-data set KEY VALUE
    bk.py meta-data get KEY [--default VALUE]
    bk.py artifact upload PATTERN
    bk.py artifact download PATTERN DEST
    bk.py annotate --style success --context ctx < body.md
    bk.py outcome set KEY OUTCOME        (local mode only: record a demo step result)
    bk.py mode
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LOCAL_ROOT = Path(os.environ.get("BK_LOCAL_ROOT", REPO_ROOT / "out" / "local-buildkite"))
ANNOTATION_STYLES = ("success", "info", "warning", "error")


def in_buildkite() -> bool:
    return os.environ.get("BUILDKITE") == "true" and shutil.which("buildkite-agent") is not None


def _agent(*args: str, stdin: str | None = None, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["buildkite-agent", *args], input=stdin, text=True,
                          capture_output=True, check=check)


def _show(path: Path) -> str:
    """Repo-relative path for log messages when possible."""
    try:
        return str(Path(path).resolve().relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def _local(msg: str) -> None:
    print(f"[local-mode] {msg}", file=sys.stderr)


# --- meta-data ------------------------------------------------------------------
def _meta_file() -> Path:
    return LOCAL_ROOT / "meta-data.json"


def meta_data_set(key: str, value: str) -> None:
    if in_buildkite():
        _agent("meta-data", "set", key, value)
        return
    path = _meta_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(path.read_text()) if path.exists() else {}
    data[key] = value
    path.write_text(json.dumps(data, indent=2, sort_keys=True))
    _local(f"meta-data set {key}={value!r} (stored in {_show(path)})")


def meta_data_get(key: str, default: str | None = None, build: str | None = None) -> str | None:
    """``build`` reads another build's meta-data (e.g. the upstream build of a trigger)."""
    if in_buildkite():
        args = ["meta-data", "get", key] + (["--default", default] if default is not None else [])
        args += ["--build", build] if build else []
        proc = _agent(*args, check=False)
        return proc.stdout if proc.returncode == 0 else default
    if build:
        _local(f"meta-data get {key} --build {build}: local mode has a single build; using local store")
    path = _meta_file()
    data = json.loads(path.read_text()) if path.exists() else {}
    return data.get(key, default)


# --- artifacts ------------------------------------------------------------------
def artifact_upload(pattern: str) -> list[str]:
    files = sorted(f for f in glob.glob(pattern, recursive=True) if os.path.isfile(f))
    if in_buildkite():
        _agent("artifact", "upload", pattern)
        return files
    store = LOCAL_ROOT / "artifacts"
    for f in files:
        dest = store / f
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, dest)
    _local(f"artifact upload {pattern!r}: {len(files)} file(s) copied to "
           f"{_show(store)} (NOT uploaded to Buildkite)")
    return files


def artifact_download(pattern: str, dest: str, build: str | None = None) -> list[str]:
    """``build`` downloads from another build (e.g. the upstream build of a trigger)."""
    if in_buildkite():
        _agent("artifact", "download", pattern, dest, *(["--build", build] if build else []))
        return sorted(glob.glob(os.path.join(dest, pattern), recursive=True))
    store = LOCAL_ROOT / "artifacts"
    matches = sorted(p for p in store.glob(pattern) if p.is_file())
    if not matches:
        raise FileNotFoundError(f"no local artifacts match {pattern!r} in {store}")
    out = []
    for src in matches:
        target = Path(dest) / src.relative_to(store)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        out.append(str(target))
    _local(f"artifact download {pattern!r}: {len(out)} file(s) from the local store")
    return out


# --- annotations ----------------------------------------------------------------
def annotate(body: str, style: str = "info", context: str = "default", append: bool = False) -> Path | None:
    if style not in ANNOTATION_STYLES:
        raise ValueError(f"style must be one of {ANNOTATION_STYLES}")
    if in_buildkite():
        args = ["annotate", "--style", style, "--context", context] + (["--append"] if append else [])
        _agent(*args, stdin=body)
        return None
    path = LOCAL_ROOT / "annotations" / f"{context}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if append and path.exists() else "w"
    with path.open(mode) as fh:
        if mode == "w":
            fh.write(f"<!-- annotation style={style} context={context} (local-mode, not sent) -->\n")
        fh.write(body)
    _local(f"annotation [{style}] context={context} written to {_show(path)}")
    return path


# --- step outcomes --------------------------------------------------------------
def step_outcome(key: str) -> str:
    """passed | soft_failed | hard_failed | errored | neutral | unknown."""
    if in_buildkite():
        proc = _agent("step", "get", "outcome", "--step", key, check=False)
        if proc.returncode != 0:
            return "unknown"
        return proc.stdout.strip() or "unknown"
    path = LOCAL_ROOT / "outcomes.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    return data.get(key, "unknown")


def record_local_outcome(key: str, outcome: str) -> None:
    path = LOCAL_ROOT / "outcomes.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(path.read_text()) if path.exists() else {}
    data[key] = outcome
    path.write_text(json.dumps(data, indent=2, sort_keys=True))


def build_info() -> dict:
    """Build identity from Buildkite env vars, or from git when running locally."""
    def git(*args: str) -> str:
        try:
            return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True,
                                  text=True, check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return "unknown"
    env = os.environ
    return {
        "mode": "buildkite" if in_buildkite() else "local",
        "pipeline": env.get("BUILDKITE_PIPELINE_SLUG", "local-demo"),
        "build_number": env.get("BUILDKITE_BUILD_NUMBER", "local"),
        "build_url": env.get("BUILDKITE_BUILD_URL", ""),
        "commit": env.get("BUILDKITE_COMMIT") or git("rev-parse", "HEAD"),
        "branch": env.get("BUILDKITE_BRANCH") or git("rev-parse", "--abbrev-ref", "HEAD"),
        "message": env.get("BUILDKITE_MESSAGE") or git("log", "-1", "--format=%s"),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    md = sub.add_parser("meta-data")
    md_sub = md.add_subparsers(dest="action", required=True)
    s = md_sub.add_parser("set"); s.add_argument("key"); s.add_argument("value")
    g = md_sub.add_parser("get"); g.add_argument("key"); g.add_argument("--default"); g.add_argument("--build")
    art = sub.add_parser("artifact")
    art_sub = art.add_subparsers(dest="action", required=True)
    u = art_sub.add_parser("upload"); u.add_argument("pattern")
    d = art_sub.add_parser("download"); d.add_argument("pattern"); d.add_argument("dest"); d.add_argument("--build")
    an = sub.add_parser("annotate")
    an.add_argument("--style", default="info", choices=ANNOTATION_STYLES)
    an.add_argument("--context", default="default")
    an.add_argument("--append", action="store_true")
    oc = sub.add_parser("outcome")
    oc_sub = oc.add_subparsers(dest="action", required=True)
    o = oc_sub.add_parser("set"); o.add_argument("key"); o.add_argument("outcome")
    sub.add_parser("mode")
    args = p.parse_args(argv)

    if args.cmd == "mode":
        print("buildkite" if in_buildkite() else "local")
    elif args.cmd == "meta-data" and args.action == "set":
        meta_data_set(args.key, args.value)
    elif args.cmd == "meta-data":
        value = meta_data_get(args.key, args.default, args.build)
        if value is None:
            print(f"meta-data key {args.key!r} not found", file=sys.stderr)
            return 1
        print(value)
    elif args.cmd == "artifact" and args.action == "upload":
        if not artifact_upload(args.pattern):
            print(f"no files match {args.pattern!r}", file=sys.stderr)
            return 1
    elif args.cmd == "artifact":
        try:
            artifact_download(args.pattern, args.dest, args.build)
        except FileNotFoundError as exc:
            print(exc, file=sys.stderr)
            return 1
    elif args.cmd == "outcome":
        if in_buildkite():
            print("outcomes are recorded by Buildkite itself; ignoring", file=sys.stderr)
        else:
            record_local_outcome(args.key, args.outcome)
    elif args.cmd == "annotate":
        annotate(sys.stdin.read(), args.style, args.context, args.append)
    return 0


if __name__ == "__main__":
    sys.exit(main())
