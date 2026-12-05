# Outside AI hostile-input review of UAI-2 by Grok, 2026-12-04

An AI assistant from another company (Grok, free tier) was asked to read `docs/interop/UAI-2.md`
only and write 40 HTTP responses most likely to make two careful implementations disagree, or to make one accept a
broken answer as `complete`, each with the outcome it believed the text requires. The owner pasted its answer into a
Claude Code session, which ran every response against both implementations. **CLAIMED as to the review itself, not
independent review**: the owner commissioned it and was advised to use a new chat; neither that nor its reading only
that file is verified.
Every result below was EXECUTED in the Claude Code session.

## Files

| File | SHA-256 | What it is |
|---|---|---|
| `grok-cases.json` | `0c7486a35f1f08308ac38501b5a449c66a773ab75279559a490a81d12f9b2a83` | Grok's answer as pasted, unedited: 40 responses (10 per answer format) |
| `session-probes.json` | `1764a01112f96d60e8de4ea2cd4b4af4d33be463d9a587e74bb0c8a747629e47` | 10 further responses written in the Claude Code session, not by Grok, to finish what two of Grok's cases meant to test and to try its other ideas on more formats |
| `probe.py` | `e9d6049fe3f419dee0d30a54ab9c3cab8253959731da7d1c538908cb5e6cb8c4` | Serves each response byte for byte to the Python and Node adapters, on every route that reads its format (Chat Completions responses on `openai`, `groq` and `copilot-azure`) |
| `results-at-3de81a9.json` | `a13722c9d29096b72aa3b6dbaef211bbdc072042af2f9b186136542e57218069` | Both files run at `3de81a9` (the PR #76 merge, before any change): 80 runs |
| `results-at-d4e42dd.json` | `626c620909e473940a82da4c9ad1c48875202b71bc5da70b54eca44b1a1e2976` | The same 80 runs at `d4e42dd`, after Steps 2.12 to 2.16 |

To reproduce from a checkout at either commit: `python -I probe.py <checkout> grok-cases.json`, then the same with
`session-probes.json`; the two outputs, joined in that order, equal the results file for that commit.

## What Grok's 40 cases showed

At `3de81a9` the two implementations agreed on all 60 runs. Against Grok's own expectations:

- **29 matched**, on both implementations.
- **5 marked "undecided"**, and rightly: two repeated keys, a lone surrogate, an error object beside an answer, and a
  `charset=utf-16` header. The first four became decisions D5, D6 and D7 (below). The charset header is settled by D4:
  the body is read as UTF-8 whatever a header says; both implementations already did.
- **6 Grok got wrong.** Four expected a finish value differing from the table only in case or spaces (`End_Turn`,
  ` end_turn `, Gemini `stop`, `Length`) to be `unknown`; section 3.3 refuses any other reported ending, and both
  implementations did. The sentence that misled it is reworded (D8). One expected HTTP 204 to be `http_error`; 204 is
  inside 200 to 299, and an empty body is refused as not JSON. One gave a Cloudflare answer a `finish_reason` beside
  `response`, a shape Cloudflare does not use; that shape reports no ending, so `unknown` (section 3.5) is right.
- **Two cases did not test what they said**: the JSON escaping turned the "whitespace-only body" and the "trailing
  data" bodies into text with a literal backslash. `session-probes.json` repeats both as meant; both implementations
  handle them correctly.

## What the session's 10 probes showed

| Probe | At `3de81a9` | Decision |
|---|---|---|
| A byte that is not UTF-8 | Python refused; **Node returned `complete` with U+FFFD** in its place | D4: refused (Annex B item 11), Node fixed |
| A key repeated (`finish_reason`, `content`) | both kept the last value | D5: refused (item 12), both fixed |
| A lone surrogate in the text | both returned it | D6: refused (item 13), both fixed |
| An `error` object beside a whole answer (Anthropic, Gemini) | both `complete` | D7: refused (item 14), both fixed |
| Whitespace-only body; valid JSON then a newline, then garbage, then a second object | both correct | none |

The only disagreement between the implementations came from the session's probes, not from Grok's cases.

## After

At `d4e42dd` the implementations agree on all 80 runs. Exactly 20 runs changed outcome, each to `invalid_response`,
each from decisions D4 to D7; no other outcome moved. The decisions are in the suite as 21 new cases (99 in all),
with three new tests in `tests/test_provider_layer.py` for the decision path, which the suite does not reach.

## What it does not show

An implementation by anyone outside the project; a security review; any real provider's behaviour. Every response
came from a stand-in.
