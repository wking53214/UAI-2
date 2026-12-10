"""soak_failover.py: the soak against a primary and a standby that change places at every server crash.

    python interop/soak_failover.py --seconds 1800 --workers 8 --ids 40 --seed 1 --out report.json

It starts two PostgreSQL servers on this machine: a primary, and a streaming standby made from it with pg_basebackup.
With `--synchronous` (the default) the standby is synchronous and the soak runs with `--require-sync`: a commit counts
only once the standby has applied it. The soak's server crash becomes a FAILOVER:

1. the replication link to the standby is cut for a random 0 to 1.5 s (commits in flight then wait on it);
2. the primary is killed (`pg_ctl -m immediate`) and the standby is promoted, so it is the primary now;
3. the old primary's data is thrown away and it is rebuilt as the new standby, from the new primary, ready for the next
   failover. Until it streams again a synchronous commit has no standby to confirm it: it waits, and is counted as
   ambiguous, never as told committed.

The workers never learn which server is the primary: they connect through two fixed front ports, with a two-host address
and `target_session_attrs=read-write`, so they reach whichever one accepts writes. Each front port is a small relay that is
pointed at the server behind it after every rebuild.

`--asynchronous` is the negative control. The standby is asynchronous, the soak runs without `--require-sync`, and every
failover cuts the link for 1.5 s first, so commits a worker was told succeeded are missing on the promoted standby. The soak
MUST report them lost (`DURABLE broken`). A run of it that finds nothing means the checks cannot see this failure.

What it is NOT: separate machines, or a failover manager. The servers share one kernel, clock and disk, and the script
decides when to fail over; a real deployment needs fencing so that an old primary can never accept writes again. The report
says what it was under `setup`. Everything it makes is removed at the end. Arguments other than its own go to the soak.
"""

from __future__ import annotations

import json
import random
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import psycopg

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "cns_interop" / "tests"))
import soak  # type: ignore[import-not-found]  # noqa: E402
from pg_cluster import Cluster, make_standby, promote  # type: ignore[import-not-found]  # noqa: E402

SYNC_SETUP = ("same machine, a primary and a SYNCHRONOUS standby that change places at every server crash (link cut 0 to "
              "1.5 s, primary killed, standby promoted, old primary rebuilt as the new standby); NOT separate hosts, no "
              "fencing or failover manager")
ASYNC_SETUP = ("NEGATIVE CONTROL: same machine, a primary and an ASYNCHRONOUS standby that change places at every server "
               "crash, the link cut 1.5 s before each; acknowledged commits are expected to be lost")


class Relay:
    """A TCP relay on a fixed local port. `target` can be changed; `block` drops traffic (the link is cut)."""

    def __init__(self, target: int) -> None:
        self.target = target
        self.block = threading.Event()
        self._conns: List[socket.socket] = []
        self._lock = threading.Lock()
        self.ls = socket.socket()
        self.ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.ls.bind(("127.0.0.1", 0))
        self.ls.listen(64)
        self.port = self.ls.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                c, _ = self.ls.accept()
            except OSError:
                return
            try:
                u = socket.create_connection(("127.0.0.1", self.target), timeout=2)
                u.settimeout(None)
            except OSError:
                try:
                    c.shutdown(socket.SHUT_RDWR)  # nothing behind this port right now: the client moves on to the next host
                except OSError:
                    pass
                c.close()
                continue
            with self._lock:
                self._conns += [c, u]
            for a, b in ((c, u), (u, c)):
                threading.Thread(target=self._pipe, args=(a, b), daemon=True).start()

    def _pipe(self, a: socket.socket, b: socket.socket) -> None:
        try:
            while True:
                d = a.recv(65536)
                if not d:
                    break
                if not self.block.is_set():
                    b.sendall(d)
        except OSError:
            pass
        for s in (a, b):
            try:
                # shutdown, not only close: the workers are forked from this process and hold copies of these sockets,
                # so a plain close would never end the connection and a client would wait on a dead server for ever.
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                s.close()
            except OSError:
                pass

    def drop_all(self) -> None:
        """Close every relayed connection: after a cut the streams are broken mid-message and must start again."""
        with self._lock:
            conns, self._conns = self._conns, []
        for s in conns:
            try:
                s.shutdown(socket.SHUT_RDWR)
                s.close()
            except OSError:
                pass

    def close(self) -> None:
        self.ls.close()
        self.drop_all()


