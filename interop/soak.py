"""soak.py: a long mixed-traffic run against the REAL PostgreSQL ledger, with failures injected, then every invariant checked.

    python interop/soak.py --seconds 600 --workers 8 --ids 40 --seed 1

What runs (nothing is mocked: a throwaway PostgreSQL cluster, real worker processes, the real `PostgresLedger` and the real
hash-chained audit writer):

* Workers race for a small pool of message ids, so the same message is contended all the time. Each worker reserves a
  message, writes the audit entry (the receiver audits a permit BEFORE acting), then does the business write and the
  ledger commit on ONE transaction (`commit_in`), and chooses at random to finish normally, release, stall past its lease,
  abandon the lease, or SIGKILL itself just before COMMIT.
* A chaos loop kills the database server without a clean shutdown (`pg_ctl -m immediate`) and restarts it, and SIGKILLs
  random workers, which the supervisor replaces.

Invariants checked after the run (a failure is a finding, printed with the evidence, and the exit status is 1):

1. EXACTLY ONCE: no message has more than one business effect.
2. SPENT MEANS EFFECT: the messages the ledger holds as committed are exactly the messages that have an effect (the effect
   and the spend are one transaction, so neither can exist without the other).
3. DURABLE: every commit a worker was TOLD succeeded is present afterwards, including across a server kill.
4. AUDIT AHEAD OF ACTION: every effect has an audit entry, and the audit chain verifies end to end after workers were
   SIGKILLed while writing it.
5. NOTHING STUCK: after the leases lapse, no message is still leased forever; a leftover lease is only ever one that can be
   retaken.

A commit whose answer was lost because the server died is AMBIGUOUS (it may or may not have happened). The workers log it as
ambiguous and the checks accept either outcome for it; the other invariants still bind it.

`--mid-commit P` aims at exactly that window. With probability P a worker, at the moment it sends COMMIT, starts a timer that
SIGKILLs its own database backend a few milliseconds later, so the kill lands while the COMMIT is in flight (the server then
runs crash recovery). The report counts how many such commits ended up committed and how many rolled back, so a run shows
that BOTH outcomes of the window were reached, and every invariant is still checked afterwards.

Reaching that window is a matter of timing, and a short run on a fast runner can miss it. `--min-cuts N` (with --mid-commit) keeps the
run going past --seconds until N commits were really cut off in flight, up to --max-extend seconds; the report says how long it ran
(`ran_seconds`, `extended_seconds`). Nothing about the invariants is relaxed: a run that never reaches the window still shows zero cuts.

A DATABASE ELSEWHERE (for the ledger with the database on another network stack or another host)

    python interop/soak.py --seconds 1200 --dsn "host=10.200.0.2 port=5432 user=postgres dbname=postgres" \
        --db-kill-cmd "<crash the server>" --db-start-cmd "<start it again>" --net-faults faults.json

With `--dsn` the soak starts no database of its own: it uses the one at that address, crashes it with `--db-kill-cmd` and
starts it with `--db-start-cmd` (both required, each run as a program with its arguments, no shell). `--net-faults` names a
JSON file of faults the chaos loop also injects between the workers and the database, each a pair of commands:
`{"cut": {"on": ["ip", "link", "set", "vh0", "down"], "off": [...]}}`. A fault is always switched off again before the
chaos loop goes on. When a fault is injected is chance, so `--min-net-faults N` keeps the run going past --seconds until N
were, up to --max-extend seconds (as --min-cuts does for cuts). Without `--dsn` nothing about the run changes. Two settings are refused with it: `--mid-commit`, whose cut
kills a database backend by its process id and so only works when the server runs on the same machine (elsewhere it would
silently do nothing), and `--state-dir`, until resuming a run against a database the soak does not own is designed.
`interop/soak_netns.py` runs this with PostgreSQL in its own network namespace on one machine.

`--require-sync` (with `--dsn`) is for a database with a synchronous standby. Every worker opens the ledger with
`require_sync_replication`, and runs its own commit (the effect and the spend in one transaction) at
`synchronous_commit = remote_apply`, bounded by a cancel timer. A commit the standby did not confirm comes back from
PostgreSQL as success with a warning; the worker counts it as ambiguous (`commit-unconfirmed`), never as told committed.

CHECKPOINTS (for runs of hours or days, on a host that may restart)

    python interop/soak.py --seconds 86400 --state-dir /var/lib/uai-soak/run1 --checkpoint-every 600 --out report.json
    python interop/soak.py --seconds 86400 --state-dir /var/lib/uai-soak/run1 --resume --out report.json   # after any interruption

Without `--state-dir` nothing above changes: the run lives in temporary directories and ends in one piece. With it, everything
that matters is kept in that directory (the PostgreSQL data directory, the worker logs, the hash-chained audit file, and
`checkpoint.json`), and the run is cut into SEGMENTS of `--checkpoint-every` seconds. At the end of each segment the workers stop,
the leases lapse, and ALL five invariants are checked on everything so far, so the result is written down as evidence: a run that
dies at hour 20 still leaves a verified result up to its last checkpoint. The first segment that finds anything stops the run
with the finding (an invariant that broke is not buried under more traffic).

`--resume` carries on from the checkpoint. If the supervisor or the whole host died in the middle of a segment, the database
server is stopped if it is still running and started again, so it goes through crash recovery on the data it had (a real chaos event
in its own right), and the invariants are then checked over the work of the interrupted segment too. Workers left over from a killed
supervisor stop on their own, and a lock file keeps two supervisors off one directory. The seed, workers, ids and mid-commit
settings must match the checkpoint; `--seconds` may be raised to extend a finished run. Time the host was down is not counted
as run time; the report lists it under `gaps`. A heartbeat is written every 30 s, so an interruption loses at most the last 30 s
of run time and kill counts from the totals (the work itself is checked in full).

What a checkpointed run is NOT: the traffic is paused for a few seconds at the end of each segment (and for as long as the check takes,
which grows with the logs: they hold a line per attempt, and a 15 minute run wrote hundreds of thousands, so a multi-day run needs
gigabytes and every checkpoint rereads all of it; use a large `--checkpoint-every` and a disk with room). The report says how long the pauses
were (`paused_seconds`) and how many interruptions were recovered (`interruptions`); `uninterrupted` is true only for a run that was never
resumed. A run that was resumed does not close the "one continuous soak of hours" gap in docs/EVIDENCE.md; only an uninterrupted one does.
The state directory must be on a disk, not tmpfs, or a restart would lose it.
"""

