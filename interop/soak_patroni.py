"""soak_patroni.py: the soak against two PostgreSQL servers run by Patroni, a failover manager, with fencing.

    python interop/soak_patroni.py --seconds 1800 --workers 8 --ids 40 --seed 1 --out report.json

It needs Patroni and etcd (Ubuntu: `apt-get install patroni etcd-server`) and PostgreSQL. It starts one etcd and two Patroni
nodes on this machine. Each node runs one PostgreSQL server; Patroni decides which is the primary, holding a leader lease in
etcd, and runs the other as a streaming standby. With `--synchronous` (the default) Patroni runs in strict synchronous mode
and the soak runs with `--require-sync`: a commit counts only once the standby has applied it, and with no standby at all
commits wait instead of being confirmed by the primary alone.

The workers reach the servers directly, with a two-host address and `target_session_attrs=read-write`, so they use whichever
one accepts writes. The soak's server crash becomes one of two failovers, chosen at random:

* `crash`: the primary's node dies (its Patroni and its PostgreSQL are killed). Patroni on the other node takes the lease
  when it expires and promotes its server. The dead node is started again and Patroni rejoins it as the standby.
* `zombie`: the primary's node is cut off from etcd and from the other node (replication and Patroni's REST API), but its
  PostgreSQL keeps running and the workers can still reach it. This is the case fencing is for. Patroni on the zombie cannot renew its lease and demotes its own
  server; the other node takes the lease and promotes. While the zombie is still writable, strict synchronous mode is what
  keeps a commit there from being confirmed. When the cut is healed Patroni rewinds the zombie (pg_rewind) and rejoins it
  as the standby: it must never come back as a second primary.

A sampler asks both servers every 0.1 s whether they accept writes and reports how long both did at once
(`both_writable_seconds`). That overlap is not itself a failure: the soak's own checks decide whether anything a worker was
told committed was lost. `--asynchronous` is the negative control: Patroni without synchronous mode, and every failover a
zombie. Commits the zombie confirms before it demotes itself never reach the new primary, and the soak MUST report them
lost (`DURABLE broken`); the run exits 0 only if it did.

What it is NOT: separate machines, a real network partition (the cuts are local relays that drop traffic) or a three-node
etcd. Patroni's watchdog (a last fence for a Patroni process that hangs) is off: this machine has none. The report says
what it was under `setup`. Everything it makes is removed at the end.
"""

from __future__ import annotations

import json
import os
import pwd
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import psycopg

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "cns_interop" / "tests"))
import soak  # type: ignore[import-not-found]  # noqa: E402
from pg_cluster import bindir, free_port  # type: ignore[import-not-found]  # noqa: E402
from soak_failover import Relay  # noqa: E402

SYNC_SETUP = ("same machine, two PostgreSQL servers run by Patroni (one etcd) in STRICT SYNCHRONOUS mode; every server crash "
              "is a failover Patroni performs: the primary's node killed, or the primary cut off from etcd and the standby "
              "while still reachable by the workers (a zombie, which must fence itself); NOT separate hosts, NOT a real "
              "network partition, one etcd node, no watchdog")
ASYNC_SETUP = ("NEGATIVE CONTROL: the same Patroni pair WITHOUT synchronous mode, every failover a zombie; acknowledged "
               "commits are expected to be lost")
TTL, LOOP_WAIT, RETRY_TIMEOUT = 10, 2, 3


def patroni_command() -> List[str]:
    """The Python that can run Patroni (the distribution's, which has its psycopg2) and the patroni script."""
    script = shutil.which("patroni")
    if script is None:
        raise SystemExit("soak_patroni.py needs Patroni: apt-get install patroni etcd-server")
    # The distribution's Python first: a Python set up for the tests (a CI runner's, a virtual environment's) has no psycopg2.
    for py in ("/usr/bin/python3", "/usr/bin/python3.12", "/usr/bin/python3.11", "/usr/bin/python3.10", "python3"):
        exe = shutil.which(py)
        if exe and subprocess.run([exe, "-c", "import patroni.__main__, psycopg2"], capture_output=True).returncode == 0:
            return [exe, script]
    raise SystemExit("no Python on this machine can import Patroni and psycopg2")


