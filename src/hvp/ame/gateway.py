"""AME gateway server (M1c): a local OpenAI-compatible HTTP endpoint in front of all providers.

Callers (workers, the orchestrator, your tools) hold only a short-lived LEASE TOKEN. The gateway validates the lease,
spends quota, adds the provider key (which never leaves this process), forwards the call and reports the outcome to the AME.

Security properties (each tested in tests/test_gateway.py):
 * binds to loopback only unless allow_remote is set; admin token >= 16 chars, constant-time comparison;
 * the upstream URL always comes from the registry (a caller cannot choose a destination: no SSRF);
 * the model name is forced to the leased model; only whitelisted body fields are forwarded; max_tokens is capped;
 * request size cap, JSON only; keys/leases never appear in responses, logs or the ledger (leases are logged as 6-char prefixes);
 * all AME state changes happen under one lock; upstream I/O happens outside it."""
from __future__ import annotations

import hmac
import json
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from hvp.core.ledger import Ledger
from hvp.core.redact import redact_text

from .keys import KeyResolver, KeyUnavailable
from .router import AME, LeaseError, NoQualifyingProvider, QuotaExhausted

LOOPBACK = {"127.0.0.1", "::1", "localhost"}
BODY_KEYS = {"messages", "temperature", "top_p", "max_tokens", "stop", "stream", "seed", "presence_penalty", "frequency_penalty", "response_format"}
ROLES = {"system", "user", "assistant", "tool"}


def unknown_egress_profiles(registry: dict[str, Any], egress: dict[str, dict[str, str]]) -> dict[str, list[str]]:
    """{profile name: [provider ids]} for providers whose egress_profile is neither "direct" nor defined in the egress file."""
    out: dict[str, list[str]] = {}
    for prov in registry.get("providers", []):
        name = prov.get("egress_profile", "direct")
        if name != "direct" and name not in egress:
            out.setdefault(name, []).append(str(prov.get("id")))
    return out


class HttpError(Exception):
    def __init__(self, status: int, code: str, headers: dict[str, str] | None = None) -> None:
        super().__init__(code)
        self.status, self.code, self.headers = status, code, headers or {}


