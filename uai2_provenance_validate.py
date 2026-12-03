"""Independent validator for UAI-2 provenance records.

Recomputes digests and re-checks every stage link from the stored record.
It shares no code with uai2_provenance; hashing is reimplemented here.
Usage: python3 -I uai2_provenance_validate.py RECORD.json [--prompt TEXT]
"""

import hashlib
import json
import re
import sys

HEX64 = re.compile(r"^[0-9a-f]{64}$")
PORTABLE_MAX_TOKENS = 512


def _sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _wire_body(provider, model, prompt, max_tokens):
    if provider == "google-gemini":
        return {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"maxOutputTokens": max_tokens}}
    if provider == "groq":
        return {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens}
    if provider == "cloudflare-workers-ai":
        return {"prompt": prompt, "max_tokens": max_tokens}
    return None


def validate_record(record, prompt=None):
    """Return a list of error strings. An empty list means every check passed."""
    errors = []

    def check(condition, message):
        if not condition:
            errors.append(message)

    check(record.get("schema") == "uai2.provenance.v1", "unexpected schema")
    execution_id = record.get("execution_id", "")
    check(execution_id.startswith("stack-exec-"), "execution_id is not a STACK execution id")

    body = dict(record)
    final = dict(body.get("final", {}))
    stored_hash = final.pop("record_sha256", None)
    body["final"] = final
    check(stored_hash == _sha(body), "record_sha256 does not match recomputed digest")

    stages = record.get("stages", {})
    req = stages.get("request", {})
    inv = stages.get("adapter_invocation", {})
    norm = stages.get("normalized_response", {})
    fin = record.get("final", {})

    check(req.get("stage_id") == execution_id + ":request", "request stage id not linked to execution")
    check(req.get("parent_id") is None, "request stage must be a root")
    check(inv.get("execution_id") == execution_id, "adapter invocation not linked to execution id")
    check(inv.get("parent_id") == req.get("stage_id"), "adapter invocation parent is not the request stage")
    check(norm.get("parent_id") == inv.get("stage_id"), "normalized response parent is not the invocation")
    check(norm.get("stage_id") == execution_id + ":normalized-response", "normalized stage id not linked")
    check(fin.get("parent_id") == execution_id, "final record parent is not the execution")
    check(fin.get("child_ids") == [req.get("stage_id"), inv.get("stage_id"), norm.get("stage_id")],
          "final record child_ids do not match the three stages")
    check(fin.get("stage_id") == execution_id + ":final", "final stage id not linked")

    native = inv.get("native_request_id")
    if native is not None:
        check(native != execution_id and not str(native).startswith("stack-"),
              "provider-native request id collides with a STACK identifier")

    raw = inv.get("raw_response", {})
    if raw.get("state") == "captured":
        check(isinstance(raw.get("sha256"), str) and HEX64.match(raw["sha256"]) is not None,
              "captured raw response has no valid sha256")
    elif raw.get("state") == "unavailable":
        check(raw.get("sha256") is None, "unavailable raw response must not carry a digest")
    else:
        errors.append("raw response state is neither captured nor unavailable")

    state = inv.get("evidence_state")
    if state == "unavailable":
        check(inv.get("outcome") == "unavailable", "unavailable invocation must have outcome unavailable")
        check(raw.get("state") == "unavailable", "unavailable invocation claims a captured raw response")
    elif state == "present":
        check(inv.get("outcome") in ("success", "failure"), "present invocation has invalid outcome")
    else:
        errors.append("evidence_state is neither present nor unavailable")

    if norm.get("state") == "produced":
        fields = norm.get("fields")
        check(isinstance(fields, dict), "produced normalized response has no fields")
        check(norm.get("normalized_sha256") == _sha(fields), "normalized_sha256 does not match fields")
        check(record.get("outcome") == "success", "produced response with non-success outcome")
    elif norm.get("state") == "not_produced":
        check(norm.get("normalized_sha256") is None and norm.get("fields") is None,
              "not_produced response carries data")
        check(record.get("outcome") == "failure", "failure outcome must not produce a response")
        check(record.get("error_category"), "failure record has no error category")
    else:
        errors.append("normalized response state is invalid")

    if prompt is not None:
        request_body = {
            "model": inv.get("model_requested"),
            "system_instruction": "",
            "user_messages": [prompt],
            "max_output_tokens": PORTABLE_MAX_TOKENS,
            "generation_settings": {},
        }
        check(req.get("logical_request_sha256") == _sha(request_body),
              "logical request digest does not match the stated prompt")
        check(req.get("prompt_text_stored") is False, "record claims prompt text was stored")
        expected_wire = _sha(_wire_body(inv.get("provider"), inv.get("model_requested"), prompt, PORTABLE_MAX_TOKENS))
        if state == "present" and inv.get("wire_request_sha256") is not None:
            check(inv.get("wire_request_sha256") == expected_wire,
                  "wire request digest does not match the reconstructed wire body")
    return errors


def main(argv):
    if len(argv) < 2:
        print("usage: uai2_provenance_validate.py RECORD.json [--prompt TEXT]")
        return 2
    prompt = None
    if "--prompt" in argv:
        prompt = argv[argv.index("--prompt") + 1]
    with open(argv[1], encoding="utf-8") as handle:
        record = json.load(handle)
    errors = validate_record(record, prompt)
    print(("PASS " if not errors else "FAIL ") + argv[1])
    for message in errors:
        print("  - " + message)
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
