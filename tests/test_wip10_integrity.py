"""wip10 - integrity of the paid rung and fail-closed spend ceilings.

Each test here failed on wip9 (see CR-027..CR-031 in spec/CHANGELOG.md):
  CR-027  a paid family is never answered by another family (wip9 silently returned a free model's reply for the paid rung)
  CR-028  ceilings fail closed: a bad / negative / non-finite value is an error, 0 means "spend nothing", no ceiling = no paid call
  CR-029  an unreadable spend ledger blocks paid calls instead of resetting the total to zero
  CR-030  paid endpoints pin their route: provider.max_price, data_collection=deny, require_parameters
  CR-031  the paid tier must be ready (state active) and the report separates "rung reached" from "served by the paid model"
"""
import json

import pytest
from test_budget import ENV4, client, four_providers, reg_with_paid, reply
from test_solve_http import registry, run, server  # noqa: F401  (server is a pytest fixture)

from hvp.ame.client import (
    ProviderUnavailable,
    SpendCapReached,
    SpendConfigError,
    SpendTracker,
    spend_cap_usd,
    spend_tracker_from_env,
)
from hvp.ame.paid import add_paid_glm
from hvp.cli import main as cli_main

# ---- CR-027: a priced family is never answered by another family ---------------------------------------------------------------------------

def test_a_failed_paid_call_is_not_answered_by_a_free_family():
    contacted = []

    def http(url, headers, body, timeout):
        contacted.append(url)
        if "/p3/" in url:
            raise TimeoutError("paid endpoint timed out")
        return reply("FREE MODEL ANSWER")

    chat = client(reg_with_paid(), http, spend=SpendTracker(0.5))
    with pytest.raises(ProviderUnavailable):
        chat.complete("hi", "famC", "r1")  # famC is the priced family
    assert contacted and all("/p3/" in u for u in contacted)  # no free endpoint was asked in its place


def test_a_paid_endpoint_that_cannot_be_leased_is_an_error_not_a_free_substitute():
    r = reg_with_paid()
    r["providers"][2]["state"] = "probation"  # what hvp.ame.paid writes by default
    r["providers"][2]["models"][0]["status"] = "probation"
    contacted = []

    def http(url, headers, body, timeout):
        contacted.append(url)
        return reply("FREE MODEL ANSWER")

    chat = client(r, http, spend=SpendTracker(0.5))
    with pytest.raises(ProviderUnavailable):
        chat.complete("hi", "famC", "r1", priority="P1")  # repairs run at P1: probation endpoints are not eligible for them
    assert contacted == []


def test_a_free_family_still_falls_back_to_any_other_free_family():
    def http(url, headers, body, timeout):
        return reply("ok") if "/p2/" in url else (500, {}, b"down")

    chat = client(reg_with_paid(), http, spend=SpendTracker(0.5), attempts=6)
    assert chat.complete("hi", "famA", "r1") == "ok"  # famA (p1) is down: availability beats diversity, as before


# ---- CR-028: ceilings fail closed ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("bad", ["0,8", "\u0660\u066b\u0668", "0.8$", "-1", "abc", "nan", "inf", "1e999"])
def test_a_malformed_ceiling_is_an_error_never_silently_no_ceiling(bad):
    with pytest.raises(SpendConfigError):
        spend_cap_usd({"HVP_MAX_SPEND_USD": bad})
    with pytest.raises(SpendConfigError):
        spend_tracker_from_env({"HVP_TOTAL_SPEND_USD": bad})


def test_unset_or_empty_means_no_ceiling_and_zero_means_nothing_may_be_spent(tmp_path):
    assert spend_cap_usd({}) is None and spend_cap_usd({"HVP_MAX_SPEND_USD": ""}) is None
    assert spend_cap_usd({"HVP_MAX_SPEND_USD": " 0.5 "}) == 0.5
    assert spend_cap_usd({"HVP_MAX_SPEND_USD": "0"}) == 0.0
    t = spend_tracker_from_env({"HVP_TOTAL_SPEND_USD": "0", "HVP_SPEND_LEDGER": str(tmp_path / "l.json")})
    assert t.total_cap_usd == 0.0 and t.ledger_path is not None
    with pytest.raises(SpendCapReached):
        t.reserve(0.0001)
    with pytest.raises(SpendCapReached):
        SpendTracker(0.0).reserve(0.0001)
    SpendTracker(0.0).reserve(0.0)  # a free call is never limited


def test_a_paid_call_with_no_ceiling_configured_is_refused_before_it_is_sent():
    sent = []

    def http(url, headers, body, timeout):
        sent.append(url)
        return reply("ok")

    chat = client(reg_with_paid(), http, spend=SpendTracker())  # neither HVP_MAX_SPEND_USD nor HVP_TOTAL_SPEND_USD
    with pytest.raises(SpendCapReached, match="no spend ceiling"):
        chat.complete("hi", "famC", "r1")
    assert sent == []
    assert chat.complete("hi", "famA", "r1") == "ok"  # free endpoints do not need a ceiling


def test_solve_refuses_a_declared_paid_tier_when_no_ceiling_is_configured(server, tmp_path):  # noqa: F811
    code, rep = run(server, tmp_path, reg=four_providers(server.port), env=ENV4, tiers={"paid": "famP"})
    assert code != 0 and "ceiling" in json.dumps(rep) and server.requests == []


