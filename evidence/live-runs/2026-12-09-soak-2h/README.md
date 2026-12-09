# A 2-hour checkpointed soak with commits cut off mid-flight, 2026-12-09

One run of `interop/soak.py` on its own PostgreSQL cluster, with database crashes, worker kills and commits cut off while
COMMIT was in flight, for 7,200 seconds of traffic, checked at every checkpoint. The report is the unaltered output of
`--out`.

Code under test: commit `ba4e37f` (`main` after PR #86), run from a checkout of it.

Command: `python interop/soak.py --seconds 7200 --workers 8 --ids 40 --seed 20261209 --mid-commit 0.05 --state-dir <dir>
--checkpoint-every 900 --out <file>`, then the same with `--resume` after each interruption.

**Where it ran:** a Claude Code cloud workspace (Linux, 4 cores, Python 3.13, PostgreSQL 16.15). **One machine.** From
15:16:36Z to 20:37:52Z wall time; 7,201.7 seconds of traffic in 7 segments.

**Not one unbroken run.** The workspace was paused twice while the session sat idle, and every process stopped: last seen
15:24:09Z, resumed 18:19:20Z; last seen 18:31:28Z, resumed 18:57:09Z. Each time the run was resumed from its state
directory, which first crash-recovers the database on the data it had, then checks every invariant over the work of the
interrupted segment too. The report records both gaps (`gaps`, `interruptions: 2`, `uninterrupted: false`); time the host
was down is not counted as traffic. From 18:57Z to 19:22Z a 25-minute namespace soak
(`evidence/live-runs/2026-12-09-soak-netns-25min/`) ran on the same machine and shared its CPU.

| File | SHA-256 |
|---|---|
| `soak-2h-seed20261209.json` | `7ec268b5407ed2f6b2f23db15596781e58223cb0fb0caa28018a4efd05610fe5` |

| Server crashes | Worker kills | Commits cut off in flight | Ambiguous (committed / rolled back) | Messages with an effect | Committed in the ledger | Told committed | Late commits refused `lease_lost` | Audit entries | Findings |
|---|---|---|---|---|---|---|---|---|---|
| 641 | 641 | 1,512 | 1,657 (1,524 / 133) | 92,698 | 92,698 | 91,796 | 7,342 | 113,109 | **0** |

Every invariant held at every checkpoint and at the end: one effect per message, the ledger's committed messages equal the
messages with an effect, every commit a worker was told succeeded is present, the audit chain verifies and covers every
effect, and no lease was left. Both outcomes of the cut-off window were reached.

## What it does not show

- An uninterrupted run of hours: two interruptions, recorded above.
- Separate hosts, a real network, clock drift between hosts or a standby failover.
- More than 2 hours. Rare timings that need days are not excluded.
