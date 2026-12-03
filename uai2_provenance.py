"""Prospective STACK provenance records for UAI-2 executions.

Records are built during a real execution. Nothing here reconstructs history.
Digests cover canonical JSON. Prompt text is not stored; only its digest is.
Evidence states are explicit: "present" means the adapter produced evidence,
"unavailable" means it did not, and outcome "failure" means evidence exists
and records a failure.
"""

import hashlib
import json
import os
import uuid
from datetime import datetime, timezone

RECORD_SCHEMA = "uai2.provenance.v1"
RAW_CAPTURED = "captured"
RAW_UNAVAILABLE = "unavailable"


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def canonical_sha256(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def new_execution_id():
    return "stack-exec-" + uuid.uuid4().hex


def new_invocation_id():
    return "stack-inv-" + uuid.uuid4().hex


def logical_request_digest(request):
    """Digest of the CNS ModelRequest fields. Excludes nothing; stores no text."""
    return canonical_sha256({
        "model": request.model,
        "system_instruction": request.system_instruction,
        "user_messages": list(request.user_messages),
        "max_output_tokens": request.max_output_tokens,
        "generation_settings": dict(request.generation_settings),
    })


def normalized_fields(response):
    """Fields of the normalized CNS ModelResponse that are recorded and hashed."""
    usage = response.usage
    return {
        "content": response.content,
        "provider": response.provider,
        "model": response.model,
        "completion_status": response.completion_status.value,
        "usage": None if usage is None else {
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
        },
        "request_id": response.request_id,
    }


def _raw_state(adapter_evidence):
    digest = getattr(adapter_evidence, "response_sha256", None)
    if digest is None:
        return {"state": RAW_UNAVAILABLE, "sha256": None}
    return {"state": RAW_CAPTURED, "sha256": digest}


def _adapter_stage(invocation_id, execution_id, request_stage_id, adapter_evidence,
                   provider, model, error_category):
    if adapter_evidence is None:
        return {
            "stage_id": invocation_id,
            "parent_id": request_stage_id,
            "execution_id": execution_id,
            "evidence_state": "unavailable",
            "provider": provider,
            "model_requested": model,
            "native_request_id": None,
            "outcome": "unavailable",
            "error_category": error_category,
            "wire_request_sha256": None,
            "raw_response": {"state": RAW_UNAVAILABLE, "sha256": None},
        }
    return {
        "stage_id": invocation_id,
        "parent_id": request_stage_id,
        "execution_id": execution_id,
        "evidence_state": "present",
        "provider": adapter_evidence.provider,
        "model_requested": adapter_evidence.model_requested,
        "model_reported": getattr(adapter_evidence, "model_reported", None),
        "native_request_id": getattr(adapter_evidence, "request_id", None),
        "outcome": adapter_evidence.outcome,
        "error_category": adapter_evidence.error_category,
        "http_status": adapter_evidence.http_status,
        "latency_ms": adapter_evidence.latency_ms,
        "wire_request_sha256": adapter_evidence.request_sha256,
        "raw_response": _raw_state(adapter_evidence),
    }


def build_record(*, execution_id, invocation_id, request_digest, adapter_evidence,
                 provider, model, error_category, response_fields, cns_package,
                 cns_git_head):
    """Assemble the final, self-hashed record that links every stage by ID."""
    request_stage_id = execution_id + ":request"
    adapter_stage = _adapter_stage(
        invocation_id, execution_id, request_stage_id, adapter_evidence,
        provider, model, error_category,
    )
    normalized_stage_id = execution_id + ":normalized-response"
    if response_fields is None:
        normalized_stage = {
            "stage_id": normalized_stage_id,
            "parent_id": invocation_id,
            "state": "not_produced",
            "normalized_sha256": None,
            "fields": None,
        }
        outcome = "failure"
    else:
        normalized_stage = {
            "stage_id": normalized_stage_id,
            "parent_id": invocation_id,
            "state": "produced",
            "normalized_sha256": canonical_sha256(response_fields),
            "fields": response_fields,
        }
        outcome = "success"

    body = {
        "schema": RECORD_SCHEMA,
        "execution_id": execution_id,
        "created_utc": utc_now(),
        "outcome": outcome,
        "error_category": error_category,
        "environment": {
            "cns_package": cns_package,
            "cns_git_head": cns_git_head,
            "transport_trace_id": None,
            "transport_trace_id_note": "not generated by the UAI-2 adapters",
        },
        "stages": {
            "request": {
                "stage_id": request_stage_id,
                "parent_id": None,
                "logical_request_sha256": request_digest,
                "prompt_text_stored": False,
            },
            "adapter_invocation": adapter_stage,
            "normalized_response": normalized_stage,
        },
        "final": {
            "stage_id": execution_id + ":final",
            "parent_id": execution_id,
            "child_ids": [request_stage_id, invocation_id, normalized_stage_id],
        },
    }
    body["final"]["record_sha256"] = canonical_sha256(body)
    return body


def write_record(path, record):
    """Create a new record file. Never overwrites an existing file."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    with os.fdopen(fd, "w") as handle:
        json.dump(record, handle, indent=2, sort_keys=True)
        handle.write("\n")
