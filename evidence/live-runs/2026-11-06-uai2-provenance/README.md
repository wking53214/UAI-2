# Provider runs, 2026-11-06: the retired uai2 adapters, before `uai.connect`

These are the earliest live provider records for UAI-2, from **before** the 2026-11-11 change that made `uai.connect` the one way in
and retired the top-level `uai2_*` adapters (commit `1660122`). They were made by code that is not on this branch or on `main`: the
`uai2_*` adapters and an uncommitted `uai2_provenance` layer, kept since 2026-11-21 in a local salvage bundle. They are history, not
evidence for the current code. Nothing in this repository writes or reads these formats today.

Each file is copied **unaltered** from that bundle (branch `salvage/uncommitted-20261121`, commit `118c8aa`, folder `evidence/`). All
seven were scanned for API key prefixes, tokens, an email address and the operator's home path: no matches. No prompt text is stored;
the records keep digests. The stored answers are fixed test phrases (for example `UAI-2 LIVE GROQ CONTRACT PASS`) and, from the
Cloudflare model, a short arithmetic reply.

The same run made six more `uai2.provenance.v1` records (Gemini and Cloudflare Workers AI, positive and negative cases). They are
**not published**: each records the operator's local path in its `environment` field, and each carries a digest over its own
contents, so removing the path would leave records that no longer verify. They are kept privately, unaltered.

## The files

| File | SHA-256 | What it is |
|---|---|---|
| `uai2-gemini-live-20261106T193330Z.json` | `ce903fbbe6f71bbb6aec4ef5dbc7c8347ace4274eed0f42560d243e37512e8e9` | One live call, Google Gemini (`gemini-3.1-flash-lite`): completed |
| `uai2-groq-live-20261106T194347Z.json` | `b4cc13bf7d7a75d4588c61941965192c609bc76ee58874b65dcd6d34c36b5e02` | One live call, Groq (`openai/gpt-oss-120b`): completed |
| `uai2-factory-gemini-20261106T200249Z.json` | `0ef8b17b85c3c6bbaedc4c8ad87d2b0aad0446f1aa3e4f1408f3439b3c6cd98f` | The same through the `uai2_factory` path, Gemini: completed |
| `uai2-factory-groq-20261106T200250Z.json` | `15f7e156642e3bc1b55c8a2ec71ec7e7164d3f92a8b5bb91bb6de990752a0889` | The same through the `uai2_factory` path, Groq: completed |
| `uai2-cloudflare-factory-20261106T202812Z.json` | `4d491979dea2e9ff3d3670e621ee2659e0185965d627522ea8812dd34def5a19` | Cloudflare Workers AI (`@cf/meta/llama-3.1-8b-instruct`) through the factory: completed |
| `uai2-groq-provenance-20261106T215429Z.json` | `622be6dd5123eb52477832ff009da2fc3370a024c50d1eb603508d706a09e2a4` | A `uai2.provenance.v1` record, Groq: **failure**, category `http_error` |
| `uai2-groq-provenance-20261106T215520Z.json` | `43fc72a7f325d3db8ed6730d77bee7ec1db825fce328335c73a9187f5249e6b1` | A `uai2.provenance.v1` record, Groq: **success** |

## The `uai2.provenance.v1` format, for reading the last two files

One record per execution, with linked stages: `request` (the digest of the logical request; the prompt is not stored) →
`adapter_invocation` (what the adapter reported) → `normalized_response` (the fields read from the answer, and their digest) →
`final`, which names its children and carries `record_sha256`, a SHA-256 over the canonical JSON of the whole record. That digest was
re-checked for both files by the retired independent validator (`uai2_provenance_validate.py`, not on `main`; see below): both pass.

The current record (`cns_interop.providers.Provenance`, format `uai.provenance.v1`) is a different, flatter format. It digests the exact
request and response bytes rather than a logical request.

The two names differ by one character: `uai2.provenance.v1` (these files) and `uai.provenance.v1` (UAI-2 section 7, the current
code). They are not versions of one format.

## Where the code that made them is

Since 2026-12-03 the recovered code is on the branch `parked/uai2-provenance`, at commit
`61b21bac0836e8243f4634d6b6418810162ee7a2` (pull request #85, closed without merging on 2026-12-09; kept as an archive, not for
merge). Its `PARKED.md` says what it holds and why it stays off `main`. That the branch holds the code exactly as it ran on 2026-11-06
is CLAIMED by its recovery commits: the salvage commit `118c8aa` is in a local bundle, not on GitHub, so the trees cannot be compared
here. EXECUTED on 2026-12-09: the branch's copies of all seven files are byte-identical to the ones in this folder, and its
`uai2_provenance_validate.py`, run as `python3 -I uai2_provenance_validate.py <file>` from a checkout of that commit, passes both
`uai2.provenance.v1` records and fails a copy of the success record with its outcome changed. The live calls themselves cannot be
re-run: they used keys and providers as they were that day.

## What this does not show

That the current code behaves this way, or anything about any provider beyond these seven calls on one day.
