# Outside AI ambiguity review of UAI-2.md by Grok, 2026-12-04

`review.txt` (SHA-256 `012d176e6687b7920f0856f7d0fefa24256d7cab3a6e013239727ec8a54c5354`) is the answer of an AI assistant from another company (Grok, free
tier) asked to find places in `docs/interop/UAI-2.md` at commit `5d938c2` where two careful engineers could
build implementations that behave differently. It was told to read that file only, with no code or tests, and the owner was advised to use a new chat. Neither is verified. The owner pasted
the answer into a Claude Code session, which wrote it here unedited. It was not received from Grok directly, and whether
it read only that file is its own statement.

**CLAIMED as to the review itself, not independent review**: the owner commissioned it. What follows is the triage done
in the Claude Code session, and every "confirmed" below was EXECUTED there against both implementations, with probe
cases run through `contracts/uai2/run_conformance.py`.

## Triage

| Finding | Result | Action |
|---|---|---|
| 2, 3 | Both implementations refuse a reported ending outside the 3.4 table. While probing nearby, a real difference turned up: an answer that reports **no** ending was refused by Python and returned as `unknown` by Node, on all six routes (14 of 14 probes) | **Fixed** in Python (Annex B item 9, owner decision D1), 12 suite cases |
| 11 | Confirmed: Python trimmed whitespace around a key read from the environment and sent the request; Node refused before building one | **Fixed** in Python (Annex B item 10, D2), 2 suite cases |
| 4 | Both implementations agree (`invalid_response` for an error object in a 200; `provider_error` only for Cloudflare's `success: false`); the text allowed either reading | Section 4.2 clarified (D3), 3 suite cases |
| 8 | Both implementations agree since Annex B item 3; section 3.5 and Annex A still spoke of the route, not the answer format | Section 3.5 and Annex A clarified (D3) |
| 6, 14 | Real but minor: the deadline's last moment, where `latency_ms` is measured | Added to `docs/interop/implementers/KNOWN_AMBIGUITIES.md` (D3) |
| 1, 5, 7, 10, 12, 13, 15 | The text already decides them: "MUST be skipped"; "MUST NOT accept a boolean"; section 5 defines the label as configured; "absent unless both counts"; "MUST NOT invent a category"; finiteness applies to numbers; RFC 8174 capitals | None |
| 9 | Section 7 keeps `call` and `outcome` separate; the record is not checked by the suite (known ambiguity 7) | None |

Two real defects and four wording issues from fifteen findings.
