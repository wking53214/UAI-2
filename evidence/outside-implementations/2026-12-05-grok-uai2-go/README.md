# UAI-2 implementation in Go by an outside AI, from the documents alone, 2026-12-05

An AI assistant from another company (Grok, free tier) was asked to implement UAI-2 as a conformance adapter in Go,
standard library only, reading only `docs/interop/UAI-2.md`, `contracts/uai2/README.md`,
`docs/interop/implementers/KNOWN_AMBIGUITIES.md` and `contracts/uai2/conformance-suite.json` on `main` at `6a2d306`
(the PR #77 merge), and no implementation code. The prompt warned that Go's `encoding/json` keeps the last of a
repeated key and replaces invalid UTF-8 and lone surrogates with U+FFFD. The owner pasted the answer into a Claude Code
session, which saved it here unedited and ran it.

**CLAIMED as to the implementation's independence, not independent review**: the owner commissioned and directed it,
and that it read only those files is its own statement (`grok-notes.txt`). It is the first implementation of UAI-2
written outside the project, but by an AI the owner directed, so the claim that the interface can be implemented
independently stays NOT ESTABLISHED. Every result below was EXECUTED in the Claude Code session.

## Files

| File | SHA-256 | What it is |
|---|---|---|
| `main.go` | `ee0b55edb8e5c5ae7d9ba9110f63551f22dd1c7ea0753051af633eae7a0d3193` | Grok's code as pasted. Never edited |
| `grok-notes.txt` | `3fc1d88a591f828ecfcb241aba4b5f7f39ab351ab02861597ceb497f355859cf` | Its "Ambiguities" and "Statement" sections as pasted |
| `report-kit-6a2d306.json` | `49ae99a8022ab7bb15cbd3566644f066d576b8347fece88fabcb7de64ab612f5` | `reproduce.py` from the UAI-2 kit built at `6a2d306` (99 cases), run against it |
| `report-kit-9f1d2f5.json` | `844a64f711789d49a48e14e5e9c142afb2bff490c526e9c395c3f50c425f530c` | The same from the kit built at `9f1d2f5`, after Steps 2.17 to 2.20 (105 cases) |
| `key_over_http.py` | `8a5f0595e7cbf04de561201c23f1160e27aa0aa779545b1b60a7446296c1a511` | Asks each adapter for one call to `http://<address outside loopback>:<port>/127.0.0.1` and records what a listener there received |
| `key_over_http-at-6a2d306.txt` | `a12c65e0fe3d88d45f8860bd37422ea1165a11076a1ffe9efc426be9fc06ee90` | Its output, with the Python and Node implementations at `6a2d306` |

Built with Go 1.24.7: `go mod init grokuai2 && go build -o adapter .` in a folder holding only `main.go` (the
`go.mod` that makes is not Grok's and is not kept). It compiled with no change. The reports name the adapter by its
path on the session's machine.

## Result at `6a2d306`

80 of the 98 cases the specification decides passed, and the one decided by the reference (the size cap). It passed
every request rule, key check, HTTP status category, cut-off and no-ending answer, both Cloudflare shapes, the edge id
rule, the surrogate pair, the null `error` field and exact finish values. The 18 failures:

| Cases | Cause | Whose |
|---|---|---|
| 16: not UTF-8 (4), repeated key (4), lone surrogate (5), `error` beside an answer (3) | It followed its JSON library and did not check `error` beside an answer; `grok-notes.txt` says so. The text says MUST for each | The implementation's |
| `groq-refusal-field` | Section 3.3 required "a provider refusal field" to fail but named none | Partly the text's: settled as UAI-2 Annex B item 16 |
| `plain-http-to-another-host-is-refused-before-sending` | It reported `connection_error`; the suite expects a caller error, which the text did not say | The text's: settled as Annex B item 15 |

**Not caught by the suite at `6a2d306`**: its address check treats any URL containing `127.0.0.1` as loopback.
`key_over_http-at-6a2d306.txt` shows it sending the request, with the `Authorization` header, over plain `http` to
`192.0.2.2`, the session machine's address outside loopback, while the Python and Node implementations refused before
sending. Settled as Annex B item 17, with two suite cases that serve outside loopback.

Probing the refusal field also showed the authors' own implementations differed on a `refusal` of `""`, `false` or
`{}` and on Gemini's `promptFeedback.blockReason`: Annex B item 16.

## Result at `9f1d2f5`

81 of 104 passed, and the reference case. The 23 failures are the 18 above plus the five new cases it does not meet
(an empty `refusal`, a `blockReason` beside a candidate, an empty `blockReason`, and the two addresses outside
loopback). It passes the new case for a null `refusal`. Its code was not changed.

## What it does not show

An implementation by a person outside the project; a security review; any real provider's behaviour.
