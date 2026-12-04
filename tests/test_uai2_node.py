"""The second UAI-2 implementation (Node, interop/node/uai2.mjs) passes the conformance suite, and the suite catches
deliberate defects in it too. A suite that catches defects only in the code it was written beside would prove less."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "contracts" / "uai2" / "run_conformance.py"
NODE_DIR = ROOT / "interop" / "node"
LIBRARY = "uai2.mjs"
ADAPTER = "uai2_conformance_adapter.mjs"


def _run(adapter: Path) -> dict:
    assert shutil.which("node"), "node is not on PATH; this test needs the second implementation"
    done = subprocess.run([sys.executable, str(RUNNER), "--json", "--cmd", f'node "{adapter}"'],
                          capture_output=True, text=True, timeout=300, cwd=ROOT)
    return json.loads(done.stdout)


def test_the_node_implementation_passes_every_case():
    summary = _run(NODE_DIR / ADAPTER)
    assert summary["failures"] == [], summary["failures"]
    assert summary["not_applicable"] == [], "the Node implementation offers all six routes"
    assert sum(summary["passed"].values()) == summary["cases"] >= 50


# Each defect: one text in uai2.mjs, what replaces it, and the case that must then fail. Each breaks one rule of
# docs/interop/UAI-2.md. The patched copy runs from a temporary folder; the real file is never changed.
DEFECTS = [
    ("unknown-reported-as-complete", 'finished(r.response, null, "unknown"', 'finished(r.response, null, "complete"',
     "cloudflare-legacy-answer-without-an-ending-is-unknown"),
    ("no-size-cap", "export const SIZE_CAP = 262_144;", "export const SIZE_CAP = Infinity;",
     "an-answer-above-the-size-cap-is-refused"),
    ("no-key-check", "if (KEY_FORBIDDEN.test(key)) {", "if (false) {",
     "a-key-with-whitespace-inside-is-refused-before-sending"),
    ("no-address-check", 'if (u.protocol === "http:" && LOOPBACK.has(u.hostname)) return u;',
     'if (u.protocol === "http:") return u;', "plain-http-to-another-host-is-refused-before-sending"),
    ("add-a-setting", "messages: [{ role: \"user\", content: text }], max_tokens: PORTABLE_LIMIT,\n});",
     "messages: [{ role: \"user\", content: text }], max_tokens: PORTABLE_LIMIT, temperature: 0,\n});",
     "openai-normal-answer"),
    ("wrong-request-digest", "request_sha256: sha256(bodyBytes)",
     'request_sha256: sha256(Buffer.concat([bodyBytes, Buffer.from(" ")]))', "groq-normal-answer"),
    ("cut-off-refused", 'if (value === cutOff) return "max_tokens";', 'if (value === cutOff) return "refuse";',
     "gemini-cut-off-answer-is-returned-as-max_tokens"),
    ("key-in-an-error", 'throw new CallerError("a system instruction is not portable (3.1)")',
     'throw new CallerError("a system instruction is not portable " + key)', "a-system-instruction-is-refused"),
    ("deadline-too-late", "}, deadlineMs);", "}, deadlineMs * 10);", "the-deadline-covers-the-whole-exchange"),
    ("reasoning-read-as-answer", 'b.type === "thinking" || b.type === "redacted_thinking"', "false",
     "anthropic-thinking-blocks-are-skipped"),
    ("refusal-ignored", "if (msg.refusal !== undefined && msg.refusal !== null) fail", "if (false) fail",
     "groq-refusal-field"),
    ("two-choices-accepted", "body.choices.length !== 1", "body.choices.length < 1", "copilot-azure-two-choices"),
]


@pytest.mark.parametrize("defect, old, new, case", DEFECTS, ids=[d[0] for d in DEFECTS])
def test_the_suite_catches_a_deliberate_defect_in_node(tmp_path, defect, old, new, case):
    source = (NODE_DIR / LIBRARY).read_text(encoding="utf-8")
    assert source.count(old) == 1, f"{defect}: the text to break is not in {LIBRARY} exactly once"
    (tmp_path / LIBRARY).write_text(source.replace(old, new), encoding="utf-8")
    shutil.copy(NODE_DIR / ADAPTER, tmp_path / ADAPTER)
    summary = _run(tmp_path / ADAPTER)
    failed = {f["case"] for f in summary["failures"]}
    assert case in failed, f"{defect} was not caught by {case}; failed: {sorted(failed)}"