from __future__ import annotations

import argparse
import datetime
import fcntl
import json
import multiprocessing as mp
import os
import random
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "cns_interop" / "tests"))

import psycopg  # noqa: E402
from pg_cluster import Cluster  # type: ignore[import-not-found]  # noqa: E402

from cns_interop.envelope import Refused  # noqa: E402
from cns_interop.grants import append_audit, verify_audit  # noqa: E402
from cns_interop.ledger_postgres import PostgresLedger  # noqa: E402

SENDER = "uai:ed25519:" + "b" * 64


def _until(deadline: Any) -> float:
    """A worker's deadline is a plain time, or a shared value the supervisor may push later (see `min_cuts`)."""
    return float(deadline.value) if hasattr(deadline, "value") else float(deadline)


def _count(work: str, kind: str) -> int:
    """How many times any worker has logged `kind` so far."""
    n = 0
    for name in os.listdir(work):
        if name.endswith(".log"):
            with open(os.path.join(work, name)) as fh:
                n += sum(1 for line in fh if line.split(" ", 1)[0].strip() == kind)
    return n


def _log(fh: Any, kind: str, mid: str = "") -> None:
    fh.write(f"{kind} {mid}\n")


def _iso(t: float) -> str:
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_json_atomic(path: str, obj: Any) -> None:
    """Write so that a crash at any instant leaves either the old file or the new one, never half of one."""
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(obj, fh, indent=1, sort_keys=True)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    fd = os.open(os.path.dirname(path) or ".", os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _fs_type(path: str) -> str:
    """The file system type that holds `path` ('' if unknown), from the longest matching mount point."""
    real, best, fs = os.path.realpath(path), "", ""
    try:
        with open("/proc/mounts") as fh:
            for line in fh:
                parts = line.split()
                mnt = parts[1].replace("\\040", " ")
                if (real == mnt or real.startswith(mnt.rstrip("/") + "/")) and len(mnt) >= len(best):
                    best, fs = mnt, parts[2]
    except (OSError, IndexError):
        return ""
    return fs


def _lock_state(state: str, wait_s: float = 30.0) -> Any:
    """Hold an exclusive lock on the state directory for the life of the run. The workers inherit it, so while workers of a killed
    supervisor are still alive the lock stays held and a second supervisor waits for them to stop instead of racing them."""
    fh = open(os.path.join(state, "lock"), "a+")
    end = time.time() + wait_s
    while True:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fh
        except OSError:
            if time.time() >= end:
                raise SystemExit(f"{state} is in use: another soak, or workers of a killed one, still hold its lock") from None
            time.sleep(0.5)


def _kill_backend_soon(pid: int, delay_s: float) -> threading.Event:
    """SIGKILL one database backend after `delay_s`, unless the returned event is set first (the commit already returned)."""
    cancelled = threading.Event()

    def fire() -> None:
        if not cancelled.wait(delay_s):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    threading.Thread(target=fire, daemon=True).start()
    return cancelled


class RemoteDatabase:
    """A database the soak does not own: reached at `dsn`, crashed and started by the operator's commands, with network faults
    the chaos loop can switch on and off. It has the parts of `Cluster` the soak uses."""

    def __init__(self, dsn: str, kill_cmd: List[str], start_cmd: List[str],
                 net_faults: Optional[Dict[str, Dict[str, List[str]]]] = None, require_sync: bool = False) -> None:
        self.dsn, self.kill_cmd, self.start_cmd = dsn, kill_cmd, start_cmd
        self.net_faults = dict(net_faults or {})
        self.require_sync = require_sync

    @staticmethod
    def _call(cmd: List[str]) -> None:
        subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)  # noqa: S603

    def kill(self) -> None:
        self._call(self.kill_cmd)

    def start(self) -> None:
        self._call(self.start_cmd)

    def fault(self, name: str, on: bool) -> None:
        self._call(self.net_faults[name]["on" if on else "off"])

    def wait_ready(self, timeout: float = 30) -> None:
        end = time.time() + timeout
        while time.time() < end:
            try:
                psycopg.connect(self.dsn, connect_timeout=1).close()
                return
            except psycopg.Error:
                time.sleep(0.2)
        raise AssertionError("the database at --dsn did not become ready")

    def where(self) -> Dict[str, Any]:
        """Where the database is, for the report: host and port only, never a password."""
        info = psycopg.conninfo.conninfo_to_dict(self.dsn)
        return {"host": info.get("host"), "port": info.get("port"), "net_faults": sorted(self.net_faults)}

    def cleanup(self) -> None:
        for name in self.net_faults:
            self.fault(name, False)  # never leave a fault switched on


