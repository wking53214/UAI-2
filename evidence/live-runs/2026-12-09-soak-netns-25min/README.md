# A 25-minute soak with the database on its own network stack, 2026-12-09

One run of `interop/soak_netns.py`: the soak's workers on this machine, PostgreSQL inside its own network namespace joined
to it by a virtual cable (a veth pair), listening only on the cable's far end. Besides server crashes and worker kills, the
chaos loop unplugged the cable (`cut`: link down, a call fails at once) and blackholed it (`blackhole`: every packet to the
database dropped, a call hears nothing and waits). The report is the unaltered output of `--out`.

Code under test: commit `a35076b` (Step 4.3), run from a checkout of it.

Command: `python interop/soak_netns.py --seconds 1500 --workers 8 --ids 40 --seed 20261209 --out <file>`, as root.

**Where it ran:** a Claude Code cloud workspace (Linux, 4 cores, Python 3.13, PostgreSQL 16.15), from 18:57:01Z to
19:22:14Z. **One machine.** A 2-hour soak of the ordinary kind (`interop/soak.py`, its own cluster) ran on the same machine
at the same time, so the two shared the CPU. A first attempt at this run, started 18:27Z, stopped at 18:31:49Z when the
workspace was paused while the session was idle; its partial output was discarded and is not this run.

| File | SHA-256 |
|---|---|
| `soak-netns-seed20261209.json` | `d71e0b0b09a4395edbb5a0dcd7bd2c25a4db92b2bd0109eb3f81ba78856bd30c` |

| Server crashes | Cable cuts | Blackholes | Worker kills | Messages with an effect | Committed in the ledger | Told committed | Audit entries | Findings |
|---|---|---|---|---|---|---|---|---|
| 123 | 38 | 24 | 89 | 19,037 | 19,037 | 19,036 | 22,879 | **0** |

Every invariant held: one effect per message, the ledger's committed messages equal the messages with an effect, every
commit a worker was told succeeded is present, the audit chain verifies and covers every effect, and no lease was left. One
message more was committed than any worker was told about; the checks allow that (a worker can be killed after COMMIT returns
and before it writes its log line), and that this is what happened is INFERRED, not shown. No commit was cut off in flight
(`--mid-commit` cannot be used against a database the soak does not own, Step 4.2), so 0 messages were ambiguous.

## What it does not show

- **Separate hosts.** The database and the workers share one kernel, one clock and one disk. The report says so itself
  (`setup`). The gap "the ledger across separate machines" in `docs/EVIDENCE.md` stays open.
- Added network delay or packet loss: this kernel lacks the module for them, so neither was injected.
- A commit cut off in flight over the network; clock drift between hosts; a standby failover.
- More than 25 minutes.
