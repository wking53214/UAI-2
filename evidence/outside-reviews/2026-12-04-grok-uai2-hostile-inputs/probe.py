"""Serve each hostile response byte for byte to the Python and Node UAI-2 adapters and compare their outcomes.

    python -I probe.py <repository checkout> <cases.json>

Each case is served on its own loopback stand-in (the conformance runner's StandIn) to both adapters, on every route
that reads its answer format, with the route's normal request. Prints one JSON row per run: the case, the route, the
outcome the case's author expected, each adapter's outcome, and whether the two agree. Standard library only.
"""

import importlib.util
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

ROUTES = {"anthropic": ["anthropic"], "gemini": ["gemini"], "openai": ["openai", "groq", "copilot-azure"],
          "cloudflare": ["cloudflare"]}
ADAPTERS = {"python": f"{sys.executable} interop/conformance/uai2_reference_adapter.py",
            "node": "node interop/node/uai2_conformance_adapter.mjs"}


def raw(case):
    """The exact bytes to serve: the body as UTF-8, with any \\xNN written out as that byte when the case says so."""
    body = case["body"].encode("utf-8")
    if case["body_is_hex_escaped"]:
        body = re.sub(rb"\\x([0-9a-fA-F]{2})", lambda m: bytes([int(m.group(1), 16)]), body)
    return body


def outcome(got):
    if "failure" in got:
        return "refused:" + got["failure"]["category"]
    r = got.get("response")
    if not isinstance(r, dict):
        return "other:" + json.dumps(got)[:80]
    return f"{r.get('completion_status')} content={r.get('content')!r} usage={r.get('usage')}"


def ask(proc, req):
    proc.stdin.write(json.dumps(req) + "\n")
    proc.stdin.flush()
    return json.loads(proc.stdout.readline())


def main():
    repo = Path(sys.argv[1])
    cases = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
    spec = importlib.util.spec_from_file_location("rc", repo / "contracts/uai2/run_conformance.py")
    rc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rc)
    suite = json.loads((repo / "contracts/uai2/conformance-suite.json").read_text(encoding="utf-8"))
    template = {c["route"]: c for c in suite["cases"] if c["name"].endswith("-normal-answer")}
    procs = {name: subprocess.Popen(shlex.split(cmd), cwd=repo, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    text=True, bufsize=1) for name, cmd in ADAPTERS.items()}
    rows = []
    for case in cases:
        # The stand-in always sends content-type application/json; a case's own one is added only if it names a charset.
        headers = {k: v for k, v in case["headers"].items() if k.lower() != "content-type" or "charset" in v}
        for route in ROUTES[case["format"]]:
            normal = template[route]
            res = {}
            for name, proc in procs.items():
                stand_in = rc.StandIn(case["status"], raw(case), headers=headers)
                try:
                    res[name] = outcome(ask(proc, {"op": "generate", "route": route, "model": normal["model"],
                                                   "key": "uaick" + "0" * 32, "base_url": stand_in.url,
                                                   "timeout_s": 10.0, "account_id": "standinaccount",
                                                   "request": normal["request"]}))
                finally:
                    stand_in.close()
            rows.append({"id": case["id"], "route": route, "grok_expected": case["expected"], **res,
                         "agree": res["python"] == res["node"]})
    for proc in procs.values():
        proc.stdin.close()
        proc.wait(10)
    print(json.dumps(rows, indent=1, ensure_ascii=True))


if __name__ == "__main__":
    main()
