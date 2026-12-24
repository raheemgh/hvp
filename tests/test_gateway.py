"""The API distribution server, over real HTTP: a real Gateway in a thread in front of fake upstream providers (also real HTTP)."""
import json
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from hvp.ame.gateway import Gateway
from hvp.ame.gateway_client import GatewayChat
from hvp.ame.keys import KeyResolver, KeyUnavailable
from hvp.ame.router import AME
from hvp.cli import main as cli_main
from hvp.core.config import load_params
from hvp.core.ledger import Ledger
from hvp.runner.executor import Executor
from hvp.solve import solve

PARAMS = load_params()
ADMIN = "admin-token-0123456789abcdef"
KEYS = {"K1": "sk-upstream-one-aaaaaaaaaaaaaaaa", "K2": "sk-upstream-two-bbbbbbbbbbbbbbbb", "K3": "sk-upstream-three-cccccccccccccc"}
TASK = json.loads((Path(__file__).resolve().parents[1] / "spec" / "examples" / "unit_task.example.json").read_text())
GOOD = "def split_bill(total, n):\n    if n < 1 or total < 0:\n        raise ValueError('bad')\n    base, rem = divmod(total, n)\n    return [base + 1 if i < rem else base for i in range(n)]\n"


class _MockServer(ThreadingHTTPServer):
    """The default listen backlog is 5: a burst of 16 client threads overflowed it and the client saw a spurious
    'network error' (test_shared_chat_client_is_thread_safe failed ~7% of runs, never with a backlog of 128)."""
    request_queue_size = 128


class Upstream:
    """One fake provider server; behaviour(path, headers, body) -> (status, headers, payload_bytes | iterator of chunks)."""

    def __init__(self, name, behaviour=None):
        self.name, self.requests, self.behaviour = name, [], behaviour
        up = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                up.requests.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body, "host": self.headers.get("Host")})
                status, headers, payload = (up.behaviour or ok_behaviour)(self.path, self.headers, body)
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                if isinstance(payload, bytes):
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                else:
                    self.end_headers()
                    for chunk in payload:
                        self.wfile.write(chunk)
                        self.wfile.flush()

        self.srv = _MockServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.port = self.srv.server_address[1]

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()


def completion(text):
    return json.dumps({"choices": [{"message": {"content": text}}]}).encode()


def ok_behaviour(path, headers, body):
    return 200, {"Content-Type": "application/json"}, completion("hello from upstream")


def registry(ups, models=None, egress="direct"):
    provs = []
    for i, up in enumerate(ups):
        pid = f"p{i + 1}"
        provs.append({"id": pid, "base_url": f"http://127.0.0.1:{up.port}/v1", "api_style": "openai_compatible", "account_group": pid,
                      "key_ref": f"env:K{i + 1}", "egress_profile": egress, "state": "active", "multi_account_allowed": "unknown",
                      "data_policy": {"trains_on_data": "no", "retention_days": None, "region": "unknown"},
                      "models": [{"id": f"m{i + 1}", "family": f"fam{'ABC'[i]}", "context_tokens": 32768, "capabilities": ["codegen_api", "repair"],
                                  "limits": {"rpm": 600, "rpd": None, "tpm": None, "tpd": None}, "reset": "utc_midnight", "status": "active",
                                  "canary": {"pass_rate": 0.9 - 0.1 * i, "last_run_at": None}}]})
    return {"schema_version": "1.0", "providers": provs}


@pytest.fixture()
def stack(tmp_path):
    ups = [Upstream("u1"), Upstream("u2"), Upstream("u3")]
    made = {}

    def make(reg=None, **kw):
        ame = AME(reg or registry(ups), PARAMS["ame"], time.time, ledger=Ledger(tmp_path / "ame.jsonl"))
        gw = Gateway(ame, KeyResolver(env=KEYS, key_dir=tmp_path / "keys"), ADMIN, ledger=Ledger(tmp_path / "gw.jsonl"), **kw)
        host, port = gw.start()
        made["gw"], made["url"] = gw, f"http://{host}:{port}"
        return gw, made["url"]

    yield ups, make, tmp_path
    if "gw" in made:
        made["gw"].stop()
    for u in ups:
        u.stop()


