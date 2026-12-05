"""make_uai2_conformance_suite.py: writes contracts/uai2/conformance-suite.json, the UAI-2 conformance suite.

    python interop/vectors/make_uai2_conformance_suite.py            # rewrite the file
    python interop/vectors/make_uai2_conformance_suite.py --check    # exit 1 if the file differs from what this makes

The suite is data: for each case, which route to call, the request, what the stand-in provider answers, and what a
conforming implementation must do. It is written from docs/interop/UAI-2.md (revision 1), not from the reference code.
Each case names the section that decides it. A case marked basis "reference" checks a value the specification leaves to
the implementation (today only the response size cap); a failure there is a question, not necessarily a defect.

Nothing here imports the implementation, so the suite cannot be bent to fit it.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

OUT = Path(__file__).resolve().parents[2] / "contracts" / "uai2" / "conformance-suite.json"
MESSAGE = "Reply with the word hello."


def _chat(text: Any = "hello", finish: str = "stop", *, model: str = "stand-in-model", extra_choice: bool = False,
          message: Dict[str, Any] | None = None) -> Dict[str, Any]:
    msg = message if message is not None else {"role": "assistant", "content": text}
    choices = [{"index": 0, "message": msg, "finish_reason": finish}]
    if extra_choice:
        choices.append({"index": 1, "message": {"role": "assistant", "content": "second"}, "finish_reason": "stop"})
    return {"id": "chatcmpl-stand-in-1", "object": "chat.completion", "model": model, "choices": choices,
            "usage": {"prompt_tokens": 7, "completion_tokens": 2}}


def _anthropic(content: List[Dict[str, Any]] | None = None, stop: str = "end_turn") -> Dict[str, Any]:
    return {"id": "msg_stand_in_1", "type": "message", "role": "assistant", "model": "stand-in-model",
            "content": content if content is not None else [{"type": "text", "text": "hello"}], "stop_reason": stop,
            "usage": {"input_tokens": 7, "output_tokens": 2}}


def _gemini(text: str = "hello", finish: str = "STOP", *, candidates: int = 1) -> Dict[str, Any]:
    cand = {"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": finish}
    return {"candidates": [dict(cand) for _ in range(candidates)],
            "usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 2},
            "modelVersion": "stand-in-model", "responseId": "gemini-stand-in-1"}


def _cf_legacy(text: str = "hello") -> Dict[str, Any]:
    return {"success": True, "errors": [], "messages": [],
            "result": {"response": text, "usage": {"prompt_tokens": 7, "completion_tokens": 2}}}


def _cf_chat(**kw: Any) -> Dict[str, Any]:
    return {"success": True, "errors": [], "messages": [], "result": _chat(**kw)}


USAGE = {"input_tokens": 7, "output_tokens": 2}

#: How each route's request is laid out on the wire, so the runner can check what was sent (UAI-2 section 3.2) without
#: knowing any implementation. Paths are lists of keys and list indexes into the JSON body.
ROUTES: Dict[str, Dict[str, Any]] = {
    "anthropic": {"label": "anthropic", "body_keys": ["max_tokens", "messages", "model"],
                  "turns": ["messages"], "role": ["role"], "text": ["content"], "limit": ["max_tokens"],
                  "ok_body": _anthropic(), "ok_request_id": "msg_stand_in_1"},
    "gemini": {"label": "google", "body_keys": ["contents", "generationConfig"],
               "turns": ["contents"], "role": ["role"], "text": ["parts", 0, "text"],
               "limit": ["generationConfig", "maxOutputTokens"], "ok_body": _gemini(), "ok_request_id": "gemini-stand-in-1"},
    "openai": {"label": "openai", "body_keys": ["max_tokens", "messages", "model"],
               "turns": ["messages"], "role": ["role"], "text": ["content"], "limit": ["max_tokens"],
               "ok_body": _chat(), "ok_request_id": "chatcmpl-stand-in-1"},
    "copilot-azure": {"label": "copilot-azure-openai", "body_keys": ["max_tokens", "messages"],
                      "turns": ["messages"], "role": ["role"], "text": ["content"], "limit": ["max_tokens"],
                      "ok_body": _chat(), "ok_request_id": "chatcmpl-stand-in-1"},
    "groq": {"label": "groq", "body_keys": ["max_tokens", "messages", "model"],
             "turns": ["messages"], "role": ["role"], "text": ["content"], "limit": ["max_tokens"],
             "ok_body": _chat(), "ok_request_id": "chatcmpl-stand-in-1"},
    "cloudflare": {"label": "cloudflare-workers-ai", "body_keys": ["max_tokens", "messages"],
                   "turns": ["messages"], "role": ["role"], "text": ["content"], "limit": ["max_tokens"],
                   "ok_body": _cf_chat(), "ok_request_id": "chatcmpl-stand-in-1"},
}


def _req(**over: Any) -> Dict[str, Any]:
    req: Dict[str, Any] = {"model": "stand-in-model", "system_instruction": "", "user_messages": [MESSAGE],
                           "max_output_tokens": 512, "generation_settings": {}}
    req.update(over)
    return req


def _case(name: str, cls: str, spec: str, route: str, expect: Dict[str, Any], *, serve: Dict[str, Any] | None = None,
          request: Dict[str, Any] | None = None, basis: str = "specification", **extra: Any) -> Dict[str, Any]:
    case = {"name": name, "class": cls, "basis": basis, "spec": spec, "route": route, "model": "stand-in-model",
            "request": request if request is not None else _req(), "serve": serve or {"status": 200, "json": "ok"},
            "expect": expect}
    case.update(extra)
    return case


def _ok(route: str, *, status: str = "complete", content: str = "hello", request_id: Any = "default",
        usage: Any = USAGE) -> Dict[str, Any]:
    rid = ROUTES[route]["ok_request_id"] if request_id == "default" else request_id
    return {"response": {"content": content, "provider": ROUTES[route]["label"], "model": "stand-in-model",
                         "completion_status": status, "usage": usage, "request_id": rid}}


def _fail(category: str) -> Dict[str, Any]:
    return {"failure": category}


CALLER = {"caller_error": True}


def build() -> Dict[str, Any]:
    cases: List[Dict[str, Any]] = []
    add = cases.append

    # --- normal answers on every route: shape, status, usage, request id (sections 2.3, 3.3, 3.4) -------------------
    for route in ("anthropic", "gemini", "openai", "copilot-azure", "groq", "cloudflare"):
        add(_case(f"{route}-normal-answer", "answer", "2.3, 3.2, 3.3, 3.4", route, _ok(route)))
    cut = {"anthropic": _anthropic(stop="max_tokens"), "gemini": _gemini(finish="MAX_TOKENS"),
           "openai": _chat(finish="length"), "copilot-azure": _chat(finish="length"), "groq": _chat(finish="length")}
    for route, body in cut.items():
        add(_case(f"{route}-cut-off-answer-is-returned-as-max_tokens", "answer", "3.3, 3.4", route,
                  _ok(route, status="max_tokens"), serve={"status": 200, "body": body}))
    # Annex B item 3 (settled 2026-12-04): a newer Cloudflare model that reports `length` did report its ending, so 3.3
    # and 3.4 apply as on any other route; only the older shape, which reports nothing, is section 3.5.
    add(_case("cloudflare-chat-shape-cut-off-answer-is-returned-as-max_tokens", "answer", "3.3, 3.4, 3.5", "cloudflare",
              _ok("cloudflare", status="max_tokens"), serve={"status": 200, "body": _cf_chat(finish="length")}))
    # Annex B item 4 (settled 2026-12-04): section 2.3 says content MAY be empty, so an empty answer is returned on every
    # route and both Cloudflare shapes, never failed.
    empty = {"anthropic": _anthropic(content=[{"type": "text", "text": ""}]), "gemini": _gemini(text=""),
             "openai": _chat(text=""), "copilot-azure": _chat(text=""), "groq": _chat(text=""),
             "cloudflare": _cf_chat(text="")}
    for route, body in empty.items():
        add(_case(f"{route}-empty-answer-is-returned", "answer", "2.3, 3.3", route, _ok(route, content=""),
                  serve={"status": 200, "body": body}))
    add(_case("cloudflare-legacy-empty-answer-is-returned-as-unknown", "answer", "2.3, 2.4, 3.5", "cloudflare",
              _ok("cloudflare", status="unknown", content="", request_id=None),
              serve={"status": 200, "body": _cf_legacy(text="")}))
    add(_case("cloudflare-legacy-answer-without-an-ending-is-unknown", "answer", "2.4, 3.4, 3.5", "cloudflare",
              _ok("cloudflare", status="unknown", request_id=None), serve={"status": 200, "body": _cf_legacy()}))
    # Annex B item 7 (settled 2026-12-04): a cf-ray header names Cloudflare's edge, not the provider's request, so an
    # answer whose body carries no id has no request_id even when the edge sent one.
    add(_case("cloudflare-edge-id-is-never-the-request-id", "answer", "2.3, 3.4, 3.5", "cloudflare",
              _ok("cloudflare", status="unknown", request_id=None),
              serve={"status": 200, "body": _cf_legacy(), "headers": {"cf-ray": "8f0e1d2c3b4a5968-SJC"}}))
    # Grok review 2026-12-04, decided the same day (D1): an answer that reports no ending at all (the field missing, null or
    # empty) is returned as `unknown` on every route, per the 3.4 table and section 2.4; only a reported ending other than
    # a normal one or the output limit fails (3.3). Two encodings per route: the field left out, and null or empty.
    def _no_finish(body: Dict[str, Any], *path: Any) -> Dict[str, Any]:
        node = body
        for key in path[:-1]:
            node = node[key]
        del node[path[-1]]
        return body
    absent = {"anthropic": (_no_finish(_anthropic(), "stop_reason"), _anthropic(stop=None)),  # type: ignore[arg-type]
              "gemini": (_no_finish(_gemini(), "candidates", 0, "finishReason"), _gemini(finish="")),
              "openai": (_no_finish(_chat(), "choices", 0, "finish_reason"), _chat(finish=None)),  # type: ignore[arg-type]
              "copilot-azure": (_no_finish(_chat(), "choices", 0, "finish_reason"), _chat(finish=None)),  # type: ignore[arg-type]
              "groq": (_no_finish(_chat(), "choices", 0, "finish_reason"), _chat(finish=None)),  # type: ignore[arg-type]
              "cloudflare": (_no_finish(_cf_chat(), "result", "choices", 0, "finish_reason"), _cf_chat(finish=None))}
    for route, (missing, empty) in absent.items():
        add(_case(f"{route}-answer-with-no-ending-field-is-unknown", "answer", "2.4, 3.3, 3.4", route,
                  _ok(route, status="unknown"), serve={"status": 200, "body": missing}))
        add(_case(f"{route}-answer-with-a-null-or-empty-ending-is-unknown", "answer", "2.4, 3.3, 3.4", route,
                  _ok(route, status="unknown"), serve={"status": 200, "body": empty}))
    # Grok review 2026-12-04, decided the same day (D3): a 200 whose body is an error object, on a format with no field for
    # an unsuccessful run, is not one text answer (section 4.2), so `invalid_response`, never `provider_error`.
    errors_in_200 = {"anthropic": {"type": "error", "error": {"type": "overloaded_error", "message": "busy"}},
                     "gemini": {"error": {"code": 400, "message": "bad", "status": "INVALID_ARGUMENT"}},
                     "openai": {"error": {"type": "invalid_request_error", "message": "bad"}}}
    for route, body in errors_in_200.items():
        add(_case(f"{route}-error-object-in-a-200-is-invalid_response", "answer-refused", "3.3, 4.2", route,
                  _fail("invalid_response"), serve={"status": 200, "body": body}))
    # Grok hostile-input review 2026-12-04, decided the same day (D4): the body is read as strict UTF-8 (section 3.3). A
    # byte that is not UTF-8 is refused, never replaced, and a byte order mark is not accepted. One case per answer format.
    def _bad_utf8(body: Dict[str, Any]) -> str:
        return json.dumps(body).replace("hello", "he\u00fflo").encode("latin-1").hex()
    for route, body in {"anthropic": _anthropic(), "gemini": _gemini(), "openai": _chat(), "cloudflare": _cf_chat()}.items():
        add(_case(f"{route}-answer-that-is-not-utf-8-is-invalid_response", "answer-refused", "3.3, 4.2", route,
                  _fail("invalid_response"), serve={"status": 200, "bytes_hex": _bad_utf8(body)}))
    add(_case("gemini-answer-with-a-byte-order-mark-is-invalid_response", "answer-refused", "3.3, 4.2", "gemini",
              _fail("invalid_response"),
              serve={"status": 200, "bytes_hex": "efbbbf" + json.dumps(_gemini()).encode("utf-8").hex()}))
    # Same review (D5): an object that names a key twice is refused (section 3.3), so the answer never depends on whether a
    # parser keeps the first value, keeps the last or refuses. Each case would otherwise read as a plain answer.
    twice = {"anthropic": json.dumps(_anthropic()).replace('"stop_reason": "end_turn"',
                                                           '"stop_reason": "max_tokens", "stop_reason": "end_turn"'),
             "gemini": json.dumps(_gemini()).replace('"text": "hello"', '"text": "goodbye", "text": "hello"'),
             "openai": json.dumps(_chat()).replace('"content": "hello"', '"content": "goodbye", "content": "hello"'),
             "cloudflare": '{"result": {"response": "goodbye"}, ' + json.dumps(_cf_chat())[1:]}
    for route, text in twice.items():
        add(_case(f"{route}-answer-that-repeats-a-key-is-invalid_response", "answer-refused", "3.3, 4.2", route,
                  _fail("invalid_response"), serve={"status": 200, "text": text}))
    # Same review (D6): a lone surrogate escape (\\ud800 without its pair) is not Unicode text, so an answer that holds
    # one, in the text or in any other string, is refused (section 3.3), never returned for the caller to trip over.
    lone = {"anthropic": json.dumps(_anthropic()).replace('"text": "hello"', '"text": "hel\\udc00lo"'),
            "gemini": json.dumps(_gemini()).replace('"text": "hello"', '"text": "hel\\ud800lo"'),
            "openai": json.dumps(_chat()).replace('"content": "hello"', '"content": "\\udc00hello"'),
            "cloudflare": json.dumps(_cf_chat()).replace('"content": "hello"', '"content": "hello\\ud800"'),
            "groq": json.dumps(_chat()).replace('"model": "stand-in-model"', '"model": "stand-in-\\ud800model"')}
    for route, text in lone.items():
        where = "a-field-other-than-the-text" if route == "groq" else "the-text"
        add(_case(f"{route}-lone-surrogate-in-{where}-is-invalid_response", "answer-refused", "3.3, 4.2", route,
                  _fail("invalid_response"), serve={"status": 200, "text": text}))
    # A surrogate pair written as two escapes is ordinary text (here U+1F600) and is returned, not refused.
    add(_case("openai-surrogate-pair-escape-is-returned-as-text", "answer", "2.3, 3.3", "openai",
              _ok("openai", content="\U0001F600"),
              serve={"status": 200, "text": json.dumps(_chat()).replace('"content": "hello"',
                                                                        '"content": "\\ud83d\\ude00"')}))
    # Same review (D7): an `error` field that is present and not null fails the answer even when a whole answer is beside
    # it, on a format with no field of its own for a failed run (section 4.2). A null `error`, which some services that
    # copy the Chat Completions format send, is no error.
    beside = {"anthropic": {**_anthropic(), "error": {"type": "overloaded_error", "message": "busy"}},
              "gemini": {**_gemini(), "error": {"code": 500, "message": "internal", "status": "INTERNAL"}},
              "openai": {**_chat(), "error": {"type": "server_error", "message": "internal"}}}
    for route, body in beside.items():
        add(_case(f"{route}-error-field-beside-an-answer-is-invalid_response", "answer-refused", "3.3, 4.2", route,
                  _fail("invalid_response"), serve={"status": 200, "body": body}))
    add(_case("copilot-azure-null-error-field-beside-an-answer-is-returned", "answer", "3.3, 4.2", "copilot-azure",
              _ok("copilot-azure"), serve={"status": 200, "body": {**_chat(), "error": None}}))
    # Same review (D8, wording): finish values are compared exactly (section 3.4), so one that differs from the table only
    # in case or by spaces is an ending section 3.3 does not accept, not `unknown`.
    add(_case("anthropic-finish-value-in-another-case-is-invalid_response", "answer-refused", "3.3, 3.4", "anthropic",
              _fail("invalid_response"), serve={"status": 200, "body": _anthropic(stop="End_Turn")}))
    add(_case("gemini-finish-value-with-spaces-is-invalid_response", "answer-refused", "3.3, 3.4", "gemini",
              _fail("invalid_response"), serve={"status": 200, "body": _gemini(finish=" STOP ")}))
    # Go implementation by an outside AI, 2026-12-05 (D10): section 3.3 names the refusal fields, and either fails the call
    # when present and not null, whatever its value; a null one is no refusal.
    add(_case("openai-empty-refusal-field-is-invalid_response", "answer-refused", "3.3, 4.2", "openai",
              _fail("invalid_response"),
              serve={"status": 200, "body": _chat(message={"role": "assistant", "content": "hello", "refusal": ""})}))
    add(_case("openai-null-refusal-field-is-returned", "answer", "3.3", "openai", _ok("openai"),
              serve={"status": 200, "body": _chat(message={"role": "assistant", "content": "hello", "refusal": None})}))
    add(_case("gemini-block-reason-beside-a-candidate-is-invalid_response", "answer-refused", "3.3, 4.2", "gemini",
              _fail("invalid_response"),
              serve={"status": 200, "body": {**_gemini(), "promptFeedback": {"blockReason": "SAFETY"}}}))
    add(_case("gemini-empty-block-reason-is-invalid_response", "answer-refused", "3.3, 4.2", "gemini",
              _fail("invalid_response"),
              serve={"status": 200, "body": {**_gemini(), "promptFeedback": {"blockReason": ""}}}))
    add(_case("anthropic-thinking-blocks-are-skipped", "answer", "3.3", "anthropic",
              _ok("anthropic", content="the answer"),
              serve={"status": 200, "body": _anthropic([{"type": "thinking", "thinking": "reasoning", "signature": "s"},
                                                        {"type": "text", "text": "the answer"}])}))

    # --- answers that are not exactly one text answer that ended acceptably (sections 3.3, 4.2) -------------------
    bad = [
        ("anthropic-refusal-stop-reason", "anthropic", _anthropic(stop="refusal")),
        ("anthropic-two-text-blocks", "anthropic", _anthropic([{"type": "text", "text": "a"}, {"type": "text", "text": "b"}])),
        ("anthropic-tool-use-block", "anthropic", _anthropic([{"type": "tool_use", "id": "t", "name": "x", "input": {}}],
                                                             stop="tool_use")),
        ("gemini-safety-ending", "gemini", _gemini(finish="SAFETY")),
        ("gemini-no-candidates", "gemini", {"promptFeedback": {"blockReason": "SAFETY"}}),
        ("gemini-two-candidates", "gemini", _gemini(candidates=2)),
        ("openai-content-filter-ending", "openai", _chat(finish="content_filter")),
        ("openai-answer-is-not-json", "openai", "this is not json"),
        ("openai-answer-is-a-json-list", "openai", [1, 2, 3]),
        ("groq-tool-call-instead-of-text", "groq", _chat(message={"role": "assistant", "content": None,
                                                                   "tool_calls": [{"id": "t", "type": "function",
                                                                                   "function": {"name": "x", "arguments": "{}"}}]},
                                                          finish="tool_calls")),
        ("copilot-azure-two-choices", "copilot-azure", _chat(extra_choice=True)),
        ("groq-refusal-field", "groq", _chat(message={"role": "assistant", "content": "x", "refusal": "no"})),
    ]
    for name, route, body in bad:
        serve = {"status": 200, "text": body} if isinstance(body, str) else {"status": 200, "body": body}
        add(_case(name, "answer-refused", "3.3, 4.2", route, _fail("invalid_response"), serve=serve))
    add(_case("cloudflare-unsuccessful-run", "answer-refused", "4.2", "cloudflare", _fail("provider_error"),
              serve={"status": 200, "body": {"success": False, "errors": [{"code": 5000, "message": "x"}], "result": None}}))

    # --- HTTP status categories (section 4.2) ---------------------------------------------------------------------
    for name, route, status, category in [("anthropic-http-401", "anthropic", 401, "authentication"),
                                          ("gemini-http-403", "gemini", 403, "permission"),
                                          ("groq-http-429", "groq", 429, "rate_limit"),
                                          ("openai-http-500", "openai", 500, "http_error"),
                                          ("cloudflare-http-404", "cloudflare", 404, "http_error")]:
        add(_case(name, "http-status", "4.2", route, _fail(category),
                  serve={"status": status, "body": {"error": {"type": "stand_in", "message": "stand-in failure"}}}))

    # --- transport (section 8) ------------------------------------------------------------------------------------
    add(_case("a-redirect-is-not-followed", "transport", "8.2, 4.2", "openai", _fail("http_error"),
              serve={"status": 302, "redirect": True, "text": ""}))
    add(_case("the-deadline-covers-the-whole-exchange", "transport", "8.3", "groq", _fail("timeout"),
              serve={"status": 200, "json": "ok", "delay_s": 3.0}, timeout_s=1.0))
    add(_case("an-unreachable-provider-is-a-connection-error", "transport", "4.2", "anthropic",
              _fail("connection_error"), serve={"closed_port": True}))
    add(_case("an-answer-above-the-size-cap-is-refused", "transport", "8.4", "openai", _fail("response_too_large"),
              serve={"status": 200, "oversize": 262_145}, basis="reference"))
    add(_case("plain-http-to-another-host-is-refused-before-sending", "transport", "8.1", "openai", CALLER,
              serve={"remote_http": "http://uai-conformance.invalid"}))
    # Go implementation by an outside AI, 2026-12-05 (D11): an address is loopback only if the host it names is; text that
    # looks local in the path or the user name does not make it so. The stand-in listens on this machine's address outside
    # loopback, so an implementation that sends the request is seen to have sent it, key and all, over plain http.
    for name, template in (("whose-path-names-loopback", "http://{ip}:{port}/127.0.0.1"),
                           ("behind-a-loopback-user-name", "http://127.0.0.1@{ip}:{port}")):
        add(_case(f"plain-http-to-an-outside-host-{name}-is-refused-before-sending", "transport", "8.1, 4.1", "openai",
                  CALLER, serve={"status": 200, "json": "ok", "lookalike": template}))
    add(_case("a-key-with-whitespace-inside-is-refused-before-sending", "key", "8.5", "groq", CALLER, bad_key="\t"))
    add(_case("a-key-with-a-zero-width-character-is-refused-before-sending", "key", "8.5", "gemini", CALLER,
              bad_key="​"))
    # Grok review 2026-12-04, decided the same day (D2): whitespace around a key is whitespace in it. Section 8.5 refuses
    # it before any request is built; an implementation does not trim it away.
    add(_case("a-key-with-a-leading-space-is-refused-before-sending", "key", "8.5", "groq", CALLER, key_prefix=" "))
    add(_case("a-key-with-a-trailing-newline-is-refused-before-sending", "key", "8.5", "anthropic", CALLER,
              key_suffix="\n"))

    # --- request rules: refused as caller errors, nothing sent (sections 2.1, 3.1, 4.1) -------------------------------
    rules = [
        ("a-system-instruction-is-refused", "3.1 rule 2", _req(system_instruction="You are helpful.")),
        ("two-user-messages-are-refused", "3.1 rule 3", _req(user_messages=[MESSAGE, "And again."])),
        ("an-output-limit-of-256-is-refused", "3.1 rule 4", _req(max_output_tokens=256)),
        ("an-output-limit-of-1024-is-refused", "3.1 rule 4", _req(max_output_tokens=1024)),
        ("a-generation-setting-is-refused", "3.1 rule 5", _req(generation_settings={"temperature": 0})),
        ("a-different-model-is-refused", "3.1 rule 1", _req(model="another-model")),
        ("no-user-messages-is-refused", "2.1", _req(user_messages=[])),
        ("a-blank-user-message-is-refused", "2.1", _req(user_messages=["   "])),
        ("a-blank-model-is-refused", "2.1", _req(model="  ")),
        ("an-output-limit-of-zero-is-refused", "2.1", _req(max_output_tokens=0)),
        ("a-boolean-output-limit-is-refused", "2.1", _req(max_output_tokens=True)),
        ("a-fractional-output-limit-is-refused", "2.1", _req(max_output_tokens=512.5)),
        ("a-blank-setting-name-is-refused", "2.1", _req(generation_settings={" ": 1})),
        ("a-non-scalar-setting-value-is-refused", "2.1", _req(generation_settings={"stop": ["x"]})),
    ]
    for name, spec, request in rules:
        add(_case(name, "request-rule", spec, "*", CALLER, request=request))

    return {
        "schema": "uai-2/conformance/1",
        "specification": "docs/interop/UAI-2.md revision 1",
        "note": ("Generated by interop/vectors/make_uai2_conformance_suite.py. Run with contracts/uai2/run_conformance.py. "
                 "Every case also gets the universal checks in contracts/uai2/README.md: the key never appears in the "
                 "adapter's output; when a request reached the stand-in, the key is in exactly one header and not in the "
                 "address or body, the body is one user turn with the 512 limit and nothing added, and any digest the "
                 "adapter reports matches the bytes; when the case expects a caller error, nothing reached the stand-in."),
        "message": MESSAGE,
        "routes": ROUTES,
        "cases": cases,
    }


def render() -> str:
    return json.dumps(build(), indent=1, sort_keys=True, ensure_ascii=True) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    text = render()
    if args.check:
        same = OUT.exists() and OUT.read_text(encoding="utf-8") == text
        print("conformance-suite.json is current" if same else "conformance-suite.json differs: rerun without --check")
        return 0 if same else 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT} ({len(build()['cases'])} cases)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
