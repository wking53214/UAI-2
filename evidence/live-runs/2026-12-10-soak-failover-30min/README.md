# A 30-minute soak across 153 failovers to a synchronous standby, 2026-12-10

One run of `interop/soak_failover.py`. The report is the unaltered output of `--out`.

Code under test: commit `4170460` (Steps 5.1 to 5.3), run from a checkout of it.

Command: `python interop/soak_failover.py --seconds 1800 --workers 8 --ids 40 --seed 20261211 --out <file>`.

**Where it ran:** a Claude Code cloud workspace (Linux, 4 cores, Python 3.13, PostgreSQL 16.15). **One machine.** From
15:28:20Z to 15:58:26Z, 1,801.7 seconds of traffic, never interrupted.

**What it does.** A primary and a synchronous standby (`synchronous_standby_names`), with the soak's workers committing at
`synchronous_commit = remote_apply` (`soak.py --require-sync`). The workers reach the servers through two fixed front ports
with a two-host address and `target_session_attrs=read-write`. Every server crash of the soak is a failover: the
replication link is cut for 0 to 1.5 s, the primary is killed (`pg_ctl -m immediate`), the standby is promoted, and the old
primary is thrown away and rebuilt from the new primary as the next standby.

| File | SHA-256 |
|---|---|
| `soak-failover-30min-seed20261211.json` | `567f2109e2701361433b1d2c606eaccf727a0874d3e4d78766ac85e576db0cf2` |

| Failovers | Worker kills | Ambiguous (committed / rolled back) | Messages with an effect | Committed in the ledger | Told committed | Late commits refused `lease_lost` | Audit entries | Findings |
|---|---|---|---|---|---|---|---|---|
| 153 | 159 | 74 (17 / 57) | 20,845 | 20,845 | 20,830 | 1,529 | 24,677 | **0** |

Every invariant held at the end: one effect per message, the ledger's committed messages equal the messages with an
effect, every commit a worker was told succeeded is present on the server that was primary at the end (after 153
promotions), the audit chain verifies and covers every effect, and no lease was left. Both outcomes of an ambiguous commit
occurred: 17 of the commits whose answer was lost with a killed primary had reached the standby and survived.

**The checks can see a failover that loses data.** The same failovers with an asynchronous standby and the link cut 1.5 s
before each (`soak_failover.py --asynchronous`, the negative control in `tests/test_soak_failover.py`) are reported as
`DURABLE broken`: commits workers were told succeeded are missing. With the soak's durability check disabled that test
fails.

## What it does not show

- Separate hosts: both servers and the workers shared one kernel, clock and disk, and the replication link was a local relay.
- A failover manager or fencing: the script decides when to fail over and throws the old primary's data away. A real
  deployment must make sure an old primary can never accept writes again; nothing here tests that.
- No commit was cut off in flight on purpose (`--mid-commit` is refused against a database the soak does not own), and no
  commit in this run was left unconfirmed by the standby (`commit-unconfirmed` 0); that path is exercised by the Step 5.1
  test.
- More than 30 minutes.
