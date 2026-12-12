"""Steps 5.1 to 5.4: the soak against a primary with a synchronous standby (`interop/soak.py --require-sync`)."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "interop"))
sys.path.insert(0, str(ROOT / "cns_interop" / "tests"))
import soak  # type: ignore[import-not-found]  # noqa: E402
from pg_cluster import Cluster, make_standby  # type: ignore[import-not-found]  # noqa: E402
from test_ledger_postgres import Proxy  # type: ignore[import-not-found]  # noqa: E402


# The test proxy drops what it receives while the link is cut, so the replication stream is broken mid-message and
# can stay stuck. When the link comes back the test ends that stream on the primary (`_restore`); the standby then
# reconnects within the retry interval set here (copied to the standby by pg_basebackup).
FAST_RECONNECT = ["wal_retrieve_retry_interval = '1s'"]


def _restore(primary: "Cluster", link: "Proxy") -> None:
    link.block.clear()
    with psycopg.connect(primary.dsn, autocommit=True, connect_timeout=2) as db:
        db.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_replication")


def _make_synchronous(primary: "Cluster") -> None:
    with psycopg.connect(primary.dsn, autocommit=True) as db:
        db.execute("ALTER SYSTEM SET synchronous_standby_names = 'standby1'")
        db.execute("SELECT pg_reload_conf()")
    _wait_synchronous(primary)


def _wait_synchronous(primary: "Cluster") -> None:
    """Until the standby streams again as the synchronous one (after a cut its stream reconnects within seconds)."""
    with psycopg.connect(primary.dsn, autocommit=True) as db:
        for _ in range(150):
            if db.execute("SELECT count(*) FROM pg_stat_replication WHERE sync_state = 'sync' "
                          "AND state = 'streaming'").fetchone()[0] == 1:
                return
            time.sleep(0.2)
    raise AssertionError("the standby never became synchronous")


class _Partitioned(soak.RemoteDatabase):
    """The primary, never crashed here; its one network fault is the replication link to the standby."""

    def __init__(self, dsn: str, link: "Proxy") -> None:
        super().__init__(dsn, ["true"], ["true"], require_sync=True)
        self.link = link

    def fault(self, name: str, on: bool) -> None:
        (self.link.block.set if on else self.link.block.clear)()


def test_a_commit_the_standby_did_not_confirm_is_never_counted_as_told(tmp_path):
    # Step 5.1. The standby's link is cut for 6 s, then restored for 1 s, over and over. A worker's COMMIT caught by a
    # cut waits past its 3 s bound, PostgreSQL answers success with a warning, and the worker must count it as
    # ambiguous, not as committed.
    primary = Cluster(config=FAST_RECONNECT, hba_replication=True).start()
    standby = None
    try:
        primary.wait_ready()
        link = Proxy(primary.port)
        standby = make_standby(primary, link.port).start()
        standby.wait_ready()
        _make_synchronous(primary)
        db = _Partitioned(primary.dsn, link)

        def flap(start: float, end: float, stop: threading.Event) -> None:
            # Only while the workers run: a cut link also stalls the soak's own setup (it creates tables) and check.
            if stop.wait(max(0.0, start - time.time())):
                return
            while time.time() < end and not stop.is_set():
                link.block.set()
                stop.wait(min(6.0, max(0.0, end - time.time())))
                _restore(primary, link)
                stop.wait(1.0)
            link.block.clear()

        # Reaching the window is chance (about 3 a minute here), so soak again, up to 4 times, until it was reached.
        # Every soak must hold every invariant, the ones that miss the window too.
        for attempt in range(4):
            _wait_synchronous(primary)
            stop = threading.Event()
            now = time.time()
            threading.Thread(target=flap, args=(now + 3.0, now + 40.0, stop), daemon=True).start()
            try:
                report = soak.run(seconds=45, workers=8, ids=40, seed=5 + attempt, server_kills=0, verbose=False, remote=db)
            finally:
                stop.set()
                _restore(primary, link)
            assert report["require_sync"] is True
            assert report["findings"] == [] and report["ok"] is True
            assert report["tally"].get("committed", 0) > 0, report["tally"]   # confirmed commits still happen
            if report["tally"].get("commit-unconfirmed", 0) > 0:
                break
        else:
            raise AssertionError(f"no commit was left unconfirmed in 4 soaks: {report['tally']}")
    finally:
        if standby is not None:
            standby.cleanup()
        primary.cleanup()


def test_require_sync_without_a_database_elsewhere_is_refused(capsys):
    import pytest
    with pytest.raises(SystemExit) as exc:
        soak.main(["--seconds", "1", "--require-sync"])
    assert exc.value.code == 2 and "--require-sync need --dsn" in capsys.readouterr().err


def test_failovers_under_load_lose_nothing_anyone_was_told():
    # Step 5.2. A primary and a synchronous standby change places at every server crash. How many crashes land in 40 s is
    # chance: the chaos loop flips a coin every 3 to 8 s, and its random stream is shared with the replacement of killed
    # workers, so the seed does not fix the count (11 local runs of seed 3 gave 2 to 5, and CI has seen 1). Two failovers
    # are needed to prove that a rebuilt standby can itself be promoted, so this soaks again, up to 3 times, until two
    # were reached. Every soak must hold every invariant, the ones that miss the count too. The negative control is in
    # the Step 5.3 test.
    sys.path.insert(0, str(ROOT / "interop"))
    import soak_failover  # type: ignore[import-not-found]
    for attempt in range(3):
        report = soak_failover.run(40, 6, 20, 3 + attempt)
        assert report["findings"] == [] and report["ok"] is True
        assert report["kills"]["server"] == report["failovers"]
        if report["failovers"] >= 2:
            break
    else:
        raise AssertionError(f"fewer than 2 failovers in 3 soaks of 40 s: {report['failovers']} in the last")
    assert report["require_sync"] is True and report["told_committed"] > 0
    assert report["effects"] == report["ledger_committed"]
    assert "NOT separate hosts" in report["setup"]


def test_the_negative_control_an_asynchronous_failover_that_loses_commits_is_reported():
    # Step 5.3. The same failovers with an ASYNCHRONOUS standby and the link cut 1.5 s before each: commits a worker was
    # told succeeded never reached the standby. The checks must say so. Losing some depends on commits landing in the
    # cut, so this soaks again, up to 3 times, until a loss was reported; a soak that misses it must find nothing else.
    sys.path.insert(0, str(ROOT / "interop"))
    import soak_failover  # type: ignore[import-not-found]
    for attempt in range(3):
        report = soak_failover.run(40, 6, 20, 3 + attempt, synchronous=False)
        assert report["failovers"] >= 1 and "require_sync" not in report
        assert "NEGATIVE CONTROL" in report["setup"]
        others = [f for f in report["findings"] if not f.startswith("DURABLE broken")]
        assert others == [], others
        if report["control_detected_loss"]:
            assert report["ok"] is False
            break
    else:
        raise AssertionError("the checks did not report a lost commit in 3 asynchronous failover soaks")