def _as_postgres() -> Dict[str, Any]:
    """Patroni runs PostgreSQL, which refuses to run as root: as root, its process runs as the postgres user."""
    if os.geteuid() != 0:
        return {}
    pw = pwd.getpwnam("postgres")

    def drop() -> None:
        os.setgid(pw.pw_gid)
        os.setuid(pw.pw_uid)

    return {"preexec_fn": drop, "env": {**os.environ, "HOME": pw.pw_dir, "USER": "postgres"}}


def _http(url: str) -> int:
    try:
        with urllib.request.urlopen(url, timeout=1) as resp:  # noqa: S310 (a local Patroni REST port)
            return int(resp.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)
    except OSError:
        return 0


class Node:
    def __init__(self, name: str, root: str, etcd_port: int, synchronous: bool, cmd: List[str]) -> None:
        self.name, self.cmd = name, cmd
        self.dir = os.path.join(root, name)
        os.makedirs(self.dir)
        self.sock = tempfile.mkdtemp(prefix="uai-pts-")
        self.pg_port, self.rest_port = free_port(), free_port()
        self.etcd = Relay(etcd_port)        # this node's way to etcd, which a zombie loses
        self.repl = Relay(self.pg_port)     # how the other node replicates from this one, which a zombie loses too
        self.rest = Relay(self.rest_port)   # how the other node's Patroni asks this one, lost too
        conf = {
            "scope": "uai", "name": name,
            "restapi": {"listen": f"127.0.0.1:{self.rest_port}", "connect_address": f"127.0.0.1:{self.rest.port}"},
            # use_proxies: talk to etcd only through the relay, never to addresses etcd itself advertises
            "etcd3": {"hosts": [f"127.0.0.1:{self.etcd.port}"], "use_proxies": True},
            "bootstrap": {
                "dcs": {"ttl": TTL, "loop_wait": LOOP_WAIT, "retry_timeout": RETRY_TIMEOUT,
                        "maximum_lag_on_failover": 1048576 * 64,
                        "synchronous_mode": synchronous, "synchronous_mode_strict": synchronous,
                        "postgresql": {"use_pg_rewind": True, "use_slots": True,
                                       "parameters": {"wal_log_hints": "on", "max_wal_senders": 10,
                                                      "max_replication_slots": 10, "hot_standby": "on",
                                                      "wal_keep_size": "256MB"}}},
                "initdb": [{"encoding": "UTF8"}, "data-checksums"],
                "pg_hba": ["local all all trust", "host replication all 127.0.0.1/32 trust",
                           "host all all 127.0.0.1/32 trust"],
            },
            "postgresql": {
                "listen": f"127.0.0.1:{self.pg_port}", "connect_address": f"127.0.0.1:{self.repl.port}",
                "data_dir": os.path.join(self.dir, "data"), "bin_dir": bindir(),
                "pgpass": os.path.join(self.dir, "pgpass"),
                "authentication": {"superuser": {"username": "postgres"}, "replication": {"username": "postgres"},
                                   "rewind": {"username": "postgres"}},
                "parameters": {"unix_socket_directories": self.sock, "fsync": "on"},
            },
            "watchdog": {"mode": "off"},
            "tags": {"nofailover": False, "noloadbalance": False, "clonefrom": False, "nosync": False},
        }
        self.config = os.path.join(self.dir, "patroni.yml")
        Path(self.config).write_text(json.dumps(conf, indent=1))  # JSON is YAML
        if os.geteuid() == 0:
            for d in (self.dir, self.sock):
                shutil.chown(d, "postgres", "postgres")
            shutil.chown(self.config, "postgres", "postgres")
        self.proc: Optional[subprocess.Popen] = None  # type: ignore[type-arg]

    @property
    def dsn(self) -> str:
        return f"host=127.0.0.1 port={self.pg_port} user=postgres dbname=postgres"

    def start(self) -> None:
        log = open(os.path.join(self.dir, "patroni.log"), "ab")
        self.proc = subprocess.Popen([*self.cmd, self.config], stdout=log, stderr=log, start_new_session=True,  # noqa: S603
                                     cwd=self.dir, **_as_postgres())

    def kill(self) -> None:
        """The node dies: Patroni and its PostgreSQL are killed at once."""
        if self.proc is not None and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.proc.wait(timeout=10)
        pid_file = Path(self.dir, "data", "postmaster.pid")
        try:
            os.kill(int(pid_file.read_text().split()[0]), signal.SIGKILL)
        except (OSError, ValueError, IndexError):
            pass

    def role(self) -> str:
        if _http(f"http://127.0.0.1:{self.rest_port}/primary") == 200:
            return "primary"
        if _http(f"http://127.0.0.1:{self.rest_port}/replica") == 200:
            return "replica"
        return "unknown"

    def writable(self) -> bool:
        try:
            with psycopg.connect(self.dsn, connect_timeout=1, autocommit=True) as db:
                row = db.execute("SELECT pg_is_in_recovery()").fetchone()
                return row is not None and row[0] is False
        except psycopg.Error:
            return False

    def cut(self, on: bool) -> None:
        for relay in (self.etcd, self.repl, self.rest):
            if on:
                relay.block.set()
            else:
                relay.block.clear()
                relay.drop_all()

    def cleanup(self) -> None:
        self.kill()
        for relay in (self.etcd, self.repl, self.rest):
            relay.close()
        shutil.rmtree(self.sock, ignore_errors=True)