class FailoverPair(soak.RemoteDatabase):
    """A primary and a standby behind two front relays. `kill` fails over; `start` rebuilds the old primary as the standby."""

    def __init__(self, synchronous: bool = True, seed: int = 1) -> None:
        self.synchronous = synchronous
        self.rnd = random.Random(f"failover:{seed}")
        config = ["wal_retrieve_retry_interval = '1s'"]
        if synchronous:
            config.append("synchronous_standby_names = 'standby1'")  # copied to every standby made from it
        primary = Cluster(config=config, hba_replication=True).start()
        primary.wait_ready()
        self.link = Relay(primary.port)  # the standby's replication stream comes through here
        standby = make_standby(primary, self.link.port).start()
        standby.wait_ready()
        self.fronts = [Relay(primary.port), Relay(standby.port)]
        self.slot = {id(primary): 0, id(standby): 1}
        self.primary: Cluster = primary
        self.standby: Optional[Cluster] = standby
        self.old: Optional[Cluster] = None
        self.failovers = 0
        dsn = ("host=127.0.0.1,127.0.0.1 port={},{} user=postgres dbname=postgres target_session_attrs=read-write"
               .format(self.fronts[0].port, self.fronts[1].port))
        super().__init__(dsn, ["true"], ["true"], require_sync=synchronous)
        self._wait_streaming()

    def _wait_streaming(self, timeout: float = 60) -> None:
        want = "sync" if self.synchronous else "async"
        end = time.time() + timeout
        while time.time() < end:
            try:
                with psycopg.connect(self.primary.dsn, autocommit=True, connect_timeout=2) as db:
                    row = db.execute("SELECT count(*) FROM pg_stat_replication WHERE state = 'streaming' "
                                     "AND sync_state = %s", (want,)).fetchone()
                    if row is not None and row[0] == 1:
                        return
            except psycopg.Error:
                pass
            time.sleep(0.2)
        raise AssertionError(f"the standby did not stream as {want} within {timeout} s")

    def kill(self) -> None:
        """Fail over: cut the link, kill the primary, promote the standby, restore the link."""
        assert self.standby is not None, "a failover needs a standby"
        cut = 1.5 if not self.synchronous else self.rnd.choice([0.0, self.rnd.uniform(0.0, 1.5)])
        if cut:
            self.link.block.set()
            time.sleep(cut)
        self.primary.kill()
        promote(self.standby)
        self.link.block.clear()
        self.link.drop_all()
        self.old, self.primary, self.standby = self.primary, self.standby, None
        self.link.target = self.primary.port
        self.failovers += 1

    def start(self) -> None:
        """Rebuild the old primary, from scratch, as the standby of the new one. Its data is thrown away: it must never
        come back with writes the new primary does not have."""
        old = self.old
        if old is None:
            return
        slot = self.slot.pop(id(old))
        old.cleanup()
        self.old = None
        standby = make_standby(self.primary, self.link.port).start()
        standby.wait_ready()
        self.slot[id(standby)] = slot
        self.fronts[slot].target = standby.port
        self.fronts[slot].drop_all()
        self.standby = standby
        self._wait_streaming()

    def wait_ready(self, timeout: float = 30) -> None:
        super().wait_ready(timeout)

    def fault(self, name: str, on: bool) -> None:
        raise KeyError(name)  # no separate network faults: the link cut is part of every failover

    def where(self) -> Dict[str, Any]:
        return {"servers": 2, "synchronous": self.synchronous,
                "front_ports": [f.port for f in self.fronts], "net_faults": []}

    def cleanup(self) -> None:
        for relay in (*self.fronts, self.link):
            relay.close()
        for c in (self.primary, self.standby, self.old):
            if c is not None:
                c.cleanup()


def _own_options(argv: List[str]) -> Tuple[List[str], bool]:
    rest, synchronous = [], True
    for a in argv:
        if a == "--asynchronous":
            synchronous = False
        elif a == "--synchronous":
            synchronous = True
        else:
            rest.append(a)
    return rest, synchronous


def run(seconds: float, workers: int, ids: int, seed: int, synchronous: bool = True, **kw: Any) -> Dict[str, Any]:
    pair = FailoverPair(synchronous=synchronous, seed=seed)
    try:
        report = soak.run(seconds=seconds, workers=workers, ids=ids, seed=seed, verbose=False, remote=pair, **kw)
    finally:
        pair.cleanup()
    report["setup"] = SYNC_SETUP if synchronous else ASYNC_SETUP
    report["failovers"] = pair.failovers
    if not synchronous:
        # The negative control passes when the checks DID see the loss.
        report["control_detected_loss"] = any(f.startswith("DURABLE broken") for f in report["findings"])
    return report


def main(argv: List[str]) -> int:
    argv, synchronous = _own_options(argv)
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seconds", type=float, default=300.0)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--ids", type=int, default=40)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--max-extend", type=float, default=90.0)
    ap.add_argument("--out", default="")
    opts = ap.parse_args(argv)
    report = run(opts.seconds, opts.workers, opts.ids, opts.seed, synchronous, max_extend_s=opts.max_extend)
    text = json.dumps(report, indent=1, sort_keys=True)
    print(text)
    if opts.out:
        Path(opts.out).write_text(text + "\n")
    if synchronous:
        return 0 if report.get("ok") else 1
    return 0 if report["control_detected_loss"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
