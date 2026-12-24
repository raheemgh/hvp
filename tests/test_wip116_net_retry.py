"""wip11.6 / CR-041. The A4_glm_open run (wip11.4): every lost GLM candidate was a `network_error` (5 of 12 attempts); the failed attempts lasted from
about 7 to about 33 minutes each while the successful ones took one or two minutes. A priced family has ONE endpoint, so after one network error the
call gave up on it for good and the unit went on with fewer candidates (cron_next was built from ONE candidate after 71 minutes).
(1) a PRICED endpoint gets one more attempt after a network error (OpenRouter routes each request afresh, so the retry often lands on a faster
    provider); the total deadline of CR-040 bounds both attempts; a free endpoint still rotates to the next one as before;
(2) pilot rows list the kinds of network error (`net_errors`), so a timeout can be told from a dropped connection without reading the trail."""
import json

import pytest
from test_budget import client, reg_with_paid

from hvp.ame.client import ProviderUnavailable, SpendTracker
from hvp.pilot import _net_errors

OK = json.dumps({"choices": [{"message": {"content": "```python\nx = 1\n```"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 5, "completion_tokens": 5}}).encode()


def flaky(fail_first):
    state = {"n": 0}

    def http(url, headers, body, timeout):
        state["n"] += 1
        if state["n"] <= fail_first:
            raise TimeoutError("the call exceeded its total deadline")
        return 200, {}, OK
    http.state = state  # type: ignore[attr-defined]
    return http


def test_a_priced_endpoint_gets_one_more_attempt_after_a_network_error():
    h = flaky(1)
    c = client(reg_with_paid(), h, spend=SpendTracker(1.0))
    assert "x = 1" in c.complete("hi", "famC", "r1")
    assert [x["outcome"] for x in c.calls] == ["network_error", "ok"] and h.state["n"] == 2


def test_two_network_errors_in_a_row_still_end_in_an_outage_after_exactly_two_attempts():
    h = flaky(10)
    c = client(reg_with_paid(), h, spend=SpendTracker(1.0))
    with pytest.raises(ProviderUnavailable):
        c.complete("hi", "famC", "r1")
    assert h.state["n"] == 2 and [x["outcome"] for x in c.calls] == ["network_error", "network_error"]


def test_free_endpoints_are_not_retried_in_place():
    h = flaky(10)
    c = client(reg_with_paid(), h, spend=SpendTracker(1.0))
    with pytest.raises(ProviderUnavailable):
        c.complete("hi", "famA", "r1")
    endpoints = [(x["provider"], x["model"]) for x in c.calls]
    assert len(endpoints) == len(set(endpoints))  # each free endpoint was tried once, then the call rotated on


def test_net_errors_are_summarised_per_run_row():
    calls = [{"outcome": "ok"}, {"outcome": "network_error", "detail": "TimeoutError"}, {"outcome": "network_error", "detail": "TimeoutError"},
             {"outcome": "network_error", "detail": "IncompleteRead"}, {"outcome": "http_503"}]
    assert _net_errors(calls) == ["IncompleteRead", "TimeoutError"]
