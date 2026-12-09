# UAI-2: the provider-neutral model interface, revision 1

> **Status.** Revision 1, written 2026-12-02 from the code at commit `42ca34f`. It describes the interface as it is
> implemented, so that someone else can implement it without reading the source. One implementation exists (Python,
> `uai/` and `cns_interop/providers.py`). A conformance suite of 105 cases checks an implementation against this text
> ([contracts/uai2/](../../contracts/uai2/README.md)); the reference passes it. A second implementation (Node,
> `interop/node/uai2.mjs`) was written on 2026-12-03 from this text and the suite, in an AI session run by the author,
> without consulting the reference's source; it passes the suite too. It is separately written, by the same project,
> not independent. No one outside the project has reviewed this text. Where the reference does something this text does not require, or does
> something questionable, Annex B says so instead of hiding it.

UAI-2 is the part of this repository that lets a caller ask a model for text without knowing which company runs the
model. It is one request shape, one response shape, one set of failure categories and one record of each call,
placed over several providers' different APIs. It is a separate thing from UAI-1, the signed decision protocol
([UAI-1.md](UAI-1.md)). UAI-2 does not sign, verify or authorize anything. A model reached through UAI-2 is an
untrusted source of text.

## 0. Conventions

The key words MUST, MUST NOT, SHOULD, SHOULD NOT and MAY are used as in RFC 2119 and RFC 8174, and only when in
capitals.

| Term | Meaning |
|---|---|
| caller | the code that builds a request and reads the response |
| implementation | code that offers the `generate` operation of section 2.5 |
| provider | a company's model service, reached over HTTPS |
| route | one way of reaching one provider: an endpoint, a key, a request format. Annex A lists the reference's routes |
| exchange | one HTTP request to a provider and the reading of its answer |
| profile | a named set of extra rules that narrows the general contract so a request means the same thing on every route |

Normative text is sections 1 to 8. Annexes A and B are informative.

## 1. Scope

In scope: the data a caller sends and receives (section 2), the portable text profile (section 3), how a failure is
reported (section 4), what the provider and model labels mean (section 5), the separate native data (section 6), the
record of each call (section 7), and the transport and key rules (section 8).

Out of scope for revision 1, and absent from the reference: streaming, tool or function calling, conversations with
more than one turn, images, audio or any other non-text input or output, asynchronous calls, retries, choosing a
provider automatically, and a way for a provider to declare what it supports. UAI-1 and the path from a model's answer
to a signed decision (`uai/judge.py`, [POLICY_CHAIN_SPEC.md](POLICY_CHAIN_SPEC.md)) are also out of scope.

## 2. The general contract

The general contract defines the shapes. It is wider than anything the reference can send; section 3 says what may
actually be sent today.

### 2.1 ModelRequest

| Field | Type | Rule |
|---|---|---|
| `model` | text | MUST be non-empty after leading and trailing whitespace is removed |
| `system_instruction` | text | any text, including empty |
| `user_messages` | ordered list of text | MUST hold at least one item; each item MUST be non-empty after whitespace is removed |
| `max_output_tokens` | integer | MUST be greater than zero. A boolean MUST NOT be accepted as an integer |
| `generation_settings` | mapping from text to (text, integer, number, boolean or null) | names MUST be non-empty after whitespace is removed; a number MUST be finite (no NaN, no infinity). Empty by default |

An implementation MUST refuse a request that breaks any rule above when the request is built, before anything is
sent. A built request MUST NOT change afterwards, including its settings mapping.

### 2.2 TokenUsage

| Field | Type | Rule |
|---|---|---|
| `input_tokens` | integer | MUST be zero or more; a boolean MUST NOT be accepted |
| `output_tokens` | integer | same |

Both fields are present together or the usage is absent. Counts are as the provider reported them and are not
checked against anything.

### 2.3 ModelResponse

| Field | Type | Rule |
|---|---|---|
| `content` | text | the answer. MAY be empty (Annex B, item 4) |
| `provider` | text | MUST be non-empty after whitespace is removed. Its meaning is fixed in section 5 |
| `model` | text | MUST be non-empty after whitespace is removed. Its meaning is fixed in section 5 |
| `completion_status` | one of the values in 2.4 | required |
| `usage` | TokenUsage or absent | absent when the provider did not report both counts as non-negative integers |
| `request_id` | text or absent | when present, MUST be non-empty after whitespace is removed |
| `native_response` | provider-specific data or absent | kept apart from every field above; section 6 |