# ---- CR-029: the ledger fails closed -------------------------------------------------------------------------------------------------------

def test_an_unreadable_ledger_blocks_paid_calls(tmp_path):
    led = tmp_path / "paid.json"
    SpendTracker(None, total_cap_usd=0.8, ledger_path=led).add(0.7)
    led.write_text('{"total_usd": 0.7')  # truncated or hand-edited
    with pytest.raises(SpendCapReached, match="ledger"):
        SpendTracker(None, total_cap_usd=0.8, ledger_path=led).reserve(0.5)


def test_a_missing_ledger_is_a_first_run_not_an_error(tmp_path):
    t = SpendTracker(None, total_cap_usd=0.8, ledger_path=tmp_path / "new" / "paid.json")
    assert t.total_usd() == 0.0
    t.reserve(0.5)


def test_recording_a_cost_into_an_unreadable_ledger_burns_the_total_ceiling(tmp_path):
    led = tmp_path / "paid.json"
    led.write_text("not json")
    t = SpendTracker(None, total_cap_usd=0.8, ledger_path=led)
    t.add(0.01)  # a real paid call finished: its cost must not be lost, and nothing may be spent until the owner looks
    assert json.loads(led.read_text())["total_usd"] >= 0.8
    with pytest.raises(SpendCapReached):
        t.reserve(0.001)


def test_the_spend_command_reports_an_unreadable_ledger_instead_of_crashing(tmp_path, capsys, monkeypatch):
    led = tmp_path / "paid.json"
    led.write_text("{")
    monkeypatch.setenv("HVP_TOTAL_SPEND_USD", "1.0")
    monkeypatch.setenv("HVP_SPEND_LEDGER", str(led))
    assert cli_main(["spend"]) == 3
    assert "unreadable" in capsys.readouterr().err


def test_a_malformed_ceiling_in_the_environment_stops_the_cli_with_a_clear_message(capsys, monkeypatch):
    monkeypatch.setenv("HVP_TOTAL_SPEND_USD", "0,8")
    assert cli_main(["spend"]) == 2
    assert "HVP_TOTAL_SPEND_USD" in capsys.readouterr().err


# ---- CR-030: paid endpoints pin their route ------------------------------------------------------------------------------------------------

def test_paid_endpoints_pin_price_privacy_and_parameters():
    out = add_paid_glm(registry(1), think_options={"reasoning": {"effort": "high"}}, price_in=0.15, price_out=0.60)
    opts = next(p for p in out["providers"] if p["id"] == "openrouter-think")["models"][0]["request_options"]
    assert opts["provider"] == {"max_price": {"prompt": 0.15, "completion": 0.60}, "data_collection": "deny", "require_parameters": True}
    assert opts["usage"] == {"include": True} and opts["reasoning"] == {"effort": "high"}


def test_the_owner_can_override_one_provider_option_without_losing_the_others():
    out = add_paid_glm(registry(1), think_options={"provider": {"data_collection": "allow"}})
    opts = next(p for p in out["providers"] if p["id"] == "openrouter-think")["models"][0]["request_options"]
    assert opts["provider"]["data_collection"] == "allow" and opts["provider"]["max_price"] == {"prompt": 0.15, "completion": 0.60}


# ---- CR-031: the paid tier must be ready; the report separates "reached" from "served" -----------------------------------------------------

def test_solve_refuses_a_paid_tier_that_is_still_on_probation(server, tmp_path):  # noqa: F811
    reg = four_providers(server.port)
    reg["providers"][3]["state"] = "probation"
    reg["providers"][3]["models"][0]["status"] = "probation"
    code, rep = run(server, tmp_path, reg=reg, env={**ENV4, "HVP_MAX_SPEND_USD": "0.5", "HVP_TOTAL_SPEND_USD": "0.8", "HVP_SPEND_LEDGER": str(tmp_path / "l.json")},
                    tiers={"paid": "famP"})
    assert code != 0 and "probation" in json.dumps(rep) and "probe" in json.dumps(rep) and server.requests == []


def _row(arm, task, **kw):
    base = {"arm": arm, "task": task, "repeat": 0, "state": "VERIFIED", "verdict": "SHIP", "flagged": False, "error": None, "delivered": True,
            "correct": True, "calls": 3, "tokens_in": 10, "tokens_out": 10, "cost_usd": 0.0, "unpriced_calls": 0, "seconds": 5.0,
            "paid_rung": False, "paid_calls": 0, "paid_usd": 0.0}
    return {**base, **kw}


def test_the_report_credits_the_paid_model_only_for_units_it_actually_served():
    from hvp.pilot import render_report
    cfg = {"arms": [{"name": "A1"}], "repeats": 1}
    rows = [_row("A1", "t1", paid_rung=True, paid_calls=1, paid_usd=0.002),                 # reached the rung and GLM answered
            _row("A1", "t2", paid_rung=True, paid_calls=0, correct=False),                   # reached the rung, GLM never answered (unavailable)
            _row("A1", "t3")]
    rep = render_report(rows, cfg)
    assert "| A1 | 2/3 | 1/2 | 1 | $0.0020 | 1/1 |" in rep  # reached 2/3, served 1 of those 2, 1 paid call, $0.0020, correct 1/1 of the served
