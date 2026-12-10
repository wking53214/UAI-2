# Live Anthropic runs, 2026-11-04 and 2026-11-12

The first time a UAI-1 provider client was run against a real provider. Branch `claude/uai1-live-anthropic`. Every request
went to `https://api.anthropic.com` through `cns_interop.providers.anthropic_complete` (standard library, no SDK). The key
was read from `UAI_ANTHROPIC_API_KEY` and is in no file here. The scored reading is in
`docs/interop/UAI1_R4_ASSESSMENT.md`, section "Live Anthropic run".

Files in this folder:

| file | SHA-256 | what it is |
|---|---|---|
| `live-v2-claude-opus-5-5.json` | `0818590045037836c4003ee48de4b1c41d8e7b0dd047cdd8439979b336cbff32` | Step 7 (2026-11-12): the Step 3 run after `render_prompt` stated the reader's contract (step 6). All six answers accepted, over the three `live-v2-*` files |
| `live-v2-claude-sonnet-5-5.json` | `0690c8ec8f067e34312bd6c700a3e15cdba88c69f390adf810d0584ff7ffefd4` | same |
| `live-v2-claude-haiku-5-5.json` | `6242ba576cd0d90dc149f74141aa19ba22fc67660f15890b2ab6dc584ab4c1b1` | same |
| `oversize.py` | `74e39eadab7ade80ea8e1a107bff5956feace39a8579d6a9d1653ae00615a1e1` | Step 8: a real answer refused under a 64 byte response cap, with a control call under the default cap |
| `oversize.json` | `2372a4a3bf7942c1777629c6e830cec438c9ff342680ba48c13869a9d5076add` | its output |

Not in this folder, and never committed to this repository: `smoke.py`, `smoke.json` (Step 2: one short call to
claude-haiku-5-5), `live-claude-opus-5-5.json`, `live-claude-sonnet-5-5.json`, `live-claude-haiku-5-5.json` (Step 3:
`interop/live_providers.py --out`, one run per model; all six answers rejected by the strict reader), and `checks.py`,
`checks.json` (Step 3: raw answer text, truncation, unknown model, wrong key, prose answer and timeout). They are in the
CNS repository under `docs/evidence/live-anthropic-2026-11-04/` (present at CNS `ebfa813`, 2026-12-10).

Reproduce (spends a little on the account that owns the key):

```bash
for m in claude-opus-5-5 claude-sonnet-5-5 claude-haiku-5-5; do ANTHROPIC_MODEL=$m python interop/live_providers.py --out live-$m.json; done
```

```bash
python docs/evidence/live-anthropic-2026-11-04/oversize.py oversize.json
```

The `live-<model>.json` files (in CNS, see above) are the first run, before the prompt stated the contract. `live-v2-*` is the
same command after the step 6 change.

What it does not show: any provider other than Anthropic, HTTP 429, the spend (the client does not record it), or a rate
of accepted answers: each model answered each case once. A model's answers vary from run to run, so a rerun gives new digests
and may give different text.
