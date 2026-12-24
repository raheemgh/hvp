"""wip11.5 / CR-040. A paid smoke run of A4_glm_open ran for about two hours and the provider answered only about five times.
`urllib.request.urlopen(req, timeout=T)` bounds each socket operation, not the whole call: a provider (or an intermediary) that keeps the connection
alive by sending a byte now and then lets one call last far longer than HVP_CALL_TIMEOUT_S, and the run only prints one line per finished unit, so
nothing showed where the time went. (1) the timeout is now also a TOTAL deadline for the call; (2) HVP_TRACE=1 prints one line per call."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from test_budget import client, reg_with_paid

from hvp.ame.client import SpendTracker, urllib_post

OK_BODY = json.dumps({"choices": [{"message": {"content": "```python\nx = 1\n```"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 5, "completion_tokens": 5}}).encode()


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        if self.path.startswith("/trickle"):
            try:
                for _ in range(40):  # a byte every 0.2 s for 8 s: no single socket operation ever waits longer than the timeout
                    self.wfile.write(b" ")
                    self.wfile.flush()
                    time.sleep(0.2)
            except OSError:
                return
        self.wfile.write(OK_BODY)

    def log_message(self, *a):
        pass


@pytest.fixture
def slow_server():
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_a_provider_that_trickles_bytes_cannot_hold_a_call_beyond_its_deadline(slow_server):
    t0 = time.monotonic()
    with pytest.raises(TimeoutError) as e:
        urllib_post(slow_server + "/trickle", {"Content-Type": "application/json"}, b"{}", 1.0)
    assert time.monotonic() - t0 < 2.5 and "total deadline" in str(e.value)  # not the 8 s the provider wanted


def test_a_normal_call_is_unaffected(slow_server):
    status, _, raw = urllib_post(slow_server + "/fast", {"Content-Type": "application/json"}, b"{}", 5.0)
    assert status == 200 and json.loads(raw)["choices"][0]["finish_reason"] == "stop"


def test_hvp_trace_prints_one_line_per_call(monkeypatch, capsys):
    monkeypatch.setenv("HVP_TRACE", "1")
    c = client(reg_with_paid(), lambda url, h, b, t: (200, {}, OK_BODY), spend=SpendTracker(1.0))
    assert "x = 1" in c.complete("hi", "famC", "r1")
    err = capsys.readouterr().err
    lines = [x for x in err.splitlines() if x.startswith("[trace ")]
    assert len(lines) == 1 and " ok " in lines[0] and "/" in lines[0]


def test_without_hvp_trace_nothing_is_printed(monkeypatch, capsys):
    monkeypatch.delenv("HVP_TRACE", raising=False)
    c = client(reg_with_paid(), lambda url, h, b, t: (200, {}, OK_BODY), spend=SpendTracker(1.0))
    c.complete("hi", "famC", "r1")
    assert "[trace" not in capsys.readouterr().err
