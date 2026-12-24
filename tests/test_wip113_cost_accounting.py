"""wip11.3 / CR-037. Found by the GLM-alone run: the log, `analyze.py` and the report columns "cost per run / per correct solve" showed $0.0000
for paid calls while the ledger said $0.0022. `_usage` priced calls only from the price table (which has no entry for the paid endpoint) and
ignored the cost the provider itself reported, as well as the cost of billed replies that could not be read."""
import pytest

from hvp.solve import _usage

TABLE = {"p1/m1": {"in": 0.0, "out": 0.0}}


def ok(provider, model, **kw):
    return {"provider": provider, "model": model, "outcome": "ok", "usage": {"in": 100, "out": 200}, **kw}


def test_the_reported_cost_of_a_paid_call_is_counted_although_the_table_has_no_price_for_it():
    u = _usage([ok("op", "glm", cost_usd=0.0004), ok("p1", "m1")], TABLE)
    assert u["cost_usd"] == pytest.approx(0.0004) and u["unpriced_calls"] == 0  # not "unpriced": the provider told us the price
    assert u["by_model"]["op/glm"]["cost_usd"] == pytest.approx(0.0004)


def test_a_billed_unreadable_reply_is_part_of_the_cost():
    calls = [ok("op", "glm", cost_usd=0.0004), {"provider": "op", "model": "glm", "outcome": "bad_response", "detail": "x", "cost_usd": 0.0006}]
    u = _usage(calls, None)
    assert u["cost_usd"] == pytest.approx(0.0010) and u["calls"] == 1  # one readable call, two bills


def test_the_reported_figure_wins_over_the_table_and_is_never_added_twice():
    table = {"op/glm": {"in": 1.0, "out": 1.0}}  # would give $0.0003 for 100 in + 200 out
    u = _usage([ok("op", "glm", cost_usd=0.0004)], table)
    assert u["cost_usd"] == pytest.approx(0.0004)


def test_calls_without_a_reported_cost_keep_the_table_estimate():
    u = _usage([ok("p1", "m1")], {"p1/m1": {"in": 1.0, "out": 2.0}})
    assert u["cost_usd"] == pytest.approx((100 * 1.0 + 200 * 2.0) / 1e6)
