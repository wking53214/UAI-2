"""The soak against a database it does not own (`interop/soak.py --dsn`, Step 4.1).

The database here is a throwaway cluster on this machine, started by the test, so the run works anywhere the other soak
tests do; `interop/soak_netns.py` puts it on its own network stack. What is shown: the soak starts no database of its own,
crashes and restarts the one it is given with the operator's commands, switches network faults on and always off again, keeps
every invariant, and never writes the address's password into its report.
"""

from __future__ import annotations

import json
import os
import shlex
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "interop"))
sys.path.insert(0, str(ROOT / "cns_interop" / "tests"))
import soak  # type: ignore[import-not-found]  # noqa: E402
from pg_cluster import Cluster  # type: ignore[import-not-found]  # noqa: E402


def _as_owner(cmd: str) -> list:
    return ["su", "postgres", "-c", cmd] if os.geteuid() == 0 else shlex.split(cmd)


def _recorder(log: Path, line: str) -> list:
    return [sys.executable, "-c", f"open({str(log)!r}, 'a').write({line + chr(10)!r})"]


def test_a_soak_against_a_database_it_does_not_own_holds_every_invariant_through_crashes_and_network_faults(tmp_path):
    cluster = Cluster().start()
    try:
        cluster.wait_ready()
        faults_log = tmp_path / "faults.log"
        remote = soak.RemoteDatabase(
            cluster.dsn + " password=not-a-real-secret",
            _as_owner(f"{cluster.bin}/pg_ctl -D {cluster.dir} -m immediate -w stop"),
            _as_owner(f"{cluster.bin}/pg_ctl -D {cluster.dir} -l {cluster.dir}/log -w -t 30 start"),
            {"cut": {"on": _recorder(faults_log, "on cut"), "off": _recorder(faults_log, "off cut")},
             "blackhole": {"on": _recorder(faults_log, "on blackhole"), "off": _recorder(faults_log, "off blackhole")}})
        report = soak.run(seconds=30, workers=6, ids=6, seed=7, verbose=False, remote=remote)
        server_log = Path(cluster.dir, "log").read_text(errors="replace")
    finally:
        cluster.cleanup()
    assert report["findings"] == [], report["findings"]
    assert report["ok"] is True and report["effects"] > 0
    assert report["effects"] == report["ledger_committed"]
    assert report["kills"]["server"] > 0
    # The operator's commands really crashed it: the server itself recorded one crash recovery per kill.
    assert server_log.count("not properly shut down; automatic recovery in progress") == report["kills"]["server"]
    assert report["database"] == {"host": "127.0.0.1", "port": str(cluster.port), "net_faults": ["blackhole", "cut"]}
    assert "not-a-real-secret" not in json.dumps(report)
    lines = faults_log.read_text().splitlines()
    injected = sum(v for k, v in report["kills"].items() if k.startswith("net:"))
    assert injected > 0 and len(lines) == 2 * injected + 2
    for on, off in zip(lines[0:-2:2], lines[1:-2:2]):               # every fault switched on is switched off before the next
        assert on.startswith("on ") and off == "off " + on[3:]
    assert sorted(lines[-2:]) == ["off blackhole", "off cut"]       # and at the end every fault is switched off once more
