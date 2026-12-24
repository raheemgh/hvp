"""Phase 2 groundwork: request options, endpoint prices, the paid-spend ceilings, and the paid model as the LAST rung only."""
import copy
import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import jsonschema
import pytest
from helpers import BUGGY, GOOD, Scripted, add_unit
from referencing import Registry, Resource
from test_solve_http import ENV, P, registry

from hvp.ame.client import (
    ChatClient,
    ProviderUnavailable,
    SpendCapReached,
    SpendConfigError,
    SpendTracker,
    call_cost_usd,
    spend_cap_usd,
    spend_tracker_from_env,
    worst_case_usd,
)
from hvp.ame.paid import add_paid_glm
from hvp.ame.router import AME
from hvp.cli import main as cli_main
from hvp.phase2.models import Pool
from hvp.phase2.pipeline import Features, build_unit
from hvp.runner.executor import Executor
from hvp.solve import priced_families

ROOT = Path(__file__).resolve().parents[1]
PRICE = {"in_per_mtok": 1.0, "out_per_mtok": 2.0}  # USD per million tokens; big on purpose so cents are visible


def reply(text="ok", cost=None, pin=100, pout=50):
    usage = {"prompt_tokens": pin, "completion_tokens": pout}
    if cost is not None:
        usage["cost"] = cost
    return 200, {}, json.dumps({"choices": [{"message": {"content": text}}], "usage": usage}).encode()


def reg_with_paid(**model_extra):
    """p1/famA free, p2/famB free, p3/famC PAID (price + options)."""
    r = copy.deepcopy(registry(1))
    r["providers"][2]["models"][0].update({"price": PRICE, **model_extra})
    return r


def client(reg, http, **kw):
    return ChatClient(AME(reg, P["ame"], time.time), ENV, http, **kw)


# ---- request options, prices, cost -------------------------------------------------------------------------------------------------------

def test_request_options_are_merged_but_core_fields_are_protected():
    seen = []

    def http(url, headers, body, timeout):
        seen.append(json.loads(body))
        return reply()

    r = reg_with_paid(request_options={"reasoning": {"effort": "high"}, "usage": {"include": True}, "model": "evil", "messages": [], "stream": True})
    client(r, http, spend=SpendTracker(1.0)).complete("hi", "famC", "r1")  # a paid call needs a ceiling (CR-028)
    b = seen[0]
    assert b["reasoning"] == {"effort": "high"} and b["usage"] == {"include": True}
    assert b["model"] == "m3" and b["messages"][0]["content"] == "hi" and "stream" not in b


def test_cost_prefers_the_reported_figure_then_the_price_then_zero():
    m = {"price": PRICE}
    assert call_cost_usd(m, {"in": 1_000_000, "out": 1_000_000}, 0.0123) == 0.0123
    assert call_cost_usd(m, {"in": 1_000_000, "out": 500_000}) == pytest.approx(2.0)
    assert call_cost_usd(m, {"in": 5, "out": 5}, "bad") == pytest.approx(15 / 1e6)
    assert call_cost_usd({}, {"in": 10**9, "out": 10**9}) == 0.0  # no price = free
    assert worst_case_usd({}, "x" * 3000, 4096) == 0.0
    assert worst_case_usd({"price": PRICE}, "x" * 3000, 1000) == pytest.approx((1000 * 1.0 + 1000 * 2.0) / 1e6)


def test_spend_is_tracked_and_priced_calls_are_audited():
    chat = client(reg_with_paid(), lambda url, h, b, t: reply(cost=0.004) if "/p3/" in url else reply(), spend=SpendTracker(1.0))  # a free endpoint reports no cost
    chat.complete("hi", "famC", "r1")
    assert chat.spend.spent_usd == pytest.approx(0.004) and chat.calls[-1]["cost_usd"] == pytest.approx(0.004)
    chat.complete("hi", "famA", "r1")  # a free endpoint adds nothing
    assert chat.spend.spent_usd == pytest.approx(0.004) and "cost_usd" not in chat.calls[-1]


# ---- the ceilings apply to PAID endpoints only ----------------------------------------------------------------------------------------------

