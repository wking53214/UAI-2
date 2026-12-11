"""Steps 6.1 and 6.2: the soak against two PostgreSQL servers run by Patroni (`interop/soak_patroni.py`).

It needs Patroni and etcd (`apt-get install patroni etcd-server`; CI installs them). Where they are missing these tests fail
and say so: the repository allows no skips.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "interop"))
import soak_patroni  # type: ignore[import-not-found]  # noqa: E402


def _needs_patroni() -> None:
    missing = [tool for tool in ("patroni", "etcd") if shutil.which(tool) is None]
    assert not missing, f"not installed: {missing}; apt-get install patroni etcd-server"


def test_patroni_fails_over_after_the_primary_node_dies_and_nothing_anyone_was_told_is_lost():
    # Step 6.1, `crash`: the primary's Patroni and PostgreSQL are killed; Patroni on the other node takes the lease and
    # promotes; the dead node is started again and must rejoin as the synchronous standby (the run waits for that).
    _needs_patroni()
    report = soak_patroni.run(50, 6, 20, 3, kinds=("crash",))
    assert report["findings"] == [] and report["ok"] is True
    assert report["failovers"]["crash"] >= 1 and report["failovers"]["zombie"] == 0
    assert report["require_sync"] is True and report["told_committed"] > 0
    assert "NOT separate hosts" in report["setup"]


def test_a_zombie_primary_fences_itself_and_nothing_anyone_was_told_is_lost():
    # Step 6.1, `zombie`: the primary is cut off from etcd and the other node but the workers can still reach it. It must
    # stop accepting writes (the run waits for that), the other node is promoted, and after the cut heals the zombie must
    # rejoin as the standby, never as a second primary (the run waits for that too).
    _needs_patroni()
    report = soak_patroni.run(50, 6, 20, 3, kinds=("zombie",))
    assert report["findings"] == [] and report["ok"] is True
    assert report["failovers"]["zombie"] >= 1 and report["failovers"]["crash"] == 0
    assert report["told_committed"] > 0
    assert report["both_writable_seconds"] >= 0  # recorded; the soak's checks decide whether anything was lost


def test_without_synchronous_mode_the_soak_catches_what_a_zombie_primary_loses():
    # Step 6.2, the negative control: Patroni WITHOUT synchronous mode, every failover a zombie. The zombie confirms commits
    # before it notices it lost the lease and demotes itself; those never reach the new primary. The soak MUST report them
    # lost, or its "nothing was lost" in the tests above would mean nothing. Whether a given failover loses anything depends
    # on timing, so the control gets up to three runs; each must find nothing BUT that loss.
    _needs_patroni()
    for seed in (3, 4, 5):
        report = soak_patroni.run(50, 6, 20, seed, synchronous=False)
        assert report["failovers"]["zombie"] >= 1 and report["failovers"]["crash"] == 0
        assert "NEGATIVE CONTROL" in report["setup"] and not report.get("require_sync")
        assert all(f.startswith("DURABLE broken") for f in report["findings"]), report["findings"]
        if report["control_detected_loss"]:
            return
    raise AssertionError("three asynchronous zombie runs and the soak never caught a lost commit")