def worker(dsn: str, table: str, audit: str, seed: int, ids: int, deadline: Any, outdir: str, wid: int,
           mid_commit: float = 0.0, require_sync: bool = False) -> None:
    """One worker process. It is killed at random by the chaos loop and by itself, and it never finishes cleanly on purpose."""
    rnd = random.Random(seed)
    log = open(os.path.join(outdir, f"w{wid}-{seed}.log"), "a", buffering=1)
    led = None
    parent = mp.parent_process()  # a worker whose supervisor was killed must not run on against the database and the audit file
    while time.time() < _until(deadline) and (parent is None or parent.is_alive()):
        try:
            if led is None:
                led = PostgresLedger(dsn, table=table, connect_timeout_s=1, statement_timeout_ms=2_000,
                                     require_sync_replication=require_sync)
            mid = f"m{int(time.time() // 3)}-{rnd.randrange(ids)}"  # a fresh pool every 3 s, so contention never runs dry
            try:
                r = led.reserve(SENDER, mid, None, lease_ms=rnd.choice([250, 700, 1500]))
            except Refused as exc:
                _log(log, "reserve-" + exc.code)
                time.sleep(0.01 if exc.code == "replayed" else 0.3)
                continue
            _log(log, "reserved", mid)
            roll = rnd.random()
            if roll >= 0.60 and roll < 0.70:
                led.release(r)
                _log(log, "released", mid)
                continue
            if roll >= 0.70 and roll < 0.78:
                _log(log, "abandoned", mid)  # the lease is left to lapse
                continue
            try:
                append_audit(audit, {"at": int(time.time() * 1000), "outcome": "permitted", "decision_id": mid,
                                     "worker": wid})
            except Refused as exc:
                _log(log, "audit-" + exc.code, mid)
                continue
            if 0.78 <= roll < 0.86:
                time.sleep(2.0)  # stall past the longest lease (1.5 s), then try to commit late
            db = psycopg.connect(dsn, connect_timeout=1)
            notices: List[str] = []
            try:
                if require_sync:
                    db.add_notice_handler(lambda n: notices.append(str(getattr(n, "message_primary", n))))
                    db.execute("SET LOCAL synchronous_commit = 'remote_apply'")
                db.execute("INSERT INTO " + table + "_effects (key, n) VALUES (%s, 1) "
                           "ON CONFLICT (key) DO UPDATE SET n = " + table + "_effects.n + 1", (mid,))
                led.commit_in(db, r)
                if roll >= 0.86 and roll < 0.93:
                    os.kill(os.getpid(), signal.SIGKILL)  # dies before COMMIT: neither the effect nor the spend may exist
                cancel = None
                if mid_commit > 0 and rnd.random() < mid_commit:
                    # The delay is denser near zero (one draw, so seeded runs use the same random stream): on a runner where COMMIT takes well
                    # under a millisecond a uniform 0 to 2 ms timer almost always fires after the commit has returned.
                    cancel = _kill_backend_soon(db.info.backend_pid, 0.002 * rnd.random() ** 2)
                if require_sync:  # a COMMIT waiting for the standby ignores statement_timeout, so it is bounded from outside
                    watchdog = threading.Timer(3.0, db.cancel)
                    watchdog.daemon = True
                    watchdog.start()
                try:
                    db.commit()
                    if cancel is not None:
                        cancel.set()
                except psycopg.Error:
                    if cancel is not None:
                        _log(log, "mid-commit-cut", mid)
                    _log(log, "ambiguous", mid)  # the server went away during COMMIT: it may or may not have happened
                    continue
                finally:
                    if require_sync:
                        watchdog.cancel()
                if any("synchronous replication" in n for n in notices):
                    _log(log, "commit-unconfirmed", mid)  # committed on this node only: it may be lost in a failover
                    _log(log, "ambiguous", mid)
                    continue
                _log(log, "committed", mid)
            except Refused as exc:
                db.rollback()
                _log(log, "commit-" + exc.code, mid)
            except psycopg.Error:
                _log(log, "db-error", mid)
            finally:
                try:
                    db.close()
                except Exception:
                    pass
        except Refused as exc:
            _log(log, "unavailable-" + exc.code)
            led = None
            time.sleep(0.3)
        except psycopg.Error:
            _log(log, "db-error")
            led = None
            time.sleep(0.3)


