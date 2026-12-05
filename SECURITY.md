# Security policy, and a request for review

**Status:** no independent security review of this repository has been done. The only audit is the project's own
(`docs/AUDIT_2026-11-17.md`), which says it is a self-audit. Outside AI assistants have read the UAI-2 text as
hostile readers (`evidence/outside-reviews/`); that is not a security review either. If you review it, you will be
the first.

## Reporting a vulnerability

Report privately through GitHub: the repository's **Security** tab, **Report a vulnerability**. Please do not open a
public issue for something that could be used against a deployment before it is fixed.

Include what you did, what happened, what you expected, and the commit you tested. A failing test or a short script
is the most useful form. Never send a real API key or private key; the suites use throwaway keys only.

This is a small project with one maintainer. There is no bounty and no guaranteed response time. What happens to a
report:

1. It is reproduced. If it reproduces, it becomes a failing test before anything is fixed.
2. The fix goes through the same numbered, tested steps as every other change, and the specification changes only
   where the text was wrong, never to fit a defect in the code.
3. Once fixed, the report is published under `evidence/outside-reviews/` with each file's SHA-256, credited as you ask
   (or anonymous), and labelled for what it is.

Only `main` is supported. No release has been tagged.

## What to review

Three areas carry the security weight. Each names the rule and the code that is meant to meet it.

| Area | The rule | Code |
|---|---|---|
| API key handling | UAI-2 section 8 items 5 to 7: a key with whitespace, control or format characters is refused before anything is sent; the key goes in exactly one request header; it never appears in a response, record, log line, error or printed object | `cns_interop/providers.py`, `interop/node/uai2.mjs` |
| Transport | UAI-2 section 8 items 1 to 4: `https` only, except plain `http` to a host that is loopback as a URL parser reads it; no redirect followed; one deadline over the whole exchange; a size cap | the same two files |
| Reading a provider's answer | UAI-2 section 3.3: strict UTF-8 with no byte order mark, no repeated key, no lone surrogate, an `error` or refusal field that is present and not null fails the call; nothing in the answer is taken as more than text | the same two files, and `uai/bridge.py` (the check on the completion status) |

Also in scope, if you have time: the signed decision format and the receiver that acts on it. UAI-1 sections 2 and 3
(strict reading, Ed25519 verification that refuses non-canonical and small-order keys, replay by `(from, id)`), and
UAI-1 section 7a (a valid signature is never permission). Code: `cns_interop/`, `interop/act.py`,
`interop/node/act.mjs`. The deployment choices are in `docs/interop/SECURITY_PROFILES.md`.

## Threat model, in plain words

Who is trusted, and who is not:

- **The provider's server is not trusted.** Assume it is hostile or compromised: it can send any bytes, any status,
  any headers, a redirect, an endless body, or nothing. The rules above exist so that such a server can neither
  learn the key it was not meant to have nor make the caller accept a malformed answer as a good one.
- **The network is not trusted.** Outside the loopback interface, only TLS (`https`) protects the key. Plain `http`
  is allowed to loopback only, for tests.
- **The model's text is not trusted.** It is returned as text. In the decision path it is advice; the decider's policy decides (`docs/EVIDENCE.md` section 5).
- **The caller is trusted** with its own key and configuration, but a mistake in its configuration (an address that
  is not loopback over plain `http`, a key with a stray newline) must be refused before the key leaves the machine.
- **A sender of a signed message is not trusted** until the receiver's own trust list and grants say so.

The question for a reviewer: can a hostile provider, network or sender make the code send a key where it should not,
accept an answer or a message that the text says to refuse, or act without the receiver's own permission?

## Out of scope

- **CNS**, which this repository pins by commit and does not change. Report CNS issues to CNS.
- **Real providers' behaviour.** Every test uses a stand-in; what a live provider sends today is not shown here.
- **Volume denial of service** against a deployment, and anything that needs root on the caller's machine.
- **Key custody procedures.** `docs/KEY_CUSTODY.md` records what is decided and what is not exercised (a hardware
  token, a human delivery channel); that is a known gap, not a finding.
- **Known limits already written down:** the open findings in `docs/AUDIT_2026-11-17.md`, the items in
  `docs/interop/implementers/KNOWN_AMBIGUITIES.md`, and UAI-2 Annex B. A new consequence of one of these is in scope.
