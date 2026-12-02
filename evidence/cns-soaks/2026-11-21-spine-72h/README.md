# CNS spine soak, 72 hours, 2 processes, honest traffic only (2026-11-21)

> **This is a soak of the CNS evidence spine, not of UAI-2.** It ran `scripts/spine_load/flood2.py` in the CNS repository. It does not
> exercise UAI's PostgreSQL ledger, its hash-chained audit writer, its envelope or signing code, or any UAI-1 message. It therefore does
> **not** close the "one continuous soak of hours" gap listed in [docs/EVIDENCE.md](../../../docs/EVIDENCE.md), which concerns
> `interop/soak.py` against UAI's own ledger. It is kept here so that the multi-hour runs of the CNS side of the project sit next to
> UAI's own evidence, and so that nobody mistakes one for the other. See [UAI_CNS_INTEGRATION_BOUNDARY.md](../../../UAI_CNS_INTEGRATION_BOUNDARY.md).

**Provenance.** Copied unaltered from the CNS repository (`wking53214/CNS`, branch `main`): the raw summary from
`docs/evidence/soak-72h-2026-11-21/soak_72h.json` (added in commit `ae9b20f`), and the text below from `docs/evidence/SPINE_SOAK_72H_2026-11-21_v1.md`. Command run there: `flood2.py soak 259200`. The run itself happened on the dates in the text
below, on one machine, and was not repeated or independently checked. Nothing here was re-run for UAI-2.

| File | SHA-256 |
|---|---|
| `soak_72h.json` | `e9e948d2597124d01900705c8c8834a2be571606406532cf553dc950d16559be` |

The text below is the CNS repository's own write-up, verbatim. Its paths (`scripts/`, `chains/`, `docs/`) refer to the CNS repository.

---

# Spine soak, 72 hours, 2 processes (2026-11-21 to 2026-11-24)

Run with `scripts/spine_load/flood2.py soak 259200`, started 2026-11-21 11:01:58 -05:00 and ended 2026-11-24 11:01:58 -05:00 with exit code 0.
Four cores, 6 GB of memory, no other soak running at the same time. The sibling checkouts were each at their `origin/main` on 2026-11-21.

| Measure | Result |
|---|---|
| Total runs | 22,751,902 (87.8 runs per second) |
| Wrong or errors | 0 |
| 99th percentile | 67.8 ms in both processes |
| Peak memory, process 0 | 29 MB after the first minute, 30 MB at the end and at the peak |
| Peak memory, process 1 | 28 MB after the first minute, 29 MB at the end and at the peak |
| Median time | 19.1 ms at the start, 18.3 ms at the end |

Memory did not grow over 72 hours. The median time did not drift. Each process showed one short stretch where the one-minute median reached about
41 ms; the 99th percentile was not affected, and the cause was not investigated.

This run used the bounded-memory version of `soak_worker` in the same commit: a 2000-run window for the median and a log-spaced histogram for the
99th percentile, so the soak itself uses constant memory. The 99th percentile is read from 5 percent wide buckets, so it is accurate to about 5 percent.
A run that raises an exception counts as wrong instead of ending the soak.

Throughput is lower than the 419 runs per second of the 7 minute soak in `SPINE_LOAD_TEST_2026-11-12_v1.md`. The spine does more work per run than it did on
2026-11-12, so the two numbers are not comparable.

The raw summary, with one memory and median reading per process per minute, is `soak-72h-2026-11-21/soak_72h.json`.
