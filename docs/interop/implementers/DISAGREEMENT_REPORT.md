# UAI-1 or UAI-2 disagreement report (template)

Copy this file, fill it in, and send it to the project (an issue on the repository is fine). One report per disagreement. Do not include
keys or secrets; the suite uses throwaway test keys only.

| Field | Your answer |
|---|---|
| Who you are (a team or a name; may be anonymous) | |
| Language and verifier library you used for Ed25519 | |
| Kit version (`manifest_sha256` from `reproduce.py`, the first line of `MANIFEST.sha256`, or the repository commit you took the files from) | |
| Did you work from the kit documents alone? (yes / no; if no, what else did you read) | |
| Case name (from `conformance-suite.json`) | |
| What your implementation returned | |
| What the suite expected | |
| The sentence in `UAI-1.md` or `UAI-2.md` you relied on | |
| Which is it? (a bug in yours / a bug in the reference / a sentence that is ambiguous or wrong / unsure) | |
| What would have prevented it | |

Also welcome: any step in `implementers/README.md` that you could not follow, any case you pass only because of a choice the text
does not fix, and any ambiguity that `KNOWN_AMBIGUITIES.md` does not already list.
