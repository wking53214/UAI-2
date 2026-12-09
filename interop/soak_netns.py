"""soak_netns.py: the soak with PostgreSQL on its own network stack, so the network between the workers and the database is
real and can fail. Linux, as root, with `ip` and `iptables`.

    sudo python interop/soak_netns.py --seconds 1200 --workers 8 --ids 40 --seed 1 --out report.json

It makes a network namespace with a virtual cable (a veth pair) to this machine, starts a throwaway PostgreSQL cluster inside
the namespace listening only on the cable's far end, and runs `interop/soak.py --dsn` against it. The soak crashes and
restarts that server, kills workers, and also injects two network faults between the workers and the database:

* `cut`: the cable is unplugged (`ip link set ... down`), so a connection attempt fails at once and an open one breaks;
* `blackhole`: every packet to the database is dropped (`iptables ... -j DROP`), so a caller hears nothing and waits.

With `--net-delay-ms D` and `--net-loss-pct L` the cable is also slow and lossy for the whole run, in both directions
(`tc qdisc ... netem delay Dms loss L%` on each end). That needs the kernel's netem module: where it is missing the run stops
with an error before anything starts, rather than run without them.

What it is NOT: separate machines. The database and the workers share one kernel, one clock and one disk. The report says what
it was under `setup`.

Everything it makes is removed at the end, whatever happened. Arguments other than its own are passed to the soak.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, Tuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "cns_interop" / "tests"))
import soak  # type: ignore[import-not-found]  # noqa: E402
from pg_cluster import bindir  # type: ignore[import-not-found]  # noqa: E402

def setup_line(delay_ms: float, loss_pct: float) -> str:
    impaired = (f"added delay {delay_ms:g} ms and packet loss {loss_pct:g} percent each way" if delay_ms or loss_pct
                else "no added delay or packet loss")
    return ("same machine, PostgreSQL in its own network namespace behind a veth pair; network faults: link cut and blackhole; "
            f"{impaired}; NOT separate hosts")


def _own_options(argv: List[str]) -> Tuple[List[str], float, float]:
    """Take --net-delay-ms and --net-loss-pct out of the arguments; the rest go to the soak."""
    rest, delay, loss = [], 0.0, 0.0
    it = iter(argv)
    for a in it:
        if a in ("--net-delay-ms", "--net-loss-pct"):
            value = float(next(it))
            if not 0 <= value <= (10_000 if a == "--net-delay-ms" else 50):
                raise SystemExit(f"{a} {value:g} is out of range")
            delay, loss = (value, loss) if a == "--net-delay-ms" else (delay, value)
        else:
            rest.append(a)
    return rest, delay, loss


def _sh(cmd: List[str], check: bool = True) -> subprocess.CompletedProcess:  # type: ignore[type-arg]
    return subprocess.run(cmd, check=check, capture_output=True, text=True)  # noqa: S603


def _as_postgres(ns: str, cmd: str) -> List[str]:
    return ["ip", "netns", "exec", ns, "su", "postgres", "-c", cmd]


def main(argv: List[str]) -> int:
    argv, delay_ms, loss_pct = _own_options(argv)
    if os.geteuid() != 0:
        print("soak_netns.py needs root: it makes a network namespace and firewall rules", file=sys.stderr)
        return 2
    for tool in ("ip", "iptables", "su"):
        if shutil.which(tool) is None:
            print(f"soak_netns.py needs `{tool}`, which is not installed", file=sys.stderr)
            return 2
    out = argv[argv.index("--out") + 1] if "--out" in argv else ""
    n = os.getpid() % 250 + 1
    ns, host_if, db_if = f"uaisoak{n}", f"uaih{n}", f"uaid{n}"
    host_ip, db_ip = f"10.231.{n}.1", f"10.231.{n}.2"
    work = tempfile.mkdtemp(prefix="uai-netns-")
    os.chmod(work, 0o755)
    data, sock = os.path.join(work, "pg"), os.path.join(work, "sock")
    for d in (data, sock):
        os.makedirs(d)
        shutil.chown(d, "postgres", "postgres")
    bin_ = bindir()
    drop = ["OUTPUT", "-d", db_ip, "-j", "DROP"]
    try:
        _sh(["ip", "netns", "add", ns])
        _sh(["ip", "link", "add", host_if, "type", "veth", "peer", "name", db_if])
        _sh(["ip", "link", "set", db_if, "netns", ns])
        _sh(["ip", "addr", "add", f"{host_ip}/30", "dev", host_if])
        _sh(["ip", "link", "set", host_if, "up"])
        _sh(["ip", "netns", "exec", ns, "ip", "addr", "add", f"{db_ip}/30", "dev", db_if])
        _sh(["ip", "netns", "exec", ns, "ip", "link", "set", db_if, "up"])
        _sh(["ip", "netns", "exec", ns, "ip", "link", "set", "lo", "up"])
        if delay_ms or loss_pct:
            netem = ["netem", "delay", f"{delay_ms:g}ms", "loss", f"{loss_pct:g}%"]
            for side in (["tc", "qdisc", "add", "dev", host_if, "root"], ["ip", "netns", "exec", ns, "tc", "qdisc", "add", "dev", db_if, "root"]):
                done = _sh([*side, *netem], check=False)
                if done.returncode != 0:
                    print(f"soak_netns.py: cannot add delay or loss ({done.stderr.strip()}); this kernel may lack the netem module. "
                          "Nothing was run.", file=sys.stderr)
                    return 3
        _sh(["su", "postgres", "-c", f"{bin_}/initdb -D {data} -A trust -U postgres"])
        with open(os.path.join(data, "postgresql.conf"), "a") as fh:
            fh.write(f"\nlisten_addresses = '{db_ip}'\nport = 5432\nunix_socket_directories = '{sock}'\nfsync = on\n")
        with open(os.path.join(data, "pg_hba.conf"), "a") as fh:
            fh.write(f"host all all {host_ip}/32 trust\n")
        start = _as_postgres(ns, f"{bin_}/pg_ctl -D {data} -l {data}/log -w -t 30 start")
        kill = _as_postgres(ns, f"{bin_}/pg_ctl -D {data} -m immediate -w stop")
        _sh(start)
        faults = {"cut": {"on": ["ip", "link", "set", host_if, "down"], "off": ["ip", "link", "set", host_if, "up"]},
                  "blackhole": {"on": ["iptables", "-I", *drop], "off": ["iptables", "-D", *drop]}}
        faults_file = os.path.join(work, "faults.json")
        Path(faults_file).write_text(json.dumps(faults))
        code = soak.main([*argv, "--dsn", f"host={db_ip} port=5432 user=postgres dbname=postgres",
                          "--db-kill-cmd", shlex.join(kill), "--db-start-cmd", shlex.join(start), "--net-faults", faults_file])
        if out and os.path.exists(out):
            report = json.loads(Path(out).read_text(encoding="utf-8"))
            report["setup"] = setup_line(delay_ms, loss_pct)
            if delay_ms or loss_pct:
                # The cable was unplugged and plugged back in many times: say whether the delay and loss were still on at the end.
                shown = (_sh(["tc", "qdisc", "show", "dev", host_if], check=False).stdout
                         + _sh(["ip", "netns", "exec", ns, "tc", "qdisc", "show", "dev", db_if], check=False).stdout)
                report["netem_at_end"] = shown.count("netem") == 2
                if not report["netem_at_end"]:
                    report["ok"] = False
                    report.setdefault("findings", []).append("SETUP: the added delay or loss was no longer applied at the end")
            Path(out).write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
            if not report["ok"]:
                code = 1
        return int(code)
    finally:
        while _sh(["iptables", "-D", *drop], check=False).returncode == 0:
            pass
        _sh(_as_postgres(ns, f"{bin_}/pg_ctl -D {data} -m immediate -w stop"), check=False)
        _sh(["ip", "link", "del", host_if], check=False)
        _sh(["ip", "netns", "del", ns], check=False)
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
