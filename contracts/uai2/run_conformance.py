#!/usr/bin/env python3
"""run_conformance.py: check ANY implementation of the UAI-2 interface against conformance-suite.json.

    python contracts/uai2/run_conformance.py --cmd "python path/to/your_adapter.py"

Standard library only. It imports nothing from this repository, so an independent implementation can be tested without
the reference source. The runner plays the provider: for each case it starts a local stand-in server on a loopback
address that answers the way the case says, tells the adapter to call it, and then checks two things: what the adapter
answered, and what actually arrived at the stand-in (the bytes, the headers, where the key was).

Your adapter is a program that reads one JSON request per line on stdin and writes one JSON answer per line on stdout.
The protocol is in README.md in this directory. Exit status 0 only if every case that applies to the adapter passed.
A case marked basis "reference" checks a value the specification leaves to the implementation; it is counted
separately, so a failure there reads as a question, not necessarily a defect.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import shlex
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


class StandIn:
    """One loopback HTTP server that answers every request the same way and remembers what arrived."""

    def __init__(self, status: int, body: bytes, *, delay_s: float = 0.0, location: str = "",
                 headers: Dict[str, str] | None = None, host: str = "127.0.0.1") -> None:
        self.received: List[Dict[str, Any]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self) -> None:
                length = int(self.headers.get("content-length") or 0)
                data = self.rfile.read(length) if length else b""
                outer.received.append({"method": self.command, "path": self.path,
                                       "headers": [(k.lower(), v) for k, v in self.headers.items()], "body": data})
                if delay_s:
                    time.sleep(delay_s)
                try:
                    self.send_response(status)
                    if location:
                        self.send_header("location", location)
                    for name, value in (headers or {}).items():
                        self.send_header(name, value)
                    self.send_header("content-type", "application/json")
                    self.send_header("content-length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # the adapter gave up first, as it should past its deadline

            do_POST = do_GET = do_PUT = _answer

            def log_message(self, *a: Any) -> None:
                return None

        self.server = ThreadingHTTPServer((host, 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.url = f"http://{host}:{self.port}"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def _outward_address() -> Optional[str]:
    """An IPv4 address of this machine outside loopback, or None. Connecting a UDP socket sends nothing; it only asks the
    system which local address it would use (192.0.2.1 is a documentation address, never a real host)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            addr = s.getsockname()[0]
        if not addr.startswith("127.") and addr != "0.0.0.0":
            return addr
    except OSError:
        pass
    try:
        return next(a for a in socket.gethostbyname_ex(socket.gethostname())[2] if not a.startswith("127."))
    except (OSError, StopIteration):
        return None


def _closed_port() -> str:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return f"http://127.0.0.1:{port}"


def _get(value: Any, path: List[Any]) -> Any:
    for step in path:
        if isinstance(step, int):
            if not isinstance(value, list) or step >= len(value):
                return None
        elif not isinstance(value, dict):
            return None
        value = value[step] if isinstance(step, int) else value.get(step)
    return value


def _served_bytes(case: Dict[str, Any], route: Dict[str, Any]) -> bytes:
    serve = case["serve"]
    if "oversize" in serve:
        return b"x" * int(serve["oversize"])
    if "bytes_hex" in serve:
        return bytes.fromhex(serve["bytes_hex"])  # bytes that are not UTF-8 (3.3)
    if "text" in serve:
        return str(serve["text"]).encode("utf-8")
    body = route["ok_body"] if serve.get("json") == "ok" else serve.get("body")
    return json.dumps(body).encode("utf-8")


