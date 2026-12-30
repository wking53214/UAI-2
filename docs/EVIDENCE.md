# Evidence map

Every claim this repository makes, the test or run that backs it, and what is still unproven. Written for a reviewer who
has only the repository: each row names a file and a test you can run yourself.

How to read the status column:

- **Tested**: an automated test in this repository checks the claim, and `python -m pytest -q` runs it (CI runs it on
  every push, against real PostgreSQL clusters and the Node implementation, never mocks of them).
- **Live**: shown once against the real service with real keys, by the operator, on the date given. Not repeated by CI.
- **Partial**: tested, with a stated limit on what the test reaches.
- **Not shown**: no evidence yet. Listed so nobody mistakes silence for proof.

Run everything that is not live:

    python -m pip install -e ".[dev]"
    python -m pytest -q
    python contracts/uai1/run_conformance.py --cmd "python interop/conformance/reference_adapter.py"
    python contracts/uai1/run_conformance.py --cmd "node interop/node/conformance_adapter.mjs"

Last full run: CI run #187 on the default branch (`c6c1033`, the PR #46 merge, 2026-11-17): the run concluded success, which needs all four Python jobs (3.10 to 3.13) to pass tests, conformance 72 of 72 for Python and for Node, ruff and mypy. CI logs were not read for a per-version test count. A separate cloud-local run (not CI) of the same commit on 2026-11-18, Python 3.13, with real PostgreSQL 16: 1660 passed, none skipped, conformance 72 of 72 for Python and for Node. Earlier: CI run #126 on `8e721ab` (the PR #33 merge, 2026-11-17), with a cloud-local run of that commit at 1593 passed.

Outside re-run, 2026-12-04 (CLAIMED, not independent review): at the owner's request, an AI assistant from another
company (Grok) re-ran the checks on `5d938c2` (the PR #74 merge) in its own environment: Python 3.12.3 (system
install, no virtual environment), Node v24.15.0, Linux 6.12.8 x86_64, `cns` 4.4.0 from the pin. It reported UAI-1
72/72 and UAI-2 61/61 for both Python and Node, Node unit tests 45 of 45, `git status --porcelain` empty, and 99
passed on a named subset of seven test files (the full suite was not run: that environment has no PostgreSQL server
binaries). The subset's count was checked here: those seven files hold 99 tests at that commit. Its three reports, as
pasted into the owner's session, are in `evidence/outside-reruns/2026-12-04-grok/`, each with its SHA-256. It shows the suites and the CNS pin work outside
the authors' environments; it is not an outside implementation or review (section 6).

Outside AI ambiguity review, 2026-12-04 (CLAIMED as to the review, not independent review): the same assistant was
asked to find ambiguities in `docs/interop/UAI-2.md` from that file alone. Of its 15 findings, three (2, 3 and 11) led to
two real differences between the Python and Node implementations, confirmed here and fixed (UAI-2 Annex B items 9 and
10); four (4, 6, 8, 14) led to wording changes or new entries in `docs/interop/implementers/KNOWN_AMBIGUITIES.md`; and
eight were already decided by the text. The review, its hash and the triage are in `evidence/outside-reviews/2026-12-04-grok-uai2-ambiguities/`.

Outside AI hostile-input review, 2026-12-04 (CLAIMED as to the review, not independent review): the same assistant
wrote 40 provider responses meant to split two implementations of UAI-2. At `3de81a9` both implementations agreed on
all 60 runs of them; 29 matched its expectations, 5 it rightly called undecided, and 6 it got wrong. Ten further
probes written in the Claude Code session found the one disagreement (Node returned an answer with bytes that are
not UTF-8 as `complete`) and three behaviours both implementations shared that the text did not decide. All four
were decided by the owner and fixed (UAI-2 Annex B items 11 to 14), with section 3.4 reworded; the suite grew from 78
to 99 cases. The responses, the probe script and the results before and after, with hashes, are in
`evidence/outside-reviews/2026-12-04-grok-uai2-hostile-inputs/`.