def test_the_ceiling_stops_a_paid_call_before_it_is_sent():
    sent = []

    def http(url, headers, body, timeout):
        sent.append(1)
        return reply(cost=0.01)

    chat = client(reg_with_paid(), http, spend=SpendTracker(0.02))
    chat.max_tokens = 100  # the worst case per call is tiny, so the ceiling is reached by real spending
    chat.complete("hi", "famC", "r1")
    chat.complete("hi", "famC", "r1")
    assert chat.spend.spent_usd == pytest.approx(0.02)
    with pytest.raises(SpendCapReached):
        chat.complete("hi", "famC", "r1")
    assert len(sent) == 2  # the third request never left


def test_a_worst_case_above_the_remaining_budget_is_refused_even_if_the_real_cost_would_be_small():
    chat = client(reg_with_paid(), lambda *a: reply(cost=0.0), spend=SpendTracker(0.001))  # worst case: 4096 x $2/M = $0.008
    with pytest.raises(SpendCapReached):
        chat.complete("hi", "famC", "r1")


def test_free_endpoints_keep_working_after_every_paid_ceiling_is_exhausted(tmp_path):
    tr = SpendTracker(0.0001, total_cap_usd=0.0001, ledger_path=tmp_path / "l.json")
    tr.add(0.5)  # far over both ceilings
    chat = client(reg_with_paid(), lambda *a: reply("free ok"), spend=tr)
    assert chat.complete("hi", "famA", "r1") == "free ok" and chat.complete("hi", None, "r1") == "free ok"
    with pytest.raises(SpendCapReached):
        chat.complete("hi", "famC", "r1")


def test_the_ceiling_is_not_a_provider_failure_so_nothing_retries_or_fails_over_past_it():
    assert not issubclass(SpendCapReached, ProviderUnavailable)
    chat = client(reg_with_paid(), lambda *a: reply(), spend=SpendTracker(0.0000001))
    with pytest.raises(SpendCapReached):
        chat.complete("hi", "famC", "r1")


def test_a_priced_endpoint_is_never_an_any_family_fallback():
    calls = []

    def http(url, headers, body, timeout):
        calls.append(url)
        return 500, {}, b"down"  # every free endpoint fails

    chat = client(reg_with_paid(), http, attempts=6)
    with pytest.raises(ProviderUnavailable):
        chat.complete("hi", "famA", "r1")
    with pytest.raises(ProviderUnavailable):
        chat.complete("hi", None, "r1")
    assert calls and not any("/p3/" in u for u in calls)  # the paid endpoint (p3) was never contacted


def test_the_all_runs_ledger_survives_processes_and_enforces_the_total_ceiling(tmp_path):
    led = tmp_path / "paid.json"
    a = SpendTracker(None, total_cap_usd=0.05, ledger_path=led)
    a.add(0.03)
    b = SpendTracker(None, total_cap_usd=0.05, ledger_path=led)  # a "second run" reading the same file
    assert b.total_usd() == pytest.approx(0.03)
    b.reserve(0.02)  # 0.03 + 0.02 = 0.05: still allowed
    b.release(0.02)
    with pytest.raises(SpendCapReached) as e:
        b.reserve(0.021)
    assert "TOTAL" in str(e.value)
    b.add(0.01)
    assert a.total_usd() == pytest.approx(0.04) and json.loads(led.read_text())["total_usd"] == pytest.approx(0.04)


def test_env_helpers(tmp_path):
    assert spend_cap_usd({"HVP_MAX_SPEND_USD": "0.5"}) == 0.5
    assert spend_cap_usd({"HVP_MAX_SPEND_USD": "0"}) == 0.0 and spend_cap_usd({}) is None  # CR-028: 0 now means "spend nothing", unset means "no ceiling"
    with pytest.raises(SpendConfigError):
        spend_cap_usd({"HVP_MAX_SPEND_USD": "x"})  # and a typo is an error, never a silent "no ceiling"
    t = spend_tracker_from_env({"HVP_MAX_SPEND_USD": "0.2", "HVP_TOTAL_SPEND_USD": "0.8", "HVP_SPEND_LEDGER": str(tmp_path / "x.json")})
    assert (t.cap_usd, t.total_cap_usd, t.ledger_path) == (0.2, 0.8, tmp_path / "x.json")
    assert spend_tracker_from_env({}).ledger_path is None  # no total ceiling, no ledger file


def test_the_spend_command_reports_the_ledger(tmp_path, capsys, monkeypatch):
    led = tmp_path / "paid.json"
    SpendTracker(None, total_cap_usd=1.0, ledger_path=led).add(0.123)
    monkeypatch.setenv("HVP_TOTAL_SPEND_USD", "1.0")
    monkeypatch.setenv("HVP_SPEND_LEDGER", str(led))
    assert cli_main(["spend"]) == 0
    assert "$0.1230" in capsys.readouterr().out


