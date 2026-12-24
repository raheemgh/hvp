"""wip11.4 / CR-039. Two findings of the half-paid runs on BOLTANE-HARD:
(1) A3p was worse than the paid model ALONE (2/6 against 4/6): the strong model only entered as a repairer of a weak model's code, judged by tests the
    weak models wrote, and the weak code was delivered when the repair failed. The owner wants to open the field completely: a PRICED family may be
    declared a worker / thinker (`paid_workers`), still under the spend ceilings and never answered by a free model.
(2) A reasoning model that spends its whole max_tokens thinking answers with empty content (finish_reason=length) and is billed for it. The client
    now retries ONCE with a bigger budget for that endpoint (never above a cap), instead of throwing the bill away."""
import json
import time

import pytest
from helpers import BUGGY, GOOD, Scripted, add_unit
from test_budget import client, four_providers, reg_with_paid
from test_solve_http import ENV, EX, TASK, P, registry, server  # noqa: F401  (server is a pytest fixture)

from hvp.ame.client import ChatClient, ProviderUnavailable, SpendTracker
from hvp.ame.router import AME
from hvp.phase2.models import Pool
from hvp.phase2.pipeline import Features, build_unit
from hvp.runner.executor import Executor
from hvp.solve import solve

ENV4 = {**ENV, "KEY_P4": "sk-test-key-four-dddddddddddddd"}


def _chat(port, **kw):
    return ChatClient(AME(four_providers(port), P["ame"], time.time), ENV4, spend=kw.pop("spend", SpendTracker(0.5)), **kw)


# ---- paid workers through solve ----------------------------------------------------------------------------------------------------------------
def test_a_priced_family_can_be_declared_a_worker_and_is_the_only_one_asked(server, tmp_path):  # noqa: F811
    tr = SpendTracker(0.5)
    code, rep = solve(TASK, None, P, tmp_path, chat_client=_chat(server.port, spend=tr), executor=EX, require_net_isolation=False,
                      tiers={"workers": ["famP"], "thinker": "famP"}, profile="vote", paid_workers=("famP",))
    assert rep["state"] == "VERIFIED", rep.get("error")
    assert {r["path"].split("/")[1] for r in server.requests} == {"p4"}  # every call went to the paid endpoint, none to a free one
    assert rep["paid_delivered"] is True and tr.spent_usd > 0
    assert "paid_workers=['famP']" in " ".join(rep["notes"])


def test_paid_workers_must_be_priced_families(server, tmp_path):  # noqa: F811
    code, rep = solve(TASK, None, P, tmp_path, chat_client=_chat(server.port), executor=EX, require_net_isolation=False,
                      tiers={"workers": ["famA"]}, profile="vote", paid_workers=("famA",))
    assert code == 40 and "not a priced family" in rep["error"]


def test_paid_workers_need_a_spend_ceiling(server, tmp_path):  # noqa: F811
    code, rep = solve(TASK, None, P, tmp_path, chat_client=_chat(server.port, spend=SpendTracker(None)), executor=EX, require_net_isolation=False,
                      tiers={"workers": ["famP"]}, profile="vote", paid_workers=("famP",))
    assert code == 40 and "spend ceiling" in rep["error"]
    assert not [r for r in server.requests if r["path"].split("/")[1] == "p4"]  # nothing was sent


def test_without_the_declaration_a_priced_family_is_still_never_a_worker(server, tmp_path):  # noqa: F811
    code, rep = solve(TASK, None, P, tmp_path, chat_client=_chat(server.port), executor=EX, require_net_isolation=False,
                      tiers={"workers": ["famP"]}, profile="vote")
    assert {r["path"].split("/")[1] for r in server.requests} <= {"p1", "p2", "p3"}  # wip10 rule (CR-027) unchanged


# ---- attribution at pipeline level -------------------------------------------------------------------------------------------------------------
def test_code_written_by_a_paid_worker_is_attributed_to_it():
    pool = Pool(families=["glm"], strong_family="glm", rungs_available=("alt_free", "strong_free"), paid_workers=("glm",))
    unit = add_unit(difficulty=0.7)
    m = Scripted({"glm": GOOD})
    rec = build_unit(unit, m, pool, Executor(), Features(n_candidates=3))
    assert rec.state == "VERIFIED" and rec.code_hash in rec.paid_hashes
    free = build_unit(add_unit(difficulty=0.7), Scripted({"fa": GOOD, "fb": GOOD}), Pool(families=["fa", "fb"]), Executor(), Features(n_candidates=2))
    assert free.paid_hashes == []
    fixed = build_unit(add_unit(difficulty=0.7), Scripted({"glm": BUGGY}, {"strong_free": GOOD}), pool, Executor(), Features(n_candidates=2))
    assert fixed.state == "VERIFIED" and fixed.code_hash in fixed.paid_hashes  # a repair by a paid worker counts as the paid model's code too