class PatroniPair(soak.RemoteDatabase):
    """etcd and two Patroni nodes. `kill` performs a failover; `start` brings the old primary back as the standby."""

    def __init__(self, synchronous: bool = True, seed: int = 1, kinds: Tuple[str, ...] = ("crash", "zombie")) -> None:
        self.synchronous = synchronous
        self.kinds = kinds
        self.rnd = random.Random(f"patroni:{seed}")
        self.root = tempfile.mkdtemp(prefix="uai-patroni-")
        os.chmod(self.root, 0o755)
        self.etcd_port, peer = free_port(), free_port()
        etcd_dir = os.path.join(self.root, "etcd")
        self.etcd = subprocess.Popen(  # noqa: S603
            ["etcd", "--name", "e1", "--data-dir", etcd_dir,
             "--listen-client-urls", f"http://127.0.0.1:{self.etcd_port}",
             "--advertise-client-urls", f"http://127.0.0.1:{self.etcd_port}",
             "--listen-peer-urls", f"http://127.0.0.1:{peer}", "--initial-advertise-peer-urls", f"http://127.0.0.1:{peer}",
             "--initial-cluster", f"e1=http://127.0.0.1:{peer}"],
            stdout=subprocess.DEVNULL, stderr=open(os.path.join(self.root, "etcd.log"), "ab"), start_new_session=True)
        cmd = patroni_command()
        self.nodes = [Node(n, self.root, self.etcd_port, synchronous, cmd) for n in ("n1", "n2")]
        self.failovers: Dict[str, int] = {"crash": 0, "zombie": 0}
        self.both_writable = 0.0
        self.both_writable_episodes = 0
        self.old: Optional[Node] = None
        self._stop = threading.Event()
        dsn = ("host=127.0.0.1,127.0.0.1 port={},{} user=postgres dbname=postgres target_session_attrs=read-write"
               .format(self.nodes[0].pg_port, self.nodes[1].pg_port))
        super().__init__(dsn, ["true"], ["true"], require_sync=synchronous)
        self.nodes[0].start()
        self._wait(lambda: self.nodes[0].role() == "primary", 90, "the first node did not become primary")
        self.nodes[1].start()
        self._wait_standby(self.nodes[1])
        threading.Thread(target=self._sample, daemon=True).start()

    @staticmethod
    def _wait(cond: Any, timeout: float, why: str) -> None:
        end = time.time() + timeout
        while time.time() < end:
            if cond():
                return
            time.sleep(0.2)
        raise AssertionError(why)

    def _wait_standby(self, node: Node, timeout: float = 120) -> None:
        """Until `node` is the standby AND the primary streams to it (Patroni calls a node a replica before that)."""
        url = f"http://127.0.0.1:{node.rest_port}/" + ("synchronous" if self.synchronous else "replica")
        self._wait(lambda: _http(url) == 200 and self._streaming(), timeout, f"{node.name} did not rejoin as the standby")

    def _streaming(self) -> bool:
        try:
            with psycopg.connect(self.primary().dsn, connect_timeout=1, autocommit=True) as db:
                row = db.execute("SELECT count(*) FROM pg_stat_replication WHERE state = 'streaming'").fetchone()
                return row is not None and row[0] == 1
        except (psycopg.Error, AssertionError):
            return False

    def _sample(self) -> None:
        both_since: Optional[float] = None
        while not self._stop.wait(0.1):
            both = all(n.writable() for n in self.nodes)
            now = time.time()
            if both and both_since is None:
                both_since = now
                self.both_writable_episodes += 1
            elif not both and both_since is not None:
                self.both_writable += now - both_since
                both_since = None

    def primary(self) -> Node:
        for n in self.nodes:
            if n.role() == "primary":
                return n
        raise AssertionError("no node is the primary")

    def kill(self) -> None:
        old = self.primary()
        other = next(n for n in self.nodes if n is not old)
        kind = "zombie" if not self.synchronous else self.rnd.choice(list(self.kinds))
        if kind == "crash":
            old.kill()
        else:
            old.cut(True)
        self._wait(lambda: other.role() == "primary", 4 * TTL, f"{other.name} was not promoted after a {kind}")
        if kind == "zombie":
            self._wait(lambda: not old.writable(), 4 * TTL, "the zombie never stopped accepting writes")
        self.old, self.kind = old, kind
        self.failovers[kind] += 1

    def start(self) -> None:
        old = self.old
        if old is None:
            return
        if self.kind == "crash":
            old.start()
        else:
            old.cut(False)
        self._wait_standby(old)
        self.old = None

    def fault(self, name: str, on: bool) -> None:
        raise KeyError(name)

    def where(self) -> Dict[str, Any]:
        return {"servers": 2, "manager": "patroni", "synchronous": self.synchronous,
                "ports": [n.pg_port for n in self.nodes], "net_faults": []}

    def cleanup(self) -> None:
        self._stop.set()
        for n in self.nodes:
            n.cleanup()
        try:
            os.killpg(self.etcd.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        self.etcd.wait(timeout=10)
        shutil.rmtree(self.root, ignore_errors=True)


def run(seconds: float, workers: int, ids: int, seed: int, synchronous: bool = True,
        kinds: Tuple[str, ...] = ("crash", "zombie"), **kw: Any) -> Dict[str, Any]:
    pair = PatroniPair(synchronous=synchronous, seed=seed, kinds=kinds)
    try:
        report = soak.run(seconds=seconds, workers=workers, ids=ids, seed=seed, verbose=False, remote=pair, **kw)
    finally:
        pair.cleanup()
    report["setup"] = SYNC_SETUP if synchronous else ASYNC_SETUP
    report["failovers"] = dict(pair.failovers)
    report["both_writable_seconds"] = round(pair.both_writable, 2)
    report["both_writable_episodes"] = pair.both_writable_episodes
    if not synchronous:
        report["control_detected_loss"] = any(f.startswith("DURABLE broken") for f in report["findings"])
    return report


def main(argv: List[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seconds", type=float, default=300.0)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--ids", type=int, default=40)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--max-extend", type=float, default=90.0)
    ap.add_argument("--asynchronous", action="store_true", help="the negative control: no synchronous mode")
    ap.add_argument("--out", default="")
    opts = ap.parse_args(argv)
    report = run(opts.seconds, opts.workers, opts.ids, opts.seed, not opts.asynchronous, max_extend_s=opts.max_extend)
    text = json.dumps(report, indent=1, sort_keys=True)
    print(text)
    if opts.out:
        Path(opts.out).write_text(text + "\n")
    if opts.asynchronous:
        return 0 if report["control_detected_loss"] else 1
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