def _segment(cluster: Any, table: str, audit: str, work: str, rnd: random.Random, workers: int, ids: int, mid_commit: float,
             seconds: float, server_kills: int, kills: Dict[str, int], min_cuts: int, max_extend_s: float,
             beat: Optional[Callable[[], None]] = None, min_net_faults: int = 0) -> float:
    """Run the workers and the chaos loop for `seconds` (longer if `min_cuts` asks for it), then stop the workers.
    `kills` is updated in place. `beat`, if given, is called about every 30 s. Returns how long it ran, in seconds."""
    started = time.time()
    deadline = mp.Value("d", started + seconds)  # shared, so the supervisor can extend it
    procs: Dict[int, mp.Process] = {}

    def spawn(slot: int) -> None:
        p = mp.Process(target=worker, args=(cluster.dsn, table, audit, rnd.randrange(1 << 30), ids, deadline, work, slot, mid_commit,
                                                   getattr(cluster, "require_sync", False)))
        p.start()
        procs[slot] = p

    for slot in range(workers):
        spawn(slot)
    next_chaos = time.time() + 3
    last_beat = time.time()
    while True:
        if time.time() >= deadline.value:
            # `min_cuts`: the window under test is reached by chance, so a short run may miss it. Keep going, up to a cap,
            # until enough commits were really cut off in flight. The assertions stay as strict; only the run gets longer.
            if (mid_commit > 0 and min_cuts > 0 and _count(work, "mid-commit-cut") < min_cuts
                    and time.time() < started + seconds + max_extend_s):
                deadline.value = time.time() + 2.0
            elif (min_net_faults > 0 and sum(v for k, v in kills.items() if k.startswith("net:")) < min_net_faults
                    and time.time() < started + seconds + max_extend_s):
                deadline.value = time.time() + 2.0  # the same for network faults: chance decides when one is injected
            elif server_kills != 0 and kills["server"] == 0 and time.time() < started + seconds + max_extend_s:
                deadline.value = time.time() + 2.0  # and for a run that has not crashed the server once
            else:
                break
        time.sleep(0.25)
        if beat is not None and time.time() - last_beat >= 30:
            beat()
            last_beat = time.time()
        for slot, p in list(procs.items()):
            if not p.is_alive() and time.time() < deadline.value - 1:
                spawn(slot)
        if time.time() >= next_chaos:
            next_chaos = time.time() + rnd.uniform(3, 8)
            # Past the planned length and still short of --min-net-faults: inject a fault now rather than leave it to
            # chance, which (one event in five) could run out the extension cap first.
            owed_fault = (min_net_faults > 0 and time.time() >= started + seconds
                          and sum(v for k, v in kills.items() if k.startswith("net:")) < min_net_faults)
            # The same for a server crash: a short run can reach its planned length without one, and then it has not tested
            # what it says it tested.
            owed_crash = server_kills != 0 and kills["server"] == 0 and time.time() >= started + seconds
            if not owed_fault and (owed_crash or (rnd.random() < 0.5 and (server_kills < 0 or kills["server"] < server_kills))):
                cluster.kill()
                kills["server"] += 1
                time.sleep(rnd.uniform(0.5, 2.0))
                cluster.start()
                cluster.wait_ready()
            elif getattr(cluster, "net_faults", None) and (owed_fault or rnd.random() < 0.4):
                name = rnd.choice(sorted(cluster.net_faults))
                cluster.fault(name, True)
                try:
                    time.sleep(rnd.uniform(0.5, 3.0))
                finally:
                    cluster.fault(name, False)
                kills["net:" + name] = kills.get("net:" + name, 0) + 1
            else:
                victim = rnd.choice(list(procs.values()))
                if victim.is_alive() and victim.pid:
                    os.kill(victim.pid, signal.SIGKILL)
                    kills["worker"] += 1
    for p in procs.values():
        p.join(timeout=30)
        if p.is_alive():
            p.kill()
    return time.time() - started


