#!/usr/bin/env python3
"""SIMULATED release: promote the verified artifact and write a release report.

Reads the approval-time inputs from build meta-data (set by the input step),
records which exact artifact bytes were "released", and writes
dist/release-report.md. No package registry, server or cloud API is contacted.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bk  # noqa: E402
from discover_components import REPO_ROOT  # noqa: E402


def main() -> int:
    dist = REPO_ROOT / "dist"
    manifest = json.loads((dist / "manifest.json").read_text())
    version = (bk.meta_data_get("release-version") or manifest["version"]).strip()
    channel = (bk.meta_data_get("release-channel") or "staging").strip()
    notes = (bk.meta_data_get("release-notes") or "").strip() or "(none provided)"
    info = bk.build_info()
    archive = manifest["archive"]
    report = f"""# Simulated release {version}

> SIMULATION: no external system was modified. In a real pipeline this step would
> publish the archive below (for example to an artifact registry) using credentials
> injected at runtime by the agent's secrets integration.

| field | value |
|---|---|
| version (from input step) | `{version}` |
| target environment (simulated) | `{channel}` |
| release candidate | `{manifest['release_id']}` |
| artifact | `{archive['name']}` |
| sha256 | `{archive['sha256']}` |
| commit | `{info['commit']}` |
| build | {info['pipeline']} #{info['build_number']} |
| simulated at | {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} |

## Release notes
{notes}
"""
    (dist / "release-report.md").write_text(report)
    bk.meta_data_set("released-version", version)
    bk.annotate(f"🚀 **Simulated release** `{version}` → `{channel}` · artifact `{archive['name']}` "
                f"(`{archive['sha256'][:12]}…`)\n", style="info", context="release")
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