def call(url, path, token=None, body=None, method=None, headers=None, raw=None):
    h = {"Content-Type": "application/json", **(headers or {})}
    if token:
        h["Authorization"] = f"Bearer {token}"
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(url + path, data=data, headers=h, method=method or ("POST" if data is not None else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, dict(r.headers.items()), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers.items()), e.read()


def lease(url, run="run1", **kw):
    st, _, b = call(url, "/admin/lease", ADMIN, {"run_id": run, **kw})
    assert st == 200, b
    return json.loads(b)["leases"]


CHAT = {"messages": [{"role": "user", "content": "hi"}]}


# ---- auth and surface -----------------------------------------------------------------------------------------------------------------
def test_health_is_open_admin_needs_token_and_status_hides_secrets(stack):
    ups, make, _ = stack
    gw, url = make()
    assert call(url, "/healthz")[0] == 200
    for tok in (None, "wrong", ADMIN[:-1]):
        assert call(url, "/admin/status", tok)[0] == 401
        assert call(url, "/admin/lease", tok, {"run_id": "r"})[0] == 401
    st, _, b = call(url, "/admin/status", ADMIN)
    text = b.decode()
    assert st == 200 and len(json.loads(text)["endpoints"]) == 3
    assert "key_ref" not in text and "K1" not in text and not any(v in text for v in KEYS.values())


def test_refuses_remote_bind_and_weak_admin_token(stack):
    ups, _, tmp = stack
    ame = AME(registry(ups), PARAMS["ame"], time.time)
    with pytest.raises(ValueError):
        Gateway(ame, KeyResolver(env=KEYS), ADMIN, host="0.0.0.0")
    with pytest.raises(ValueError):
        Gateway(ame, KeyResolver(env=KEYS), "short")
    Gateway(ame, KeyResolver(env=KEYS), ADMIN, host="0.0.0.0", allow_remote=True)  # explicit opt-in works


# ---- forwarding ------------------------------------------------------------------------------------------------------------------------
def test_forwards_with_provider_key_forced_model_whitelist_and_cap(stack):
    ups, make, _ = stack
    gw, url = make(max_tokens_cap=1000)
    ls = lease(url, only_family="famA")
    assert len(ls) == 1 and "key_ref" not in json.dumps(ls)
    body = {**CHAT, "model": "gpt-evil", "max_tokens": 999999, "base_url": "http://evil.test", "n": 5, "tools": [{"x": 1}], "temperature": 0.1,
            "url": "http://evil.test/steal", "user": "x"}
    st, hdrs, raw = call(url, "/v1/chat/completions", ls[0]["lease_token"], body, headers={"X-HVP-Run": "run1"})
    assert st == 200 and json.loads(raw)["choices"][0]["message"]["content"] == "hello from upstream" and hdrs["X-HVP-Endpoint"] == "p1/m1"
    sent = ups[0].requests[0]
    assert sent["auth"] == f"Bearer {KEYS['K1']}" and sent["path"] == "/v1/chat/completions"
    assert sent["body"]["model"] == "m1" and sent["body"]["max_tokens"] == 1000 and sent["body"]["temperature"] == 0.1
    assert set(sent["body"]) <= {"messages", "model", "max_tokens", "temperature"}  # evil/unknown fields never reach the provider
    assert not ups[1].requests and not ups[2].requests


def test_caller_cannot_choose_destination_or_inject_authorization(stack):
    ups, make, _ = stack
    gw, url = make()
    l1 = lease(url, only_family="famA")[0]["lease_token"]
    call(url, "/v1/chat/completions", l1, CHAT, headers={"X-HVP-Run": "run1", "X-Forwarded-Host": "evil.test", "Host": "evil.test"})
    assert ups[0].requests[0]["auth"] == f"Bearer {KEYS['K1']}" and ups[0].requests[0]["host"].startswith("127.0.0.1")


def test_lease_validation_run_binding_and_missing_headers(stack):
    ups, make, _ = stack
    gw, url = make()
    tok = lease(url, run="runA")[0]["lease_token"]
    assert call(url, "/v1/chat/completions", tok, CHAT, headers={"X-HVP-Run": "runB"})[0] == 401  # foreign run
    assert call(url, "/v1/chat/completions", "nonsense", CHAT, headers={"X-HVP-Run": "runA"})[0] == 401
    assert call(url, "/v1/chat/completions", tok, CHAT)[0] == 401  # no run header
    assert call(url, "/v1/chat/completions", None, CHAT, headers={"X-HVP-Run": "runA"})[0] == 401
    assert call(url, "/v1/chat/completions", tok, CHAT, headers={"X-HVP-Run": "runA"})[0] == 200
    assert call(url, "/v1/models", tok)[0] == 200 and call(url, "/v1/models", "x")[0] == 401


def test_expired_lease_is_rejected(stack):
    ups, _, tmp = stack
    t = {"now": 1_000_000.0}
    ame = AME(registry(ups), PARAMS["ame"], lambda: t["now"])
    gw = Gateway(ame, KeyResolver(env=KEYS), ADMIN)
    host, port = gw.start()
    url = f"http://{host}:{port}"
    tok = lease(url)[0]["lease_token"]
    t["now"] += PARAMS["ame"]["lease_ttl_s"] + 1
    assert call(url, "/v1/chat/completions", tok, CHAT, headers={"X-HVP-Run": "run1"})[0] == 401
    gw.stop()


def test_bad_requests(stack):
    ups, make, _ = stack
    gw, url = make(max_body=2000)
    tok = lease(url)[0]["lease_token"]
    h = {"X-HVP-Run": "run1"}
    assert call(url, "/v1/chat/completions", tok, raw=b"{not json", headers=h)[0] == 400
    assert call(url, "/v1/chat/completions", tok, [1, 2], headers=h)[0] == 400
    assert call(url, "/v1/chat/completions", tok, {"messages": "x"}, headers=h)[0] == 400
    assert call(url, "/v1/chat/completions", tok, {"messages": [{"role": "root", "content": "x"}]}, headers=h)[0] == 400
    assert call(url, "/v1/chat/completions", tok, {"messages": [{"role": "user", "content": "x" * 5000}]}, headers=h)[0] == 413
    assert call(url, "/nope", tok, {})[0] == 404 and call(url, "/admin/lease", ADMIN, {"nope": 1})[0] == 400


# ---- failures map to AME state ---------------------------------------------------------------------------------------------------------
def test_upstream_429_pauses_endpoint_and_is_not_a_breaker_failure(stack):
    ups, make, _ = stack
    ups[0].behaviour = lambda p, h, b: (429, {"Retry-After": "90"}, b"{}")
    gw, url = make()
    tok = lease(url, only_family="famA")[0]["lease_token"]
    st, hdrs, _ = call(url, "/v1/chat/completions", tok, CHAT, headers={"X-HVP-Run": "run1"})
    assert st == 429 and hdrs["Retry-After"] == "90"
    status = json.loads(call(url, "/admin/status", ADMIN)[2])
    e = [x for x in status["endpoints"] if x["endpoint"] == "p1/m1"][0]
    assert e["paused_s"] > 60 and e["breaker"] == "closed"
    assert [x["family"] for x in lease(url, count=3)] == ["famB", "famC"] or {x["family"] for x in lease(url, count=3)} == {"famB", "famC"}


def test_upstream_errors_open_breaker_and_map_to_502_504(stack):
    ups, make, _ = stack
    ups[0].behaviour = lambda p, h, b: (500, {}, b"{}")
    ups[1].behaviour = lambda p, h, b: (time.sleep(1.5), (200, {}, completion("late")))[1]
    gw, url = make(upstream_timeout=0.4)
    n = PARAMS["ame"]["breaker"]["failures"]
    for _ in range(n):
        tok = lease(url, only_family="famA")[0]["lease_token"]
        assert call(url, "/v1/chat/completions", tok, CHAT, headers={"X-HVP-Run": "run1"})[0] == 502
    assert lease(url, only_family="famA") == []  # breaker is open now
    tok = lease(url, only_family="famB")[0]["lease_token"]
    assert call(url, "/v1/chat/completions", tok, CHAT, headers={"X-HVP-Run": "run1"})[0] == 504
    events = [json.loads(x)["type"] for x in (Path(gw.ledger.path)).read_text().splitlines()]
    assert "call" in events
    assert not any(v in Path(gw.ledger.path).read_text() for v in KEYS.values())


def test_unreachable_upstream_is_502(stack):
    ups, make, _ = stack
    reg = registry(ups)
    reg["providers"][0]["base_url"] = "http://127.0.0.1:1/v1"
    gw, url = make(reg)
    tok = lease(url, only_family="famA")[0]["lease_token"]
    assert call(url, "/v1/chat/completions", tok, CHAT, headers={"X-HVP-Run": "run1"})[0] == 502


def test_local_quota_exhaustion_is_429_without_calling_upstream(stack):
    ups, make, _ = stack
    reg = registry(ups)
    reg["providers"][0]["models"][0]["limits"]["rpm"] = 2
    gw, url = make(reg)
    toks = [lease(url, only_family="famA", priority="P0")[0]["lease_token"] for _ in range(2)]
    for t in toks:
        assert call(url, "/v1/chat/completions", t, CHAT, headers={"X-HVP-Run": "run1"})[0] == 200
    last = call(url, "/v1/chat/completions", toks[0], CHAT, headers={"X-HVP-Run": "run1"})
    assert last[0] == 429 and last[1]["Retry-After"] and len(ups[0].requests) == 2


def test_missing_key_is_a_502_that_names_nothing(stack):
    ups, make, tmp = stack
    gw, url = make()
    gw.keys = KeyResolver(env={}, key_dir=tmp / "keys")
    tok = lease(url, only_family="famA")[0]["lease_token"]
    st, _, raw = call(url, "/v1/chat/completions", tok, CHAT, headers={"X-HVP-Run": "run1"})
    assert st == 502 and b"key_unavailable" in raw and b"K1" not in raw


# ---- streaming ----------------------------------------------------------------------------------------------------------------------------
def test_streaming_is_relayed_in_order(stack):
    ups, make, _ = stack
    events = [f'data: {{"choices":[{{"delta":{{"content":"{w}"}}}}]}}\n\n'.encode() for w in ("Hel", "lo", " world")] + [b"data: [DONE]\n\n"]
    ups[0].behaviour = lambda p, h, b: (200, {"Content-Type": "text/event-stream"}, iter(events))
    gw, url = make()
    tok = lease(url, only_family="famA")[0]["lease_token"]
    st, hdrs, raw = call(url, "/v1/chat/completions", tok, {**CHAT, "stream": True}, headers={"X-HVP-Run": "run1"})
    assert st == 200 and hdrs["Content-Type"] == "text/event-stream" and raw == b"".join(events)
    assert ups[0].requests[0]["body"]["stream"] is True and gw.stats["ok"] == 1


# ---- feedback, concurrency, egress --------------------------------------------------------------------------------------------------------------
def test_feedback_moves_the_endpoint_score(stack):
    ups, make, _ = stack
    gw, url = make()
    tok = lease(url, only_family="famA")[0]["lease_token"]
    before = [e for e in json.loads(call(url, "/admin/status", ADMIN)[2])["endpoints"] if e["endpoint"] == "p1/m1"][0]["ewma"]
    for _ in range(5):
        assert call(url, "/v1/feedback", tok, {"downstream": "rejected_by_gate"})[0] == 200
    after = [e for e in json.loads(call(url, "/admin/status", ADMIN)[2])["endpoints"] if e["endpoint"] == "p1/m1"][0]["ewma"]
    assert after < before and call(url, "/v1/feedback", tok, {"downstream": "bogus"})[0] == 401 and call(url, "/v1/feedback", "x", {"downstream": "accepted"})[0] == 401


def test_concurrent_calls_are_consistent(stack):
    ups, make, _ = stack
    gw, url = make()

    def one(i):
        tok = lease(url, run=f"r{i}", count=1)[0]["lease_token"]
        return call(url, "/v1/chat/completions", tok, CHAT, headers={"X-HVP-Run": f"r{i}"})[0]

    with ThreadPoolExecutor(12) as pool:
        statuses = list(pool.map(one, range(60)))
    assert statuses == [200] * 60 and sum(len(u.requests) for u in ups) == 60 and gw.stats["ok"] == 60
    st = json.loads(call(url, "/admin/status", ADMIN)[2])
    assert sum(e["day_count"] for e in st["endpoints"]) == 60 and st["leases_issued"] == 60


def test_http_proxy_egress_profile_routes_through_the_proxy(stack):
    ups, make, _ = stack
    seen = []

    class P(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers["Content-Length"])
            body = self.rfile.read(n)
            seen.append(self.path)  # a forward proxy receives the ABSOLUTE url
            req = urllib.request.Request(self.path, data=body, headers={"Content-Type": "application/json", "Authorization": self.headers["Authorization"]}, method="POST")
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req) as r:
                payload = r.read()
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    proxy = ThreadingHTTPServer(("127.0.0.1", 0), P)
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    reg = registry(ups)
    reg["providers"][0]["egress_profile"] = "phone"
    gw, url = make(reg, egress={"phone": {"type": "http_proxy", "url": f"http://127.0.0.1:{proxy.server_address[1]}"}})
    tok = lease(url, only_family="famA")[0]["lease_token"]
    assert call(url, "/v1/chat/completions", tok, CHAT, headers={"X-HVP-Run": "run1"})[0] == 200
    assert seen and seen[0].startswith("http://127.0.0.1:") and ups[0].requests
    tok2 = lease(url, only_family="famB")[0]["lease_token"]
    call(url, "/v1/chat/completions", tok2, CHAT, headers={"X-HVP-Run": "run1"})
    assert len(seen) == 1  # the direct profile bypasses the proxy
    reg["providers"][1]["egress_profile"] = "unknown-profile-type"
    proxy.shutdown()


