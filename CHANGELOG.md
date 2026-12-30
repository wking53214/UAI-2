# Changelog

The wire format has its own version (`uai/1`) and does not change with the package version.

## 0.1.0 (not yet tagged)

Added
- The stand-in CNS rosters in `interop/demo.py` and two test files say what each gate's pass must be about (strict
  binding), so they run on CNS `v4.5.1` and on 5.0.0. No assertion changed. The package itself builds no roster.
- `interop/soak_patroni.py`: the soak across failovers Patroni performs (two servers, one etcd, strict synchronous
  mode), including a zombie primary that must fence itself, with a negative control without synchronous mode the checks
  must catch. CI installs Patroni and etcd. Evidence of a 30-minute run with 49 failovers
  (`evidence/live-runs/2026-12-11-soak-patroni-30min/`): zero findings.
- `soak.py`: a short run that reaches its planned length without a server crash is owed one.
- `interop/soak_failover.py`: the soak across repeated failovers to a synchronous standby, with an asynchronous
  negative control the checks must catch; `soak.py --require-sync`. Evidence of a 30-minute run with 153 failovers
  (`evidence/live-runs/2026-12-10-soak-failover-30min/`): zero findings.
- Evidence of two soaks on GitHub-hosted runners (`evidence/live-runs/2026-12-10-soak-github-runner/`): one unbroken
  4.5-hour run and a 2-hour namespace run with added delay and loss; zero findings in both.
- `.github/workflows/soak.yml`, started by hand only, and `interop/soak_netns.py --net-delay-ms/--net-loss-pct`.
- Evidence of a 2-hour checkpointed soak (`evidence/live-runs/2026-12-09-soak-2h/`): zero findings, resumed twice.
- `interop/soak.py --min-net-faults`: a run against a database elsewhere continues until that many network faults were
  injected, so the soak's fault tests no longer depend on chance.
- `interop/soak.py --dsn`: the soak can run against a database it does not own, crashing and restarting it with the
  operator's commands and injecting network faults; `--mid-commit` and `--state-dir` are refused with it.
  `interop/soak_netns.py` runs it with PostgreSQL on its own network stack on one machine, with cable cuts and blackholes.

Changed
- UAI-2 Annex B item 2 (one category for refusals and malformed answers) now has a revisit trigger: the first outside
  implementation report or 2027-03-01, whichever comes first. Text only; revision 1 is unchanged.

