"""A short differential fuzz of the Python and Node UAI-1 readers (interop/diff_fuzz.py). Both are written inside this project."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "interop"))

import diff_fuzz  # type: ignore[import-not-found]  # noqa: E402



def test_python_and_node_never_disagree_about_accept_or_refuse_on_mutated_messages():
    rep = diff_fuzz.run(seed=11, per_case=12)
    assert rep["comparisons"] == 12 * len(diff_fuzz.SUITE)
    assert rep["accept_vs_refuse_disagreements"] == [], rep["accept_vs_refuse_disagreements"][:2]
    assert rep["first_accepts"] > 0                       # some mutants still verify (harmless edits), so accepts are being compared


def test_the_fuzz_can_fail_a_reader_that_accepts_everything_is_reported(tmp_path):
    stub = tmp_path / "accept_all.py"
    stub.write_text("import sys, json\nfor line in sys.stdin:\n"
                    "    r = json.loads(line)\n"
                    "    print(json.dumps({'ok': True} if r['op'] == 'reset' else {'accept': {'digest': '00'}}), flush=True)\n")
    ref = [sys.executable, str(diff_fuzz.ROOT / "interop/conformance/reference_adapter.py")]
    rep = diff_fuzz.run(seed=11, per_case=4, cmds=[ref, [sys.executable, str(stub)]])
    assert rep["ok"] is False and rep["accept_vs_refuse_disagreements"]


def test_a_text_with_two_defects_is_refused_by_both_readers_with_either_code():
    """UAI-1 section 2, "One defect or two" (audit 2026-11-17 finding 1, option A): the refusal is required; the code
    may be malformed or profile. These are the audit's reproducers, on which the two readers pick different codes."""
    spec = (diff_fuzz.ROOT / "docs" / "interop" / "UAI-1.md").read_text(encoding="utf-8")
    assert "The refusal code is fixed when a text has **one** defect." in spec
    assert "both `malformed` and `profile` are conforming, and the refusal itself is required" in spec
    recv = diff_fuzz.SUITE[0]["steps"][0]["receive"]
    for cmd in ([sys.executable, str(diff_fuzz.ROOT / "interop/conformance/reference_adapter.py")],
                ["node", str(diff_fuzz.ROOT / "interop/node/conformance_adapter.mjs")]):
        reader = diff_fuzz.Adapter(cmd)
        try:
            for text in ('{"x":1.', '{"x":1,"x":9007199254740993}'):
                reader.ask({"op": "reset"})
                got = reader.ask({"op": "receive", **recv, "wire_text": text})
                assert got in ({"refuse": "malformed"}, {"refuse": "profile"}), (cmd[-1], text, got)
        finally:
            reader.close()
