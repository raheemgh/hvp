"""wip11.16 / CR-051. A reasoning model can spend its whole `max_tokens` on thinking and answer with nothing: the call is still billed (the owner measured 100000
reasoning tokens and $0.0522 on one such reply). Two things were missing. (1) Nothing said how often it happened: a pilot row did not tell an exhausted call from any
other unreadable reply. (2) CR-039's one retry with a DOUBLED budget was made without looking at the arm's own spend cap, so one bad unit could cost up to three
times its worst case before the arm noticed. Now each attempt records how it ended (finish reason, reasoning tokens, the budget it was sent with), a call that ended
with `length` after spending at least 90% of its budget on reasoning counts as `thinking_exhausted`, and the enlarged retry is NOT made when its worst case could
take the arm past its `max_spend_usd`. First attempts are unchanged. Everything is a SIMULATION (fake provider, no network, no key)."""
import json
import time

import pytest
from test_solve_http import EX, GOOD, P, fence, registry
from test_wip1113_paid_trio import ENV, tasks_dir, trio

from hvp.ame import client as client_mod
from hvp.ame.client import ChatClient, ProviderUnavailable, SpendTracker
from hvp.ame.router import AME
from hvp.pilot import render_report, run_pilot
from hvp.solve import _usage

FREE_ENV = {"KEY_P1": "sk-test-key-one-aaaaaaaaaaaaaaaa", "KEY_P2": "sk-test-key-two-bbbbbbbbbbbbbbbb", "KEY_P3": "sk-test-key-three-cccccccccccccc"}


def thinking_exhausted(note):
    return client_mod.thinking_exhausted(note)


def reply(body, content, finish, completion, reasoning, cost):
    usage = {"prompt_tokens": 100, "completion_tokens": completion, "cost": cost}
    if reasoning is not None:
        usage["completion_tokens_details"] = {"reasoning_tokens": reasoning}
    obj = {"choices": [{"message": {"content": content}, "finish_reason": finish}], "usage": usage}
    return 200, {}, json.dumps(obj).encode()


def cut(cost=0.003, reasoning="all", content=None):
    """A reply that ended at the token limit; by default the whole budget of THIS request went to reasoning."""
    def step(b):
        n = b["max_tokens"]
        return reply(b, content, "length", n, n if reasoning == "all" else reasoning, cost)
    return step


def fine(text="hello", cost=0.002, reasoning=800):
    return lambda b: reply(b, text, "stop", 900, reasoning, cost)


class Seq:
    """Fake provider that answers with the given steps in order and fails the test on a request nobody planned."""

    def __init__(self, *steps):
        self.steps, self.bodies = list(steps), []

    def __call__(self, url, headers, body, timeout):
        b = json.loads(body)
        self.bodies.append(b)
        assert self.steps, f"an unplanned request was sent (max_tokens={b.get('max_tokens')})"
        return self.steps.pop(0)(b)


def paid_chat(http, arm_cap=None):
    chat = ChatClient(AME(trio(), P["ame"], time.time), ENV, http, spend=SpendTracker(1.0))
    chat.arm_cap_usd = arm_cap
    return chat


# ---- what counts as exhausted ----------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("note, expected", [
    ({"finish": "length", "reasoning": 4096, "max_tokens": 4096}, True),
    ({"finish": "length", "reasoning": 3687, "max_tokens": 4096}, True),    # just above 90%
    ({"finish": "length", "reasoning": 3686, "max_tokens": 4096}, False),   # 3686 < 0.9 * 4096 = 3686.4
    ({"finish": "length", "reasoning": 2000, "max_tokens": 4096}, False),   # a long visible answer was cut, not the thinking
    ({"finish": "stop", "reasoning": 4096, "max_tokens": 4096}, False),
    ({"finish": "length", "max_tokens": 4096}, False),                      # reasoning not reported: it cannot be classified
    ({"finish": "length", "reasoning": 4096}, False),                       # the budget it was sent with is unknown
    ({"finish": "length", "reasoning": "4096", "max_tokens": 4096}, False),
    ({"finish": "length", "reasoning": True, "max_tokens": 1}, False),      # a bool is not a count
    ({}, False),
])
def test_exhausted_means_length_plus_at_least_ninety_percent_of_the_budget_spent_on_reasoning(note, expected):
    assert thinking_exhausted(note) is expected


