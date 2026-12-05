# Call for implementers: UAI-2

**Wanted:** one person or team outside this project to implement UAI-2 in a language of their choice, from the
documents alone, and send back the conformance report. No provider account, API key or payment is needed.

## Why this matters

UAI-2 is a contract for calling a language model through one interface, whatever the provider. A contract is only
as good as its text: if two strangers read it and build programs that behave the same, the text is precise. Today
that has not been shown. Every implementation that passes the suite was written inside this project, and the one
written outside it (a Go adapter by an AI the owner directed, `evidence/outside-implementations/2026-12-05-grok-uai2-go/`)
is not independent. So the claim "the provider interface can be implemented independently" is recorded as
**NOT ESTABLISHED** in `CLAIM_EVIDENCE_CROSSWALK.md`. Your implementation is what would settle it, either way.

A failure is as useful as a pass. Each disagreement is a bug in your code, a bug in ours, or a sentence in the
specification that two careful readers took differently. The Go attempt found three of the last kind
(`docs/interop/UAI-2.md` Annex B items 15 to 17).

## What to build

A conformance adapter: a program that reads one JSON request per line on standard input, makes one model call in the
UAI-2 portable text profile, and writes one JSON answer per line. The protocol is in `contracts/uai2/README.md`,
section "The adapter protocol". You implement the six routes in `docs/interop/UAI-2.md` Annex A, or as many as you
choose; a route you do not offer is reported as not applicable, not as failed.

Read these, and only these:

| File | What it is |
|---|---|
| `docs/interop/UAI-2.md` | the specification |
| `contracts/uai2/README.md` | the adapter protocol and what the suite checks |
| `docs/interop/implementers/KNOWN_AMBIGUITIES.md` | what the text leaves open. Read it before you start |
| `contracts/uai2/conformance-suite.json` | the cases, as plain data |

Do **not** read `cns_interop/`, `uai/`, `interop/` or any other implementation code in this repository. The kit below
holds none, so working from the kit is the easy way to stay clean.

Section "Library defaults that break the text" in `contracts/uai2/README.md` lists, for Python, JavaScript and Go,
where a language's default JSON and text handling breaks a rule of section 3.3. Most of the Go attempt's failures
were there.

## Get the kit

Download `uai2-kit.zip` from the repository's GitHub release for UAI-2 and check its SHA-256 against the one in the
release notes. Or build it yourself from a checkout (Python 3, standard library only):

    python contracts/uai1/build_kit.py --kit uai2 --out uai2-kit.zip

The zip extracts to `uai2-kit/`. Every file's SHA-256 is in `MANIFEST.sha256`; `reproduce.py` checks them before it
runs anything.

## Run it

From the extracted `uai2-kit/` folder:

    python reproduce.py --cmd "<your adapter command>" --out report.json

Two cases (section 8 item 1) serve on this machine's address outside loopback, so run it on a machine that has one.
Where there is none those two fail and say why.

## Send it back

Open an issue on this repository titled "UAI-2 implementation report: <language>", and attach:

1. `report.json`, unedited.
2. Your adapter's source, or a link to it, so the project can run it again. If you cannot share the source, say so;
   the result is then recorded as CLAIMED, not EXECUTED.
3. One `docs/interop/implementers/DISAGREEMENT_REPORT.md` per case you fail or think is wrong.
4. A short statement: who you are (a name, a team or anonymous), what you read, how long it took, and whether you
   used an AI assistant and for what. Using one is fine; not saying so is not.

Do not send keys or secrets. The suite uses throwaway test keys only.

## What counts as independent

Your report counts toward the claim if all of these hold:

- you are not the owner of this repository, and the owner did not direct or pay for the work;
- you did not read the implementation code named above;
- the project can run your adapter against the kit and get your result.

An implementation that misses one of these is still welcome and is published, labelled for what it is.

## What the project does with it

The project runs your adapter against the same kit, publishes your files under `evidence/outside-implementations/`
with each file's SHA-256 (as it did for the Go attempt), credits you as you ask, and changes the specification or
the reference for every disagreement that is the text's or ours, through the same numbered, tested steps as Annex B.
Nothing you send is edited. Whatever the result, `CLAIM_EVIDENCE_CROSSWALK.md` changes only on the evidence.

## What this does not ask for

A security review (that is `SECURITY.md`), live provider calls, or UAI-1. A UAI-1 implementation is welcome too: its
guide is `docs/interop/implementers/README.md` and its kit is built with
`python contracts/uai1/build_kit.py --out uai1-kit.zip`.
