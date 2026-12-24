"""AME-lite: endpoint selection, quotas, circuit breakers, probation and data-sensitivity rules (spec 05 section 2).
No HTTP here: this is the decision engine behind the gateway (M1); the forwarder only needs `authorize()`.
Time is injected (testability); randomness is injected (deterministic tokens in tests)."""
from __future__ import annotations

import secrets
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from hvp.core.ledger import Ledger

P_ORDER = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}


class NoQualifyingProvider(Exception):
    """Raised instead of downgrading sensitivity (spec 2.6): the run stops with an explanation."""


class LeaseError(Exception):
    pass


class QuotaExhausted(LeaseError):
    """The lease is valid but the endpoint has no quota right now (maps to HTTP 429)."""


@dataclass
class Lease:
    token: str
    provider_id: str
    model_id: str
    family: str
    run_id: str
    expires_at: float
    data_policy: dict[str, Any]
    limits: dict[str, Any]
    gateway_base_url: str = "http://127.0.0.1:8787/v1"

    def public(self) -> dict[str, Any]:  # what an entity may see: never a key, never key_ref
        return {"lease_token": self.token, "provider_id": self.provider_id, "model_id": self.model_id, "family": self.family,
                "gateway_base_url": self.gateway_base_url, "expires_at": self.expires_at, "data_policy": self.data_policy, "limits": self.limits}


@dataclass
class Selection:
    leases: list[Lease]
    shortfall: str | None = None  # why fewer than requested were returned


@dataclass
class _EP:
    provider: dict[str, Any]
    model: dict[str, Any]
    rpm_tokens: float
    rpm_ts: float
    day_key: int = 0
    day_count: int = 0
    paused_until: float = 0.0
    fails: deque[float] = field(default_factory=deque)
    open_until: float = 0.0
    probe_in_flight: bool = False
    ewma: float = 0.5
    last_used: float = -1.0
    probation_successes: int = 0
    state_override: str | None = None

    @property
    def key(self) -> str:
        return f"{self.provider['id']}/{self.model['id']}"

    @property
    def rpm(self) -> float:
        return float(self.model.get("limits", {}).get("rpm") or 0)

    @property
    def rpd(self) -> float | None:
        v = self.model.get("limits", {}).get("rpd")
        return float(v) if v else None