def test_unsupported_egress_type_is_502(stack):
    ups, make, _ = stack
    reg = registry(ups)
    reg["providers"][0]["egress_profile"] = "x"
    gw, url = make(reg, egress={"x": {"type": "socks5", "url": "socks5://127.0.0.1:1"}})
    tok = lease(url, only_family="famA")[0]["lease_token"]
    assert call(url, "/v1/chat/completions", tok, CHAT, headers={"X-HVP-Run": "run1"})[0] == 502


def test_unknown_egress_profile_fails_closed_never_direct(stack):
    ups, make, _ = stack
    reg = registry(ups)
    reg["providers"][0]["egress_profile"] = "phone"  # named by the registry, defined nowhere
    gw, url = make(reg, egress={})
    tok = lease(url, only_family="famA")[0]["lease_token"]
    code, _, body = call(url, "/v1/chat/completions", tok, CHAT, headers={"X-HVP-Run": "run1"})
    assert code == 502 and "egress_unknown_profile" in str(body) and not ups[0].requests  # the provider was never contacted


def test_gateway_command_refuses_to_start_with_an_undefined_egress_profile(stack, capsys):
    ups, _, tmp = stack
    reg = registry(ups)
    reg["providers"][0]["egress_profile"] = "phone"
    regf, eg = tmp / "reg.json", tmp / "egress.json"
    regf.write_text(json.dumps(reg))
    base = ["gateway", "--registry", str(regf), "--out", str(tmp / "gw"), "--key-dir", str(tmp / "keys"), "--port", "0"]
    assert cli_main(base) == 2  # no --egress at all
    err = capsys.readouterr().err
    assert "'phone'" in err and "p1" in err and "no --egress given" in err
    eg.write_text(json.dumps({"other": {"type": "direct"}}))
    assert cli_main(base + ["--egress", str(eg)]) == 2  # a file that lacks the profile
    assert "'phone'" in capsys.readouterr().err


