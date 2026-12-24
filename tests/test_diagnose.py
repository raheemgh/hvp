"""`hvp diagnose`: the reason a provider fails, its live model list, and a registry refreshed from it."""
from __future__ import annotations

import copy
import json
import socket
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from hvp import cli
from hvp.ame import diagnose as dg
from hvp.ame.router import AME
from hvp.core.config import load_params

ROOT = Path(__file__).resolve().parent.parent


def registry(*providers: dict) -> dict:
    reg = json.loads((ROOT / "docs" / "registry.lite.example.json").read_text())
    reg["providers"] = list(providers)
    return reg


def provider(pid: str, models: list[str], key_ref: str = "env:K_" + "X", base: str = "http://h.test/v1") -> dict:
    base_p = json.loads((ROOT / "docs" / "registry.lite.example.json").read_text())["providers"][0]
    p = copy.deepcopy(base_p)
    p.update({"id": pid, "account_group": pid, "key_ref": key_ref, "base_url": base, "state": "probation"})
    tmpl = p["models"][0]
    p["models"] = []
    for mid in models:
        m = copy.deepcopy(tmpl)
        m.update({"id": mid, "family": dg.family_of(mid), "status": "probation", "limits": {"rpm": 7, "rpd": None, "tpm": None, "tpd": None}})
        p["models"].append(m)
    return p


class Fake:
    """Scripted HTTP: routes by (method, path suffix); a value may be a (status, body) or an exception to raise."""

    def __init__(self, routes: dict[tuple[str, str], object]):
        self.routes, self.calls = routes, []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, dict(headers)))
        for (m, suffix), out in self.routes.items():
            if m == method and url.endswith(suffix):
                if isinstance(out, BaseException):
                    raise out
                return out  # type: ignore[return-value]
        return 404, '{"error": {"message": "no route"}}'


def models_body(*ids: str) -> str:
    return json.dumps({"data": [{"id": i} for i in ids]})


CHAT_OK = (200, json.dumps({"choices": [{"message": {"content": "ok"}}]}))
ENV = {"K_X": "sk-test-key-123456789"}


def test_http_and_network_classification_tables():
    assert dg.classify_http(200, "")[0] == "ok"
    assert dg.classify_http(401, '{"error": {"message": "bad key"}}')[0] == "key"
    assert dg.classify_http(402, "")[0] == "credit"
    assert dg.classify_http(403, '{"error": {"message": "Country, region, or territory not supported"}}')[0] == "region"
    assert dg.classify_http(403, "Forbidden")[0] == "forbidden"
    assert dg.classify_http(403, "<html><title>Access denied | api.groq.com used Cloudflare to restrict access</title>")[0] == "waf"
    assert dg.classify_http(404, "")[0] == "path" and dg.classify_http(429, "")[0] == "quota" and dg.classify_http(503, "")[0] == "server"
    assert dg.classify_network_error(urllib.error.URLError(socket.gaierror(-2, "x")))[0] == "dns"
    assert dg.classify_network_error(ConnectionResetError())[0] == "reset"
    assert dg.classify_network_error(urllib.error.URLError(ConnectionRefusedError()))[0] == "refused"
    assert dg.classify_network_error(TimeoutError())[0] == "timeout"
    assert dg.classify_network_error(urllib.error.URLError(TimeoutError()))[0] == "timeout"


def test_a_healthy_provider_is_ok_and_its_live_models_are_compared_with_the_registry():
    p = provider("good", ["m-big-70b", "m-small"])
    http = Fake({("GET", "/models"): (200, models_body("m-big-70b", "m-small", "m-new-120b", "text-embedding-3", "m-new-7b")), ("POST", "/chat/completions"): CHAT_OK})
    r = dg.check_provider(p, ENV, http)
    assert r.verdict == "OK" and r.listed == 5 and r.registry_models == [("m-big-70b", True), ("m-small", True)]
    assert r.candidates == ["m-new-120b", "m-new-7b"]  # the embedding model is not offered; bigger first
    assert "OK in" in r.chat and r.chat.startswith("m-big-70b")
    assert http.calls[0][2]["Authorization"] == "Bearer " + ENV["K_X"]  # sent, but never printed (see render below)