### 2.4 Completion status

| Value | Meaning |
|---|---|
| `complete` | the provider reported that the answer ended normally |
| `max_tokens` | the provider reported that the answer was cut off at the output limit |
| `stopped` | the answer ended at a stop condition the caller set. Defined for later use. The portable profile sets none, so an implementation of that profile MUST NOT produce it |
| `unknown` | the provider did not say why the answer ended, or said something not listed above |

An implementation MUST NOT report `complete` unless the provider itself reported a normal ending. Not knowing is
`unknown`, never `complete`.

### 2.5 The operation

`generate(request) -> ModelResponse`, synchronous. It either returns one response or fails in one of the two ways in
section 4. It MUST NOT return a response for a failed call. One call MUST make at most one exchange with the provider;
retrying is the caller's choice, not the implementation's.

## 3. The portable text profile

The general contract allows requests that providers interpret differently. A system instruction, a second message
or a temperature setting does not mean the same thing on every route. The portable text profile removes those
differences by refusing them. It is the only profile defined in revision 1, and the only one the reference
implements (`uai/bridge.py::PortableTextProvider`).

### 3.1 Request rules

An implementation of the profile is configured with one provider label and one model name (section 5). Before
sending anything it MUST check, and MUST refuse as a caller error (section 4.1):

1. `request.model` not exactly equal to the configured model name;
2. a `system_instruction` that is not empty;
3. a number of `user_messages` other than one;
4. a `max_output_tokens` other than 512;
5. a `generation_settings` mapping that is not empty.

The reference checks them in this order. A conforming implementation MAY check them in another order; the outcome
for a request that breaks any one of them is the same refusal.

### 3.2 What is sent

The implementation MUST send the one user message as the only user turn, with an output limit of 512 tokens in the
provider's own field for it, and MUST NOT add a system instruction, an example, a tool definition, a sampling setting
or any other instruction of its own. Fields the provider's API requires (the model name, an API version) are not
additions. Annex A shows the request body the reference sends on each route.

### 3.3 What is accepted

The implementation MUST read the provider's answer strictly and MUST fail the call (section 4.2) unless the answer
is exactly one text answer:

