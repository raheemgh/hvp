import copy
import json

import pytest

from hvp.ame.router import AME, LeaseError, NoQualifyingProvider
from hvp.core.config import load_params
from hvp.core.ledger import Ledger

PARAMS = load_params()["ame"]


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def model(mid, fam, rpm=60, rpd=None, caps=("codegen_api", "repair"), status="active", ctx=32768, pass_rate=0.8):
    return {"id": mid, "family": fam, "context_tokens": ctx, "capabilities": list(caps), "limits": {"rpm": rpm, "rpd": rpd, "tpm": None, "tpd": None},
            "reset": "utc_midnight", "status": status, "canary": {"pass_rate": pass_rate, "last_run_at": None}}


def prov(pid, models, state="active", trains="no"):
    return {"id": pid, "base_url": "https://x.test/v1", "api_style": "openai_compatible", "account_group": pid, "key_ref": f"vault:{pid}",
            "models": models, "data_policy": {"trains_on_data": trains, "retention_days": None, "region": "unknown"},
            "multi_account_allowed": "unknown", "state": state, "egress_profile": "direct"}


def reg(*provs):
    return {"schema_version": "1.0", "providers": list(provs)}


def make(registry, clock=None, **kw):
    c = clock or Clock()
    seq = iter(range(10_000))
    return AME(registry, PARAMS, c, token_fn=lambda: f"tok{next(seq)}", **kw), c


def test_diversity_returns_distinct_families_and_reports_shortfall():
    a, _ = make(reg(prov("p1", [model("m1", "famA"), model("m2", "famA")]), prov("p2", [model("m3", "famB")])))
    s = a.request("r1", "codegen_api", count=3, require_distinct_families=True)
    assert sorted(x.family for x in s.leases) == ["famA", "famB"] and "2 distinct" in s.shortfall
    s = a.request("r1", "codegen_api", count=3, require_distinct_families=False)
    assert len(s.leases) == 3 and s.shortfall is None


def test_hard_filters_capability_context_exclusion_state_status():
    r = reg(prov("p1", [model("m1", "famA", caps=("classify",)), model("m2", "famB", ctx=1000), model("m3", "famC", status="disabled"),
                        model("m4", "famD", status="removed"), model("m5", "famE")]), prov("p2", [model("m6", "famF")], state="disabled"))
    a, _ = make(r)
    assert [x.model_id for x in a.request("r", "codegen_api", count=9, min_context_tokens=8000).leases] == ["m5"]
    assert [x.model_id for x in a.request("r", "codegen_api", count=9, exclude_families=("famE",)).leases] == ["m2"]
    assert a.request("r", "codegen_api", count=9, min_context_tokens=8000, exclude_families=("famE",)).leases == []


def test_restricted_data_only_to_providers_that_do_not_train_and_never_downgrades():
    r = reg(prov("p1", [model("m1", "famA")], trains="unknown"), prov("p2", [model("m2", "famB")], trains="yes"))
    a, _ = make(r)
    with pytest.raises(NoQualifyingProvider):
        a.request("r", "codegen_api", sensitivity="restricted")
    assert len(a.request("r", "codegen_api", sensitivity="internal", count=2).leases) == 2
    r2 = reg(prov("p1", [model("m1", "famA")], trains="no"), prov("p2", [model("m2", "famB")], trains="unknown"))
    a, _ = make(r2)
    assert [x.provider_id for x in a.request("r", "codegen_api", count=2, sensitivity="restricted").leases] == ["p1"]


def test_quota_token_bucket_refills_and_daily_limit_resets_at_utc_midnight():
    a, c = make(reg(prov("p1", [model("m1", "famA", rpm=6, rpd=8)])))
    leases = []
    c.t = 86400 * 11 + 10.0
    a.eps["p1/m1"].rpm_tokens, a.eps["p1/m1"].rpm_ts = 6, c.t
    for _ in range(6):
        s = a.request("r", "codegen_api", priority="P0")
        assert s.leases
        a.authorize(s.leases[0].token, "r")
        leases.append(s.leases[0])
    assert a.request("r", "codegen_api", priority="P0").leases == []  # bucket empty
    c.t += 30  # refill 3 tokens
    for _ in range(2):
        s = a.request("r", "codegen_api", priority="P0")
        a.authorize(s.leases[0].token, "r")
    assert a.request("r", "codegen_api", priority="P0").leases == []  # rpd=8 used
    c.t = 86400 * 12 + 5.0  # next UTC day
    assert a.request("r", "codegen_api", priority="P0").leases


def test_reserve_for_critical_priorities():
    a, c = make(reg(prov("p1", [model("m1", "famA", rpm=10)])))
    ep = a.eps["p1/m1"]
    ep.rpm_tokens = 2.5  # below reserve (0.2*10 + 1 = 3)
    assert a.request("r", "codegen_api", priority="P2").leases == [] and a.request("r", "codegen_api", priority="P3").leases == []
    assert a.request("r", "codegen_api", priority="P0").leases and a.request("r", "codegen_api", priority="P1").leases