# ---- each attempt records how it ended -----------------------------------------------------------------------------------------------------
def test_a_reply_emptied_by_thinking_is_recorded_with_its_facts_and_the_enlarged_retry_is_marked():
    net = Seq(cut(cost=0.003), fine(f"{fence(GOOD)}"))
    chat = paid_chat(net, arm_cap=1.0)
    assert chat.complete("write it", "haiku", "rid") == fence(GOOD)
    first, second = chat.calls[-2], chat.calls[-1]
    assert first["outcome"] == "bad_response" and first["finish"] == "length" and first["reasoning"] == first["max_tokens"] == 4096 and first["retry"] == "enlarged"
    assert first["cost_usd"] == 0.003 and thinking_exhausted(first)
    assert second["outcome"] == "ok" and second["finish"] == "stop" and second["max_tokens"] == 8192 and "retry" not in second and not thinking_exhausted(second)
    assert [b["max_tokens"] for b in net.bodies] == [4096, 8192]  # the doubled budget, once


def test_an_answer_cut_short_after_thinking_is_recorded_too_and_is_still_returned():
    net = Seq(cut(cost=0.004, reasoning=4000, content="def f(:"))  # some text came out, but the thinking took 4000 of 4096
    chat = paid_chat(net)
    assert chat.complete("write it", "haiku", "rid") == "def f(:"
    note = chat.calls[-1]
    assert note["outcome"] == "ok" and note["finish"] == "length" and note["reasoning"] == 4000 and note["max_tokens"] == 4096 and thinking_exhausted(note)


# ---- the arm cap and the enlarged retry ---------------------------------------------------------------------------------------------------------
def test_the_enlarged_retry_is_not_made_when_its_worst_case_could_take_the_arm_past_its_cap():
    net = Seq(cut(cost=0.003))
    chat = paid_chat(net, arm_cap=0.006)  # 0.003 spent + about 0.0042 for a call of 8192 tokens at the output price is above 0.006
    with pytest.raises(ProviderUnavailable) as e:
        chat.complete("write it", "haiku", "rid")
    assert "spend cap" in str(e.value) and "NOT made" in str(e.value) and "quota" not in str(e.value)
    assert len(net.bodies) == 1 and net.bodies[0]["max_tokens"] == 4096  # nothing bigger was ever sent
    note = chat.calls[-1]
    assert note["outcome"] == "bad_response" and note["retry"] == "blocked_arm_cap" and thinking_exhausted(note)
    assert chat.arm_spent_usd() == pytest.approx(0.003)


def test_the_enlarged_retry_is_made_when_the_cap_leaves_room_or_there_is_no_cap():
    for cap in (0.05, None):
        net = Seq(cut(cost=0.003), fine())
        chat = paid_chat(net, arm_cap=cap)
        assert chat.complete("write it", "haiku", "rid") == "hello"
        assert [b["max_tokens"] for b in net.bodies] == [4096, 8192]
        assert chat.arm_spent_usd() == pytest.approx(0.005)


def test_a_free_endpoint_is_never_blocked_by_an_arm_cap():
    net = Seq(lambda b: reply(b, None, "length", b["max_tokens"], b["max_tokens"], None), fine())
    chat = ChatClient(AME(registry(1), P["ame"], time.time), FREE_ENV, net, spend=SpendTracker(None))
    chat.arm_cap_usd = 0.000001
    assert chat.complete("write it", "famA", "rid") == "hello"
    assert chat.calls[-2]["retry"] == "enlarged" and [b["max_tokens"] for b in net.bodies] == [4096, 8192]


def test_the_arm_meter_counts_every_priced_call_including_the_unreadable_ones():
    net = Seq(cut(cost=0.003), fine(cost=0.002), fine(cost=0.0007))
    chat = paid_chat(net)
    assert chat.arm_spent_usd() == 0.0
    chat.complete("a", "haiku", "r1")
    chat.complete("b", "haiku", "r2")
    assert chat.arm_spent_usd() == pytest.approx(0.0057)
    assert chat.spend.spent_usd == pytest.approx(0.0057)  # the process-wide figure is unchanged by the meter