def test_call_timeout_is_configurable_and_defaults_to_90():
    from hvp.ame.client import call_timeout_s
    assert call_timeout_s({}) == 90.0
    assert call_timeout_s({"HVP_CALL_TIMEOUT_S": "240"}) == 240.0
    assert call_timeout_s({"HVP_CALL_TIMEOUT_S": "abc"}) == 90.0  # garbage -> default
    assert call_timeout_s({"HVP_CALL_TIMEOUT_S": "-5"}) == 90.0 and call_timeout_s({"HVP_CALL_TIMEOUT_S": "0"}) == 90.0


# ---- keys -------------------------------------------------------------------------------------------------------------------------------------------
def test_key_store_modes_names_and_no_leaks(tmp_path):
    kr = KeyResolver(env={"E": "from-env "}, key_dir=tmp_path / "k")
    assert kr.get("env:E") == "from-env"
    kr.set("my.key-1", "secret-value-123")
    assert kr.get("file:my.key-1") == "secret-value-123" and kr.names() == ["my.key-1"]
    assert (tmp_path / "k" / "my.key-1").stat().st_mode & 0o777 == 0o600 and (tmp_path / "k").stat().st_mode & 0o777 == 0o700
    (tmp_path / "k" / "my.key-1").chmod(0o644)
    with pytest.raises(KeyUnavailable) as e:
        kr.get("file:my.key-1")  # group/world readable: refused
    assert "secret-value-123" not in str(e.value)
    for bad in ("env:../x", "file:a/b", "vault:x", "env:", "file:" + "a" * 65, "file:a b"):
        with pytest.raises(KeyUnavailable):
            kr.get(bad)
    with pytest.raises(KeyUnavailable):
        kr.set("dup", "v")
        kr.set("dup", "v2")
    for badv in ("", "  ", "a\nb", "x" * 5000):
        with pytest.raises(KeyUnavailable):
            kr.set("n", badv)
    assert kr.remove("dup") and not kr.remove("dup")