class Gateway:
    def __init__(self, ame: AME, keys: KeyResolver, admin_token: str, host: str = "127.0.0.1", port: int = 0, max_body: int = 1_000_000,
                 upstream_timeout: float = 120.0, max_tokens_cap: int = 8192, egress: dict[str, dict[str, str]] | None = None,
                 ledger: Ledger | None = None, allow_remote: bool = False, clock: Callable[[], float] = time.time) -> None:
        if host not in LOOPBACK and not allow_remote:
            raise ValueError("refusing to bind a non-loopback address without allow_remote=True")
        if len(admin_token) < 16:
            raise ValueError("admin token must be at least 16 characters")
        self.ame, self.keys, self.admin_token, self.max_body = ame, keys, admin_token, max_body
        self.upstream_timeout, self.max_tokens_cap, self.egress, self.ledger, self.clock = upstream_timeout, max_tokens_cap, egress or {}, ledger, clock
        self.lock = threading.Lock()
        self.host, self.port = host, port
        self._server: ThreadingHTTPServer | None = None
        self.stats = {"calls": 0, "ok": 0, "errors": 0}

    def _bump(self, key: str) -> None:
        with self.lock:
            self.stats[key] += 1

    # ---- lifecycle ---------------------------------------------------------------------------------------------------------------
    def start(self) -> tuple[str, int]:
        self._server = ThreadingHTTPServer((self.host, self.port), _handler(self))
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self.host, self.port

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()

    # ---- helpers ----------------------------------------------------------------------------------------------------------------------
    def log(self, etype: str, data: dict[str, Any]) -> None:
        if self.ledger:
            with self.lock:
                self.ledger.append("gateway", etype, data)

    def _opener(self, provider: dict[str, Any]) -> urllib.request.OpenerDirector:
        name = provider.get("egress_profile", "direct")
        if name != "direct" and name not in self.egress:  # fail closed (spec 06 rule 21): never fall back to a direct connection
            raise HttpError(502, "egress_unknown_profile")
        prof = self.egress.get(name, {"type": "direct"})
        kind = prof.get("type", "direct")
        if kind == "direct":
            return urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if kind == "http_proxy" and prof.get("url", "").startswith(("http://", "https://")):
            return urllib.request.build_opener(urllib.request.ProxyHandler({"http": prof["url"], "https": prof["url"]}))
        raise HttpError(502, "egress_unsupported")

    def check_admin(self, token: str | None) -> None:
        if not token or not hmac.compare_digest(token.encode(), self.admin_token.encode()):
            raise HttpError(401, "unauthorized")

    # ---- admin ----------------------------------------------------------------------------------------------------------------------------
    def admin_lease(self, body: dict[str, Any]) -> dict[str, Any]:
        try:
            with self.lock:
                sel = self.ame.request(
                    str(body["run_id"])[:80], str(body.get("capability", "codegen_api")), int(body.get("count", 1)),
                    require_distinct_families=bool(body.get("require_distinct_families", False)), exclude_families=tuple(body.get("exclude_families", [])),
                    min_context_tokens=int(body.get("min_context_tokens", 0)), sensitivity=str(body.get("sensitivity", "public")),
                    priority=str(body.get("priority", "P2")), only_family=body.get("only_family"), exclude_endpoints=tuple(body.get("exclude_endpoints", [])))
        except NoQualifyingProvider:
            raise HttpError(409, "no_qualifying_provider") from None
        except (KeyError, ValueError, TypeError):
            raise HttpError(400, "bad_request") from None
        return {"leases": [lease.public() for lease in sel.leases], "shortfall": sel.shortfall}

    # ---- the forwarded call ---------------------------------------------------------------------------------------------------
    def build_upstream_body(self, body: dict[str, Any], model: str) -> dict[str, Any]:
        msgs = body.get("messages")
        if not isinstance(msgs, list) or not 1 <= len(msgs) <= 200:
            raise HttpError(400, "bad_messages")
        for m in msgs:
            if not isinstance(m, dict) or m.get("role") not in ROLES or not isinstance(m.get("content"), str):
                raise HttpError(400, "bad_messages")
        out = {k: v for k, v in body.items() if k in BODY_KEYS}
        out["model"] = model  # forced: the caller cannot reach another model than the one leased
        out["max_tokens"] = min(int(out.get("max_tokens") or 4096), self.max_tokens_cap)
        return out

    def forward(self, token: str, run_id: str, body: dict[str, Any], send_head: Callable[[int, dict[str, str]], None],
                send_chunk: Callable[[bytes], None]) -> tuple[int, bytes | None, dict[str, str]]:
        """Returns (status, body_bytes_or_None_if_streamed, extra_headers). Raises HttpError for gateway-level failures."""
        t0 = time.monotonic()
        try:
            with self.lock:
                ep = self.ame.authorize(token, run_id)
        except QuotaExhausted:
            raise HttpError(429, "quota_exhausted", {"Retry-After": "5"}) from None
        except LeaseError:
            raise HttpError(401, "invalid_lease") from None
        up_body = self.build_upstream_body(body, ep.model["id"])
        try:
            key = self.keys.get(ep.provider["key_ref"])
        except KeyUnavailable:
            raise HttpError(502, "key_unavailable") from None
        opener = self._opener(ep.provider)
        url = ep.provider["base_url"].rstrip("/") + "/chat/completions"
        req = urllib.request.Request(url, data=json.dumps(up_body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})})
        endpoint = f"{ep.provider['id']}/{ep.model['id']}"
        extra = {"X-HVP-Endpoint": endpoint}
        stream = bool(up_body.get("stream"))
        self._bump("calls")

        def report(outcome: str, retry: float | None = None) -> None:
            with self.lock:
                self.ame.report(token, outcome, retry_after_s=retry)

        try:
            resp = opener.open(req, timeout=self.upstream_timeout)
        except urllib.error.HTTPError as e:
            raw = e.read(65536)
            if e.code == 429:
                ra = e.headers.get("Retry-After")
                try:
                    wait = float(ra) if ra else None
                except ValueError:
                    wait = None
                report("rate_limited", wait)
                self.log("call", {"endpoint": endpoint, "status": 429, "ms": round(1000 * (time.monotonic() - t0)), "lease": token[:6]})
                raise HttpError(429, "upstream_rate_limited", {"Retry-After": str(int(wait)) if wait else "30", **extra}) from None
            report("error")
            self._bump("errors")
            self.log("call", {"endpoint": endpoint, "status": e.code, "ms": round(1000 * (time.monotonic() - t0)), "lease": token[:6], "detail": redact_text(raw.decode("utf-8", "replace"))[:120]})
            raise HttpError(502, "upstream_error", extra) from None
        except TimeoutError:
            report("timeout")
            self._bump("errors")
            self.log("call", {"endpoint": endpoint, "status": 504, "ms": round(1000 * (time.monotonic() - t0)), "lease": token[:6]})
            raise HttpError(504, "upstream_timeout", extra) from None
        except (urllib.error.URLError, OSError) as e:
            if isinstance(getattr(e, "reason", None), TimeoutError):
                report("timeout")
                raise HttpError(504, "upstream_timeout", extra) from None
            report("error")
            self._bump("errors")
            self.log("call", {"endpoint": endpoint, "status": 502, "ms": round(1000 * (time.monotonic() - t0)), "lease": token[:6], "detail": type(e).__name__})
            raise HttpError(502, "upstream_unreachable", extra) from None
        with resp:
            if not stream:
                try:
                    raw = resp.read(4_000_000)
                except (TimeoutError, OSError):
                    report("timeout")
                    raise HttpError(504, "upstream_timeout", extra) from None
                report("ok")
                self._bump("ok")
                self.log("call", {"endpoint": endpoint, "status": 200, "ms": round(1000 * (time.monotonic() - t0)), "lease": token[:6], "bytes": len(raw)})
                return 200, raw, extra
            send_head(200, {"Content-Type": "text/event-stream", "Cache-Control": "no-cache", **extra})
            try:
                while True:
                    chunk = resp.read1(4096)
                    if not chunk:
                        break
                    send_chunk(chunk)
            except (TimeoutError, OSError):
                report("error")
                self._bump("errors")
                self.log("call", {"endpoint": endpoint, "status": "stream_broken", "lease": token[:6]})
                return 200, None, extra
            report("ok")
            self._bump("ok")
            self.log("call", {"endpoint": endpoint, "status": 200, "stream": True, "ms": round(1000 * (time.monotonic() - t0)), "lease": token[:6]})
            return 200, None, extra


