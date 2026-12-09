"""Step 4.3: the soak with PostgreSQL on its own network stack (`interop/soak_netns.py`).

It needs root, `ip` and `iptables`. Here it runs as root directly; on a CI runner it runs through `sudo -n`, which GitHub's
runners allow. Where neither works this test fails and says why: the repository allows no skips.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[1] / "interop" / "soak_netns.py"


def test_a_soak_across_a_network_namespace_with_cuts_and_blackholes_holds_every_invariant_and_cleans_up(tmp_path):
    out = tmp_path / "report.json"
    cmd = [sys.executable, str(RUNNER), "--seconds", "30", "--workers", "6", "--ids", "10", "--seed", "3",
           "--min-net-faults", "2", "--out", str(out)]
    if os.geteuid() != 0:
        cmd = ["sudo", "-n", *cmd]
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0 and out.exists(), (
        f"the namespace soak did not run (exit {done.returncode}); it needs root or passwordless sudo, `ip` and `iptables`:\n"
        f"{done.stderr[-2000:]}")
    report = json.loads(out.read_text())
    assert report["findings"] == [] and report["ok"] is True
    assert report["effects"] > 0 and report["effects"] == report["ledger_committed"]
    assert report["database"]["host"].startswith("10.231.")       # reached over the cable, not over loopback
    assert report["kills"]["server"] > 0
    # When a fault is injected is chance, and one CI run injected none in 30 s: the run is extended (up to a cap) until two were.
    assert sum(v for k, v in report["kills"].items() if k.startswith("net:")) >= 2, report["kills"]
    assert "NOT separate hosts" in report["setup"]                   # the report labels itself
    left = subprocess.run((["sudo", "-n"] if os.geteuid() != 0 else []) + ["ip", "netns", "list"],
                          capture_output=True, text=True).stdout
    assert "uaisoak" not in left, f"a namespace was left behind: {left}"


def _run(tmp_path, *extra: str):
    out = tmp_path / "report.json"
    cmd = [sys.executable, str(RUNNER), "--seconds", "10", "--workers", "4", "--ids", "10", "--seed", "3", *extra, "--out", str(out)]
    if os.geteuid() != 0:
        cmd = ["sudo", "-n", *cmd]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=300), out


def test_added_delay_and_loss_are_applied_for_the_whole_run_or_the_run_refuses_to_start(tmp_path):
    """Step 4.7. Where the kernel has netem the run is slow and lossy, says so, and shows the impairment survived every cable
    cut. Where it has not, the run stops before anything starts: it never runs unimpaired under an impaired label."""
    done, out = _run(tmp_path, "--net-delay-ms", "5", "--net-loss-pct", "1", "--min-net-faults", "2")
    if done.returncode == 3:
        assert "cannot add delay or loss" in done.stderr and not out.exists()
        return
    assert done.returncode == 0, done.stderr[-2000:]
    report = json.loads(out.read_text())
    assert report["ok"] is True and report["findings"] == []
    assert "added delay 5 ms and packet loss 1 percent each way" in report["setup"]
    assert report["netem_at_end"] is True


def test_an_impossible_delay_or_loss_is_refused():
    done = subprocess.run([sys.executable, str(RUNNER), "--net-loss-pct", "80"], capture_output=True, text=True, timeout=60)
    assert done.returncode != 0 and "out of range" in done.stderr   # checked before anything else, root or not
