# Outside AI re-run by Grok, 2026-12-04

Three reports from an AI assistant made by another company (Grok, free tier), which the owner asked to install and
check this repository in its own environment. **CLAIMED, not independent review**: the owner commissioned and
directed it, it re-ran this project's own tests on this project's own code, and nobody outside the project wrote or
reviewed anything. See `docs/EVIDENCE.md` for how it is counted.

## Files

| File | SHA-256 | What it is |
|---|---|---|
| `1-first-report-no-commit.txt` | `7240ca814aead94a5ebe5d3fdb1b3d9f417a389d0d15ba859fc29086330b95a9` | Its first report, before it was given instructions. No commit, versions or raw output. From its 52-case UAI-2 count it ran a commit before the PR #74 merge |
| `2-rerun-on-5d938c2.txt` | `dad51934e8c1340591a3dd84e1f502879fdeac1dad2ff7bbfbee8699e3e4f19b` | Its re-run on `5d938c2` (the PR #74 merge) from a written instruction: environment, the four conformance results, Node tests, why the full pytest run could not complete. The last line, its `uname -a`, came in a separate message and is appended here |
| `3-followup-pytest-subset.txt` | `9fe696a9b05f37e3b8fa0e8aec8013571260c9c1ed44347b92c7b25abc79e42e` | Its answer to a follow-up instruction: the commit, `git status --porcelain`, and the pytest output for a named seven-file subset |

## How these files were made

The owner pasted each report into a Claude Code session; Claude Code wrote it to these files. They were not received
from Grok directly, so their only provenance is that chain. The text is as pasted with one change: each em dash
(U+2014) is written as `--`, because this repository's documents use none. Nothing else was edited.

## What was checked here

- The commit in reports 2 and 3, `5d938c210462a35b3623ff14978306321d10aa80`, is the PR #74 merge on `main`.
- The seven test files named in report 3 hold exactly 99 tests at that commit (`pytest --collect-only`, run in the
  Claude Code session on 2026-12-04), matching its "99 passed".
- Its conformance and Node results match the session's own runs on the same code.

## What it does not show

An implementation by anyone outside the project; a review of the design or the security; the PostgreSQL ledger tests
(its environment had no server binaries); the full test suite; any live provider call. Its environment details are its
own statements.