def test_cli_key_commands(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "cli-secret-value-777")
    kd = str(tmp_path / "keys")
    assert cli_main(["key", "add", "prov1", "--key-dir", kd]) == 0
    assert cli_main(["key", "add", "prov1", "--key-dir", kd]) == 2  # exists
    assert cli_main(["key", "list", "--key-dir", kd]) == 0
    out = capsys.readouterr().out
    assert "prov1" in out and "cli-secret-value-777" not in out
    assert cli_main(["key", "rm", "prov1", "--key-dir", kd]) == 0


# ---- end to end through the gateway: the solving process holds NO provider key ------------------------------------------------------------------------------------
def fence(code):
    return f"```python\n{code}# HVP:END\n```"


def test_solve_through_the_gateway_without_any_provider_key(stack, tmp_path):
    ups, make, _ = stack
    for u in ups:
        u.behaviour = lambda p, h, b: (200, {}, completion(fence(GOOD)))
    gw, url = make()
    chat = GatewayChat(url, ADMIN)
    code, rep = solve(TASK, None, PARAMS, tmp_path / "out", gateway=chat, env={}, executor=Executor(require_net_isolation=False), require_net_isolation=False)
    assert code == 0 and rep["state"] == "VERIFIED" and rep["llm_calls"] == 3
    assert {c["family"] for c in chat.calls} == {"famA", "famB", "famC"}
    blob = "\n".join(p.read_text(errors="replace") for p in (tmp_path / "out").rglob("*") if p.is_file())
    assert not any(v in blob for v in KEYS.values())  # the solver process never had them
    assert all(r["auth"].startswith("Bearer sk-upstream") for u in ups for r in u.requests)  # only the gateway held them