# ---- the paid model enters through ONE door: the last automated repair rung ----------------------------------------------------------------

POOL = Pool(families=["fa", "fb", "fc"], strong_family="fa", paid_family="glm", rungs_available=("alt_free", "strong_free", "paid_mid"))


class Recording(Scripted):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.repair_calls: list[tuple[str, str]] = []
        self.generate_families: list[str] = []

    def generate(self, unit, family, strategy, attempt):
        self.generate_families.append(family)
        return super().generate(unit, family, strategy, attempt)

    def repair(self, unit, code, packet, rung, family, attempt):
        self.repair_calls.append((rung, family))
        return super().repair(unit, code, packet, rung, family, attempt)


def feat(**kw):
    return Features(**{"n_candidates": 3, **kw})


def test_the_paid_family_is_called_last_and_only_after_every_free_rung_failed():
    models = Recording({"fa": BUGGY, "fb": BUGGY, "fc": BUGGY}, repairs={"alt_free": BUGGY, "strong_free": BUGGY, "paid_mid": GOOD})
    rec = build_unit(add_unit(), models, POOL, Executor(), feat())
    assert [r for r, _ in models.repair_calls] == ["alt_free", "strong_free", "paid_mid"]
    assert models.repair_calls[-1] == ("paid_mid", "glm") and all(f != "glm" for _, f in models.repair_calls[:-1])
    assert "glm" not in models.generate_families  # the paid model never writes first-line candidates
    assert rec.state == "VERIFIED" and rec.code == GOOD  # and its answer was verified by the same gates as everyone's


def test_the_paid_family_is_never_called_when_a_free_rung_succeeds():
    models = Recording({"fa": BUGGY, "fb": BUGGY, "fc": BUGGY}, repairs={"alt_free": GOOD})
    build_unit(add_unit(), models, POOL, Executor(), feat())
    assert all(f != "glm" for _, f in models.repair_calls) and [r for r, _ in models.repair_calls] == ["alt_free"]


def test_a_wrong_answer_from_the_paid_model_is_not_delivered():
    models = Recording({"fa": BUGGY, "fb": BUGGY, "fc": BUGGY}, repairs={"alt_free": BUGGY, "strong_free": BUGGY, "paid_mid": BUGGY})
    rec = build_unit(add_unit(), models, POOL, Executor(), feat())
    assert models.repair_calls[-1][0] == "paid_mid" and rec.state != "VERIFIED"  # gates apply to the paid model exactly as to the free ones


def test_without_a_paid_family_the_ladder_is_the_free_one():
    models = Recording({"fa": BUGGY, "fb": BUGGY, "fc": BUGGY}, repairs={"alt_free": BUGGY, "strong_free": BUGGY, "paid_mid": GOOD})
    rec = build_unit(add_unit(), models, Pool(families=["fa", "fb", "fc"], strong_family="fa"), Executor(), feat())
    assert all(r != "paid_mid" for r, _ in models.repair_calls) and rec.state != "VERIFIED"


def test_priced_families_are_found_so_solve_can_keep_them_out_of_every_free_role():
    ame = AME(reg_with_paid(), P["ame"], time.time)
    assert priced_families(ame) == {"famC"}


# ---- registry helper: two priced endpoints on a DEDICATED key ----------------------------------------------------------------------------------

def _schema_validator():
    S = ROOT / "spec" / "schemas"
    store = Registry()
    for f in S.glob("*.json"):
        store = store.with_resource(f.name, Resource.from_contents(json.loads(f.read_text())))
    return jsonschema.Draft202012Validator(json.loads((S / "provider_registry.schema.json").read_text()), registry=store)


