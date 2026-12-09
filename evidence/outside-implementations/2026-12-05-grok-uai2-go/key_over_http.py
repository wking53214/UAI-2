"""Does an adapter send a key over plain http to a host outside loopback whose address merely contains 127.0.0.1?

    python -I key_over_http.py <this machine's address outside loopback> <repository checkout> <go adapter binary>

Starts a listener on that address, asks each adapter (the Go one, the Python reference, Node) for one call to
http://<address>:<port>/127.0.0.1, and prints each adapter's answer and the requests the listener received.
"""

import http.server
import json
import subprocess
import sys
import threading

seen = []


class Handler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        seen.append({"path": self.path, "client": self.client_address[0],
                     "authorization_header_present": "Authorization" in self.headers})
        self.send_response(500)
        self.end_headers()

    def log_message(self, *args):
        return None


def main():
    host, repo, go_adapter = sys.argv[1:4]
    server = http.server.ThreadingHTTPServer((host, 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    request = {"op": "generate", "route": "openai", "model": "m", "key": "uaick" + "0" * 32,
               "base_url": f"http://{host}:{server.server_address[1]}/127.0.0.1", "timeout_s": 5, "account_id": "a",
               "request": {"model": "m", "system_instruction": "", "user_messages": ["hi"], "max_output_tokens": 512,
                           "generation_settings": {}}}
    adapters = [("grok-go", [go_adapter]),
                ("python", [sys.executable, "interop/conformance/uai2_reference_adapter.py"]),
                ("node", ["node", "interop/node/uai2_conformance_adapter.mjs"])]
    for name, cmd in adapters:
        before = len(seen)
        answer = subprocess.run(cmd, input=json.dumps(request) + "\n", capture_output=True, text=True, cwd=repo,
                                timeout=30).stdout.strip()
        print(name, "| answer:", answer[:100], "| plain-http requests received:", len(seen) - before, seen[before:])


if __name__ == "__main__":
    main()
