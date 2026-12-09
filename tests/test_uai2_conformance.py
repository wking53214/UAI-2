"""The UAI-2 conformance suite: the reference passes it, the committed file is what the generator makes, and the suite
catches each of ten deliberate defects. A suite that the reference passes but that catches nothing would prove nothing."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "contracts" / "uai2" / "run_conformance.py"
REFERENCE = ROOT / "interop" / "conformance" / "uai2_reference_adapter.py"

# The reference adapter with one defect, chosen by argv[1]. Each patch breaks one rule of docs/interop/UAI-2.md.
MUTANT = r'''
import dataclasses, functools, importlib, json, sys, urllib.request
sys.path.insert(0, ROOT)
sys.path.insert(0, ROOT + "/interop/conformance")
import uai2_reference_adapter as ref
from cns_interop import providers as p
kind = sys.argv[1]
if kind == "follow-redirects":
    p._NoRedirect.redirect_request = urllib.request.HTTPRedirectHandler.redirect_request
elif kind == "add-a-setting":
    encode = p._encode
    p._encode = lambda body: encode({**body, "temperature": 0})
elif kind == "no-key-check":
    p._check_key = lambda key: None
elif kind == "no-address-check":
    p._check_url = lambda url: None
elif kind == "no-size-cap":
    c = importlib.import_module("uai.connect")
    big = functools.partial(p.openai_complete, max_response_bytes=10**9)
    c.PROVIDERS = {**c.PROVIDERS, "openai": dataclasses.replace(c.PROVIDERS["openai"], make=big)}
for line in sys.stdin:
    op = json.loads(line)
    out = ref.handle(op)
    if kind == "unknown-reported-as-complete" and out.get("response", {}).get("completion_status") == "unknown":
        out["response"]["completion_status"] = "complete"
    if kind == "key-in-an-error" and "caller_error" in out:
        out["caller_error"] += " key=" + op["key"]
    if kind == "wrong-request-digest" and "record" in out:
        out["record"]["request_sha256"] = "0" * 64
    if kind == "cut-off-refused" and out.get("response", {}).get("completion_status") == "max_tokens":
        out = {"failure": {"category": "invalid_response", "reason": "cut off"}}
    if kind == "canned-answer" and op["op"] == "generate":
        out = {"response": {"content": "hello", "provider": "openai", "model": "stand-in-model",
                            "completion_status": "complete", "usage": None, "request_id": None}}
    print(json.dumps(out), flush=True)
'''


def _run(cmd: str) -> dict:
    done = subprocess.run([sys.executable, str(RUNNER), "--json", "--cmd", cmd], capture_output=True, text=True,
                          timeout=300, cwd=ROOT)
    return json.loads(done.stdout)


def test_the_committed_suite_is_what_the_generator_makes():
    done = subprocess.run([sys.executable, "interop/vectors/make_uai2_conformance_suite.py", "--check"],
                          capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 0, done.stdout


def test_the_reference_passes_every_case():
    summary = _run(f'"{sys.executable}" "{REFERENCE}"')
    assert summary["failures"] == [], summary["failures"]
    assert summary["not_applicable"] == []
    assert sum(summary["passed"].values()) == summary["cases"] >= 50


@pytest.mark.parametrize("defect, case", [
    ("canned-answer", "openai-http-500"),
    ("follow-redirects", "a-redirect-is-not-followed"),
    ("add-a-setting", "openai-normal-answer"),
    ("no-key-check", "a-key-with-whitespace-inside-is-refused-before-sending"),
    ("no-address-check", "plain-http-to-another-host-is-refused-before-sending"),
    ("no-size-cap", "an-answer-above-the-size-cap-is-refused"),
    ("unknown-reported-as-complete", "cloudflare-legacy-answer-without-an-ending-is-unknown"),
    ("key-in-an-error", "a-system-instruction-is-refused"),
    ("wrong-request-digest", "groq-normal-answer"),
    ("cut-off-refused", "gemini-cut-off-answer-is-returned-as-max_tokens"),
])
def test_the_suite_catches_a_deliberate_defect(tmp_path, defect, case):
    script = tmp_path / "mutant.py"
    script.write_text(f"ROOT = {str(ROOT)!r}\n" + MUTANT, encoding="utf-8")
    summary = _run(f'"{sys.executable}" "{script}" {defect}')
    failed = {f["case"] for f in summary["failures"]}
    assert case in failed, f"{defect} was not caught by {case}; failed: {sorted(failed)}"