def test_add_paid_glm_produces_a_valid_registry_with_two_priced_endpoints():
    base = registry(1)
    out = add_paid_glm(base, fast_options={"reasoning": {"effort": "low"}}, think_options={"reasoning": {"effort": "high"}})
    added = {**out, "providers": [p for p in out["providers"] if p["id"].startswith("openrouter-")]}  # fixtures use http://, the schema wants https://
    _schema_validator().validate(added)
    fast = next(p for p in out["providers"] if p["id"] == "openrouter-fast")["models"][0]
    think = next(p for p in out["providers"] if p["id"] == "openrouter-think")["models"][0]
    assert fast["id"] == think["id"] == "z-ai/glm-5.3-flash:floor" and (fast["family"], think["family"]) == ("glm-fast", "glm-think")
    assert fast["request_options"]["reasoning"] == {"effort": "low"} and think["request_options"]["reasoning"] == {"effort": "high"}
    assert fast["price"]["out_per_mtok"] > 0 and fast["status"] == "probation"
    again = add_paid_glm(out, fast_options={}, think_options={})  # idempotent: replaces, never duplicates
    assert sorted(p["id"] for p in again["providers"]).count("openrouter-fast") == 1
    assert len(base["providers"]) == 3  # the input registry is untouched
    AME(out, P["ame"], time.time)  # the router accepts it


def test_add_paid_glm_can_add_only_the_think_endpoint():
    out = add_paid_glm(registry(1), think_options={"reasoning": {"effort": "high"}})
    assert [p["id"] for p in out["providers"]][-1] == "openrouter-think" and not any(p["id"] == "openrouter-fast" for p in out["providers"])


def test_the_paid_key_variable_must_not_be_shared_with_a_free_provider():
    base = registry(1)  # its providers use KEY_P1 .. KEY_P3
    with pytest.raises(ValueError, match="DEDICATED"):
        add_paid_glm(base, think_options={}, key_env="KEY_P1")


def test_the_gateway_refuses_a_registry_with_priced_endpoints(tmp_path, capsys):
    regf = tmp_path / "r.json"
    regf.write_text(json.dumps(reg_with_paid()))
    assert cli_main(["gateway", "--registry", str(regf), "--out", str(tmp_path / "gw"), "--port", "0"]) == 2
    assert "priced (paid) endpoints are not supported by the gateway" in capsys.readouterr().err