def test_solve_through_the_gateway_feeds_verdicts_back_to_the_router(stack, tmp_path):
    """Over the real gateway HTTP path: accepted / rejected_by_gate verdicts move each endpoint's EWMA (nobody sent them before)."""
    ups, make, _ = stack
    buggy = "def split_bill(total, n):\n    if n < 1 or total < 0:\n        raise ValueError('bad')\n    return [total // n] * n\n"
    ups[0].behaviour = lambda p, h, b: (200, {}, completion(fence(buggy)))
    for u in ups[1:]:
        u.behaviour = lambda p, h, b: (200, {}, completion(fence(GOOD)))
    gw, url = make()

    def ewma():
        return {e["endpoint"]: e["ewma"] for e in json.loads(call(url, "/admin/status", ADMIN)[2])["endpoints"]}

    before = ewma()
    chat = GatewayChat(url, ADMIN)
    code, rep = solve(TASK, None, PARAMS, tmp_path / "out", gateway=chat, env={}, executor=Executor(require_net_isolation=False), require_net_isolation=False)
    assert rep["state"] == "VERIFIED"
    after = ewma()
    assert after["p1/m1"] < before["p1/m1"] and after["p2/m2"] > before["p2/m2"] and after["p3/m3"] > before["p3/m3"]
    assert chat.last_lease() is None or isinstance(chat.last_lease(), str)