def run(seconds: float = 60.0, workers: int = 6, ids: int = 30, seed: int = 1, server_kills: int = -1,
        verbose: bool = True, mid_commit: float = 0.0, min_cuts: int = 0, max_extend_s: float = 90.0,
        state_dir: str = "", resume: bool = False, checkpoint_every: float = 600.0,
        remote: Optional[RemoteDatabase] = None, min_net_faults: int = 0) -> Dict[str, Any]:
    if remote is not None and (state_dir or mid_commit > 0):
        raise ValueError("a database the soak does not own cannot be used with --state-dir or --mid-commit")
    if state_dir:
        return _run_checkpointed(seconds, workers, ids, seed, server_kills, verbose, mid_commit, min_cuts, max_extend_s,
                                 state_dir, resume, checkpoint_every)
    rnd = random.Random(seed)
    work = tempfile.mkdtemp(prefix="uai-soak-")
    audit = os.path.join(work, "audit.jsonl")
    table = "soak_" + uuid.uuid4().hex[:10]
    cluster: Any = remote if remote is not None else Cluster().start()
    report: Dict[str, Any] = {"seconds": seconds, "workers": workers, "ids": ids, "seed": seed, "mid_commit": mid_commit,
                              "min_cuts": min_cuts, "findings": []}
    if remote is not None:
        report["database"] = remote.where()
        if remote.require_sync:
            report["require_sync"] = True
    try:
        cluster.wait_ready()
        PostgresLedger(cluster.dsn, table=table)
        with psycopg.connect(cluster.dsn, autocommit=True) as db:
            db.execute(f"CREATE TABLE {table}_effects (key text PRIMARY KEY, n int NOT NULL)")
        kills = {"server": 0, "worker": 0}
        ran = _segment(cluster, table, audit, work, rnd, workers, ids, mid_commit, seconds, server_kills, kills, min_cuts, max_extend_s,
                       min_net_faults=min_net_faults)
        report["kills"] = kills
        report["ran_seconds"] = round(ran, 1)
        report["extended_seconds"] = round(max(0.0, ran - seconds), 1)
        time.sleep(2.0)  # let every lease lapse
        report.update(check(cluster.dsn, table, audit, work))
    finally:
        cluster.cleanup()
    if verbose:
        print(json.dumps(report, indent=1, sort_keys=True))
    return report


def _term(signum: int, frame: Any) -> None:
    raise KeyboardInterrupt  # so a plain `kill` still runs the `finally` that stops the database server cleanly