def test_breaker_opens_half_opens_with_single_probe_and_closes():
    a, c = make(reg(prov("p1", [model("m1", "famA")])))
    for _ in range(PARAMS["breaker"]["failures"]):
        s = a.request("r", "codegen_api")
        a.report(s.leases[0].token, "error")
        c.t += 1
    ep = a.eps["p1/m1"]
    assert a.breaker_state(ep, c.t) == "open" and a.request("r", "codegen_api").leases == []
    c.t += PARAMS["breaker"]["open_s"] + 1
    assert a.breaker_state(ep, c.t) == "half_open"
    probe = a.request("r", "codegen_api")
    assert len(probe.leases) == 1 and a.request("r", "codegen_api").leases == []  # only ONE probe while half-open
    a.report(probe.leases[0].token, "ok")
    assert a.breaker_state(ep, c.t) == "closed" and a.request("r", "codegen_api").leases


def test_failed_probe_reopens_and_old_failures_expire_from_window():
    a, c = make(reg(prov("p1", [model("m1", "famA")])))
    ep = a.eps["p1/m1"]
    for _ in range(PARAMS["breaker"]["failures"] - 1):
        a.report(a.request("r", "codegen_api").leases[0].token, "timeout")
    c.t += PARAMS["breaker"]["window_s"] + 5  # window passed: those failures no longer count
    a.report(a.request("r", "codegen_api").leases[0].token, "timeout")
    assert a.breaker_state(ep, c.t) == "closed"
    ep.open_until = c.t - 1  # simulate: breaker was open and is now half-open
    probe = a.request("r", "codegen_api")
    a.report(probe.leases[0].token, "error")
    assert a.breaker_state(ep, c.t) == "open"


def test_rate_limit_pauses_endpoint_and_does_not_trip_breaker():
    a, c = make(reg(prov("p1", [model("m1", "famA")])))
    a.report(a.request("r", "codegen_api").leases[0].token, "rate_limited", retry_after_s=45)
    assert a.request("r", "codegen_api").leases == []
    c.t += 46
    assert a.request("r", "codegen_api").leases and a.breaker_state(a.eps["p1/m1"], c.t) == "closed"


def test_lease_validation_expiry_run_binding_and_no_key_leak():
    a, c = make(reg(prov("p1", [model("m1", "famA")])))
    lease = a.request("run-1", "codegen_api").leases[0]
    with pytest.raises(LeaseError):
        a.authorize(lease.token, "run-2")  # bound to one run
    with pytest.raises(LeaseError):
        a.authorize("nonsense", "run-1")
    a.authorize(lease.token, "run-1")
    c.t += PARAMS["lease_ttl_s"] + 1
    with pytest.raises(LeaseError):
        a.authorize(lease.token, "run-1")  # expired
    blob = json.dumps(lease.public())
    assert "key_ref" not in blob and "vault:" not in blob and "api_key" not in blob


def test_probation_only_for_noncritical_priorities_within_traffic_cap_then_promotion():
    r = reg(prov("p1", [model("good", "famA")]), prov("p2", [model("new", "famB")], state="probation"))
    a, c = make(r)
    assert [x.model_id for x in a.request("r", "codegen_api", count=2, priority="P0").leases] == ["good"]  # never repair/gate
    # cap 10%: need ~10 normal leases before the first probation lease is allowed
    got_probation = None
    for i in range(30):
        c.t += 5
        s = a.request("r", "codegen_api", count=2, require_distinct_families=True, priority="P2")
        if any(x.model_id == "new" for x in s.leases):
            got_probation = i
            break
    assert got_probation is not None and got_probation >= 5
    share = a.probation_leases / a.total_leases
    assert share <= PARAMS["probation"]["traffic_cap_fraction"] + 1 / a.total_leases
    tok = [x for x in s.leases if x.model_id == "new"][0].token
    for _ in range(PARAMS["probation"]["promote_after_successes"]):
        a.report(tok, "ok", downstream="accepted")
    assert a.provider_state(a.eps["p2/new"]) == "active"
    assert any(x.model_id == "new" for x in a.request("r", "codegen_api", count=2, priority="P0").leases)


def test_score_prefers_measured_pass_rate_and_updates_with_feedback():
    r = reg(prov("p1", [model("a", "famA", pass_rate=0.9)]), prov("p2", [model("b", "famB", pass_rate=0.5)]))
    a, c = make(r)
    assert a.request("r", "codegen_api").leases[0].model_id == "a"
    for _ in range(40):  # a keeps being rejected by gates -> its EWMA falls below b's prior
        a.report(a.request("r", "codegen_api", count=2).leases[0].token, "ok", downstream="rejected_by_gate")
        for ep in a.eps.values():
            ep.rpm_tokens = ep.rpm
    top = a.request("r", "codegen_api").leases[0].model_id
    assert a.eps["p1/a"].ewma < 0.2 and top == "b"


def test_unknown_limits_use_conservative_default_and_registry_is_not_mutated():
    m = model("m1", "famA")
    m["limits"] = {"rpm": None, "rpd": None, "tpm": None, "tpd": None}
    original = reg(prov("p1", [m]))
    snapshot = copy.deepcopy(original)
    a, _ = make(original)
    assert a.eps["p1/m1"].rpm == PARAMS["probation"]["default_rpm_unknown"] and original == snapshot


def test_canary_transitions_and_model_removal_and_ledger(tmp_path):
    lg = Ledger(tmp_path / "ame.jsonl")
    a, _ = make(reg(prov("p1", [model("m1", "famA", status="probation")])), ledger=lg)
    assert a.canary_result("p1", "m1", 0.95) == "probation"
    assert a.canary_result("p1", "m1", 0.5) == "disabled" and a.request("r", "codegen_api").leases == []
    assert a.canary_result("p1", "m1", None, removed=True) == "removed"
    lg.verify()
    assert [e["type"] for e in lg.events()] == ["canary"] * 3
