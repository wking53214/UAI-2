#!/usr/bin/env python3
"""reproduce.py: check this kit, then run its conformance suite against your adapter, using nothing but the kit.

    python reproduce.py --cmd "<your adapter command>" [--out report.json]

Standard library only. It needs no file outside the folder it sits in. In order:

1. every file is checked against MANIFEST.sha256; if any file is missing or differs, it stops and runs nothing;
2. each conformance runner in the kit (contracts/*/run_conformance.py) runs against your adapter;
3. it prints a report (and writes it to --out if given): the manifest's own SHA-256, which names the exact kit, your
   Python version and platform, your adapter command, and each suite's summary as its runner gave it.

Exit status 0 only if the kit is intact and every suite passed. Send the report with your results: someone else can
rerun the same kit and adapter and compare. (In the source repository this file is contracts/reproduce_kit.py.)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List


def check_manifest(kit: Path) -> List[str]:
    """Every problem with the kit's files, or [] if each listed file is present and matches its digest."""
    manifest = kit / "MANIFEST.sha256"
    if not manifest.is_file():
        return ["MANIFEST.sha256 is missing"]
    problems = []
    for line in manifest.read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        path = kit / name
        if not path.is_file():
            problems.append(f"{name} is missing")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            problems.append(f"{name} does not match MANIFEST.sha256")
    return problems


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cmd", required=True, help="your adapter command, as each runner takes it")
    ap.add_argument("--out", help="also write the report to this file")
    opts = ap.parse_args(argv)
    kit = Path(__file__).resolve().parent
    report: Dict[str, Any] = {
        "kit": kit.name,
        "manifest_sha256": hashlib.sha256((kit / "MANIFEST.sha256").read_bytes()).hexdigest()
        if (kit / "MANIFEST.sha256").is_file() else None,
        "python": sys.version.split()[0], "platform": platform.platform(), "adapter": opts.cmd,
        "kit_problems": check_manifest(kit), "suites": {}}
    ok = not report["kit_problems"]
    if ok:
        for runner in sorted(kit.glob("contracts/*/run_conformance.py")):
            res = subprocess.run([sys.executable, "-I", str(runner), "--cmd", opts.cmd,
                                  "--suite", str(runner.with_name("conformance-suite.json")), "--json"],
                                 capture_output=True, text=True, cwd=kit, timeout=1800)
            try:
                summary: Any = json.loads(res.stdout)
            except ValueError:
                summary = {"unreadable_output": res.stdout[-2000:], "stderr": res.stderr[-2000:]}
            report["suites"][runner.parent.name] = {"exit_status": res.returncode, "summary": summary}
            ok = ok and res.returncode == 0
    report["ok"] = ok
    text = json.dumps(report, indent=1, sort_keys=True)
    print(text)
    if opts.out:
        Path(opts.out).write_text(text + "\n", encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
