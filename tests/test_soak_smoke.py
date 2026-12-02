"""A short run of interop/soak.py, so the soak itself is kept working. The long run (minutes to hours) is a manual job:
`python interop/soak.py --seconds 900` (for hours, add `--state-dir DIR` so it can be resumed after a restart). This one is long enough to include a server kill and contended commits."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

SOAK = Path(__file__).resolve().parents[1] / "interop" / "soak.py"
sys.path.insert(0, str(SOAK.parent))
import soak  # type: ignore[import-not-found]  # noqa: E402


def test_a_short_soak_with_a_server_kill_holds_every_invariant():
    report = soak.run(seconds=25, workers=6, ids=6, seed=3, server_kills=2, verbose=False)
    assert report["findings"] == [], report["findings"]
    assert report["ok"] is True
    assert report["effects"] > 0                                    # real work happened, not an empty pass
    assert report["effects"] == report["ledger_committed"]          # the spend and the effect are one thing
    assert report["tally"].get("reserve-replayed", 0) > 0           # the same messages really were contended


def test_a_commit_cut_off_mid_flight_leaves_every_invariant_intact():
    """The window the main soak never reached: the database backend is killed while COMMIT is in flight. The outcome of such
    a commit is unknown to the worker (ambiguous), so the run must reach it, and nothing may be duplicated, lost or half done."""
    report = soak.run(seconds=25, workers=6, ids=6, seed=5, server_kills=0, verbose=False, mid_commit=0.5, min_cuts=3)
    assert report["findings"] == [], report["findings"]
    assert report["ok"] is True
    # Reaching the window is chance, and one CI run reached it zero times in 25 s. The run therefore continues (up to a cap) until
    # it has really cut off commits; the requirement is not lowered.
    assert report["tally"].get("mid-commit-cut", 0) >= 3, report["tally"]
    assert report["ambiguous"] > 0                                  # and the workers really did not know the outcome
    assert report["ambiguous"] == report["ambiguous_committed"] + report["ambiguous_rolled_back"]


def _soak(state: Path, out: Path, seconds: int, *extra: str, seed: int = 11) -> subprocess.Popen:  # type: ignore[type-arg]
    cmd = [sys.executable, str(SOAK), "--seconds", str(seconds), "--workers", "4", "--ids", "6", "--seed", str(seed),
           "--state-dir", str(state), "--checkpoint-every", "4", "--out", str(out), *extra]
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)


@pytest.mark.parametrize("how", ["supervisor", "host"])
def test_a_checkpointed_soak_killed_in_the_middle_resumes_and_still_holds_every_invariant(tmp_path, how):
    """`--state-dir` makes a soak survive a restart. Run one, SIGKILL it in the middle of its second segment, resume it, and require
    that the interruption is recorded, the run finishes, and every invariant holds over the work of BOTH halves.
    `supervisor`: only the supervisor dies, so its workers and the database server are left running (they must stop on their own
    or be stopped). `host`: everything dies at once, as in a crash, and the server leaves a stale postmaster.pid and runs crash recovery."""
    state, out = tmp_path / "state", tmp_path / "report.json"
    first = _soak(state, out, 12)
    ck = state / "checkpoint.json"
    end = time.time() + 120
    while True:
        assert time.time() < end and first.poll() is None, "the first run did not reach its second segment: " + str(first.communicate())
        try:
            seen = json.loads(ck.read_text())
        except (OSError, ValueError):
            seen = {}
        if seen.get("segments") and seen.get("open_segment"):
            break
        time.sleep(0.25)
    time.sleep(1.5)  # let the second segment do real work before it is cut off
    if how == "supervisor":
        os.kill(first.pid, signal.SIGKILL)
    else:
        postmaster = int((state / "pg" / "postmaster.pid").read_text().split()[0])
        os.killpg(first.pid, signal.SIGKILL)
        os.kill(postmaster, signal.SIGKILL)
    first.wait()
    assert not out.exists(), "the killed run must not have finished"

    second = _soak(state, out, 12, "--resume")
    stdout, stderr = second.communicate(timeout=240)
    assert second.returncode == 0, stderr[-3000:] + stdout[-3000:]
    report = json.loads(out.read_text())
    assert report["findings"] == [] and report["ok"] is True, report["findings"]
    assert report["interruptions"] == 1 and len(report["gaps"]) == 1 and report["gaps"][0]["segment"] == 1
    assert report["invocations"] == 2 and report["uninterrupted"] is False   # a resumed run is never reported as one continuous run
    assert report["segments"] >= 2 and report["ran_seconds"] >= 11            # the time before the kill counts, the downtime does not
    assert report["effects"] > 0 and report["effects"] == report["ledger_committed"]
    assert report["tally"].get("reserve-replayed", 0) > 0


def test_a_checkpoint_is_not_overwritten_or_resumed_with_different_settings(tmp_path):
    """Both refusals happen before anything is started, so they need no database."""
    state = tmp_path / "state"
    state.mkdir()
    (state / "checkpoint.json").write_text(json.dumps({"params": {"seed": 11, "workers": 4, "ids": 6, "mid_commit": 0.0}}))
    out = tmp_path / "report.json"
    plain = _soak(state, out, 5)
    assert plain.wait(timeout=60) != 0 and "already holds a checkpoint" in plain.stderr.read()
    other = _soak(state, out, 5, "--resume", seed=12)
    assert other.wait(timeout=60) != 0 and "cannot resume: --seed" in other.stderr.read()
    empty = _soak(tmp_path / "nothing", out, 5, "--resume")
    assert empty.wait(timeout=60) != 0 and "no checkpoint" in empty.stderr.read()
