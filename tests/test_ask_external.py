"""CR-044: tools/ask_external.py sends one prompt to one model and keeps the raw answer; it refuses a call whose worst case exceeds the cap."""
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = str(ROOT / "tools" / "ask_external.py")


def serve(reply, status=200):
    seen = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            data = json.dumps(reply).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, seen


def run(tmp_path, srv, *extra, key="sk-or-v1-secretsecretsecret"):
    prompt = tmp_path / "p.md"
    prompt.write_text("write code " * 100, encoding="utf-8")
    env = {"PATH": os.environ.get("PATH", ""), "TESTKEY": key}
    return subprocess.run([sys.executable, TOOL, "--model", "m/x", "--prompt", str(prompt), "--out", str(tmp_path / "ans" / "a.txt"), "--base-url",
                           f"http://127.0.0.1:{srv.server_port}", "--key-env", "TESTKEY", *extra], capture_output=True, text=True, env=env, timeout=60)


OK = {"choices": [{"message": {"content": "```python\ndef f():\n    return 1\n```"}, "finish_reason": "stop"}], "provider": "Test",
      "usage": {"prompt_tokens": 300, "completion_tokens": 50, "cost": 0.0001, "completion_tokens_details": {"reasoning_tokens": 20}}}


def test_the_answer_is_saved_raw_and_the_route_is_the_registrys(tmp_path):
    srv, seen = serve(OK)
    try:
        r = run(tmp_path, srv, "--cap", "0.05", "--max-tokens", "1000")
    finally:
        srv.shutdown()
    assert r.returncode == 0, r.stdout + r.stderr
    assert (tmp_path / "ans" / "a.txt").read_text(encoding="utf-8").startswith("```python")
    assert "finish_reason=stop" in r.stdout and "reasoning_tokens=20" in r.stdout and "cost=$0.0001" in r.stdout
    b = seen[0]
    assert b["provider"] == {"max_price": {"prompt": 0.15, "completion": 0.6}, "data_collection": "deny", "require_parameters": True}
    assert b["reasoning"] == {"effort": "high"} and b["max_tokens"] == 1000 and "temperature" not in b


def test_a_call_whose_worst_case_exceeds_the_cap_is_refused_before_anything_is_sent(tmp_path):
    srv, seen = serve(OK)
    try:
        r = run(tmp_path, srv, "--cap", "0.001", "--max-tokens", "32000")
    finally:
        srv.shutdown()
    assert r.returncode == 2 and "refused" in r.stdout and seen == []


def test_an_empty_answer_is_reported_as_billed_and_not_saved(tmp_path):
    srv, _ = serve({**OK, "choices": [{"message": {"content": None}, "finish_reason": "length"}]})
    try:
        r = run(tmp_path, srv, "--cap", "0.05", "--max-tokens", "1000")
    finally:
        srv.shutdown()
    assert r.returncode == 2 and "EMPTY" in r.stdout and not (tmp_path / "ans" / "a.txt").exists()


def test_an_http_error_shows_the_providers_reason_and_never_the_key(tmp_path):
    srv, _ = serve({"error": {"message": "No endpoints found. key sk-or-v1-secretsecretsecret rejected"}}, status=404)
    try:
        r = run(tmp_path, srv, "--cap", "0.05", "--max-tokens", "1000")
    finally:
        srv.shutdown()
    assert r.returncode == 2 and "HTTP 404" in r.stdout and "No endpoints found" in r.stdout and "secretsecret" not in r.stdout + r.stderr


def test_no_key_means_no_call(tmp_path):
    srv, seen = serve(OK)
    try:
        r = run(tmp_path, srv, "--cap", "0.05", key="")
    finally:
        srv.shutdown()
    assert r.returncode == 2 and "is not set" in r.stdout and seen == []