- a single answer: one candidate or one choice. Zero or several MUST fail;
- in a single text part. A non-text part, several text parts, a tool call or a provider refusal field MUST fail.
  The refusal fields of this revision's formats are the Chat Completions message's `refusal` and Gemini's
  `promptFeedback.blockReason`; either fails the call when it is present and not null, whatever its value and
  whatever else the body holds. Anthropic reports a refusal as an ending (`refusal`), which the next point covers.
  Blocks the provider marks as reasoning (for example Anthropic's `thinking` and `redacted_thinking`) MUST be skipped,
  not read as the answer;
- that ended normally, or was cut off at the output limit. Any other ending the provider reports (a content filter,
  a refusal, an error) MUST fail.

The answer body MUST be valid UTF-8 with no byte order mark. A body that is not MUST fail with
`invalid_response`; an implementation MUST NOT replace the bytes it cannot decode and return the rest. A body in
which one JSON object names the same key twice MUST also fail with `invalid_response`, whichever value a parser
would keep, and so MUST a body in which any key or string holds a lone surrogate escape (for example `\ud800` without
the escape that completes it), which is not Unicode text.

A cut-off answer is returned with status `max_tokens`, not refused, because the profile delivers text, not a
decision. A caller that must not act on part of an answer MUST check `completion_status`.

### 3.4 Status mapping

| Provider's own finish value | Status |
|---|---|
| `end_turn` (Anthropic), `STOP` (Gemini), `stop` (Chat Completions format) | `complete` |
| `max_tokens` (Anthropic), `MAX_TOKENS` (Gemini), `length` (Chat Completions format) | `max_tokens` |
| absent or empty | `unknown` |

Finish values are compared exactly: case, spaces and every other character count, so `End_Turn`, `end_turn` with a
space before it, and `Stop` are not in the table. On the routes of this revision, a reported value that is not in the table is an ending
section 3.3 does not accept, and the call fails with `invalid_response`; only a value that is absent or empty gives
`unknown`. A route added later MUST say which of its finish values map to `complete` and `max_tokens`.

### 3.5 Routes that do not report an ending

Some answer formats never say why an answer ended (the older Cloudflare Workers AI answer, `{"response": text}`).
For such an answer an implementation MUST report `unknown`, never `complete`, and the caller cannot tell a cut-off
answer from a whole one. The rule follows the format of each answer, not the route: a route that can answer in both
formats (Cloudflare Workers AI) reads an answer in a format that reports its ending under sections 3.3 and 3.4 (Annex
B item 3). An implementation SHOULD know which of its routes can answer in a format like this and record it (the
reference marks the route with `reports_finish=False` in `uai/connect.py`).

## 4. Failures

There are two kinds, and they MUST be kept apart.

### 4.1 Caller errors

A request that breaks section 2.1 or 3.1, or a call configured with an address that breaks section 8 item 1 or a key
that breaks section 8 item 5, is a mistake by the caller. It MUST be refused before any exchange is made, and it MUST
NOT be reported as a provider failure. The reference raises `ValueError` or `TypeError`.

### 4.2 Execution failures

Anything that goes wrong once the call is under way MUST be reported as an execution failure with two parts:

- `category`: one word from the table below, at most 80 characters;
- `reason`: a sentence for people, at most 200 characters.

An execution failure MUST NOT carry an API key or any part of one, and MUST NOT carry the error object the provider
library or the HTTP stack raised (whose fields can hold headers, addresses or keys). The reference raises
`uai.ProviderExecutionError` and deliberately does not chain the original exception.

| Category | When |
|---|---|
| `timeout` | the whole exchange did not finish within the deadline (section 8) |
| `connection_error` | the provider could not be reached |
| `rate_limit` | the provider answered HTTP 429 |
| `authentication` | the provider answered HTTP 401 |
| `permission` | the provider answered HTTP 403 |
| `http_error` | the provider answered any other status outside 200 to 299 |
| `response_too_large` | the answer was larger than the size cap (section 8) |
| `invalid_response` | the provider answered, but not with exactly one text answer that ended acceptably (section 3.3). This includes an answer that is not JSON, a blocked or filtered answer, and a provider's refusal |
| `provider_error` | the provider reported an unsuccessful run in a field its answer format defines for that (Cloudflare Workers AI's `success: false`), or the implementation failed in a way it cannot place |
| `identity_mismatch` | the response's labels differ from the configured ones (section 5) |

A status between 200 and 299 whose body carries an `error` field that is present and not null, instead of an answer
or beside one, on a format with no field for an unsuccessful run, is `invalid_response`: the provider has said
something went wrong, so it is not exactly one text answer that ended acceptably. An `error` field that is null is
no error.

An implementation MUST NOT invent a new category for a failure that fits one above. A new category is a change to
this specification. A caller that meets a category it does not know MUST treat it as a failure, not a success.

## 5. Provider identity

`ModelResponse.provider` is the label the implementation's configuration gives the route (Annex A, column "label").
`ModelResponse.model` is the model name the caller configured. They name what was asked for, not what answered.

An implementation MUST fail with `identity_mismatch` if the result it built carries labels that differ from its
configuration. This catches a wiring mistake. It is not, and MUST NOT be described as, verification of which
service or model produced the answer: no provider signs its answers, and some routes (routers such as OpenRouter)
can be answered by a different model than the one named. Whatever model name the provider reported SHOULD be kept in
`native_response` (section 6) and in the record of the call (section 7), where a reader can compare it with the
name asked for.

## 6. Native response

`native_response` holds provider-specific data next to the normalized fields, never mixed into them. A caller that
wants the same behaviour on every route MUST NOT depend on its contents. The reference puts four items in it:
`finish_reason` (the provider's own value), `model_reported`, `request_sha256` and `response_sha256` (section 7).

## 7. The record of each call: `uai.provenance.v1`

An implementation SHOULD record every exchange it attempts. The reference does, through
`cns_interop.providers.Provenance`. When it does, the record MUST have these fields:

| Field | Type | Meaning |
|---|---|---|
| `schema` | text | the record format: `uai.provenance.v1`. A change to any field's presence or meaning MUST change this value |
| `call_id` | text | an id made by the caller for this one record, unique per record. The reference uses 32 lowercase hexadecimal characters (a random UUID) |
| `provider` | text | the route's label |
| `model_requested` | text | the model name sent |
| `model_reported` | text | the model name the provider reported; empty if it reported none |
| `request_sha256` | text | lowercase hexadecimal SHA-256 of the exact request body bytes sent |
| `response_sha256` | text | lowercase hexadecimal SHA-256 of the response body bytes read, up to the size cap; empty if nothing was read |
| `latency_ms` | integer | time spent on the call, in milliseconds |
| `finish_reason` | text | the provider's own finish value; empty if none |
| `call` | text | `ok` if a usable answer came back; otherwise why not; `not-made` before the call |
| `outcome` | text | `pending`, then once only `accepted` or `rejected` |
| `reason` | text | why it was rejected; may be empty |
| `http_status` | integer or null | the status the provider answered, if it answered |
| `input_tokens`, `output_tokens` | integer or null | as the provider reported them |
| `request_id` | text | the provider's own id for the exchange; empty if none |

The digests MUST be taken over the bytes that actually left and arrived, not over a re-encoding of them. The
reference encodes a request body as JSON with keys sorted and hashes exactly those bytes.

**Encoding.** When written to a file, a record is one JSON object per line, keys sorted, UTF-8. The reference writes a
line when the record is settled as accepted or rejected.

**What it proves.** The record is the caller's own statement of what it sent and received. Nothing in it is signed by
the provider, and it MUST NOT be presented as proof to a third party of what a provider said.

## 8. Transport and key handling

Every exchange MUST meet these rules. They exist so that an API key reaches only the host it belongs to and a slow or
hostile server cannot hold the caller.

1. **Address.** The provider address MUST use `https`. Plain `http` is allowed only to a loopback address on the
   same machine (`127.0.0.1`, `::1`, `localhost`), for testing. Any other address is a caller error (section 4.1):
   it MUST be refused before any request is built, never reported as `connection_error`.
   An address is loopback only if the host it names, as a URL parser reads it, is one of these; the same text in the
   path, the user name or anywhere else does not make it loopback.
2. **Redirects.** A redirect MUST NOT be followed. It would carry the key to a second host.
3. **Deadline.** One deadline MUST cover the whole exchange: connecting, sending, waiting and reading together. A
   time limit per read is not enough. Past the deadline the call fails with `timeout` and nothing read is used. The
   reference uses 30 seconds by default (45 for Cloudflare Workers AI).
4. **Size cap.** The implementation MUST stop reading at a cap and fail with `response_too_large` above it. The
   reference's cap is 262,144 bytes.
5. **Key checks.** A key that contains whitespace, a control character or a format character (Unicode categories
   `Cc` and `Cf`) MUST be refused before any request is built. The error MUST NOT show the key or any part of it.
6. **Key placement.** The key MUST be sent in exactly one request header and nowhere else: not in the address, not in
   the body.
7. **Key exposure.** The key MUST NOT appear in a response object, a record, a log line, an error, or the printed form
   of any object the implementation returns.
8. **Error detail.** An implementation MAY include the provider's own error message in a reason, shortened, with any
   occurrence of the key replaced.

## Conformance

The suite in [contracts/uai2/](../../contracts/uai2/README.md) checks an implementation through a small adapter
program, against a stand-in provider on a loopback address (two cases use this machine's address outside loopback,
to check section 8 item 1). Each case names the section of this text that decides
it. Passing it is necessary for conformance, not sufficient: it covers the portable text profile on the six routes in
Annex A, and it leaves out the places listed in Annex B.

## Change control

This is revision 1. Any change to sections 2 to 8 that a conforming implementation would notice makes a new
revision, with a migration note under `docs/migrations/`. A change to the record fields in section 7 also changes the
`schema` value.

---

## Annex A (informative): the reference's routes

Seven routes are offered by `uai.connect`; the table lists the six that the conformance suite and the Node implementation cover, and OpenRouter, below it, is the seventh. Two of the six, `openai` and `copilot-azure` (with its old name `copilot`), have
never been called against the real service, so the reference refuses them as a caller error unless the caller passes
`allow_untested=True` (`uai.UNTESTED`). That is the reference's policy, not a rule of this specification. "Key" is the
environment variable read (the first that is set). The output
limit field carries 512 in the portable profile.

| Name in `uai.connect` | Label (section 5) | Key | Endpoint | Request body | Output limit field | Model reported from | Request id from | Reports an ending |
|---|---|---|---|---|---|---|---|---|
| `anthropic` | `anthropic` | `UAI_ANTHROPIC_API_KEY`, `ANTHROPIC_API_KEY` | `/v1/messages`, headers `x-api-key` and `anthropic-version: 2023-06-01` | `model`, `max_tokens`, `messages` with one user turn | `max_tokens` | `model` | `id` | yes (`stop_reason`) |
| `gemini` | `google` | `GEMINI_API_KEY` | `/v1beta/models/<model>:generateContent`, header `x-goog-api-key` | `contents` with one user part, `generationConfig` | `generationConfig.maxOutputTokens` | `modelVersion` | `responseId` | yes (`finishReason`) |
| `openai` | `openai` | `OPENAI_API_KEY` | `/v1/chat/completions`, bearer token | `model`, `messages` with one user turn, `max_tokens` | `max_tokens` | `model` | `id` | yes (`finish_reason`) |
| `copilot-azure` (also `copilot`) | `copilot-azure-openai` | `AZURE_OPENAI_API_KEY`, plus `AZURE_OPENAI_ENDPOINT` | `<resource>/openai/deployments/<deployment>/chat/completions?api-version=2024-10-21`, header `api-key` | as `openai`, without `model` | `max_tokens` | `model` | `id` | yes (`finish_reason`) |
| `groq` | `groq` | `GROQ_API_KEY` | `/openai/v1/chat/completions`, bearer token | as `openai` | `max_tokens` | `model` | `id` | yes (`finish_reason`) |
| `cloudflare` | `cloudflare-workers-ai` | `CLOUDFLARE_API_TOKEN`, plus `CLOUDFLARE_ACCOUNT_ID` | `/client/v4/accounts/<account>/ai/run/<model>`, bearer token | `messages` with one user turn, `max_tokens` | `max_tokens` | `result.model` (newer models only) | `result.id`, else the `cf-ray` header | in the newer Chat Completions shape (`finish_reason`); the older shape reports nothing (section 3.5), so the route is marked as not reporting |

Usage counts are read from `usage.input_tokens` and `usage.output_tokens` (Anthropic), `usageMetadata.promptTokenCount`
and `usageMetadata.candidatesTokenCount` (Gemini), and `prompt_tokens` and `completion_tokens` (the rest).

OpenRouter is offered by `uai.connect` as `openrouter` (Chat Completions format; key `OPENROUTER_API_KEY`; live runs
recorded). It is not in the conformance suite or the Node implementation. A client function for GitHub Models also
exists and is not offered (retired by GitHub on 2026-07-30). OpenAI and Azure OpenAI have never been called
against the real service, and no live run has yet gone through `uai.connect` or the typed bridge
([README_ENGINEERING.md](../../README_ENGINEERING.md) section C).

## Annex B (informative): where the reference differs or is weak

Found while writing this revision against commit `42ca34f`. None was fixed in the revision itself; each was a
candidate for a later change. Items 3, 4, 6 and 7, where the Node implementation followed the normative text and the
reference did not, were settled on 2026-12-04 by changing the reference to match the text; the text did not change.
Items 3, 4 and 7 now have suite cases. Item 6 cannot be caused from outside an implementation, so each
implementation's own tests cover it. Item 5, a path only the Python reference had, was removed the same day. Items 1,
2 and 8 were decided the same day without a change: each records why. Items 9 and 10 were found by an outside AI review and settled the same day.

1. **The identity check cannot fail on the front-door path.** `Connection.model_provider()` builds every result with
   the same labels the bridge was configured with, so `identity_mismatch` is reachable only from a hand-written
   provider function given to `PortableTextProvider`. Section 5 is still worth keeping; it is not exercised by the six
   routes. **Decided 2026-12-04: kept as is.** The check guards provider functions written by hand, and
   `tests/test_uai2_bridge.py::test_structured_result_rejects_identity_mismatch` exercises it.
2. **Refusals and filtered answers share a category with malformed ones.** An Anthropic `refusal`, a Gemini
   `SAFETY` ending and an answer that is not JSON all leave as `invalid_response`. A caller cannot tell "the provider
   declined" from "the provider sent something unreadable" without reading `reason`. A separate category (for
   example `refused`) would need a new revision. **Decided 2026-12-04: deferred to a later revision.** Revision 1 keeps
   `invalid_response` for both. A new category changes the text, both implementations and the suite, so it waits
   until an outside implementer can take part in the change.
   **Revisit trigger, set 2026-12-09:** this item is decided again at the first outside implementation report (issue
   #80) or on 2027-03-01, whichever comes first. A new category would separate only the refusals a provider flags (a
   refusal field, a safety ending, a block reason); a model that declines in plain text with a normal ending would
   still be `complete`, and the decision must say so.
3. **Settled 2026-12-04, in the reference.** Cloudflare's newer models were treated as if they never reported an
   ending, so a newer model that said `length` was failed with `invalid_response`. Sections 3.3 and 3.4 decide it: that
   answer did report its ending and is returned with `max_tokens`, as Node already did. Only the older answer shape,
   which reports nothing, is section 3.5. Suite case `cloudflare-chat-shape-cut-off-answer-is-returned-as-max_tokens`.
4. **Settled 2026-12-04, in the reference.** Cloudflare Workers AI failed an answer with no text while the other
   routes returned an empty `content`. Section 2.3 decides it: `content` MAY be empty, so an empty answer is returned
   on every route and in both Cloudflare shapes, as Node already did. The decision path is unaffected: its strict
   reader refuses empty text as it refuses any reply that is not the expected JSON. Suite cases
   `<route>-empty-answer-is-returned` and `cloudflare-legacy-empty-answer-is-returned-as-unknown`.
5. **Settled 2026-12-04, in the reference.** `PortableTextProvider` accepted a provider function that returned bare
   text and labelled it `complete` without any report from the provider, which section 2.4 forbids. Nothing in the
   repository used that path except its own tests. It is removed: bare text now fails with `invalid_response`, and a
   provider function returns a `ProviderResult` that says how the answer ended.
6. **Settled 2026-12-04, in the reference.** An unexpected error, one that is not one of the provider module's own
   refusals, reached the caller as `provider_error` with the reason "provider completion failed", which hid what went
   wrong. It now keeps its kind: the reason is "unexpected <class name> while reading the answer", as in Node. The
   error's message is still never copied, since it could hold anything, a key included. The suite cannot cause such an
   error from outside an implementation, so each implementation's own tests check it.
7. **Settled 2026-12-04, in the reference.** When a provider answered through Cloudflare's edge and its body carried
   no id, `request_id` held the `cf-ray` header, which names the edge exchange, not the provider's own request. The
   edge id now goes to `native_response.edge_id` and never to `request_id`, as in Node. Suite case
   `cloudflare-edge-id-is-never-the-request-id`.
8. **The decision path uses different output limits.** `Connection.complete`, used on the way to a UAI-1 decision,
   keeps each client's own default limit (16,000 for Anthropic, none sent for Gemini, 512 for the rest). Only the
   portable profile forces 512. The decision path is outside this specification but uses the same clients.
   **Decided 2026-12-04: kept as is, outside this specification.** The decision path reads its answer strictly as
   JSON and refuses one that reports being cut off, so a larger limit does not change what is accepted.
9. **Settled 2026-12-04, in the reference.** Found by an outside AI review (Grok) of this text. An answer that
   reports no ending at all (the field missing, null or empty) was failed with `invalid_response` by the reference
   and returned with `unknown` by Node, on every route. Section 3.4 maps "absent or empty" to `unknown`, section 2.4
   says not knowing is `unknown`, and the "any other ending the provider reports" of section 3.3 is about an ending
   that was reported. The reference now returns such an answer with `unknown`, as Node did. The decision path still
   refuses it. Suite cases `<route>-answer-with-no-ending-field-is-unknown` and
   `<route>-answer-with-a-null-or-empty-ending-is-unknown`.
10. **Settled 2026-12-04, in the reference.** Found by the same review. The reference trimmed whitespace from around a
   key read from the environment and sent the rest; Node refused such a key. Section 8.5 decides it: a key that
   contains whitespace is refused before any request is built, and whitespace around a key is in it. The reference no
   longer trims. Suite cases `a-key-with-a-leading-space-is-refused-before-sending` and
   `a-key-with-a-trailing-newline-is-refused-before-sending`.
11. **Settled 2026-12-04, in Node.** Found by a probe written in a Claude Code session to extend an outside AI
   hostile-input review (Grok). A body holding bytes that are not UTF-8 was refused by the reference and returned by Node as
   `complete`, with each bad byte replaced by U+FFFD, so the text the caller got was not the text the provider sent.
   Section 3.3 now says the body MUST be valid UTF-8 with no byte order mark. Node decodes strictly, as the
   reference did. Suite cases `<route>-answer-that-is-not-utf-8-is-invalid_response` and
   `gemini-answer-with-a-byte-order-mark-is-invalid_response`.
12. **Settled 2026-12-04, in the text and both implementations.** Found by the same hostile-input review. A body
   whose object named a key twice was read by both implementations, each keeping the last value, so two `stop_reason`
   or two `content` fields gave an answer chosen by the parser; a parser that keeps the first value or refuses would
   have returned something else. Section 3.3 now refuses such a body with `invalid_response`, and both
   implementations do, on the decision path as well. Suite cases `<route>-answer-that-repeats-a-key-is-invalid_response`.
13. **Settled 2026-12-04, in the text and both implementations.** Found by the same hostile-input review. A lone
   surrogate escape in an answer's text was returned by both implementations, so the caller received a string that
   cannot be written as UTF-8 and that some runtimes refuse to parse at all. Section 3.3 now refuses such a body with
   `invalid_response`, wherever in it the escape is, and both implementations do, on the decision path as well. Suite
   cases `<route>-lone-surrogate-in-the-text-is-invalid_response` and
   `groq-lone-surrogate-in-a-field-other-than-the-text-is-invalid_response`.
14. **Settled 2026-12-04, in the text and both implementations.** Found by the same hostile-input review. A 200
   whose body held a whole answer and an `error` object beside it was returned by both implementations as `complete`.
   Section 4.2 spoke only of an error object instead of an answer. It now covers an `error` field that is present and
   not null, beside an answer or instead of one, on the formats with no field of their own for a failed run
   (Cloudflare Workers AI has `success`); both implementations refuse it. Suite cases
   `<route>-error-field-beside-an-answer-is-invalid_response` and
   `copilot-azure-null-error-field-beside-an-answer-is-returned`.
15. **Settled 2026-12-05, in the text.** Found by an implementation written from the documents alone by an outside AI
   (Grok, in Go). Section 8 item 1 said an address MUST use `https` but not what kind of error breaking it is, and
   section 4.1 named only sections 2.1 and 3.1 as caller errors, so that implementation reported a plain `http`
   address to another host as `connection_error` while the suite expected a caller error. Both implementations by the
   authors already refused it before sending. Sections 4.1 and 8 now say so, and section 4.1 also names the key checks
   of section 8 item 5. Suite case `plain-http-to-another-host-is-refused-before-sending`.
16. **Settled 2026-12-05, in the text and both implementations.** Found by the same Go implementation, which did not
   refuse a Chat Completions `refusal` field: section 3.3 required a provider refusal field to fail but named none.
   Probing the field then showed the two implementations by the authors differed: the reference returned an answer
   whose `refusal` was `""`, `false` or `{}`, and one with a Gemini `promptFeedback.blockReason` beside a candidate;
   Node refused those but returned one whose `blockReason` was `""`. Section 3.3 now names both fields and fails the
   call when either is present and not null, the rule section 4.2 uses for `error`. Both implementations follow it.
   Suite cases `groq-refusal-field`, `openai-empty-refusal-field-is-invalid_response`,
   `openai-null-refusal-field-is-returned`, `gemini-block-reason-beside-a-candidate-is-invalid_response` and
   `gemini-empty-block-reason-is-invalid_response`.
17. **Settled 2026-12-05, in the text and the suite.** Found in the same Go implementation, which treated any
   address containing `127.0.0.1` as loopback: given `http://<this machine's outward address>:<port>/127.0.0.1` it sent
   the request, API key included, over plain `http` to a host outside loopback. Both implementations by the authors
   refused it before sending, but the suite could not see the difference, because its stand-in listened only on
   loopback. Section 8 item 1 now says the host the address names decides, and the runner can serve on this
   machine's outward address. Suite cases `plain-http-to-an-outside-host-whose-path-names-loopback-is-refused-before-sending`
   and `plain-http-to-an-outside-host-behind-a-loopback-user-name-is-refused-before-sending`; they need a machine with an
   address outside loopback, and fail rather than pass where there is none.

### Open items for later revisions

- Conformance cases for the Annex B items, once each is settled by changing the text or the code.
- Capability discovery: a way for a route to state what it supports (an ending report, a system instruction, more
  than one turn, settings) so that wider profiles can be defined without pretending every provider supports
  everything.
- A language-neutral encoding of `ModelRequest` and `ModelResponse`. Only the record in section 7 has one today.