def _check_sent(case: Dict[str, Any], route: Dict[str, Any], arrived: Dict[str, Any], cores: Tuple[str, ...],
                problems: List[str]) -> None:
    """UAI-2 sections 3.2, 8.6: one user turn, the 512 limit, nothing added; the key in exactly one header only."""
    for core in cores:
        holders = [name for name, value in arrived["headers"] if core in value]
        if len(holders) != 1:
            problems.append(f"the key was found in {len(holders)} headers, not exactly one (8.6)")
        if core in arrived["path"]:
            problems.append("the key was in the address (8.6)")
        if core.encode() in arrived["body"]:
            problems.append("the key was in the body (8.6)")
    try:
        body = json.loads(arrived["body"].decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        problems.append("the request body is not JSON")
        return
    if not isinstance(body, dict):
        problems.append("the request body is not a JSON object")
        return
    if sorted(body) != sorted(route["body_keys"]):
        problems.append(f"the request body has fields {sorted(body)}, expected exactly {sorted(route['body_keys'])} (3.2)")
    turns = _get(body, route["turns"])
    if not isinstance(turns, list) or len(turns) != 1:
        problems.append("the request does not carry exactly one turn (3.2)")
    else:
        if _get(turns[0], route["role"]) != "user":
            problems.append("the one turn is not a user turn (3.2)")
        if _get(turns[0], route["text"]) != case["request"]["user_messages"][0]:
            problems.append("the one turn does not carry the user message unchanged (3.2)")
    if _get(body, route["limit"]) != 512:
        problems.append(f"the output limit sent is {_get(body, route['limit'])!r}, not 512 (3.2)")


def _check_answer(case: Dict[str, Any], got: Dict[str, Any], problems: List[str]) -> None:
    want = case["expect"]
    if want.get("caller_error"):
        if "caller_error" not in got:
            problems.append(f"expected a caller error, got {sorted(got)}")
        return
    if "failure" in want:
        failure = got.get("failure")
        if not isinstance(failure, dict):
            problems.append(f"expected failure {want['failure']!r}, got {sorted(got)}")
        elif failure.get("category") != want["failure"]:
            problems.append(f"expected failure {want['failure']!r}, got {failure.get('category')!r}")
        elif not isinstance(failure.get("reason"), str) or len(failure["reason"]) > 200 or len(failure["category"]) > 80:
            problems.append("a failure needs a category of at most 80 and a reason of at most 200 characters (4.2)")
        return
    response = got.get("response")
    if not isinstance(response, dict):
        problems.append(f"expected a response, got {got}")
        return
    for field, value in want["response"].items():
        if response.get(field) != value:
            problems.append(f"response {field} is {response.get(field)!r}, expected {value!r}")


def _check_record(got: Dict[str, Any], arrived: Optional[Dict[str, Any]], served: bytes, problems: List[str]) -> None:
    """UAI-2 section 7: any digest the adapter reports must be the digest of the bytes that actually moved."""
    record = got.get("record")
    if not isinstance(record, dict) or arrived is None:
        return
    if "request_sha256" in record and record["request_sha256"] != hashlib.sha256(arrived["body"]).hexdigest():
        problems.append("record request_sha256 is not the digest of the bytes that arrived (7)")
    if "response_sha256" in record and record["response_sha256"] != hashlib.sha256(served).hexdigest():
        problems.append("record response_sha256 is not the digest of the bytes served (7)")
    if "schema" in record and record["schema"] != "uai.provenance.v1":
        problems.append(f"record schema is {record['schema']!r}, not 'uai.provenance.v1' (7)")


def run_case(case: Dict[str, Any], suite: Dict[str, Any], route_name: str,
             ask: Any) -> Tuple[List[str], Dict[str, Any]]:
    route = suite["routes"][route_name]
    serve = case["serve"]
    cores = (secrets.token_hex(16),) + ((secrets.token_hex(8),) if case.get("bad_key") else ())
    key = "uaick" + cores[0] + (case["bad_key"] + cores[1] if case.get("bad_key") else "")
    key = case.get("key_prefix", "") + key + case.get("key_suffix", "")  # whitespace around the key is still in it (8.5)
    served = b"" if "closed_port" in serve or "remote_http" in serve else _served_bytes(case, route)
    if "lookalike" in serve and _outward_address() is None:
        return ["this machine has no address outside loopback, so this case cannot run; run the suite where it has "
                "one (8.1)"], {}
    servers: List[StandIn] = []
    second: Optional[StandIn] = None
    if "closed_port" in serve:
        base = _closed_port()
    elif "remote_http" in serve:
        base = serve["remote_http"]
    elif "lookalike" in serve:
        # 8.1: plain http to a host outside loopback whose address only looks local. The stand-in listens on this
        # machine's outward address, so a request that is sent arrives, and the case shows it was sent.
        ip = _outward_address() or ""
        first = StandIn(int(serve["status"]), served, host=ip)
        servers.append(first)
        base = serve["lookalike"].format(ip=ip, port=first.port)
    else:
        location = ""
        if serve.get("redirect"):
            second = StandIn(200, json.dumps(route["ok_body"]).encode())
            servers.append(second)
            location = second.url + "/redirected"
        first = StandIn(int(serve["status"]), served, delay_s=float(serve.get("delay_s", 0.0)), location=location,
                       headers=serve.get("headers"))
        servers.insert(0, first)
        base = first.url
    timeout_s = float(case.get("timeout_s", 10.0))
    op = {"op": "generate", "route": route_name, "model": case["model"], "key": key, "base_url": base,
          "timeout_s": timeout_s, "account_id": "standinaccount", "request": case["request"]}
    problems: List[str] = []
    started = time.monotonic()
    try:
        line, got = ask(op)
    finally:
        elapsed = time.monotonic() - started
        for s in servers:
            s.close()
    for core in cores:
        if core in line:
            problems.append("the key appeared in the adapter's output (8.7)")
    _check_answer(case, got, problems)
    if case["expect"].get("failure") == "timeout" and elapsed > timeout_s + 1.5:
        problems.append(f"the call took {elapsed:.1f}s against a {timeout_s:.1f}s deadline (8.3)")
    arrived = servers[0].received[0] if servers and servers[0].received else None
    if case["expect"].get("caller_error"):
        if any(s.received for s in servers):
            problems.append("a request reached the stand-in although the case is a caller error (4.1)")
    elif arrived is not None:
        if len(servers[0].received) != 1:
            problems.append(f"{len(servers[0].received)} requests reached the stand-in, at most one is allowed (2.5)")
        _check_sent(case, route, arrived, cores, problems)
    if second is not None and second.received:
        problems.append("the redirect was followed: the second host received a request (8.2)")
    _check_record(got, arrived, served, problems)
    return problems, got


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cmd", required=True, help="the adapter command (split like a shell command, not run by a shell)")
    ap.add_argument("--suite", default=str(Path(__file__).with_name("conformance-suite.json")))
    ap.add_argument("--json", action="store_true", help="print a machine-readable summary")
    args = ap.parse_args()
    suite = json.loads(Path(args.suite).read_text(encoding="utf-8"))
    proc = subprocess.Popen(shlex.split(args.cmd), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)

    def ask(req: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        assert proc.stdin and proc.stdout
        proc.stdin.write(json.dumps(req) + "\n")
        proc.stdin.flush()
        line = proc.stdout.readline()
        if not line:
            raise SystemExit("the adapter closed its output before answering")
        answer = json.loads(line)
        return line, answer if isinstance(answer, dict) else {"unreadable": answer}

    _, offered_answer = ask({"op": "routes"})
    offered = [r for r in offered_answer.get("routes", []) if r in suite["routes"]]
    if not offered:
        raise SystemExit("the adapter offers none of the suite's routes")
    counts = {"specification": [0, 0], "reference": [0, 0]}
    failures: List[Dict[str, Any]] = []
    skipped: List[str] = []
    for case in suite["cases"]:
        route_name = offered[0] if case["route"] == "*" else case["route"]
        if route_name not in offered:
            skipped.append(case["name"])
            continue
        problems, got = run_case(case, suite, route_name, ask)
        counts[case["basis"]][0 if not problems else 1] += 1
        if problems:
            failures.append({"case": case["name"], "basis": case["basis"], "spec": case["spec"], "problems": problems,
                             "got": got})
    if proc.stdin:
        proc.stdin.close()
    proc.wait(timeout=10)
    summary = {"suite": suite["schema"], "cases": len(suite["cases"]), "routes_offered": offered,
               "passed": {k: v[0] for k, v in counts.items()}, "failed": {k: v[1] for k, v in counts.items()},
               "not_applicable": skipped, "failures": failures}
    if args.json:
        print(json.dumps(summary, indent=1))
    else:
        for f in failures:
            print(f"FAIL [{f['basis']}] {f['case']} (section {f['spec']}):")
            for p in f["problems"]:
                print(f"    {p}")
        if skipped:
            print(f"not applicable (route not offered): {len(skipped)} cases")
        print(f"{summary['passed']} passed, {summary['failed']} failed of {summary['cases']} cases")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