def _run_checkpointed(seconds: float, workers: int, ids: int, seed: int, server_kills: int, verbose: bool, mid_commit: float,
                      min_cuts: int, max_extend_s: float, state_dir: str, resume: bool, checkpoint_every: float) -> Dict[str, Any]:
    """The same soak, kept in `state_dir` and cut into segments with all invariants checked and written down between them (see the
    module docstring). Everything the run needs to carry on after a restart is in that directory."""
    if checkpoint_every <= 0:
        raise SystemExit("--checkpoint-every must be positive")
    state = os.path.abspath(state_dir)
    os.makedirs(state, exist_ok=True)
    fs = _fs_type(state)
    if fs in ("tmpfs", "ramfs"):
        raise SystemExit(f"{state} is on {fs}, which a restart empties: give --state-dir a directory on a disk")
    lock = _lock_state(state)  # noqa: F841  (held until this process ends; the workers inherit it)
    ck_path = os.path.join(state, "checkpoint.json")
    work = os.path.join(state, "work")
    pgdir = os.path.join(state, "pg")
    audit = os.path.join(work, "audit.jsonl")
    params: Dict[str, Any] = {"seed": seed, "workers": workers, "ids": ids, "mid_commit": mid_commit}
    began = time.time()
    if os.path.exists(ck_path):
        if not resume:
            raise SystemExit(f"{state} already holds a checkpoint: pass --resume to carry on from it, or use an empty directory")
        with open(ck_path) as fh:
            ck: Dict[str, Any] = json.load(fh)
        for key, value in params.items():
            if ck["params"].get(key) != value:
                raise SystemExit(f"cannot resume: --{key.replace('_', '-')} is {value!r} but the checkpoint was made with "
                                 f"{ck['params'].get(key)!r}")
        if ck.get("open_segment"):  # the last supervisor died in the middle of a segment
            o = ck["open_segment"]
            credited = max(0.0, o["last_seen"] - o["started"])  # it certainly ran until its last heartbeat
            ck["active_seconds"] += credited
            ck["interruptions"] += 1
            ck["gaps"].append({"segment": o["index"], "started": _iso(o["started"]), "last_seen": _iso(o["last_seen"]),
                               "resumed": _iso(began), "credited_seconds": round(credited, 1)})
            ck["open_segment"] = None
        ck["complete"] = False
        fresh = False
    else:
        if resume:
            raise SystemExit(f"--resume: there is no checkpoint in {state}")
        if os.path.exists(pgdir):
            raise SystemExit(f"{pgdir} exists but there is no checkpoint: an earlier run was cut off before it began; use an empty directory")
        ck = {"version": 1, "table": "soak_" + uuid.uuid4().hex[:10], "params": params, "created": _iso(began), "invocations": 0,
              "interruptions": 0, "segment_counter": 0, "active_seconds": 0.0, "paused_seconds": 0.0,
              "kills": {"server": 0, "worker": 0}, "segments": [], "gaps": [], "open_segment": None, "last_check": None,
              "complete": False}
        fresh = True
    os.makedirs(work, exist_ok=True)
    table = ck["table"]
    ck["invocations"] += 1
    kills: Dict[str, int] = ck["kills"]
    try:
        old_term: Any = signal.signal(signal.SIGTERM, _term)
    except ValueError:  # not the main thread
        old_term = None
    cluster = Cluster(data_dir=pgdir)
    try:
        if not fresh:
            cluster.kill()  # if only the supervisor died the old server is still up: stop it hard; after a host crash this is a no-op
        cluster.start()  # and on a data directory that was not shut down cleanly this runs crash recovery
        cluster.wait_ready()
        if fresh:
            PostgresLedger(cluster.dsn, table=table)
            with psycopg.connect(cluster.dsn, autocommit=True) as db:
                db.execute(f"CREATE TABLE {table}_effects (key text PRIMARY KEY, n int NOT NULL)")
        _write_json_atomic(ck_path, ck)
        ran_any = False
        while ck["active_seconds"] < seconds - 0.5 and not (ck["last_check"] and ck["last_check"]["findings"]):
            remaining = seconds - ck["active_seconds"]
            final = remaining <= checkpoint_every
            idx = ck["segment_counter"]
            ck["segment_counter"] += 1
            t0 = time.time()
            ck["open_segment"] = {"index": idx, "started": t0, "last_seen": t0}
            _write_json_atomic(ck_path, ck)

            def beat() -> None:
                ck["open_segment"]["last_seen"] = time.time()
                _write_json_atomic(ck_path, ck)

            ran = _segment(cluster, table, audit, work, random.Random(f"{seed}:{idx}"), workers, ids, mid_commit,
                           remaining if final else checkpoint_every, server_kills, kills, min_cuts if final else 0, max_extend_s, beat)
            t_end = time.time()
            time.sleep(2.0)  # let every lease lapse: this is what makes the check below exact
            res = check(cluster.dsn, table, audit, work)
            ck["active_seconds"] += ran
            ck["paused_seconds"] += time.time() - t_end
            ck["open_segment"] = None
            ck["segments"].append({"index": idx, "started": _iso(t0), "ended": _iso(t_end), "active_seconds": round(ran, 1),
                                   "ok": res["ok"], "effects": res["effects"], "audit_entries": res["audit_entries"],
                                   "findings": res["findings"]})
            ck["last_check"] = res
            _write_json_atomic(ck_path, ck)
            ran_any = True
        if not ran_any:  # nothing ran in this invocation (already finished, or credited time reached the target): check what is there
            time.sleep(2.0)
            ck["last_check"] = check(cluster.dsn, table, audit, work)
        res = ck["last_check"]
        report: Dict[str, Any] = {"seconds": seconds, "workers": workers, "ids": ids, "seed": seed, "mid_commit": mid_commit,
                                  "min_cuts": min_cuts}
        report.update(res)
        active = ck["active_seconds"]
        report.update({"kills": kills, "ran_seconds": round(active, 1), "extended_seconds": round(max(0.0, active - seconds), 1),
                       "state_dir": state, "checkpoint_every": checkpoint_every, "segments": len(ck["segments"]),
                       "invocations": ck["invocations"], "interruptions": ck["interruptions"],
                       "uninterrupted": ck["invocations"] == 1, "paused_seconds": round(ck["paused_seconds"], 1),
                       "gaps": ck["gaps"]})
        ck["complete"] = True
        ck["report"] = report
        _write_json_atomic(ck_path, ck)
    finally:
        cluster.detach()  # stop the server cleanly but keep its data: a later --resume needs it
        if old_term is not None:
            signal.signal(signal.SIGTERM, old_term)
    if verbose:
        print(json.dumps(report, indent=1, sort_keys=True))
    return report