def test_stale_ids_are_reported_and_the_chat_check_uses_a_listed_model():
    p = provider("stale", ["old-model", "m-live"])
    http = Fake({("GET", "/models"): (200, models_body("m-live")), ("POST", "/chat/completions"): CHAT_OK})
    r = dg.check_provider(p, ENV, http)
    assert r.verdict == "USABLE" and r.registry_models == [("old-model", False), ("m-live", True)] and "NOT listed" in r.detail
    assert r.chat.startswith("m-live")
    assert "stale ids" in dg.render([r], registry(p)) and "old-model" in dg.render([r], registry(p))


def test_gemini_style_model_prefix_is_normalised():
    p = provider("gem", ["gemini-2.5-pro"])
    http = Fake({("GET", "/models"): (200, models_body("models/gemini-2.5-pro", "models/gemini-2.5-flash")), ("POST", "/chat/completions"): CHAT_OK})
    r = dg.check_provider(p, ENV, http)
    assert r.verdict == "OK" and r.registry_models == [("gemini-2.5-pro", True)] and r.candidates == ["gemini-2.5-flash"]


def test_no_key_is_reported_without_touching_the_network():
    http = Fake({})
    r = dg.check_provider(provider("p", ["m"], key_ref="env:NOPE_KEY"), {}, http)
    assert r.verdict == "NO_KEY" and "NOPE_KEY" in r.detail and http.calls == []


def test_keyless_providers_send_no_authorization_header():
    http = Fake({("GET", "/models"): (200, models_body("m")), ("POST", "/chat/completions"): CHAT_OK})
    assert dg.check_provider(provider("k", ["m"], key_ref="none:"), {}, http).verdict == "OK"
    assert all("Authorization" not in h for _, _, h in http.calls)


@pytest.mark.parametrize("routes,verdict,word", [
    ({("GET", "/models"): (401, '{"error": {"message": "invalid api key"}}'), ("POST", "/chat/completions"): (401, "{}")}, "KEY", "rejected"),
    ({("GET", "/models"): (403, "Country, region, or territory not supported"), ("POST", "/chat/completions"): (403, "")}, "BLOCKED", "region"),
    ({("GET", "/models"): ConnectionResetError()}, "BLOCKED", "reset"),
    ({("GET", "/models"): (403, "Access denied. Cloudflare Ray ID: 8f"), ("POST", "/chat/completions"): (403, "Access denied")}, "BLOCKED", "firewall"),
    ({("GET", "/models"): urllib.error.URLError(socket.gaierror(-2, "x"))}, "NETWORK", "dns"),
    ({("GET", "/models"): TimeoutError()}, "NETWORK", "timeout"),
    ({("GET", "/models"): (429, "{}"), ("POST", "/chat/completions"): (429, "{}")}, "QUOTA", "quota"),
])
def test_each_failure_gets_its_own_verdict_and_hint(routes, verdict, word):
    r = dg.check_provider(provider("p", ["m"]), ENV, Fake(routes))
    assert r.verdict == verdict and word in (r.detail + r.chat).lower()


def test_chat_working_without_a_models_endpoint_is_usable():
    r = dg.check_provider(provider("cf", ["@cf/x"]), ENV, Fake({("GET", "/models"): (404, "{}"), ("POST", "/chat/completions"): CHAT_OK}))
    assert r.verdict == "USABLE" and r.listed == 0


def test_provider_error_text_is_redacted():
    leak = "sk-" + "abcdefghijklmnop1234"
    r = dg.check_provider(provider("p", ["m"]), ENV, Fake({("GET", "/models"): (401, json.dumps({"error": {"message": f"bad key {leak}"}})), ("POST", "/chat/completions"): (401, "{}")}))
    assert leak not in r.detail + r.chat and "[REDACTED]" in r.detail + r.chat


def test_openrouter_only_free_models_are_offered():
    p = provider("openrouter", ["a:free"], base="https://openrouter.ai/api/v1")
    live = {"data": [{"id": "a:free", "pricing": {"prompt": "0", "completion": "0"}}, {"id": "paid/model-70b", "pricing": {"prompt": "0.001", "completion": "0.002"}},
                     {"id": "b/zero-30b", "pricing": {"prompt": "0", "completion": "0"}}, {"id": "c/other-8b:free"}]}
    http = Fake({("GET", "/models"): (200, json.dumps(live)), ("POST", "/chat/completions"): CHAT_OK})
    assert dg.check_provider(p, ENV, http).candidates == ["b/zero-30b", "c/other-8b:free"]