def test_solve_through_gateway_survives_a_failing_provider(stack, tmp_path):
    ups, make, _ = stack
    ups[0].behaviour = lambda p, h, b: (500, {}, b"{}")
    ups[1].behaviour = lambda p, h, b: (429, {"Retry-After": "60"}, b"{}")
    ups[2].behaviour = lambda p, h, b: (200, {}, completion(fence(GOOD)))
    gw, url = make()
    code, rep = solve(TASK, None, PARAMS, tmp_path / "out", gateway=GatewayChat(url, ADMIN), env={}, executor=Executor(require_net_isolation=False), require_net_isolation=False)
    assert code == 0 and rep["state"] == "VERIFIED"


def test_gateway_unreachable_or_wrong_admin_token_is_a_clean_error(stack, tmp_path):
    ups, make, _ = stack
    gw, url = make()
    code, rep = solve(TASK, None, PARAMS, tmp_path / "a", gateway=GatewayChat(url, "wrong-admin-token-000000"), env={}, executor=Executor(require_net_isolation=False), require_net_isolation=False)
    assert code == 40 and rep["state"] == "ERROR"
    code, rep = solve(TASK, None, PARAMS, tmp_path / "b", gateway=GatewayChat("http://127.0.0.1:1", ADMIN), env={}, executor=Executor(require_net_isolation=False), require_net_isolation=False)
    assert code == 40 and "unreachable" in rep["error"]


def test_cli_gateway_and_solve_end_to_end(stack, tmp_path, monkeypatch, capsys):
    ups, _, _ = stack
    for u in ups:
        u.behaviour = lambda p, h, b: (200, {}, completion(fence(GOOD)))
    reg, task = tmp_path / "reg.json", tmp_path / "task.json"
    reg.write_text(json.dumps(registry(ups)))
    task.write_text(json.dumps(TASK))
    for k, v in KEYS.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("HVP_ADMIN_TOKEN", ADMIN)
    import argparse

    from hvp.cli import start_gateway
    ns = argparse.Namespace(out=str(tmp_path / "gw"), egress=None, key_dir=str(tmp_path / "keys"), admin_token_env="HVP_ADMIN_TOKEN", host="127.0.0.1", port=0, allow_remote=False)
    gw = start_gateway(json.loads(reg.read_text()), ns, block=False)
    try:
        # (the gateway runs in this same process here, so the keys must stay in the environment; the "solver holds no key" property
        #  is asserted separately in test_solve_through_the_gateway_without_any_provider_key with env={})
        rc = cli_main(["solve", str(task), "--gateway", f"http://127.0.0.1:{gw.port}", "--out", str(tmp_path / "o"), "--allow-no-netns"])
        out = capsys.readouterr().out
        assert rc == 0 and '"state": "VERIFIED"' in out
        assert not any(v in out for v in KEYS.values()) and "HVP_ADMIN_TOKEN" in out
        assert cli_main(["solve", str(task), "--out", str(tmp_path / "o2")]) == 2  # neither registry nor gateway
    finally:
        gw.stop()
    Ledger(tmp_path / "gw" / "gateway-ledger.jsonl").verify()
    Ledger(tmp_path / "gw" / "ame-ledger.jsonl").verify()
