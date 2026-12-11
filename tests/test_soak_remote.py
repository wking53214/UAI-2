"""The soak against a database it does not own (`interop/soak.py --dsn`, Steps 4.1 and 4.2).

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

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "interop"))
sys.path.insert(0, str(ROOT / "cns_interop" / "tests"))
import soak  # type: ignore[import-not-found]  # noqa: E402
from pg_cluster import Cluster  # type: ignore[import-not-found]  # noqa: E402


def _as_owner(cmd: str) -> list:
    return ["su", "postgres", "-c", cmd] if os.geteuid() == 0 else shlex.split(cmd)


def _recorder(log: Path, line: str) -> list:
    return [sys.executable, "-c", f"open({str(log)!r}, 'a').write({line + chr(10)!r})"]


def test_owed_network_faults_are_injected_in_the_extension_not_left_to_chance(tmp_path):
    # Step 4.9: the planned length is 1 s, so every fault is owed. Left to chance (one event in five) three faults
    # rarely fit in the 40 s cap; injected when owed, they always do.
    cluster = Cluster().start()
    try:
        cluster.wait_ready()
        faults_log = tmp_path / "faults.log"
        remote = soak.RemoteDatabase(
            cluster.dsn,
            _as_owner(f"{cluster.bin}/pg_ctl -D {cluster.dir} -m immediate -w stop"),
            _as_owner(f"{cluster.bin}/pg_ctl -D {cluster.dir} -l {cluster.dir}/log -w -t 30 start"),
            {"cut": {"on": _recorder(faults_log, "on cut"), "off": _recorder(faults_log, "off cut")}})
        report = soak.run(seconds=1, workers=2, ids=4, seed=11, verbose=False, remote=remote,
                          min_net_faults=3, max_extend_s=40)
    finally:
        cluster.cleanup()
    assert report["findings"] == [] and report["ok"] is True
    assert report["kills"].get("net:cut", 0) >= 3, report["kills"]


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
        report = soak.run(seconds=30, workers=6, ids=6, seed=7, verbose=False, remote=remote, min_net_faults=2)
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
    assert injected >= 2 and len(lines) == 2 * injected + 2              # extended until two faults were injected
    for on, off in zip(lines[0:-2:2], lines[1:-2:2]):               # every fault switched on is switched off before the next
        assert on.startswith("on ") and off == "off " + on[3:]
    assert sorted(lines[-2:]) == ["off blackhole", "off cut"]       # and at the end every fault is switched off once more


@pytest.mark.parametrize("extra, why", [
    (["--mid-commit", "0.1"], "--mid-commit kills a backend by its process id"),
    (["--state-dir", "{tmp}/state"], "--state-dir is not supported with --dsn"),
    ([], "--dsn needs --db-kill-cmd and --db-start-cmd"),
])
def test_settings_that_would_silently_do_nothing_against_a_database_elsewhere_are_refused(tmp_path, capsys, extra, why):
    """Step 4.2. The mid-commit cut signals a process on this machine, so against a server elsewhere it would quietly not
    happen; resuming a run on a database the soak does not own is not designed. Both stop the run before anything starts."""
    base = ["--seconds", "1", "--dsn", "host=127.0.0.1 port=1 user=postgres dbname=postgres"]
    cmds = ["--db-kill-cmd", "true", "--db-start-cmd", "true"] if extra else []
    with pytest.raises(SystemExit) as exc:
        soak.main(base + cmds + [a.replace("{tmp}", str(tmp_path)) for a in extra])
    assert exc.value.code == 2 and why in capsys.readouterr().err
    with pytest.raises(ValueError):
        soak.run(seconds=1, verbose=False, mid_commit=0.1, remote=soak.RemoteDatabase("host=127.0.0.1", ["true"], ["true"]))


def test_the_remote_settings_are_refused_without_dsn_and_a_malformed_fault_file_is_refused(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        soak.main(["--seconds", "1", "--db-kill-cmd", "true"])
    assert exc.value.code == 2 and "need --dsn" in capsys.readouterr().err
    bad = tmp_path / "faults.json"
    bad.write_text(json.dumps({"cut": {"on": "ip link set vh0 down", "off": ["ip", "link", "set", "vh0", "up"]}}))
    with pytest.raises(SystemExit) as exc:
        soak.main(["--seconds", "1", "--dsn", "host=127.0.0.1", "--db-kill-cmd", "true", "--db-start-cmd", "true",
                   "--net-faults", str(bad)])
    assert exc.value.code == 2 and "'cut' must be" in capsys.readouterr().err


def test_a_short_run_that_has_not_crashed_the_server_is_owed_a_crash_not_left_to_chance():
    # Step 6.5. Seed 10's first chaos event is a worker kill, and a 5 s run has room for at most that one event (none on a
    # machine slow to start the workers), so before this step the run ended without ever crashing the server and still
    # reported success.
    report = soak.run(seconds=5, workers=6, ids=6, seed=10, verbose=False)
    assert report["findings"] == [] and report["ok"] is True
    assert report["kills"]["server"] >= 1
    assert report["extended_seconds"] > 0
