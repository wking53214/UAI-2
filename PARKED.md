# PARKED: do not merge

This branch is an experiment sandbox, not a candidate for main. Do not open a pull request from it into main.

## What it is

The `uai2.provenance.v1` layer from 2026-11-06: a provider-execution record that links three stages (request, adapter invocation, normalized response) under one STACK execution id, keeps a digest of the raw response (or marks it unavailable), refuses provider ids that collide with STACK ids, and signs itself with `final.record_sha256` over its own body.

It was never committed at the time. It was recovered from a local salvage bundle (branch `salvage/uncommitted-20261121`, commit `118c8aa`) on 2026-12-03 and committed on that commit's own first parent, `f899196`.

## Why it is parked

- On 2026-11-11 main made `uai.connect` the one way in and retired the top-level `uai2_*` adapters (commit `1660122`). This layer is built on those retired adapters, and it conflicts with main in 5 files.
- The 7 evidence records it produced are already on main, unaltered, in `evidence/live-runs/2026-11-06-uai2-provenance/` (commit `30606ce`). That README describes the format.
- Nothing on main writes or reads `uai2.provenance.v1` today.

The open question is whether the design (not the code) is worth bringing to `uai.connect`.

## Files

- Layer: `uai2_provenance.py`, `uai2_provenance_validate.py`, `uai2_execute.py`, `uai2_contract.py`, `uai2_live_provenance.py`
- Changed adapters: `uai2_bridge.py`, `uai2_factory.py`, `uai2_gemini.py`
- Tests: `tests/test_uai2_provenance.py`, `tests/test_uai2_execute.py`, `tests/test_uai2_contract.py`, `tests/test_uai2_live_provenance.py`, `tests/test_uai2_single_entrypoint.py`, `tests/test_uai2_v1_historical_evidence.py`, `tests/test_cns_contract_pin.py`
- Salvage Groq and Cloudflare adapters: added in `4411e90`, with `tests/test_uai2_groq.py`.
- Salvage `tests/test_uai2_cloudflare.py`: added afterwards. A token-pattern scan first held it back for a Bearer value of 20+ characters. That value is a made-up test fixture: the same line was already in this branch's earlier version of the file (and in main's history since `f899196`), and it matches no credential. With it, the 6 Cloudflare adapter tests that failed against the parent's version pass.

## Related

- Ledger side: sentinel_os branch `parked/uai2-provenance-ledger` adds a `uai2_provider_execution` ledger row that validates and hashes these records. Also parked.
- Six further records from the same run carry a local path and are kept privately in the Graveyard: `UAI-2/2026-12-03-provenance-evidence-records`.