Added
- `SECURITY.md`: how to report a vulnerability privately, what to review (key handling, transport, reading a
  provider's answer), the threat model in plain words, and what is out of scope. It says no independent review has
  been done.
- `docs/interop/CALL_FOR_IMPLEMENTERS.md`: a public call for a person or team outside the project to implement UAI-2
  from the kit alone and send back the report, with what counts as independent and what the project does with it.
- `contracts/uai2/README.md` gains "Library defaults that break the text": how the default JSON handling of
  Python, JavaScript and Go differs from section 3.3 (repeated keys, bytes that are not UTF-8, a byte order mark, lone
  surrogates, truth tests on fields that fail when present), each checked on 2026-12-05.
- A UAI-2 implementer kit (`python contracts/uai1/build_kit.py --kit uai2`), built like the UAI-1 kit: documents only,
  no implementation source, identical bytes on every build. Both kits now hold `KNOWN_AMBIGUITIES.md` and
  `reproduce.py`, which checks the kit against its manifest and runs its suite against an adapter, writing a report.

Removed
- UAI-2 Annex B item 5: `PortableTextProvider` no longer accepts bare text from a provider function and labels it
  `complete`, which section 2.4 forbids. Such a result now fails with `invalid_response`; return a `ProviderResult`.
  Breaking for any outside code that relied on the old path; nothing in this repository did.

Fixed
- UAI-2 Annex B item 17 (same implementation, which sent a key over plain `http` to a host outside loopback
  because its address contained `127.0.0.1`): section 8 item 1 says the host the address names decides, and the
  UAI-2 runner can serve on this machine's address outside loopback (`lookalike`). Two new suite cases; both
  implementations by the authors already passed them. They need a machine with such an address and fail without one.
- UAI-2 Annex B item 16 (same implementation): section 3.3 names the refusal fields, the Chat Completions
  message's `refusal` and Gemini's `promptFeedback.blockReason`, and either fails the call with `invalid_response`
  when present and not null. The reference had tested them for truth, so it returned answers whose `refusal` was
  `""`, `false` or `{}`, and it had no `blockReason` check at all; Node returned an empty `blockReason`. Both fixed,
  on the decision path too. Four new suite cases.
- UAI-2 Annex B item 15 (found by an outside AI's Go implementation written from the documents, 2026-12-05):
  sections 4.1 and 8 now say that an address breaking section 8 item 1, like a key breaking item 5, is a caller error
  refused before any request is built. Text only; both implementations and the suite already behaved so.
- UAI-2 section 3.4 (same review), wording only: finish values are compared exactly, and on this revision's
  routes a reported value not in the table fails with `invalid_response`; only an absent or empty one is `unknown`.
  The old sentence ("every other value maps to `unknown` if the answer is accepted at all") misled two outside reviews.
  Both implementations already behaved this way; two new suite cases hold it.
- UAI-2 Annex B item 14 (same review): on the Anthropic, Gemini and Chat Completions formats, a 200 whose body
  carries an `error` field that is present and not null fails with `invalid_response` in both implementations, on the
  decision path as well, even when a whole answer is beside it. Both returned such an answer as `complete`. Section
  4.2 now says so; a null `error` is no error. Three new suite cases, which both implementations failed, and one for
  the null field.
- UAI-2 Annex B item 13 (same review): a provider's answer in which any key or string holds a lone surrogate
  escape fails with `invalid_response` in both implementations, on the decision path as well, instead of being
  returned as text that cannot be written as UTF-8. Section 3.3 now says so. Five new suite cases, which both
  implementations failed, and one that a surrogate pair (an emoji) is still returned.
- UAI-2 Annex B item 12 (same review): a provider's answer in which one JSON object names a key twice fails
  with `invalid_response` in both implementations, on the decision path as well, instead of being read with the
  last value kept. Section 3.3 now says so. Four new suite cases; both implementations failed all four.
- UAI-2 Annex B item 11 (a probe extending an outside AI hostile-input review, Grok, 2026-12-04): the Node
  implementation decodes a provider's answer as strict UTF-8. A body with bytes that are not UTF-8 fails with
  `invalid_response` instead of being returned as `complete` with U+FFFD in place of each bad byte. Section 3.3 now
  requires valid UTF-8 with no byte order mark. Five new suite cases; Node failed the four UTF-8 cases, the Python
  reference passed all five. The runner can now serve raw bytes (`bytes_hex`).
- UAI-2 Annex B item 10 (same review): `uai.connect` no longer trims whitespace from around a key read from the
  environment. Such a key is refused before any request is built, as section 8.5 says and as Node did; the error never
  shows the key. Breaking for a deployment whose key variable ends in a newline: remove the newline. Two new suite
  cases; the Python reference failed both. The operator tool `interop/live_providers.py` still trims a pasted key; it
  is not the UAI-2 interface.
- UAI-2 Annex B item 9 (found by an outside AI review, Grok, 2026-12-04): an answer that reports no ending at all
  (missing, null or empty) is returned with `unknown` in the portable profile, as sections 2.4 and 3.4 say and as Node
  did, instead of failing as `invalid_response`. The decision path still refuses it. Twelve new suite cases, two per
  route; the Python reference failed all twelve, Node passed them.
- UAI-2 Annex B item 3: on the Cloudflare Workers AI route, a newer model's answer that reports `length` is returned with
  `max_tokens` in the portable profile, as sections 3.3 and 3.4 say, instead of failing as `invalid_response`. New suite
  case; the Python reference failed it, Node passed it.
- UAI-2 Annex B item 4: on the Cloudflare Workers AI route, an empty answer is returned, in either answer shape, as on
  every other route (section 2.3: `content` MAY be empty), instead of failing as `invalid_response`. Seven new suite
  cases, one per route plus the older Cloudflare shape; the Python reference failed the two Cloudflare ones.
- UAI-2 Annex B item 6: an unexpected error in the Python bridge keeps its kind in the reason ("unexpected KeyError while
  reading the answer") instead of the bare "provider completion failed", as Node does. The message is still never
  copied.
- UAI-2 Annex B item 7: a `cf-ray` header no longer becomes `request_id` when the body carries no id. It goes to
  `native_response.edge_id`, as in Node. On the decision path the provenance record keeps `request_id` empty in that
  case; its format (`uai.provenance.v1`) is unchanged, so the edge id is not written to the provenance log. The
  conformance runner can now serve response headers (`serve.headers`); new suite case.

Changed
- UAI-2 wording, no behaviour change (outside AI review, Grok, 2026-12-04): section 3.5 and Annex A say the
  "reports no ending" rule follows each answer's format, not the route; section 4.2 says a 200 whose body is an error
  object is `invalid_response`, and `provider_error` is for a format's own unsuccessful-run field. Both implementations
  already behaved so; three new suite cases hold it. `KNOWN_AMBIGUITIES.md` gains the deadline's last moment and
  where `latency_ms` is measured.
- Under `UAI_PROFILE=production` both receiver programs also require at least one `--revocation-authority`, and refuse one
  that is also a decider on `--trust`: a stolen key can sign its own rotation, and only a separate authority can revoke it
  and withdraw the successor it named (audit finding 8). Any profile refuses a `--revocation-authority` that is not an
  agent identity.

Fixed
- The receiver programs (`interop/act.py`, `interop/node/act.mjs`) did not consult signed revocations: a decision from a
  revoked decider was permitted (shown against the Node program). Both now take `--revocations <file>` (one JSON format for
  both), `--revocation-authority` and `--max-revocation-age-ms`, refuse a revoked or rotated-away decider (`untrusted`) and
  a stale list (`unavailable`), and refuse to start on a list they cannot read in full. `UAI_PROFILE=production` now
  requires `--revocations` and `--max-revocation-age-ms`. Without the options (default profile) behaviour is unchanged.
- A compromised key could sign its own revoke or rotate dated far in the future before the authority's real revoke arrived, and the key stayed trusted until that date (Python and Node receivers). The earliest effective time any valid statement gives now wins, in either arrival order.

Added
- `uai.connect` and `uai.from_env` refuse the OpenAI and Azure OpenAI routes (and `copilot`) unless the caller passes
  `allow_untested=True`, because neither has been called against the real service. `uai.UNTESTED` names the set. Rebuilt
  from the unmerged 2026-11-17 branch `claude/uai2-untested-routes`.
- `docs/interop/UAI-2.md`, revision 1: the first written specification of the provider-neutral interface (request,
  response, portable text profile, failure categories, the `uai.provenance.v1` record, transport and key rules).
  Written from the code; its Annex B lists eight places where the reference differs or is weak. No code changed.
- `contracts/uai2/`: the UAI-2 conformance suite. 52 cases, a standard-library runner that plays the provider on a
  loopback address and checks what arrived there as well as what came back, and an adapter protocol any
  implementation can speak. The reference passes; `tests/test_uai2_conformance.py` shows the suite catches ten
  deliberate defects. CI runs it.
- `interop/node/uai2.mjs`: a second implementation of the UAI-2 portable text profile (Node, standard library only),
  written from `docs/interop/UAI-2.md` and the suite without consulting the Python source. It passes all 52 cases,
  and `tests/test_uai2_node.py` shows the suite catches twelve deliberate defects in it. It follows the specification
  text where Annex B items 3, 4, 6 and 7 say the reference does not. CI runs the suite against it.
- `uai.connect` and `uai.from_env`: one way in, six routes at that release (GitHub Models, a seventh, was retired by GitHub on 2026-07-30).
- `cns_interop.providers`: Groq and Cloudflare Workers AI clients beside Anthropic, Gemini, OpenAI and Copilot.
- The `provider-call` evidence kind: a pass can carry the decider's signed record of the provider call.
- `docs/QUICKSTART.md` and `interop/examples/uai_quickstart.py`.
- UAI-1 (specification, Python and Node implementations, conformance suite), moved from CNS unchanged.
- `interop/jury.py`: the same documents through models from several companies, keeping each model's recommendation
  apart from the decider's final verdict.
- 30 adversarial conformance cases and 9 boundary cases (72 in all), agreed by both implementations.
- Every provenance record names its format (`schema`, `uai.provenance.v1`) and carries its own `call_id`, so a log
  stays readable across format changes and a record can be named from elsewhere. The signed `provider-call` evidence is unchanged.

Changed
- The request digest in a provenance record is the digest of the bytes sent.
- A provider address must be https, or http to a loopback address.
- A provider call has an overall time limit, not only a limit per read.
- Cloudflare Workers AI requests are sent as `messages` and its Chat Completions answers are read by the same rules as
  the OpenAI-compatible routes.

Retired
- `uai2_gemini`, `uai2_groq`, `uai2_cloudflare` (they followed redirects). `uai2_factory` and `uai2_bridge` forward.

Known limits: see `docs/RELEASE_READINESS.md` and `docs/EVIDENCE.md` section 6. OpenAI and Azure OpenAI have not been run live; GitHub Models is retired.
