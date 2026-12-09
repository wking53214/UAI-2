# Known ambiguities and limits

These are places where UAI-1 or UAI-2 leaves a choice open, decides less than you might expect, or where the
conformance suites cannot check you. They are known to the authors. If you meet one, follow what is written here.
If you find another, report it with `DISAGREEMENT_REPORT.md`: a new entry here is the most useful thing an outside
implementation can produce.

## UAI-1

1. **A text with two defects may get either refusal code.** The code is fixed when a text has one defect. With two,
   for example `{"x":1.` (invalid JSON and a number with a fraction) or `{"x":1,"x":9007199254740993}` (a duplicate
   key and an oversize integer), both `malformed` and `profile` conform. The refusal itself is required. The two
   implementations by the authors pick different codes for these two texts. Source: UAI-1.md section 2, "One defect
   or two".
2. **The suite covers receiving only.** Sections 1 to 3: reading, opening the envelope, admitting the signer, and
   spending a message once. The exchange, disclosure, decisions, grants, revocation, clock trust and the ledger under
   failure have no cases. Source: the implementers guide, "What the suite covers, and what it does not".
3. **One case illustrates rather than requires.** The case marked `basis: "reference"` shows what a receiver without
   a replay ledger does. Such a receiver does not conform. Source: the implementers guide, "Running the conformance
   suite".

## UAI-2

4. **`identity_mismatch` cannot be produced through a route.** It is reachable only from a provider function written
   by hand, so the suite has no case for it. Source: UAI-2.md Annex B item 1.
5. **A provider that declines to answer and a malformed answer share one category.** Both are `invalid_response`;
   only `reason` tells them apart. Revision 1 keeps it so. Source: UAI-2.md Annex B item 2.
6. **The size cap's value is yours to choose.** Revision 1 leaves the response size cap to the implementation. The
   one case marked `basis: "reference"` uses the reference's 262,144 bytes. Source: `contracts/uai2/README.md`, "What
   the suite covers, and what it does not".
7. **Most of the section 7 record is not checked.** The suite does not check `schema`, `call_id` and the rest of the
   record. It checks only that any `request_sha256` or `response_sha256` you report is the digest of the bytes that
   actually moved. Source: `contracts/uai2/README.md`, same section and "What is checked".
8. **Paths outside the portable profile are outside the specification.** One implementation by the authors calls
   the same provider clients with other output limits on its way to a UAI-1 decision. Nothing in UAI-2 governs that
   path. Source: UAI-2.md Annex B item 8.
9. **The moment of the deadline is yours.** One deadline covers the whole exchange, and past it nothing read is used,
   but an answer completed at the last moment can land on either side, by your own clock. The suite checks only that
   a stalled call returns within the deadline plus 1.5 seconds. Source: UAI-2.md section 8 item 3; `contracts/uai2/
   README.md`, "What is checked".
10. **Where `latency_ms` starts and stops is not defined.** Two implementations can record different values for the
   same exchange. The suite does not check it. Source: UAI-2.md section 7.

Every Annex B item in UAI-2.md is either settled by a change or decided without one. Items 1, 2 and 8, decided
without a change, are entries 4, 5 and 8 above.