def test_refresh_keeps_known_models_adds_live_ones_caps_and_handles_failures():
    good = provider("good", ["gone-model", "m-live"])
    dead = provider("dead", ["x"])
    nothing = provider("nothing", ["only-stale"])
    http_by = {"good": Fake({("GET", "/models"): (200, models_body("m-live", "n1-70b", "n2-30b", "n3-8b")), ("POST", "/chat/completions"): CHAT_OK}),
               "dead": Fake({("GET", "/models"): ConnectionResetError()}),
               "nothing": Fake({("GET", "/models"): (200, models_body("text-embedding-x")), ("POST", "/chat/completions"): CHAT_OK})}
    reg = registry(good, dead, nothing)
    reports = [dg.check_provider(p, ENV, http_by[p["id"]]) for p in reg["providers"]]
    fresh, notes = dg.refresh_registry(reg, reports, max_models=3)
    by = {p["id"]: p for p in fresh["providers"]}
    assert [m["id"] for m in by["good"]["models"]] == ["m-live", "n1-70b", "n2-30b"]  # known first, then the biggest new ones, capped at 3
    new = by["good"]["models"][1]
    assert new["status"] == "probation" and new["limits"]["rpm"] == 7 and new["family"] == dg.family_of("n1-70b")  # conservative inherited pace
    assert by["good"]["models"][0]["limits"]["rpm"] == 7 and "dead" in by  # unreachable providers are kept...
    assert "nothing" not in by and any("NONE usable" in n for n in notes)  # ...but a provider with nothing usable is dropped
    dropped, _ = dg.refresh_registry(reg, reports, max_models=3, drop_failed=True)
    assert {p["id"] for p in dropped["providers"]} == {"good"}
    assert reg["providers"][0]["models"][0]["id"] == "gone-model"  # the input is not modified
    AME(fresh, load_params()["ame"], lambda: 0.0)  # the refreshed registry is a valid registry


def test_render_warns_when_fewer_than_three_families_are_reachable():
    p = provider("only", ["llama-3-70b"])
    reg = registry(p)
    r = dg.check_provider(p, ENV, Fake({("GET", "/models"): (200, models_body("llama-3-70b")), ("POST", "/chat/completions"): CHAT_OK}))
    out = dg.render([r], reg)
    assert "[OK" in out and "WARNING" in out and "3 different families" in out and ENV["K_X"] not in out


# --- the command line, against a real local HTTP server ------------------------------------------------------------------------

class _H(BaseHTTPRequestHandler):
    def log_message(self, *a):  # silence
        pass

    def _send(self, status, obj):
        raw = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path.endswith("/models"):
            self._send(200 if self.headers.get("Authorization") == "Bearer sk-live-test-key-123456" else 401,
                       {"data": [{"id": "live-a-70b"}, {"id": "live-b-30b"}]} if self.headers.get("Authorization") else {"error": {"message": "no key"}})
        else:
            self._send(404, {"error": {"message": "nope"}})

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self._send(200, {"choices": [{"message": {"content": "ok"}}]})


def test_cli_diagnose_end_to_end_and_the_written_registry_is_usable(tmp_path, monkeypatch, capsys):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}/v1"
        reg = registry(provider("live", ["stale-old"], key_ref="env:LIVE_TEST_KEY", base=base), provider("nokey", ["m"], key_ref="env:MISSING_KEY_XYZ", base=base))
        path = tmp_path / "reg.json"
        path.write_text(json.dumps(reg))
        monkeypatch.setenv("LIVE_TEST_KEY", "sk-live-test-key-123456")
        monkeypatch.delenv("MISSING_KEY_XYZ", raising=False)
        out_path = tmp_path / "fresh.json"
        assert cli.main(["diagnose", "--registry", str(path), "--write", str(out_path)]) == 0
        out = capsys.readouterr().out
        assert "[USABLE  ] live" in out and "NOT listed" in out and "stale-old" in out and "live-a-70b" in out
        assert "[NO_KEY  ] nokey" in out and "MISSING_KEY_XYZ" in out and "sk-live-test-key-123456" not in out
        fresh = json.loads(out_path.read_text())
        assert [m["id"] for m in fresh["providers"][0]["models"]] == ["live-a-70b", "live-b-30b"]  # the stale id is replaced by the live ones
        AME(fresh, load_params()["ame"], lambda: 0.0)
        assert cli.main(["diagnose", "--registry", str(path), "--only", "live", "--no-chat"]) == 0
        assert "nokey" not in capsys.readouterr().out
    finally:
        srv.shutdown()