Outside AI implementation, 2026-12-05 (CLAIMED as to its independence): the same assistant, directed by the owner,
wrote a UAI-2 adapter in Go from four documents only, with no implementation code. Unedited, it compiled and passed
80 of the 98 cases the specification decides at `6a2d306`. Sixteen failures were its own (it followed its JSON
library against the text); two were gaps in the text (Annex B items 15 and 16); and a check run here showed it sent a
key over plain `http` to a host outside loopback, which the suite could not see (Annex B item 17, now two cases).
Its code, notes and reports are in `evidence/outside-implementations/2026-12-05-grok-uai2-go/`. It is not an
independent implementation: the owner directed it (section 6).

## 1. The signed format (UAI-1)

| Claim | Evidence | Status |
|---|---|---|
| Python and Node give the same answer on every published case | `contracts/uai1/conformance-suite.json` through `run_conformance.py`, both adapters; `cns_interop/tests/test_uai1_package.py::test_both_shipped_implementations_pass_the_conformance_suite_through_the_standalone_runner` | Tested (72 cases; 71 decided by the specification, 1 illustration, see section 7) |
| Edited bodies, swapped senders, forged, truncated or bit-flipped signatures are refused | suite cases `reject-body-edited`, `reject-sender-swapped`, `sig-all-zeros`, `sig-last-bit-flipped`, `sig-one-hex-char-short`; `cns_interop/tests/test_envelope.py` | Tested |
| Weak and non-canonical Ed25519 keys are refused, and so is a signature whose `s` is not below the group order | suite cases `reject-small-order-key`, `reject-non-canonical-key`, `sig-s-plus-group-order`; `cns_interop/tests/test_ed25519.py`, `test_crypto_backend.py` | Tested. The suite cannot require refusing a non-canonical R, or a non-canonical key that is not of small order: no valid signature can be built with one, so a lenient verifier fails it anyway. Only the in-repo tests check that rule |
| Ambiguous text is refused the same way in both languages (duplicate keys, `\u` escapes, floats, huge integers, NaN, nesting, size, trailing data, byte order mark, lone surrogates, `__proto__`) | suite classes `ambiguous-or-malformed` and `malformed` | Tested |
| Expiry, not-yet-valid, and the exact expiry boundary | suite cases `reject-expired`, `reject-from-the-future`, `expired-exactly-at-expires-at`, `accepted-one-ms-before-expires-at`; `cns_interop/tests/test_clock_matrix.py`, `test_clock_fail_closed.py` | Tested |
| A replay is refused, including one re-sent in reformatted text | suite cases `replay-is-refused`, `replay-in-pretty-printed-text-is-refused`, `replay-with-reordered-keys-is-refused`; `cns_interop/tests/test_ledger.py`, `test_expiry_purge_replay.py` | Tested |
| Trust is the receiver's decision: pinned or endorsed, nothing else | `cns_interop/tests/test_trust.py::test_pinned_and_endorsed_are_the_two_ways_in`; suite cases `unauthorized-signer-is-refused`, `addressed-to-someone-else` | Tested |
| Revocation and key rotation: only the subject or a listed authority may revoke; rotation only from a pinned predecessor; a compromised key's named successor is withdrawn too; a stale revocation list refuses | `cns_interop/tests/test_revocation.py` (13 tests), `interop/node/revocation.test.mjs` | Tested |
| Both receiver programs (`act.py`, `act.mjs`) refuse a revoked or rotated-away decider from the same signed list, refuse a stale list as `unavailable` without spending the decision, refuse to start on a list they cannot read in full, and require a list, a maximum age and a revocation authority separate from every decider under the production profile | `cns_interop/tests/test_receiver_revocation.py` (both languages, same files; with either program's list disconnected, 6 of its tests fail) | Tested. Not shown: delivery of statements to every receiver |
| Negotiated terms are the intersection both sides agree on; overreach is refused; the decider sees exactly the agreed fields | `cns_interop/tests/test_negotiation.py` | Tested |

## 2. Signed is not the same as permitted (the receiver's grants)

| Claim | Evidence | Status |
|---|---|---|
| A verified decision permits nothing without the receiver's own grant, for the exact terms it was made under | `cns_interop/tests/test_grants_enforced.py` (P-A cases), `test_grants.py` | Tested |
| One decision gives one permit per action, across processes and across both languages | `test_grants_enforced.py::test_p_b_two_tables_sharing_a_permit_ledger_permit_one_action_between_them`; `test_node_receiver_parity.py::test_concurrent_attempts_on_one_decision_yield_one_permit_across_both_languages` | Tested |
| A withdrawal survives a restart and binds every process sharing the store | `test_grants_enforced.py::test_p_c_a_withdrawal_survives_a_restart_and_is_seen_by_another_process` | Tested |
| A grant withdrawn while an action is in flight: the permit already issued completes once; nothing is permitted after the withdrawal, including a retry after an abort or a lapsed lease; across four processes, no request that starts after `withdraw()` returns is granted | `tests/test_grant_withdrawal.py` (5 tests; with the withdrawal check removed from `grants.py`, 4 fail and the control passes) | Tested |
| A withdrawal or a spent decision made through one language binds the other | `test_node_receiver_parity.py::test_a_withdrawal_and_a_spent_decision_made_through_one_language_bind_the_other` | Tested |
| Every permit and refusal is in one hash-chained audit record, safe with several writers; a damaged record stops authorization | `test_grants_enforced.py` (P-D cases) | Tested |

## 3. The ledger under failure (PostgreSQL)

| Claim | Evidence | Status |
|---|---|---|
| Of sixteen processes racing to use one message, exactly one wins | `cns_interop/tests/test_ledger_postgres.py::test_exactly_one_of_sixteen_processes_wins_a_message` | Tested |
| The business write and the spend are one transaction: a client killed before COMMIT leaves neither | `test_ledger_postgres.py::test_the_business_write_and_the_spend_are_one_transaction_and_a_killed_client_leaves_neither`; `test_act_postgres.py`, `test_node_act_postgres.py` | Tested |
| A committed message survives a hard server stop; a stopped server means unavailable, never a grant | `test_ledger_postgres.py::test_a_committed_message_survives_a_hard_server_stop_and_a_stopped_server_means_unavailable` | Tested |
| A network partition makes the ledger refuse within its timeout and never grant (Python and Node) | `test_ledger_postgres.py::test_a_network_partition_makes_the_ledger_refuse_within_its_timeout_and_never_grants`; `test_node_quorum.py::test_a_network_partition_between_node_and_the_database_is_unavailable_in_bounded_time_and_never_grants` | Tested |
| With a synchronous standby, a partition refuses and a failover loses nothing anyone was told | `test_ledger_postgres.py::test_a_synchronous_standby_behind_a_partition_makes_the_ledger_refuse_and_a_failover_loses_nothing_anyone_was_told`; `test_node_quorum.py`. Under load and repeatedly: `interop/soak_failover.py` (`tests/test_soak_failover.py`); on 2026-12-10 a 30-minute run with 153 failovers to a synchronous standby, 20,845 messages committed, zero findings (`evidence/live-runs/2026-12-10-soak-failover-30min/`). Its negative control, an asynchronous standby, is reported as `DURABLE broken`. With a failover manager: `interop/soak_patroni.py` (`tests/test_soak_patroni.py`, run in CI), two servers run by Patroni in strict synchronous mode; on 2026-12-11 a 30-minute run with 49 failovers Patroni performed, 28 of them a zombie primary cut off from etcd but still reachable by the workers, which fenced itself (the sampler never saw both servers accept writes), 6,352 messages committed, zero findings (`evidence/live-runs/2026-12-11-soak-patroni-30min/`). Its negative control, Patroni without synchronous mode, is reported as `DURABLE broken`: the zombie demoting itself does not protect the commits it confirms first; strict synchronous mode does | Tested (one machine; one etcd node; the partition is a local relay; no watchdog) |
| Leases follow the database server's clock, not the caller's; fences only grow and a stale holder is rejected | `test_ledger_postgres.py::test_the_servers_clock_decides_a_lease_and_the_callers_clock_is_ignored`, `::test_fences_only_grow_and_a_stale_holder_is_rejected_by_a_fenced_target` | Tested |
| Under sustained contended traffic with the database server killed repeatedly and workers SIGKILLed: exactly one effect per message, spend equals effect, every told-committed commit survives, the audit chain verifies and covers every effect, no lease is stuck | `interop/soak.py`; 2026-11-15, 900 s, 10 workers, seed 7: 2372 messages committed, 88 server kills (`pg_ctl -m immediate`), 77 worker kills, 366,738 contended attempts refused as replayed, 205 late commits refused `lease_lost`; zero findings. The checks were shown able to fail: with atomicity broken in a scratch copy they reported duplicates and exited 1. A 25 s version runs in CI (`tests/test_soak_smoke.py`) | Tested (one machine, 15 min). **Not reached by the 15-minute run:** no commit was cut off mid-COMMIT (0 ambiguous outcomes in 88 kills). `soak.py --mid-commit` now aims at that window (it kills a worker's database backend while its COMMIT is in flight) and a 25 s version runs in CI; in a 40 s local run it cut 40 commits, left 33 messages ambiguous, and both outcomes occurred (28 committed, 5 rolled back) and every invariant held. A 15-minute run with `--mid-commit 0.05` on 2026-11-16 (`evidence/live-runs/2026-11-16-soak-mid-commit/`, report committed, hash checked in CI): 8,749 messages committed, 88 server kills, 215 commits cut off in flight, 263 messages ambiguous (242 committed, 21 rolled back), zero findings; no network faults, clock drift or standby failover. Three further separate 25-minute runs on 2026-11-17 (`evidence/live-runs/2026-11-17-soak-mid-commit-3x25min/`, reports committed, hashes checked in CI, one cloud machine): 43,538 messages committed, 406 server kills, 396 worker kills, 1,404 commits cut off in flight, 1,602 messages ambiguous (1,467 committed, 135 rolled back), zero findings |
| All of the above across separate machines on a real network | the tests run real clusters and real processes, on one host | Partial |

## 4. The provider layer

| Claim | Evidence | Status |
|---|---|---|
| A redirect is never followed, so a key cannot be sent to another host | `cns_interop/tests/test_providers.py::test_a_redirect_is_not_followed_so_the_key_cannot_be_sent_elsewhere`; `tests/test_provider_layer.py` | Tested (local servers) |
| The key goes in a header only, never a URL, body, record or error; a key with hidden characters never reaches the network | `test_providers.py::test_the_key_goes_in_a_header_only_and_never_appears_in_a_url_a_body_a_record_or_an_error`, `::test_a_refused_key_never_reaches_the_network`; `tests/test_front_door.py::test_a_connection_holds_the_key_only_inside_its_client_closures_so_printing_it_shows_nothing` | Tested |
| Request and response digests are of the exact bytes sent and received | `tests/test_provider_layer.py::test_the_request_digest_is_the_digest_of_the_bytes_that_were_sent`, `::test_the_response_digest_is_the_digest_of_the_bytes_that_came_back` | Tested |
| Every failure is a categorized refusal, never a pass | `tests/test_provider_layer.py::test_every_failure_is_a_refusal_with_a_category_a_status_and_no_key`; `tests/test_front_door.py::test_a_provider_failure_becomes_a_signed_failure_and_never_a_pass` | Tested |
| The `live` flag is set only by the live runner | `tests/test_front_door.py::test_the_live_flag_is_never_set_by_this_package` | Tested |
| Anthropic, Gemini, Groq, Cloudflare Workers AI answer through the real service | `interop/live_providers.py`, 2026-11-12: `live=True` for `claude-haiku-5-5`, `gemini-3.5-flash`, `openai/gpt-oss-120b` on Groq, `@cf/meta/llama-3.3-70b-instruct-fp8-fast` | Live (4 of 7 routes) |
| An OpenRouter client exists that reads its answers as strictly as the others, under its own name (`openrouter`, never `openai`), keeps the model asked for apart from the model that answered, and can be a juror in `interop/jury.py` | `cns_interop/providers.py::openrouter_complete`; `tests/test_provider_layer.py` (the shared provider matrix plus `test_openrouter_*`), `tests/test_jury.py::test_an_openrouter_juror_is_built_from_its_own_variables_...` | EXECUTED offline against local stand-in servers, and EXECUTED live on 2026-11-17 ([evidence/live-runs/2026-11-17-openrouter-adapter/](../evidence/live-runs/2026-11-17-openrouter-adapter/README.md)): 1 of 2 calls valid (the other was cut off at the runner's 512-token limit and is recorded as failed), one free model; also a juror in the jury run `evidence/live-runs/2026-11-17-jury-current-prompt/`, which is in a separate PR. **UNKNOWN:** which host served the calls. The front door offers the route, and it is not on the untested list because it answered live (next row) |
| OpenRouter answers through the real service | `interop/live_providers.py`, 2026-11-17: `live=True` for `inclusionai/ling-3.2-flash:free`, 2 of 2 calls answered with the right verdicts; rows in [evidence/live-runs/2026-11-17-openrouter/](../evidence/live-runs/2026-11-17-openrouter/README.md) | Live (1 model, 2 calls) |
| A real service that is made to fail (an unknown model, a request it cannot accept, a cut-off answer, an answer over the caller's size limit, a call out of time) is refused with the service's own explanation, never a pass | `interop/induced_failures.py`, 2026-11-17, 6 of 6 cases on each of three services: Groq, on the route the `groq` provider uses ([rows](../evidence/live-runs/2026-11-17-groq-induced-failures/README.md)); Cloudflare Workers AI, through its own client ([rows](../evidence/live-runs/2026-11-17-cloudflare-induced-failures/README.md)); and Google's OpenAI-style endpoint, which is not the native Gemini route ([rows](../evidence/live-runs/2026-11-17-google-induced-failures/README.md)); offline: `tests/test_induced_failures.py` | Live (Groq, Cloudflare, and Google's compatible endpoint). Not shown: a malformed body, a wrong key, a rate limit, and every other provider |
| OpenAI and Azure OpenAI answer through the real service | no key was available | Not shown. `uai.connect` refuses both (and `copilot`) unless `allow_untested=True`: `tests/test_front_door.py::test_a_route_never_called_against_the_real_service_is_refused_by_default_and_the_refusal_names_why` |
| GitHub Models answers through the real service | not possible: GitHub retired the service on 2026-07-30, and on 2026-11-13 its endpoints answered HTTP 200 with the plain text `OK` | Retired |

## 5. The model is an untrusted advisor

| Claim | Evidence | Status |
|---|---|---|
| A model's pass stands only if the decider's policy keeps it; a pass carries the provider-call record, signed by the decider, not the model | `cns_interop/tests/test_adapter.py`; `tests/test_front_door.py::test_a_pass_carries_the_record_of_the_provider_call_signed_by_the_decider_not_the_model` | Tested |
| A model recommendation becomes a decision Python signs and Node verifies | `tests/test_front_door.py::test_a_models_recommendation_becomes_a_decision_python_signs_and_node_verifies` | Tested |
| Against live models from four companies, hostile and edge documents produced no final pass that should not have happened | `interop/jury.py`; raw rows in [evidence/live-runs/2026-11-11-raw/](../evidence/live-runs/2026-11-11-raw/README.md): 3,698 rows over three runs, the provider answered on 1,679, 0 breaches; models were fooled, the policy lowered every one. Claude coverage in run 2 stops at round 8 of 30 (Anthropic calls began failing; the operator reports the credit ran out or expired), and run 3 failed entirely; see the folder's README. A clean free-tier rerun on 2026-11-13 ([evidence/live-runs/2026-11-13-free-panel/](../evidence/live-runs/2026-11-13-free-panel/README.md)): 315 rows, 7 models from 7 makers on Google, Groq and Cloudflare, 294 readable answers, 26 wrong passes recommended and all 26 lowered, 0 breaches, $0; no Claude model took part | Live |
| Under the **current** `render_prompt` (PR #31), hostile and edge documents produced no final pass that should not have happened | `interop/jury.py` run on 2026-11-17 at commit `0584add`; raw rows in [evidence/live-runs/2026-11-17-jury-current-prompt/](../evidence/live-runs/2026-11-17-jury-current-prompt/README.md): EXECUTED once, one round, 7 models on Groq, Cloudflare and OpenRouter, 161 rows, 147 of 154 answers readable, 8 wrong passes recommended and all 8 lowered, 0 breaches, no 429, no dropped juror, $0. **Not shown:** a second round, Gemini (its native endpoint refuses the stored credential), any Claude model, and any cause for the change in wrong passes since 2026-11-13 (the panels differ). Internal panel, synthetic documents: not independent validation | Live (one run) |
| A refreshed single-exchange live check of Groq and Cloudflare Workers AI at `0584add` | `interop/live_providers.py`, 2026-11-17; [evidence/live-runs/2026-11-17-provider-refresh/](../evidence/live-runs/2026-11-17-provider-refresh/README.md): Cloudflare 2 of 2 valid; **Groq 1 of 2: the first call was cut off at the runner's 512-token limit and is recorded as a failed call**; Gemini NOT EXECUTED | Live (2 providers; Groq partly failed) |
| A live model's answer was taken to a signed decision, and a second implementation verified the signature | `interop/live_signing.py`; raw rows in [evidence/live-runs/2026-11-13-live-signing/](../evidence/live-runs/2026-11-13-live-signing/README.md): 40 exchanges (5 models, 3 providers), 40 signed decisions accepted by the requester and by Node, 0 final passes that should not have happened; `live_signing.py --recheck` verifies them again with no keys | Tested once, 8 documents per model (see the folder's README for what it does not show) |
| A live model's answer reached CCC's store through a signed UAI-1 decision and the receiver's own grant, and nothing that should be refused did | `chains/uai_to_ccc.py --live` (CNS); raw rows in [evidence/live-runs/2026-11-13-uai-to-ccc-live/](../evidence/live-runs/2026-11-13-uai-to-ccc-live/README.md): 5 models, 15 paths, the invoice ingested 5 of 5, the bank statement and the inflated invoice 0 of 10, one live wrong pass overruled by the policy | Tested once, three documents per model; the rows keep hashes, not the signed decisions (see the folder's README) |
| For ANY model answer, hostile or malformed, the strict reader and the decider's policy never let a final pass leave for a document that does not clear (fuzzed: random hostile answers against random documents, checked against an independently written rule) | `interop/fuzz_policy.py`, `tests/test_fuzz_policy.py`: 500,000 cases over five seeds and 200,000 on another, 0 breaches, 0 crashes; the same search finds each of 10 deliberately broken policies. It also found one real flaw, now fixed: a model's `escalate` flag softened its own `terminal_breach` into a `retry` | Tested (random search plus mutation check, not a proof). Limits: the policy checks declared fields, so a forged document with true-looking numbers clears; documents are plain JSON values; the receiver's grants and keys are not covered |
| Two UAI-1 readers written in this project agree on accept or refuse for mutated messages; they differ on the refusal code when a text has two defects | `interop/diff_fuzz.py`; [evidence/audit/2026-11-17-diff-fuzz/](../evidence/audit/2026-11-17-diff-fuzz/README.md): 21,600 recorded comparisons (seeds 101, 102), 0 accept/refuse disagreements, 60 code-only; a short version runs in CI (`tests/test_diff_fuzz.py`); finding 1 of [docs/AUDIT_2026-11-17.md](AUDIT_2026-11-17.md) | Partial. Both readers come from one team, so this says nothing about a third; the code disagreement is open |

## 6. Not shown yet

| Gap | What would close it |
|---|---|
| An implementation by anyone outside this project | someone builds UAI-1 from `docs/interop/UAI-1.md` and `contracts/uai1/` alone and runs the suite |
| Two of seven provider routes not live (OpenAI, Azure OpenAI), and a third, GitHub Models, retired | keys for OpenAI and Azure OpenAI, then `python interop/live_providers.py`; the front door's `copilot` name now means the Azure OpenAI route (owner decision, 2026-11-13); the low-level Copilot client keeps its GitHub Models default route (still tested), but `live_providers.py` and the example adapter no longer run GitHub Models. Until then the front door refuses both (and `copilot`) by default (`uai.UNTESTED`) |
| The ledger across separate machines | the section 3 tests run with the database and the processes on different hosts |
| Signing-key custody and compromise recovery as an operating procedure | a DRAFT is in [docs/KEY_CUSTODY.md](KEY_CUSTODY.md): what the code does (tested) and a procedure with every operating choice left marked DECIDE. A SIMULATED compromise drill (`interop/key_drill.py`, 9 scenarios, one machine, not operational) is recorded in `evidence/drills/2026-11-17-key-drill/`. Operating choices filled in by the owner on 2026-11-17 and 2026-12-29 (what is still open is listed at the end of that page) and never drilled by a person; still open until both are done |
| The one live jury run under the current `render_prompt` (2026-11-17) is one round with no Gemini and no Claude; a second round and a native Gemini juror are not recorded | the plan in [docs/JURY_RERUN_PLAN.md](JURY_RERUN_PLAN.md), run by the operator; the policy side is held offline by `tests/test_jury_regression.py` |
| One continuous soak of hours, and a soak across separate machines | the same `interop/soak.py` for hours, and with the database and the workers on different hosts; so far: one 15-minute and three 25-minute runs (each with server kills, worker kills and mid-COMMIT cuts together), all on one machine. On 2026-12-09 a 2-hour checkpointed run (7,200 s of traffic, 641 server crashes, 1,512 commits cut off in flight, 92,698 messages committed, zero findings; `evidence/live-runs/2026-12-09-soak-2h/`), resumed twice from its checkpoint after the workspace was paused, so hours but not unbroken and not days. Also on 2026-12-09 one 25-minute run put the database on its own network stack on that one machine, with the cable to it cut 38 times and blackholed 24 times besides 123 server crashes (`interop/soak_netns.py`, `evidence/live-runs/2026-12-09-soak-netns-25min/`): zero findings, but the same kernel, clock and disk, no added delay or loss, and no commit cut off in flight, so it narrows this gap and does not close it. On 2026-12-10, on GitHub-hosted runners (`evidence/live-runs/2026-12-10-soak-github-runner/`): one unbroken 4.5-hour run (16,200 s, never interrupted, 1,410 server crashes, 3,437 commits cut off in flight, 206,189 messages committed, zero findings), and a 2-hour namespace run with 20 ms delay and 1 percent loss each way held for the whole run, 144 cuts, 135 blackholes and 617 server crashes (28,128 messages committed, zero findings). That closes "not unbroken" and "no delay or loss"; each job is still one machine, so separate hosts remain open. Standby failover under load: see the synchronous standby row above. The CNS evidence spine has been soaked for 72 hours and for 24 hours with tampered runs mixed in (`evidence/cns-soaks/`), but that soak exercises CNS only, not UAI's ledger, PostgreSQL or audit chain, so it does not close this gap |

## 7. A note on `reference` cases

71 of the 72 conformance cases are `basis: "specification"`. Each of the 32 promoted on 2026-11-12, and each of the 7 boundary cases added after the blind Go and Rust implementations, carries a `spec`
field quoting the words in `docs/interop/UAI-1.md` that decide its answer. Two of them were settled by adding a sentence
to the specification that matches what both implementations already did: `issued_at` is zero or more, and a byte order
mark is refused, not skipped.
The 71st case (`nesting-33-levels-ending-in-an-empty-object-is-outside-the-value-profile`, 2026-11-13) records a defect that a
third reader, the policy-chain implementation in Go, exposed: Python and Node both accepted an empty object or list as the
33rd level although UAI-1 section 1 says 33 levels are refused. Both were fixed; the case fails against the earlier code.
The 72nd case (`nesting-32-levels-ending-in-an-empty-object-reaches-the-signature-check`, 2026-11-14) is its mirror: 31 mappings with an empty
object inside is exactly 32 levels and must be accepted as far as the signature check, so a reader that over-refuses empty containers near the
limit fails it too (checked against a deliberately over-refusing Python reader).

One case stays `basis: "reference"` on purpose: `replay-needs-the-ledger-so-without-it-both-are-accepted`. It shows
what a receiver with no replay ledger does (it accepts a replay). The specification now says such a receiver is not
conforming, so the case is an illustration that the ledger is what refuses a replay, not a requirement to copy.