def _handler(gw: Gateway) -> type[BaseHTTPRequestHandler]:
    class H(BaseHTTPRequestHandler):
        server_version = "hvp-gateway"
        sys_version = ""
        protocol_version = "HTTP/1.0"  # close-delimited: simplest correct framing for streamed bodies

        def log_message(self, *a: Any) -> None:  # no default access log (it could contain query strings); we log to the ledger
            pass

        def _send(self, status: int, payload: bytes, headers: dict[str, str] | None = None, ctype: str = "application/json") -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(payload)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(payload)

        def _json(self, status: int, obj: Any, headers: dict[str, str] | None = None) -> None:
            self._send(status, json.dumps(obj, ensure_ascii=False).encode(), headers)

        def _bearer(self) -> str | None:
            h = self.headers.get("Authorization", "")
            return h[7:].strip() if h.lower().startswith("bearer ") else None

        def _body(self) -> dict[str, Any]:
            try:
                n = int(self.headers.get("Content-Length", ""))
            except ValueError:
                raise HttpError(411, "length_required") from None
            if n < 0 or n > gw.max_body:
                raise HttpError(413, "body_too_large")
            try:
                obj = json.loads(self.rfile.read(n))
            except (json.JSONDecodeError, UnicodeDecodeError):
                raise HttpError(400, "bad_json") from None
            if not isinstance(obj, dict):
                raise HttpError(400, "bad_json")
            return obj

        def _run(self, fn: Callable[[], None]) -> None:
            try:
                fn()
            except HttpError as e:
                self._json(e.status, {"error": {"code": e.code}}, e.headers)
            except Exception:  # noqa: BLE001 - never leak internals (or keys) through an unexpected error
                self._json(500, {"error": {"code": "internal_error"}})

        def do_GET(self) -> None:
            def go() -> None:
                if self.path == "/healthz":
                    return self._json(200, {"ok": True})
                if self.path == "/admin/status":
                    gw.check_admin(self._bearer())
                    with gw.lock:
                        st = gw.ame.status()
                    return self._json(200, {**st, "gateway": dict(gw.stats)})
                if self.path == "/v1/models":
                    token = self._bearer()
                    lease = gw.ame.leases.get(token or "")
                    if lease is None:
                        raise HttpError(401, "invalid_lease")
                    return self._json(200, {"object": "list", "data": [{"id": lease.model_id, "object": "model"}]})
                raise HttpError(404, "not_found")

            self._run(go)

        def do_POST(self) -> None:
            def go() -> None:
                if self.path == "/admin/lease":
                    gw.check_admin(self._bearer())
                    return self._json(200, gw.admin_lease(self._body()))
                if self.path == "/v1/feedback":
                    token = self._bearer() or ""
                    body = self._body()
                    try:
                        with gw.lock:
                            gw.ame.feedback(token, str(body.get("downstream")))
                    except (LeaseError, ValueError):
                        raise HttpError(401, "invalid_lease") from None
                    return self._json(200, {"ok": True})
                if self.path == "/v1/chat/completions":
                    tok = self._bearer()
                    run_id = self.headers.get("X-HVP-Run", "")
                    if not tok or not run_id:
                        raise HttpError(401, "invalid_lease")
                    body = self._body()
                    started = {"v": False}

                    def head(status: int, headers: dict[str, str]) -> None:
                        self.send_response(status)
                        for k, v in headers.items():
                            self.send_header(k, v)
                        self.end_headers()
                        started["v"] = True

                    def chunk(b: bytes) -> None:
                        self.wfile.write(b)
                        self.wfile.flush()

                    status, raw, extra = gw.forward(tok, run_id, body, head, chunk)
                    if raw is not None:
                        self._send(status, raw, extra)
                    return None
                raise HttpError(404, "not_found")

            self._run(go)

    return H
