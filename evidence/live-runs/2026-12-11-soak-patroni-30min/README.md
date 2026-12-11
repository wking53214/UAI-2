# A 30-minute soak across 49 failovers performed by Patroni, 28 of them a fenced zombie, 2026-12-11

One run of `interop/soak_patroni.py`. The report is the unaltered output of `--out`.

Code under test: commit `bd812e1` (Steps 6.1 to 6.3), run from a checkout of it. Step 6.5, committed later, only adds an
owed server crash to runs that reach their planned length without one; this run had 49.

Command: `python interop/soak_patroni.py --seconds 1800 --workers 8 --ids 40 --seed 20261211 --out <file>`.

**Where it ran:** a Claude Code cloud workspace (Linux, 4 cores, PostgreSQL 16.15, Patroni 3.2.2 and etcd 3.4.30 from
Ubuntu's packages). **One machine.** From about 00:38Z to 01:09Z, 1,830.3 seconds of traffic, never interrupted.

**What it does.** One etcd and two Patroni nodes, each running one PostgreSQL server, in strict synchronous mode; the soak's
workers commit at `synchronous_commit = remote_apply` (`soak.py --require-sync`) and reach whichever server accepts
writes, with a two-host address and `target_session_attrs=read-write`. Every server crash of the soak is a failover that
Patroni performs, not the script: either the primary's node is killed (`crash`), or the primary is cut off from etcd and
from the other node while the workers can still reach it (`zombie`). A zombie must notice it lost its leader lease and
stop accepting writes, and after the cut heals it must rejoin as the standby, never as a second primary; the run waits for
both. A sampler asks both servers every 0.1 s whether they accept writes.

| File | SHA-256 |
|---|---|
| `soak-patroni-30min-seed20261211.json` | `50c93501cdf096614dcd3f89bc597f340d666a852f745f37afc62c2067b0859c` |

| Failovers (crash / zombie) | Worker kills | Ambiguous (committed / rolled back) | Not confirmed by the standby | Messages with an effect | Committed in the ledger | Told committed | Late commits refused `lease_lost` | Audit entries | Both servers writable | Findings |
|---|---|---|---|---|---|---|---|---|---|---|
| 49 (21 / 28) | 44 | 52 (5 / 47) | 10 | 6,352 | 6,352 | 6,347 | 379 | 7,490 | 0.0 s | **0** |

Every invariant held at the end: one effect per message, the ledger's committed messages equal the messages with an
effect, every commit a worker was told succeeded is present on the server that was primary at the end, the audit chain
verifies and covers every effect, and no lease was left. Ten commits were confirmed by a primary but not by its standby;
the workers counted them as outcomes they did not know, never as committed. The sampler never saw both servers accept
writes at the same moment.

**The checks can see a zombie that loses data.** The same Patroni pair without synchronous mode, every failover a zombie
(`soak_patroni.py --asynchronous`, the negative control in `tests/test_soak_patroni.py`), is reported as
`DURABLE broken`: the zombie confirms commits before it notices it lost the lease, and they are gone after the failover.
With the soak's durability check disabled that test fails. So the zombie demoting itself is not what protects those
commits; strict synchronous mode is.

## What it does not show

- Separate hosts: etcd, both servers and the workers shared one kernel, clock and disk. The cuts are local relays that
  drop traffic, not a real network partition.
- One etcd node, not three; etcd itself was never killed or partitioned.
- Patroni's watchdog (the last fence for a Patroni process that hangs rather than dies) was off: this machine has none.
- No commit was cut off in flight on purpose (`--mid-commit` is refused against a database the soak does not own).
- More than 30 minutes. CI runs Patroni 4.1.0 (the runner's packages); this run used 3.2.2.