def check(dsn: str, table: str, audit: str, work: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {"findings": []}
    findings: List[str] = out["findings"]
    with psycopg.connect(dsn, autocommit=True) as db:
        effects = {k: n for k, n in db.execute(f"SELECT key, n FROM {table}_effects").fetchall()}
        ledger = {i: s for i, s in db.execute(f"SELECT id, state FROM {table}").fetchall()}
        stuck = db.execute(f"SELECT count(*) FROM {table} WHERE state = 'leased' AND lease_until > "
                           "(extract(epoch from now()) * 1000)::bigint").fetchone()[0]
    committed = {i for i, s in ledger.items() if s == "committed"}
    told, ambiguous, tally = set(), set(), {}
    for name in os.listdir(work):
        if not name.endswith(".log"):
            continue
        for line in open(os.path.join(work, name)):
            parts = line.split()
            if not parts:
                continue
            tally[parts[0]] = tally.get(parts[0], 0) + 1
            if parts[0] == "committed":
                told.add(parts[1])
            elif parts[0] == "ambiguous":
                ambiguous.add(parts[1])
    twice = {k: n for k, n in effects.items() if n != 1}
    if twice:
        findings.append(f"EXACTLY ONCE broken: {twice}")
    if set(effects) != committed:
        findings.append("SPENT MEANS EFFECT broken: effect without spend "
                        f"{sorted(set(effects) - committed)[:5]}, spend without effect {sorted(committed - set(effects))[:5]}")
    lost = told - set(effects)
    if lost:
        findings.append(f"DURABLE broken: workers were told these committed but they are gone: {sorted(lost)[:5]}")
    try:
        verify_audit(audit)
        entries = [json.loads(line) for line in open(audit, "rb")] if os.path.exists(audit) else []
    except Refused as exc:
        findings.append(f"AUDIT CHAIN broken after kills: {exc}")
        entries = []
    audited = {e.get("decision_id") for e in entries}
    unaudited = set(effects) - audited
    if unaudited:
        findings.append(f"AUDIT AHEAD OF ACTION broken: effects with no audit entry {sorted(unaudited)[:5]}")
    if stuck:
        findings.append(f"NOTHING STUCK broken: {stuck} message(s) still hold a live lease after everything stopped")
    out.update({"effects": len(effects), "ledger_committed": len(committed), "told_committed": len(told),
                "ambiguous": len(ambiguous), "ambiguous_committed": len(ambiguous & committed),
                "ambiguous_rolled_back": len(ambiguous - committed), "audit_entries": len(entries), "tally": dict(sorted(tally.items())),
                "ok": not findings})
    return out


def main(argv: List[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seconds", type=float, default=60.0)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--ids", type=int, default=30, help="size of the message pool; smaller means more contention")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--server-kills", type=int, default=-1, help="at most this many server kills (default: no limit)")
    ap.add_argument("--mid-commit", type=float, default=0.0,
                    help="chance (0 to 1) that a worker's database backend is killed while its COMMIT is in flight")
    ap.add_argument("--min-cuts", type=int, default=0,
                    help="with --mid-commit: keep running past --seconds until this many commits were really cut off in flight")
    ap.add_argument("--max-extend", type=float, default=90.0, help="the most --min-cuts may extend the run, in seconds")
    ap.add_argument("--out", default="", help="write the JSON report here")
    ap.add_argument("--state-dir", default="",
                    help="keep the run in this directory (on a disk, not tmpfs) and check every invariant every --checkpoint-every "
                         "seconds, so it can be resumed after a restart")
    ap.add_argument("--checkpoint-every", type=float, default=600.0,
                    help="with --state-dir: seconds of traffic between checkpoints (the workers pause briefly at each one)")
    ap.add_argument("--resume", action="store_true", help="with --state-dir: carry on from its checkpoint")
    ap.add_argument("--dsn", default="", help="use the database at this address instead of starting one (see A DATABASE ELSEWHERE)")
    ap.add_argument("--db-kill-cmd", default="", help="with --dsn: the command that crashes that database server")
    ap.add_argument("--db-start-cmd", default="", help="with --dsn: the command that starts it again")
    ap.add_argument("--min-net-faults", type=int, default=0,
                    help="with --net-faults: keep running past --seconds until this many network faults were injected")
    ap.add_argument("--require-sync", action="store_true",
                    help="with --dsn: the database has a synchronous standby; every commit must be confirmed by it")
    ap.add_argument("--net-faults", default="", help="with --dsn: a JSON file of network faults, each {\"on\": [...], \"off\": [...]}")
    opts = ap.parse_args(argv)
    if opts.resume and not opts.state_dir:
        ap.error("--resume needs --state-dir")
    remote = None
    if opts.dsn:
        if not (opts.db_kill_cmd and opts.db_start_cmd):
            ap.error("--dsn needs --db-kill-cmd and --db-start-cmd")
        if opts.mid_commit > 0:
            ap.error("--mid-commit kills a backend by its process id, which works only on the database's own machine; not with --dsn")
        if opts.state_dir:
            ap.error("--state-dir is not supported with --dsn yet")
        faults = json.loads(Path(opts.net_faults).read_text(encoding="utf-8")) if opts.net_faults else {}
        for name, pair in faults.items():
            if not (isinstance(pair, dict) and set(pair) == {"on", "off"}
                    and all(isinstance(c, list) and c and all(isinstance(a, str) for a in c) for c in pair.values())):
                ap.error(f"--net-faults: {name!r} must be {{\"on\": [program, args...], \"off\": [program, args...]}}")
        remote = RemoteDatabase(opts.dsn, shlex.split(opts.db_kill_cmd), shlex.split(opts.db_start_cmd), faults,
                                require_sync=opts.require_sync)
    elif opts.db_kill_cmd or opts.db_start_cmd or opts.net_faults or opts.require_sync:
        ap.error("--db-kill-cmd, --db-start-cmd, --net-faults and --require-sync need --dsn")
    if opts.min_net_faults and not opts.net_faults:
        ap.error("--min-net-faults needs --net-faults")
    rep = run(opts.seconds, opts.workers, opts.ids, opts.seed, opts.server_kills, mid_commit=opts.mid_commit,
              min_cuts=opts.min_cuts, max_extend_s=opts.max_extend, state_dir=opts.state_dir, resume=opts.resume,
              checkpoint_every=opts.checkpoint_every, remote=remote, min_net_faults=opts.min_net_faults)
    if opts.out:
        Path(opts.out).write_text(json.dumps(rep, indent=1, sort_keys=True) + "\n")
    return 0 if rep.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
