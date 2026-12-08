#!/usr/bin/env python3
"""Static validation for Buildkite pipeline files.

This is a *local, static* check. It parses each file with a real YAML parser
(PyYAML) and enforces the structural rules Buildkite applies at upload time
plus this repository's policies:

  * every step has exactly one type and only attributes valid for that type;
  * step keys are unique and well-formed; depends_on targets exist; no cycles;
  * command steps declare timeout_in_minutes;
  * plugins are pinned to a version (``name#vX.Y.Z`` or a commit SHA);
  * retry rules are bounded (no wildcard "retry everything" policies);
  * concurrency and concurrency_group are used together;
  * matrix placeholders reference declared dimensions;
  * no literal secrets in env blocks or anywhere in the file.

If the real ``buildkite-agent`` binary is on PATH, ``--agent-dry-run`` also runs
``buildkite-agent pipeline upload --dry-run`` for an authoritative parse. When
the binary is absent that check is reported as SKIPPED, never as passed.

Usage:
    python3 scripts/validate_pipeline.py .buildkite/pipeline.yml out/pipeline/generated.yml
    python3 scripts/validate_pipeline.py --json-report out/pipeline/validation.json FILE...
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover - exercised only on misconfigured machines
    sys.exit("PyYAML is required: run `make venv` (installs requirements-dev.txt into .venv)")

COMMON = {"key", "if", "depends_on", "allow_dependency_failure", "branches", "type", "label", "name",
          "identifier", "id"}
STEP_ATTRIBUTES = {
    "command": COMMON | {
        "command", "commands", "agents", "artifact_paths", "cancel_on_build_failing", "concurrency",
        "concurrency_group", "concurrency_method", "env", "if_changed", "matrix", "notify",
        "parallelism", "plugins", "priority", "retry", "signature", "skip", "soft_fail",
        "timeout_in_minutes", "secrets", "cache", "image",
    },
    "wait": COMMON | {"wait", "continue_on_failure"},
    "block": COMMON | {"block", "prompt", "fields", "blocked_state", "allowed_teams"},
    "input": COMMON | {"input", "prompt", "fields", "allowed_teams"},
    "trigger": COMMON | {"trigger", "async", "build", "skip", "soft_fail"},
    "group": COMMON | {"group", "steps", "notify", "skip"},
}
TOP_LEVEL = {"steps", "env", "agents", "notify", "image", "secrets", "priority", "cache"}
KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]*$")
PINNED_PLUGIN_RE = re.compile(r"#(v\d+\.\d+\.\d+([.\-][0-9A-Za-z.]+)?|[0-9a-f]{40})$")
SECRETISH_NAME = re.compile(r"(TOKEN|SECRET|PASSWORD|PASSWD|PRIVATE_KEY|API_KEY|ACCESS_KEY)", re.I)
SECRET_PATTERNS = [
    (re.compile(r"AKIA[0-9A-Z]{16}"), "AWS access key id"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private key"),
    (re.compile(r"xox[abpr]-[0-9A-Za-z-]{10,}"), "Slack token"),
    (re.compile(r"gh[pousr]_[0-9A-Za-z]{36}"), "GitHub token"),
    (re.compile(r"bkua_[0-9a-f]{40}"), "Buildkite API token"),
]
MATRIX_REF = re.compile(r"\{\{\s*matrix(?:\.([A-Za-z0-9_]+))?\s*\}\}")
INTERPOLATION_ONLY = re.compile(r"^\$\{?[A-Za-z_][A-Za-z0-9_]*(:?-[^}]*)?\}?$")
MAX_RETRY_LIMIT = 10


@dataclass
class Result:
    path: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stats: dict = field(default_factory=dict)
    agent_dry_run: str = "not requested"

    @property
    def ok(self) -> bool:
        return not self.errors


def step_type(step) -> str | None:
    if isinstance(step, str):
        return {"wait": "wait", "block": "block", "input": "input"}.get(step)
    if not isinstance(step, dict):
        return None
    explicit = step.get("type")
    if explicit in STEP_ATTRIBUTES:
        return explicit
    found = [t for t in ("group", "trigger", "block", "input", "wait") if t in step]
    if "command" in step or "commands" in step or "plugins" in step:
        found.append("command")
    return found[0] if len(found) == 1 else None


def _as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _dep_keys(step: dict) -> list[str]:
    deps = []
    for dep in _as_list(step.get("depends_on")):
        if isinstance(dep, dict):
            dep = dep.get("step")
        if dep:
            deps.append(str(dep))
    return deps


class Validator:
    def __init__(self, path: str, document, external_keys: set[str]):
        self.r = Result(path)
        self.doc = document
        self.keys: dict[str, str] = {}
        self.graph: dict[str, list[str]] = {}
        self.external_keys = external_keys
        self.counts = {"steps": 0, "command": 0, "wait": 0, "block": 0, "input": 0,
                       "trigger": 0, "group": 0, "matrix_jobs": 0, "parallel_jobs": 0}

    def err(self, where: str, msg: str) -> None:
        self.r.errors.append(f"{where}: {msg}")

    def warn(self, where: str, msg: str) -> None:
        self.r.warnings.append(f"{where}: {msg}")

    def run(self) -> Result:
        doc = self.doc
        if isinstance(doc, list):
            steps = doc
        elif isinstance(doc, dict):
            for k in doc:
                if k not in TOP_LEVEL:
                    self.err("top-level", f"unknown attribute {k!r}")
            steps = doc.get("steps")
            self._check_env("top-level env", doc.get("env"))
        else:
            self.err("document", "pipeline must be a mapping with `steps` or a list of steps")
            return self.r
        if not isinstance(steps, list) or not steps:
            self.err("document", "`steps` must be a non-empty list")
            return self.r
        for i, step in enumerate(steps):
            self._step(step, f"steps[{i}]", in_group=False)
        self._check_dependencies()
        self.r.stats = dict(self.counts, keys=len(self.keys))
        return self.r

    def _step(self, step, where: str, in_group: bool) -> None:
        kind = step_type(step)
        if kind is None:
            self.err(where, "cannot determine step type (exactly one of command/wait/block/input/trigger/group)")
            return
        self.counts["steps"] += 1
        self.counts[kind] += 1
        if isinstance(step, str):
            return
        name = step.get("key") or step.get("label") or step.get(kind) or where
        where = f"{where} ({name})"
        for attr in step:
            if attr not in STEP_ATTRIBUTES[kind]:
                self.err(where, f"attribute {attr!r} is not valid on a {kind} step")
        key = step.get("key") or step.get("identifier") or step.get("id")
        if key is not None:
            key = str(key)
            if not KEY_RE.match(key) or key.isdigit():
                self.err(where, f"invalid key {key!r}")
            if key in self.keys:
                self.err(where, f"duplicate key {key!r} (also at {self.keys[key]})")
            self.keys[key] = where
            self.graph[key] = _dep_keys(step)
        elif kind in ("block", "input", "group"):
            self.warn(where, f"{kind} steps should have a stable key so other steps can depend on them")
        self._dangling_deps(step, where)
        if "branches" in step and "if" in step:
            self.err(where, "`branches` and `if` cannot be combined on one step")
        getattr(self, f"_check_{kind}")(step, where, in_group)

    def _dangling_deps(self, step: dict, where: str) -> None:
        self._pending = getattr(self, "_pending", [])
        for dep in _dep_keys(step):
            self._pending.append((where, dep))

    def _check_dependencies(self) -> None:
        for where, dep in getattr(self, "_pending", []):
            if dep not in self.keys and dep not in self.external_keys:
                self.err(where, f"depends_on {dep!r} does not match any step key")
        # Cycle detection (DFS, white/grey/black).
        state: dict[str, int] = {}

        def visit(node: str, stack: list[str]) -> None:
            state[node] = 1
            for nxt in self.graph.get(node, []):
                if nxt not in self.graph:
                    continue
                if state.get(nxt) == 1:
                    self.err("dependencies", "cycle: " + " -> ".join(stack + [node, nxt]))
                elif state.get(nxt) is None:
                    visit(nxt, stack + [node])
            state[node] = 2

        for node in self.graph:
            if node not in state:
                visit(node, [])

    # -- per-type checks -------------------------------------------------------
    def _check_group(self, step, where, in_group):
        if in_group:
            self.err(where, "groups cannot be nested")
        children = step.get("steps")
        if not isinstance(children, list) or not children:
            self.err(where, "group needs a non-empty `steps` list")
            return
        for i, child in enumerate(children):
            self._step(child, f"{where}.steps[{i}]", in_group=True)

    def _check_wait(self, step, where, in_group):
        pass

    def _check_fields(self, step, where):
        seen = set()
        for f in _as_list(step.get("fields")):
            k = f.get("key") if isinstance(f, dict) else None
            if not k:
                self.err(where, "every field needs a `key` (it becomes the meta-data key)")
            elif k in seen:
                self.err(where, f"duplicate field key {k!r}")
            seen.add(k)
            if isinstance(f, dict) and "select" in f and not f.get("options"):
                self.err(where, f"select field {k!r} needs options")
            if isinstance(f, dict) and "format" in f:
                try:
                    re.compile(f["format"])
                except re.error as exc:
                    self.err(where, f"field {k!r} has invalid format regex: {exc}")

    def _check_block(self, step, where, in_group):
        self._check_fields(step, where)
        if step.get("blocked_state", "passed") not in ("passed", "failed", "running"):
            self.err(where, "blocked_state must be passed, failed or running")

    def _check_input(self, step, where, in_group):
        self._check_fields(step, where)
        if not step.get("fields"):
            self.warn(where, "input step without fields collects nothing")

    def _check_trigger(self, step, where, in_group):
        slug = step.get("trigger")
        if not isinstance(slug, str) or not re.match(r"^([a-z0-9][a-z0-9\-]*|\$\{?[A-Za-z_][^}]*\}?)$", slug):
            self.err(where, f"trigger must be a pipeline slug, got {slug!r}")
        build = step.get("build", {})
        if not isinstance(build, dict):
            self.err(where, "trigger `build` must be a mapping")
            return
        for k in build:
            if k not in {"message", "commit", "branch", "env", "meta_data", "label"}:
                self.err(where, f"unknown trigger build attribute {k!r}")
        self._check_env(where + " build.env", build.get("env"))

    def _check_command(self, step, where, in_group):
        if "timeout_in_minutes" not in step:
            self.err(where, "command steps must set timeout_in_minutes")
        elif not isinstance(step["timeout_in_minutes"], int) or step["timeout_in_minutes"] <= 0:
            self.err(where, "timeout_in_minutes must be a positive integer")
        if ("concurrency" in step) != ("concurrency_group" in step):
            self.err(where, "concurrency and concurrency_group must be set together")
        if "concurrency" in step and (not isinstance(step["concurrency"], int) or step["concurrency"] < 1):
            self.err(where, "concurrency must be a positive integer")
        if step.get("concurrency_method", "ordered") not in ("ordered", "eager"):
            self.err(where, "concurrency_method must be ordered or eager")
        par = step.get("parallelism")
        if par is not None:
            if not isinstance(par, int) or par < 1:
                self.err(where, "parallelism must be a positive integer")
            else:
                self.counts["parallel_jobs"] += par
        self._check_env(where + " env", step.get("env"))
        self._check_plugins(step, where)
        self._check_retry(step.get("retry"), where)
        self._check_matrix(step, where)
        for cmd in _as_list(step.get("command")) + _as_list(step.get("commands")):
            if not isinstance(cmd, str) or not cmd.strip():
                self.err(where, "command entries must be non-empty strings")
            elif re.search(r"(?<!\$)\$[A-Za-z_]", cmd):
                self.warn(where, "`$VAR` in a command is interpolated at upload time; use `$$VAR` for runtime")
        top_agents = self.doc.get("agents") if isinstance(self.doc, dict) else None
        if not step.get("agents") and not top_agents:
            self.warn(where, "no agents; the job will target the cluster's default queue")

    def _check_plugins(self, step, where):
        for plugin in _as_list(step.get("plugins")):
            refs = plugin.keys() if isinstance(plugin, dict) else [plugin]
            for ref in refs:
                if not PINNED_PLUGIN_RE.search(str(ref)):
                    self.err(where, f"plugin {ref!r} is not pinned to a version tag or commit SHA")

    def _check_retry(self, retry, where):
        if not retry:
            return
        auto = retry.get("automatic")
        if auto is True:
            self.err(where, "`retry.automatic: true` retries every failure; list exit statuses instead")
            return
        for rule in _as_list(auto):
            if not isinstance(rule, dict):
                continue
            limit = rule.get("limit", 2)
            if not isinstance(limit, int) or not 1 <= limit <= MAX_RETRY_LIMIT:
                self.err(where, f"retry limit must be 1..{MAX_RETRY_LIMIT}, got {limit!r}")
            if rule.get("exit_status") == "*" and "signal_reason" not in rule:
                self.err(where, "wildcard exit_status retries would hide genuine failures")

    def _check_matrix(self, step, where):
        matrix = step.get("matrix")
        text = json.dumps({k: step.get(k) for k in ("label", "command", "commands", "env", "plugins")})
        refs = MATRIX_REF.findall(text)
        if matrix is None:
            if refs:
                self.err(where, "uses {{matrix}} placeholders but defines no matrix")
            return
        if isinstance(matrix, list):
            dims, jobs = {"": matrix}, len(matrix)
        else:
            setup = matrix.get("setup", {})
            dims = setup if isinstance(setup, dict) else {"": setup}
            jobs = 1
            for values in dims.values():
                jobs *= len(values)
            for adj in _as_list(matrix.get("adjustments")):
                w = adj.get("with", {})
                if isinstance(w, dict):
                    unknown = set(w) - set(dims)
                    if unknown:
                        self.err(where, f"matrix adjustment uses undeclared dimensions {sorted(unknown)}")
                    in_setup = all(w.get(d) in dims[d] for d in dims if d in w)
                    if not in_setup and set(w) != set(dims):
                        self.err(where, "a matrix adjustment adding a combination must set every dimension")
                    if not in_setup and not adj.get("skip"):
                        jobs += 1
                    elif adj.get("skip") and in_setup:
                        jobs -= 1
        for ref in refs:
            if ref and ref not in dims:
                self.err(where, f"placeholder {{{{matrix.{ref}}}}} has no matching dimension")
        self.counts["matrix_jobs"] += jobs

    def _check_env(self, where, env):
        if env is None:
            return
        if not isinstance(env, dict):
            self.err(where, "env must be a mapping")
            return
        for k, v in env.items():
            if SECRETISH_NAME.search(str(k)) and v not in (None, "") and not INTERPOLATION_ONLY.match(str(v)):
                self.err(where, f"{k} looks like a secret with a literal value; inject it at runtime instead")


def scan_for_secrets(path: str, text: str, result: Result) -> None:
    for pattern, label in SECRET_PATTERNS:
        if pattern.search(text):
            result.errors.append(f"{path}: contains what looks like a {label}")


def agent_dry_run(path: str) -> str:
    agent = shutil.which("buildkite-agent")
    if not agent:
        return "SKIPPED (buildkite-agent not installed; static validation only)"
    proc = subprocess.run([agent, "pipeline", "upload", "--dry-run", path],
                          capture_output=True, text=True)
    if proc.returncode == 0:
        return "PASSED (buildkite-agent pipeline upload --dry-run)"
    return f"FAILED: {proc.stderr.strip()[:500]}"


def validate_file(path: str, external_keys: set[str], run_agent: bool = False) -> Result:
    text = Path(path).read_text()
    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        r = Result(path)
        r.errors.append(f"YAML parse error: {exc}")
        return r
    result = Validator(path, document, external_keys).run()
    scan_for_secrets(path, text, result)
    if run_agent:
        result.agent_dry_run = agent_dry_run(path)
        if result.agent_dry_run.startswith("FAILED"):
            result.errors.append(result.agent_dry_run)
    return result


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", nargs="+")
    p.add_argument("--external-key", action="append", default=[],
                   help="step key defined in another upload (e.g. the bootstrap pipeline)")
    p.add_argument("--agent-dry-run", action="store_true",
                   help="also run `buildkite-agent pipeline upload --dry-run` when available")
    p.add_argument("--json-report", help="write machine-readable results here")
    p.add_argument("--strict", action="store_true", help="treat warnings as errors")
    args = p.parse_args(argv)

    results = [validate_file(f, set(args.external_key), args.agent_dry_run) for f in args.files]
    failed = False
    for r in results:
        status = "OK" if r.ok and not (args.strict and r.warnings) else "FAIL"
        failed |= status == "FAIL"
        s = r.stats
        summary = (f"{s.get('steps', 0)} steps, {s.get('keys', 0)} keys, {s.get('command', 0)} command, "
                   f"{s.get('group', 0)} group, {s.get('block', 0) + s.get('input', 0)} block/input, "
                   f"{s.get('trigger', 0)} trigger, {s.get('matrix_jobs', 0)} matrix jobs") if s else ""
        print(f"[{status}] {r.path}  {summary}")
        for e in r.errors:
            print(f"    error:   {e}")
        for w in r.warnings:
            print(f"    warning: {w}")
        if args.agent_dry_run:
            print(f"    buildkite-agent dry-run: {r.agent_dry_run}")
    if args.json_report:
        Path(args.json_report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json_report).write_text(json.dumps([r.__dict__ | {"ok": r.ok} for r in results], indent=2))
    print(f"\n{len(results)} file(s) checked, {sum(not r.ok for r in results)} with errors")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
