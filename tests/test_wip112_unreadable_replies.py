"""wip11.2 / CR-036. Found by the second paid smoke run (first with a working key):
(1) 2 of 4 GLM calls came back `malformed response` and nothing said why (a reasoning model that spends its whole max_tokens on thinking
    returns content null with finish_reason=length); the failed calls were billed (ledger $0.0013) but the pilot rows showed only the $0.0004
    of the two readable ones;
(2) the report credited GLM with a unit whenever one paid call completed, although the delivered code was a FREE candidate's (selection
    `fallback`): "success of what GLM served 1/1" was not GLM's success."""
import json

import pytest
from helpers import BUGGY, GOOD
from test_budget import client, reg_with_paid
from test_wip11_paid_gates import POOL, Sim, feat, unit

from hvp.ame.client import ProviderUnavailable, SpendTracker
from hvp.phase2.pipeline import build_unit
from hvp.pilot import _bad_replies, render_report
from hvp.runner.executor import Executor

EX = Executor()


def exhausted(cost=0.0004, content=None):
    body = {"choices": [{"message": {"content": content}, "finish_reason": "length"}],
            "usage": {"prompt_tokens": 900, "completion_tokens": 4096, "completion_tokens_details": {"reasoning_tokens": 4090}, "cost": cost}}
    return 200, {}, json.dumps(body).encode()


def test_an_unreadable_reply_records_why_and_what_it_cost():
    tr = SpendTracker(1.0)
    c = client(reg_with_paid(request_options={"reasoning": {"effort": "high"}}), lambda url, h, b, t: exhausted(), spend=tr)
    with pytest.raises(ProviderUnavailable):
        c.complete("hi", "famC", "r1")
    assert [x["outcome"] for x in c.calls] == ["bad_response", "bad_response"]  # CR-039: a reply emptied by the token limit gets ONE retry with a bigger budget
    rec = c.calls[0]
    assert "finish_reason=length" in rec["detail"] and "completion_tokens=4096" in rec["detail"] and "reasoning_tokens=4090" in rec["detail"]
    assert all(x["cost_usd"] == pytest.approx(0.0004) for x in c.calls) and tr.spent_usd == pytest.approx(0.0008)  # the ledger and the audit trail agree


def test_the_detail_never_contains_the_reply_content():
    c = client(reg_with_paid(), lambda url, h, b, t: exhausted(content=["secret-text-xyz"]), spend=SpendTracker(1.0))
    with pytest.raises(ProviderUnavailable):
        c.complete("hi", "famC", "r1")
    assert "secret-text-xyz" not in json.dumps(c.calls)


def test_bad_replies_are_summarised_per_run_row():
    calls = [{"outcome": "ok"}, {"outcome": "bad_response", "detail": "finish_reason=length completion_tokens=4096"},
             {"outcome": "bad_response", "detail": "finish_reason=length completion_tokens=4096"}, {"outcome": "http_503"}]
    assert _bad_replies(calls) == ["finish_reason=length completion_tokens=4096"]


def test_the_delivered_code_is_attributed_to_the_paid_model_only_when_it_wrote_it():
    rep = {"alt_free": BUGGY, "strong_free": BUGGY, "paid_mid": GOOD}
    rec = build_unit(unit(), Sim({"fa": BUGGY, "fb": BUGGY, "fc": BUGGY}, rep), POOL, EX, feat())
    assert rec.state == "VERIFIED" and rec.code_hash in rec.paid_hashes  # the paid repair wrote the delivered code
    free = build_unit(unit(), Sim({"fa": GOOD, "fb": BUGGY, "fc": BUGGY, "glm": "def add(a, b):\n    return b + a\n"}), POOL, EX, feat("danger"))
    assert free.state == "VERIFIED" and len(free.paid_hashes) == 1
    assert (free.code != GOOD) == (free.code_hash in free.paid_hashes)  # whichever candidate was delivered, the attribution follows its code
    plain = build_unit(unit(), Sim({"fa": GOOD, "fb": GOOD, "fc": BUGGY}), POOL, EX, feat())
    assert plain.paid_hashes == []


def row(**kw):
    base = {"arm": "A3p", "task": "t", "repeat": 0, "state": "VERIFIED", "correct": True, "delivered": True, "flagged": True, "error": None, "calls": 5,
            "cost_usd": 0.0, "tokens_in": 10, "tokens_out": 10, "unpriced_calls": 0, "seconds": 1.0, "paid_calls": 1, "paid_usd": 0.0003,
            "paid_rung": True, "paid_gates": ["repair"], "paid_blocked": None, "paid_delivered": False, "bad_replies": []}
    return {**base, **kw}


def test_the_report_credits_glm_only_for_code_it_delivered():
    rows = [row(task="a", paid_delivered=True), row(task="b", paid_delivered=False, bad_replies=["finish_reason=length completion_tokens=4096"])]
    md = render_report(rows, {"arms": [{"name": "A3p", "paid": "famP"}], "repeats": 1})
    sec5 = md[md.index("## 5"):]
    line = next(x for x in sec5.splitlines() if x.startswith("| A3p |"))
    assert line.split("|")[-2].strip() == "1/1"  # 1 unit delivered with GLM's code, 1 of them correct; not 2/2
    assert "finish_reason=length" in md  # and the unreadable replies say why