# ---- the counts in `usage` -----------------------------------------------------------------------------------------------------------------
def test_usage_counts_length_hits_exhaustion_retries_and_what_the_exhausted_calls_cost():
    base = {"provider": "p", "model": "m"}
    calls = [
        {**base, "outcome": "bad_response", "finish": "length", "reasoning": 4096, "max_tokens": 4096, "retry": "enlarged", "cost_usd": 0.003},
        {**base, "outcome": "ok", "usage": {"in": 10, "out": 900, "reasoning": 700}, "finish": "stop", "reasoning": 700, "max_tokens": 8192, "cost_usd": 0.002},
        {**base, "outcome": "bad_response", "finish": "length", "reasoning": 100, "max_tokens": 4096, "cost_usd": 0.001},  # a long answer cut: a length hit, not exhaustion
        {**base, "outcome": "bad_response", "finish": "length", "reasoning": 4096, "max_tokens": 4096, "retry": "blocked_arm_cap", "cost_usd": 0.003},
    ]
    u = _usage(calls, None)
    assert (u["length_hits"], u["thinking_exhausted"], u["doubled_retries"], u["retry_blocked"]) == (3, 2, 1, 1)
    assert u["exhausted_usd"] == pytest.approx(0.006)
    quiet = _usage([{**base, "outcome": "ok", "usage": {"in": 1, "out": 2}}], None)
    assert (quiet["length_hits"], quiet["thinking_exhausted"], quiet["exhausted_usd"], quiet["doubled_retries"], quiet["retry_blocked"]) == (0, 0, 0.0, 0, 0)


# ---- the pilot -----------------------------------------------------------------------------------------------------------------------------
def pilot(tmp_path, net, cap):
    tasks_dir(tmp_path, 1)
    (tmp_path / "reg.json").write_text(json.dumps(trio()))
    arm = {"name": "S_haiku", "mode": "single", "registry": "reg.json", "family": "haiku", "max_spend_usd": cap}
    cfg = {"tasks_dir": "tasks", "hidden_dir": "hidden", "repeats": 1, "arms": [arm]}
    rows = run_pilot(cfg, tmp_path / "out", base_dir=tmp_path, env={**ENV, "HVP_MAX_SPEND_USD": "1"}, http=net, executor=EX,
                     require_net_isolation=False, sleep=lambda s: None)
    return rows, (tmp_path / "out" / "report.md").read_text(encoding="utf-8")


def test_rows_and_report_show_an_exhausted_call_that_the_enlarged_retry_rescued(tmp_path):
    net = Seq(cut(cost=0.003), fine(fence(GOOD), cost=0.002))
    rows, md = pilot(tmp_path, net, cap=0.05)
    r = rows[0]
    assert r["state"] == "DELIVERED" and r["correct"] is True  # a single-model arm delivers what the model wrote; nothing verifies it before the hidden suite
    assert (r["length_hits"], r["thinking_exhausted"], r["doubled_retries"], r["retry_blocked"]) == (1, 1, 1, 0) and r["exhausted_usd"] == pytest.approx(0.003)
    sec = md[md.index("## 8"):]
    assert "| S_haiku | 1 | 1 | 1 | 0.0030 | 1 | 0 |" in sec  # length hits, exhausted, units with one, what they cost, enlarged retries, blocked by the cap


def test_rows_and_report_show_a_retry_the_arm_cap_refused(tmp_path):
    net = Seq(cut(cost=0.003))
    rows, md = pilot(tmp_path, net, cap=0.006)
    r = rows[0]
    assert r["state"] == "ERROR" and "spend cap" in r["error"] and "NOT made" in r["error"]
    assert (r["length_hits"], r["thinking_exhausted"], r["doubled_retries"], r["retry_blocked"]) == (1, 1, 0, 1)
    assert len(net.bodies) == 1  # one call, never the enlarged one
    assert "| S_haiku | 1 | 1 | 1 | 0.0030 | 0 | 1 |" in md[md.index("## 8"):]


def test_a_run_where_nothing_was_cut_has_no_exhaustion_section(tmp_path):
    rows, md = pilot(tmp_path, Seq(fine(fence(GOOD))), cap=0.05)
    assert rows[0]["correct"] is True and (rows[0]["length_hits"], rows[0]["thinking_exhausted"]) == (0, 0) and "## 8" not in md


def test_the_report_tolerates_rows_from_before_this_change():
    old = {"arm": "A", "task": "t", "repeat": 0, "state": "VERIFIED", "correct": True, "delivered": True, "flagged": False, "error": None, "calls": 3, "cost_usd": 0.0,
           "tokens_in": 1, "tokens_out": 1, "unpriced_calls": 0, "seconds": 1.0}
    assert "## 8" not in render_report([old], {"arms": [{"name": "A"}], "repeats": 1})
