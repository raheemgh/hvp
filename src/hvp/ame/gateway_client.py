"""GatewayChat: how workers/the orchestrator talk to the gateway. The caller holds NO provider keys - only the admin token
(to ask for leases) and the short-lived lease tokens the gateway hands back."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from typing import Any

from hvp.core.redact import redact_text

from .client import ProviderUnavailable
from .router import NoQualifyingProvider


class GatewayChat:
    def __init__(self, base_url: str, admin_token: str, timeout_s: float = 150.0, attempts: int = 5) -> None:
        self.base, self.admin, self.timeout_s, self.attempts = base_url.rstrip("/"), admin_token, timeout_s, attempts
        self.calls: list[dict[str, Any]] = []  # redacted audit trail
        self._tl = threading.local()  # per-thread: lease token of the last successful completion (see last_lease)

    def _req(self, method: str, path: str, token: str, body: dict[str, Any] | None = None, run_id: str | None = None) -> tuple[int, dict[str, str], Any]:
        headers = {"Authorization": f"Bearer {token}"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if run_id:
            headers["X-HVP-Run"] = run_id
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as r:  # noqa: S310 - the gateway URL is supplied by the owner
                raw, status, hdrs = r.read(4_000_000), r.status, dict(r.headers.items())
        except urllib.error.HTTPError as e:
            raw, status, hdrs = e.read(65536), e.code, dict(e.headers.items())
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ProviderUnavailable(f"gateway unreachable: {type(e).__name__}") from None
        try:
            return status, hdrs, json.loads(raw) if raw else None
        except json.JSONDecodeError:
            return status, hdrs, None

    def endpoints(self) -> list[dict[str, Any]]:
        """Sanitised endpoint rows (endpoint, provider, model, family, states, ewma) - what `hvp models` prints."""
        status, _, obj = self._req("GET", "/admin/status", self.admin)
        if status != 200 or not obj:
            raise ProviderUnavailable(f"gateway status failed (HTTP {status})")
        rows: list[dict[str, Any]] = obj["endpoints"]
        return rows

    def families(self) -> list[str]:
        status, _, obj = self._req("GET", "/admin/status", self.admin)
        if status != 200 or not obj:
            raise ProviderUnavailable(f"gateway status failed (HTTP {status})")
        best: dict[str, float] = {}
        for e in obj["endpoints"]:
            if e["provider_state"] in ("active", "probation") and e["model_status"] in ("active", "probation"):
                best[e["family"]] = max(best.get(e["family"], 0.0), e["ewma"])
        return [f for f, _ in sorted(best.items(), key=lambda kv: -kv[1])]

    def feedback(self, lease_token: str, downstream: str) -> None:
        self._req("POST", "/v1/feedback", lease_token, {"downstream": downstream})

    def last_lease(self) -> str | None:
        """Lease token of the most recent successful completion ON THIS THREAD (what feedback() needs)."""
        token: str | None = getattr(self._tl, "token", None)
        return token

    def complete(self, prompt: str, family: str | None, run_id: str, capability: str = "codegen_api", priority: str = "P2",
                 sensitivity: str = "public") -> str:
        last = "no endpoint available"
        failed: list[str] = []
        pref = family
        attempts = self.attempts
        known = set(self.families()) if family else set()
        if family not in known:
            pref = None  # labels such as "arbiter" mean "any family"
        while attempts > 0:
            status, _, obj = self._req("POST", "/admin/lease", self.admin, {
                "run_id": run_id, "capability": capability, "count": 1, "sensitivity": sensitivity, "priority": priority,
                "only_family": pref, "exclude_endpoints": failed})
            if status == 409:
                raise NoQualifyingProvider("no provider qualifies for this data sensitivity")
            if status != 200 or not obj:
                raise ProviderUnavailable(f"gateway lease failed (HTTP {status})")
            if not obj["leases"]:
                if not failed:
                    last = obj.get("shortfall") or last
                if pref is not None:
                    pref = None
                    continue
                break
            attempts -= 1
            lease = obj["leases"][0]
            ep = f"{lease['provider_id']}/{lease['model_id']}"
            failed.append(ep)
            status, hdrs, resp = self._req("POST", "/v1/chat/completions", lease["lease_token"],
                                           {"messages": [{"role": "user", "content": prompt}], "temperature": 0.2, "max_tokens": 4096}, run_id)
            rec = {"endpoint": ep, "family": lease["family"], "http": status, "run_id": run_id}
            if status == 200 and resp:
                try:
                    text = resp["choices"][0]["message"]["content"]
                    if isinstance(text, str):
                        u = resp.get("usage") or {}
                        usage = {"in": int(u.get("prompt_tokens", 0) or 0), "out": int(u.get("completion_tokens", 0) or 0)}
                        if not usage["in"] and not usage["out"]:
                            usage = {"in": len(prompt) // 4, "out": len(text) // 4, "estimated": True}
                        self.calls.append({**rec, "outcome": "ok", "chars": len(text), "usage": usage})
                        self._tl.token = lease["lease_token"]
                        return text
                except (KeyError, IndexError, TypeError):
                    pass
                self.calls.append({**rec, "outcome": "bad_response"})
                last = f"{ep}: malformed response"
                continue
            code = (resp or {}).get("error", {}).get("code", "error") if isinstance(resp, dict) else "error"
            self.calls.append({**rec, "outcome": code})
            last = f"{ep}: {code}"
        raise ProviderUnavailable(redact_text(last))
