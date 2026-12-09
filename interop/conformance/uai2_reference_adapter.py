"""The Python reference's side of the UAI-2 conformance protocol (see contracts/uai2/README.md).

Reads one JSON request per line on stdin, writes one JSON answer per line on stdout:

    {"op": "routes"}                       -> {"routes": ["anthropic", ...]}    the routes this implementation offers
    {"op": "generate", "route": ..., "model": ..., "key": ..., "base_url": ..., "timeout_s": ..., "account_id": ...,
     "request": {...}}                     -> {"response": {...}, "record": {...}}
                                            | {"failure": {"category": ..., "reason": ...}}
                                            | {"caller_error": "<text>"}

`generate` goes through the same front door a caller uses: `uai.connect(...).model_provider().generate(...)`, in the
portable text profile. The key is placed in the environment mapping `connect` reads, never in an argument of its own.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import uai  # noqa: E402
from uai.connect import PROVIDERS  # noqa: E402

#: The environment variable for each route's extra setting, filled from the op.
_EXTRA = {"cloudflare": ("CLOUDFLARE_ACCOUNT_ID", "account_id"), "copilot-azure": ("AZURE_OPENAI_ENDPOINT", "base_url")}
ROUTES = ("anthropic", "gemini", "openai", "copilot-azure", "groq", "cloudflare")


def generate(op: Dict[str, Any]) -> Dict[str, Any]:
    route = op["route"]
    env = {PROVIDERS[route].key_vars[0]: op["key"]}
    if route in _EXTRA:
        variable, field = _EXTRA[route]
        env[variable] = str(op.get(field, ""))
    raw = op["request"]
    try:
        # allow_untested: the suite checks every route offline, including the two never called against the real
        # service, which uai.connect otherwise refuses (uai.UNTESTED).
        connection = uai.connect(route, op["model"], environ=env, base_url=op["base_url"], timeout_s=op["timeout_s"],
                                 allow_untested=True)
        messages = raw.get("user_messages")
        request = uai.ModelRequest(model=raw.get("model"), system_instruction=raw.get("system_instruction"),
                                   user_messages=tuple(messages) if isinstance(messages, list) else messages,
                                   max_output_tokens=raw.get("max_output_tokens"),
                                   generation_settings=raw.get("generation_settings") or {})
        response = connection.model_provider().generate(request)
    except uai.ProviderExecutionError as exc:
        return {"failure": {"category": exc.category, "reason": exc.reason}}
    except (ValueError, TypeError) as exc:
        return {"caller_error": str(exc)[:200]}
    usage = None if response.usage is None else {"input_tokens": response.usage.input_tokens,
                                                 "output_tokens": response.usage.output_tokens}
    native = response.native_response if isinstance(response.native_response, dict) else {}
    record = {k: native[k] for k in ("request_sha256", "response_sha256", "finish_reason", "model_reported") if k in native}
    return {"response": {"content": response.content, "provider": response.provider, "model": response.model,
                         "completion_status": response.completion_status.value, "usage": usage,
                         "request_id": response.request_id},
            "record": record}


def handle(op: Dict[str, Any]) -> Dict[str, Any]:
    if op.get("op") == "routes":
        return {"routes": list(ROUTES)}
    if op.get("op") == "generate":
        return generate(op)
    return {"error": "unknown op"}


def main() -> int:
    for line in sys.stdin:
        if line.strip():
            print(json.dumps(handle(json.loads(line))), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