class AME:
    def __init__(self, registry: dict[str, Any], params: dict[str, Any], clock: Callable[[], float], token_fn: Callable[[], str] | None = None,
                 ledger: Ledger | None = None) -> None:
        self.p, self.clock, self.ledger = params, clock, ledger
        self._token = token_fn or (lambda: secrets.token_urlsafe(24))
        self.eps: dict[str, _EP] = {}
        self.leases: dict[str, Lease] = {}
        self.total_leases = self.probation_leases = 0
        default_rpm = float(params["probation"]["default_rpm_unknown"])
        for prov in registry["providers"]:
            for m in prov["models"]:
                rpm = float((m.get("limits") or {}).get("rpm") or default_rpm)  # unknown limits -> conservative default
                m = {**m, "limits": {**(m.get("limits") or {}), "rpm": rpm}}
                ep = _EP(prov, m, rpm, clock(), ewma=float((m.get("canary") or {}).get("pass_rate") or 0.5))
                self.eps[ep.key] = ep

    # ---- state helpers -----------------------------------------------------------------------------------------------
    def _log(self, etype: str, data: dict[str, Any]) -> None:
        if self.ledger:
            self.ledger.append("ame", etype, data)

    def _refill(self, ep: _EP, now: float) -> None:
        ep.rpm_tokens = min(ep.rpm, ep.rpm_tokens + (now - ep.rpm_ts) * ep.rpm / 60.0)
        ep.rpm_ts = now
        day = int(now // 86400)
        if day != ep.day_key:
            ep.day_key, ep.day_count = day, 0

    def provider_state(self, ep: _EP) -> str:
        return ep.state_override or ep.provider.get("state", "new")

    def model_status(self, ep: _EP) -> str:
        return ep.model.get("status", "active")

    def breaker_state(self, ep: _EP, now: float) -> str:
        if ep.open_until and now < ep.open_until:
            return "open"
        if ep.open_until and now >= ep.open_until:
            return "half_open"
        return "closed"

    def _headroom(self, ep: _EP) -> float:
        h = ep.rpm_tokens / ep.rpm if ep.rpm else 0.0
        if ep.rpd:
            h = min(h, (ep.rpd - ep.day_count) / ep.rpd)
        return max(0.0, h)

    def _has_quota(self, ep: _EP, priority: str) -> bool:
        if ep.rpm_tokens < 1.0 or (ep.rpd is not None and ep.day_count >= ep.rpd):
            return False
        if P_ORDER[priority] >= 2:  # P2/P3 cannot touch the reserve held for repair / release gate / escalations
            reserve = float(self.p["reserve_fraction_p0"])
            if ep.rpm_tokens < reserve * ep.rpm + 1.0:
                return False
            if ep.rpd is not None and (ep.rpd - ep.day_count) <= reserve * ep.rpd:
                return False
        return True

    # ---- selection ------------------------------------------------------------------------------------------------------------
    def request(self, run_id: str, capability: str, count: int = 1, require_distinct_families: bool = False, exclude_families: tuple[str, ...] = (),
                min_context_tokens: int = 0, sensitivity: str = "public", priority: str = "P2",
                only_family: str | None = None, exclude_endpoints: tuple[str, ...] = ()) -> Selection:
        now = self.clock()
        cands: list[_EP] = []
        any_provider_qualifies_sensitivity = False
        for ep in self.eps.values():
            self._refill(ep, now)
            pol = ep.provider.get("data_policy", {}).get("trains_on_data", "unknown")
            sens_ok = sensitivity != "restricted" or pol == "no"
            if capability in ep.model.get("capabilities", []) and sens_ok and self.provider_state(ep) in ("active", "probation") and \
                    self.model_status(ep) in ("active", "probation"):
                any_provider_qualifies_sensitivity = True
            if only_family is not None and ep.model["family"] != only_family:
                continue
            if ep.key in exclude_endpoints:
                continue
            if not self._eligible(ep, now, capability, exclude_families, min_context_tokens, sens_ok, priority):
                continue
            cands.append(ep)
        if sensitivity == "restricted" and not any_provider_qualifies_sensitivity:
            raise NoQualifyingProvider("no provider with trains_on_data == 'no' for restricted data; refusing to downgrade")

        def score(ep: _EP) -> tuple[float, float]:
            return (ep.ewma * self._headroom(ep), -ep.last_used)  # ties -> least recently used

        cands.sort(key=score, reverse=True)
        chosen: list[_EP] = []
        fams: set[str] = set()
        for ep in cands:
            if len(chosen) >= count:
                break
            if require_distinct_families and ep.model["family"] in fams:
                continue
            chosen.append(ep)
            fams.add(ep.model["family"])
        if not require_distinct_families:
            for ep in cands:
                if len(chosen) >= count:
                    break
                if ep not in chosen:
                    chosen.append(ep)
        leases = [self._issue(ep, run_id, now) for ep in chosen]
        short = None
        if len(leases) < count:
            short = f"only {len(leases)} distinct families available" if require_distinct_families and cands else "no eligible endpoint with quota"
        return Selection(leases, short)

    def _eligible(self, ep: _EP, now: float, capability: str, exclude: tuple[str, ...], min_ctx: int, sens_ok: bool, priority: str) -> bool:
        if capability not in ep.model.get("capabilities", []) or not sens_ok:
            return False
        if ep.model["family"] in exclude or int(ep.model.get("context_tokens", 0)) < min_ctx:
            return False
        pstate, mstatus = self.provider_state(ep), self.model_status(ep)
        if pstate not in ("active", "probation") or mstatus not in ("active", "probation"):
            return False
        if "probation" in (pstate, mstatus):  # section 2.7: only non-critical priorities, within the traffic cap
            if P_ORDER[priority] < 2:
                return False
            if (self.probation_leases + 1) / (self.total_leases + 1) > float(self.p["probation"]["traffic_cap_fraction"]):
                return False
        if ep.paused_until > now:
            return False
        b = self.breaker_state(ep, now)
        if b == "open" or (b == "half_open" and ep.probe_in_flight):
            return False
        return self._has_quota(ep, priority)

    def _issue(self, ep: _EP, run_id: str, now: float) -> Lease:
        if self.breaker_state(ep, now) == "half_open":
            ep.probe_in_flight = True
        lease = Lease(self._token(), ep.provider["id"], ep.model["id"], ep.model["family"], run_id, now + float(self.p["lease_ttl_s"]),
                      dict(ep.provider.get("data_policy", {})), dict(ep.model.get("limits", {})))
        self.leases[lease.token] = lease
        self.total_leases += 1
        if "probation" in (self.provider_state(ep), self.model_status(ep)):
            self.probation_leases += 1
        ep.last_used = now
        return lease

    # ---- gateway side ------------------------------------------------------------------------------------------------------------
    def authorize(self, token: str, run_id: str) -> _EP:
        """Validate token -> lease -> run -> quota and consume one request. Raises LeaseError (never leaks why in detail)."""
        now = self.clock()
        lease = self.leases.get(token)
        if lease is None or lease.run_id != run_id or now >= lease.expires_at:
            raise LeaseError("invalid, expired or foreign lease")
        ep = self.eps[f"{lease.provider_id}/{lease.model_id}"]
        self._refill(ep, now)
        if ep.paused_until > now or ep.rpm_tokens < 1.0 or (ep.rpd is not None and ep.day_count >= ep.rpd):
            raise QuotaExhausted("quota exhausted")
        ep.rpm_tokens -= 1.0
        ep.day_count += 1
        return ep

    # ---- feedback -------------------------------------------------------------------------------------------------------------------
    def report(self, token: str, outcome: str, retry_after_s: float | None = None, downstream: str | None = None) -> None:
        """outcome: ok | error | timeout | rate_limited; downstream: accepted | rejected_by_gate | rejected_by_vote."""
        now = self.clock()
        lease = self.leases.get(token)
        if lease is None:
            raise LeaseError("unknown lease")
        ep = self.eps[f"{lease.provider_id}/{lease.model_id}"]
        a = float(self.p["ewma_alpha"])
        if outcome == "rate_limited":
            ep.paused_until = now + float(retry_after_s if retry_after_s is not None else 30.0)
            ep.probe_in_flight = False
            return
        if outcome in ("error", "timeout"):
            self._failure(ep, now)
        elif outcome == "ok":
            if ep.open_until:  # successful half-open probe closes the breaker
                ep.open_until, ep.probe_in_flight = 0.0, False
                ep.fails.clear()
                self._log("breaker_closed", {"endpoint": ep.key})
        if downstream in ("accepted", "rejected_by_gate", "rejected_by_vote"):
            ep.ewma = (1 - a) * ep.ewma + a * (1.0 if downstream == "accepted" else 0.0)
            if downstream == "accepted" and "probation" in (self.provider_state(ep), self.model_status(ep)):
                ep.probation_successes += 1
                if ep.probation_successes >= int(self.p["probation"]["promote_after_successes"]):
                    ep.state_override = "active"
                    ep.model = {**ep.model, "status": "active"}
                    self._log("promoted", {"endpoint": ep.key})

    def _failure(self, ep: _EP, now: float) -> None:
        b = self.p["breaker"]
        if ep.open_until and now >= ep.open_until:  # failed half-open probe: re-open
            ep.open_until, ep.probe_in_flight = now + float(b["open_s"]), False
            self._log("breaker_reopened", {"endpoint": ep.key})
            return
        ep.fails.append(now)
        while ep.fails and now - ep.fails[0] > float(b["window_s"]):
            ep.fails.popleft()
        if len(ep.fails) >= int(b["failures"]):
            ep.open_until, ep.probe_in_flight = now + float(b["open_s"]), False
            ep.fails.clear()
            self._log("breaker_opened", {"endpoint": ep.key})

    def feedback(self, token: str, downstream: str) -> None:
        """Downstream acceptance only (EWMA + probation); never touches the breaker. downstream: accepted | rejected_by_gate | rejected_by_vote."""
        lease = self.leases.get(token)
        if lease is None:
            raise LeaseError("unknown lease")
        if downstream not in ("accepted", "rejected_by_gate", "rejected_by_vote"):
            raise ValueError("bad downstream value")
        ep = self.eps[f"{lease.provider_id}/{lease.model_id}"]
        a = float(self.p["ewma_alpha"])
        ep.ewma = (1 - a) * ep.ewma + a * (1.0 if downstream == "accepted" else 0.0)
        if downstream == "accepted" and "probation" in (self.provider_state(ep), self.model_status(ep)):
            ep.probation_successes += 1
            if ep.probation_successes >= int(self.p["probation"]["promote_after_successes"]):
                ep.state_override = "active"
                ep.model = {**ep.model, "status": "active"}
                self._log("promoted", {"endpoint": ep.key})

    def status(self) -> dict[str, Any]:
        """Sanitised health dump: never contains key_ref, keys, lease tokens."""
        now = self.clock()
        out = []
        for ep in self.eps.values():
            self._refill(ep, now)
            out.append({"endpoint": ep.key, "provider": ep.provider["id"], "model": ep.model["id"], "family": ep.model["family"],
                        "provider_state": self.provider_state(ep), "model_status": self.model_status(ep), "ewma": round(ep.ewma, 3),
                        "rpm_tokens": round(ep.rpm_tokens, 2), "rpm": ep.rpm, "day_count": ep.day_count, "rpd": ep.rpd,
                        "paused_s": max(0.0, round(ep.paused_until - now, 1)), "breaker": self.breaker_state(ep, now),
                        "capabilities": list(ep.model.get("capabilities", [])), "trains_on_data": ep.provider.get("data_policy", {}).get("trains_on_data")})
        return {"endpoints": sorted(out, key=lambda x: x["endpoint"]), "leases_issued": self.total_leases, "probation_leases": self.probation_leases}

    def canary_result(self, provider_id: str, model_id: str, pass_rate: float | None, removed: bool = False) -> str:
        """Canary outcome -> state transition (section 2.3/2.7). Returns the new model status."""
        ep = self.eps[f"{provider_id}/{model_id}"]
        if removed:
            status = "removed"
        elif pass_rate is None or pass_rate < float(self.p["probation"]["min_canary_pass_rate"]):
            status = "disabled"
        else:
            status = "probation" if self.model_status(ep) in ("new", "probation", "disabled") else self.model_status(ep)
        ep.model = {**ep.model, "status": status, "canary": {"pass_rate": pass_rate, "last_run_at": self.clock()}}
        if pass_rate is not None:
            ep.ewma = pass_rate
        self._log("canary", {"endpoint": ep.key, "status": status, "pass_rate": pass_rate})
        return status
