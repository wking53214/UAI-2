# Two soaks on a GitHub-hosted runner: 4.5 hours unbroken, and 2 hours over a slow, lossy network, 2026-12-10

Both reports are the unaltered `--out` files of one run of the manual workflow `.github/workflows/soak.yml`, downloaded
from its artifacts. Run: https://github.com/wking53214/UAI-2/actions/runs/48465284452 (attempt 1), started from this
session with the workflow's default inputs.

Code under test: commit `c68a8f0` (`main` after PR #91).

**Where it ran:** two GitHub-hosted `ubuntu-latest` runners, one per job, Python 3.13 and the runner's PostgreSQL. Each
job is **one machine**: the database and the workers share it.

| File | SHA-256 |
|---|---|
| `soak-unbroken-4h30-seed20261210.json` | `19fae1b954536c728a50c3955b7790c585770a589d2ef9a17c6b258a0cc1e10f` |
| `soak-netns-delay-loss-2h-seed20261210.json` | `b2da82448fec95f12205126ef79c41613f44ae9481326e1169e95d926461296b` |

## Unbroken: 4.5 hours, commits cut off mid-flight

`python interop/soak.py --seconds 16200 --workers 8 --ids 40 --seed 20261210 --mid-commit 0.05 --state-dir <dir>
--checkpoint-every 1800`. Job ran 03:33:38Z to 08:04:31Z.

**Unbroken:** `invocations: 1`, `interruptions: 0`, `gaps: []`, `uninterrupted: true`. The run was never stopped and
resumed. The `paused_seconds` of 34.9 is the time traffic stood still while the 8 checkpoints verified every invariant;
it is not counted as traffic (`ran_seconds` 16,200.2 in 9 segments).

| Server crashes | Worker kills | Commits cut off in flight | Ambiguous (committed / rolled back) | Messages with an effect | Committed in the ledger | Told committed | Late commits refused `lease_lost` | Audit entries | Findings |
|---|---|---|---|---|---|---|---|---|---|
| 1,410 | 1,492 | 3,437 | 3,796 (3,483 / 313) | 206,189 | 206,189 | 203,829 | 16,142 | 250,479 | **0** |

## Network: 2 hours, database behind a cut, blackholed, slow and lossy link

`sudo python interop/soak_netns.py --seconds 7200 --workers 8 --ids 40 --seed 20261210 --net-delay-ms 20 --net-loss-pct 1
--min-net-faults 2`. Job ran 03:33:38Z to 05:34:15Z.

The database was in its own network namespace behind a veth pair, with 20 ms delay and 1 percent packet loss added each
way by netem for the whole run (`netem_at_end: true`, checked on both ends after the run). The report labels itself
`NOT separate hosts`.

| Server crashes | Worker kills | Cable cuts | Blackholes | Ambiguous (committed / rolled back) | Messages with an effect | Committed in the ledger | Told committed | Audit entries | Findings |
|---|---|---|---|---|---|---|---|---|---|
| 617 | 366 | 144 | 135 | 160 (7 / 153) | 28,128 | 28,128 | 28,118 | 33,531 | **0** |

In both runs every invariant held at every check and at the end: one effect per message, the ledger's committed messages
equal the messages with an effect, every commit a worker was told succeeded is present, the audit chain verifies and
covers every effect, and no lease was left.

## What it does not show

- Separate hosts: each job ran on one machine. The network run's delay, loss, cuts and blackholes were between network
  namespaces on that machine, with one kernel, one clock and one disk.
- Clock drift between hosts or a standby failover.
- More than 4.5 hours. Rare timings that need days are not excluded.
- The network run cut no commit in flight (`--mid-commit` is refused against a database the soak does not own).