class FakeOpenRouter(BaseHTTPRequestHandler):
    seen: list[dict] = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOpenRouter.seen.append(body)
        eff = (body.get("reasoning") or {}).get("effort")
        out = json.dumps({"choices": [{"message": {"content": "def f(): pass"}}], "provider": "FakeCloud",
                          "usage": {"prompt_tokens": 40, "completion_tokens": 900 if eff == "high" else 30, "cost": 0.004,
                                    "completion_tokens_details": {"reasoning_tokens": 800 if eff == "high" else 0}}}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


def test_paid_check_respects_its_ceiling_and_never_prints_the_key():
    FakeOpenRouter.seen = []
    srv = HTTPServer(("127.0.0.1", 0), FakeOpenRouter)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env = {"PATH": "/usr/bin:/bin", "OPENROUTER_PAID_KEY": "sk-secret-key-123456"}
    cp = subprocess.run([sys.executable, str(ROOT / "tools" / "paid_check.py"), "--base-url", f"http://127.0.0.1:{srv.server_port}", "--cap", "0.010",
                         "--max-tokens", "100"], capture_output=True, text=True, env=env, timeout=60)
    srv.shutdown()
    assert cp.returncode == 0 and "sk-secret-key-123456" not in cp.stdout + cp.stderr
    assert len(FakeOpenRouter.seen) == 3 and "SKIPPED" in cp.stdout  # two $0.004 calls, then a third whose worst case would cross $0.010
    assert "reasoning_tokens=0" in cp.stdout and "provider=FakeCloud" in cp.stdout


# ---- end to end through solve(): the paid family stays out of every free role -------------------------------------------------------------

from test_solve_http import BUGGY as HTTP_BUGGY  # noqa: E402
from test_solve_http import default_behaviour, run, server  # noqa: E402,F401  (server is a pytest fixture)

FOUR = (("p1", "m1", "famA"), ("p2", "m2", "famB"), ("p3", "m3", "famC"), ("p4", "m4", "famP"))
ENV4 = {**ENV, "KEY_P4": "sk-test-key-four-dddddddddddddd"}


def four_providers(port):
    r = registry(port, FOUR)
    r["providers"][3]["models"][0]["price"] = PRICE
    return r


def test_solve_never_uses_a_priced_family_unless_it_is_the_declared_last_rung(server, tmp_path):  # noqa: F811
    code, rep = run(server, tmp_path, reg=four_providers(server.port), env=ENV4)
    assert code == 0 and rep["state"] == "VERIFIED"
    assert {r["path"].split("/")[1] for r in server.requests} <= {"p1", "p2", "p3"}  # no tiers given: p4 (paid) was never asked, not even as "any family"


def test_solve_reaches_the_paid_family_only_after_both_free_rungs_failed(server, tmp_path):  # noqa: F811
    for m in ("m1", "m2", "m3"):
        server.behaviours[m] = default_behaviour(HTTP_BUGGY)  # every free model keeps writing the buggy version, also when repairing
    tr = SpendTracker(0.5)
    import time as _t

    from hvp.ame.router import AME as _AME
    from hvp.solve import solve as _solve
    chat = ChatClient(_AME(four_providers(server.port), P["ame"], _t.time), ENV4, spend=tr)
    from test_solve_http import EX, TASK
    code, rep = _solve(TASK, None, P, tmp_path, chat_client=chat, executor=EX, require_net_isolation=False, tiers={"paid": "famP"})
    order = [r["path"].split("/")[1] for r in server.requests]
    assert rep["state"] == "VERIFIED" and "p4" in order
    first_paid = order.index("p4")
    assert all(p in {"p1", "p2", "p3"} for p in order[:first_paid]) and order[first_paid:] == ["p4"]  # paid = the very last model called, exactly once
    assert tr.spent_usd > 0  # and it was counted


def test_a_paid_family_that_has_no_price_is_refused(server, tmp_path):  # noqa: F811
    code, rep = run(server, tmp_path, reg=four_providers(server.port), env=ENV4, tiers={"paid": "famA"})  # famA is a free family
    assert code != 0 and "priced" in json.dumps(rep) and server.requests == []


# ---- probe reaches a priced endpoint (by family) and stays inside the ceilings --------------------------------------------------------------

def test_probe_can_reach_a_priced_endpoint_and_counts_its_spend(monkeypatch, tmp_path):
    from hvp.ame.probe import probe_registry
    monkeypatch.setenv("HVP_MAX_SPEND_USD", "1")
    seen = []

    def http(url, headers, body, timeout):
        seen.append(url)
        return reply("no code here", cost=0.001)

    reg = reg_with_paid()
    _, rows = probe_registry(reg, env={**ENV, "HVP_MAX_SPEND_USD": "1"}, http=http, only=["p3"], max_per_provider=1, pace=lambda s: None)
    assert seen and all("/p3/" in u for u in seen)  # reached, not "no endpoint available"
    assert rows[0].n == 3 and all("output contract" in f for f in rows[0].failures)


def test_probe_stops_at_the_ceiling_with_a_clean_message(tmp_path, capsys, monkeypatch):
    regf = tmp_path / "r.json"
    regf.write_text(json.dumps(reg_with_paid()))
    monkeypatch.setenv("KEY_P3", "sk-test-key-three-cccccccccccccc")
    monkeypatch.setenv("HVP_MAX_SPEND_USD", "0.0000001")
    rc = cli_main(["probe", "--registry", str(regf), "--out", str(tmp_path / "o.json"), "--only", "p3", "--max-per-provider", "1"])
    assert rc == 3 and "spend cap" in capsys.readouterr().err  # refused before anything was sent


# ---- the report shows how often the paid last rung was needed (the free models' weakness must stay visible) -----------------------------------

def _row(arm, task, **kw):
    base = {"arm": arm, "task": task, "repeat": 0, "state": "VERIFIED", "verdict": "SHIP", "flagged": False, "error": None, "delivered": True,
            "correct": True, "calls": 3, "tokens_in": 10, "tokens_out": 10, "cost_usd": 0.0, "unpriced_calls": 0, "seconds": 5.0,
            "paid_rung": False, "paid_calls": 0, "paid_usd": 0.0}
    return {**base, **kw}


def test_the_report_exposes_paid_rung_usage_only_when_there_was_any():
    from hvp.pilot import render_report
    cfg = {"arms": [{"name": "A1"}, {"name": "A3"}], "repeats": 1}
    free_only = [_row("A1", "t1"), _row("A3", "t1")]
    assert "الطبقة المدفوعة" not in render_report(free_only, cfg)  # an all-free report is unchanged
    rows = [_row("A1", "t1", paid_rung=True, paid_calls=1, paid_usd=0.0021), _row("A1", "t2"), _row("A3", "t1"), _row("A3", "t2")]
    rep = render_report(rows, cfg)
    assert "الطبقة المدفوعة" in rep and "| A1 | 1/2 | 1/1 | 1 | $0.0021 | 1/1 |" in rep and "| A3 | 0/2 | 0/0 | 0 | $0.0000 | 0/0 |" in rep  # CR-031: reached / served