# ---- pilot / make_arms -------------------------------------------------------------------------------------------------------------------------
def test_the_preflight_also_checks_the_key_of_paid_workers(tmp_path):
    from hvp.pilot import paid_key_problems
    (tmp_path / "reg.json").write_text(json.dumps(four_providers(1)))
    cfg = {"arms": [{"name": "A4", "mode": "hvp", "profile": "vote", "registry": "reg.json", "workers": ["famP"], "thinker": "famP", "paid_workers": ["famP"]}]}
    probs = paid_key_problems(cfg, tmp_path, {})
    assert probs and "KEY_P4" in probs[0] and probs[0].startswith("arm A4")
    assert paid_key_problems(cfg, tmp_path, ENV4) == []


def test_make_arms_can_add_the_glm_open_arm(tmp_path):
    import subprocess
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    cfg = {"tasks_dir": "x", "hidden_dir": "y", "repeats": 1, "arms": [{"name": "A3_free_full", "mode": "hvp", "profile": "full", "registry": "r.json"}]}
    p = tmp_path / "arms.json"
    p.write_text(json.dumps(cfg))
    subprocess.run([sys.executable, str(root / "bench" / "boltane_orders" / "make_arms.py"), str(p), "--paid-registry", "rp.json", "--glm-open"],
                   check=True, capture_output=True, text=True)
    arms = {a["name"]: a for a in json.loads(p.read_text())["arms"]}
    a4 = arms["A4_glm_open"]
    assert a4["workers"] == ["glm-think"] and a4["thinker"] == "glm-think" and a4["paid_workers"] == ["glm-think"] and a4["profile"] == "vote"
    assert a4["registry"] == "rp.json" and "paid" not in a4


# ---- one-time budget bump on a reply emptied by the token limit --------------------------------------------------------------------------------
def _reply(max_tokens_seen, ok_from):
    def http(url, headers, body, timeout):
        mt = json.loads(body)["max_tokens"]
        max_tokens_seen.append(mt)
        if mt < ok_from:
            obj = {"choices": [{"message": {"content": ""}, "finish_reason": "length"}], "usage": {"prompt_tokens": 50, "completion_tokens": mt, "cost": 0.0004}}
        else:
            obj = {"choices": [{"message": {"content": "```python\nx = 1\n```"}, "finish_reason": "stop"}],
                   "usage": {"prompt_tokens": 50, "completion_tokens": 300, "cost": 0.0002}}
        return 200, {}, json.dumps(obj).encode()
    return http


def test_a_reply_emptied_by_the_token_limit_is_retried_once_with_a_bigger_budget():
    seen: list[int] = []
    tr = SpendTracker(1.0)
    c = client(reg_with_paid(request_options={"max_tokens": 4000}), _reply(seen, ok_from=7000), spend=tr)
    assert "x = 1" in c.complete("hi", "famC", "r1")
    assert seen == [4000, 8000]  # one retry, the budget doubled
    assert [x["outcome"] for x in c.calls] == ["bad_response", "ok"]
    assert tr.spent_usd == pytest.approx(0.0006)  # both replies were billed and both are in the ledger


def test_the_bump_never_exceeds_its_cap_and_is_not_repeated():
    seen: list[int] = []
    c = client(reg_with_paid(request_options={"max_tokens": 30000}), _reply(seen, ok_from=10**9), spend=SpendTracker(5.0))
    with pytest.raises(ProviderUnavailable):
        c.complete("hi", "famC", "r1")
    assert seen == [30000, 48000]  # capped at 48000 and tried no further
    assert [x["outcome"] for x in c.calls] == ["bad_response", "bad_response"]
    seen2: list[int] = []
    c2 = client(reg_with_paid(request_options={"max_tokens": 48000}), _reply(seen2, ok_from=10**9), spend=SpendTracker(5.0))
    with pytest.raises(ProviderUnavailable):
        c2.complete("hi", "famC", "r1")
    assert seen2 == [48000]  # already at the cap: no retry at all
