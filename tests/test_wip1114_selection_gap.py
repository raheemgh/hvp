"""wip11.14 / CR-049. What the pilot report needs to answer criterion C-0 of the phase-2 plan ("is there a selection gap worth building an arbiter for?").
Until now a pilot row said whether the DELIVERED code was right; nothing kept the other candidates, so "a correct candidate existed but was not delivered" and
"two candidates agreed on the wrong behaviour" could not be seen. (1) the client records the reasoning tokens a reply reports, (2) the pipeline keeps a log of every
candidate it produced (bookkeeping only: no decision reads it), (3) the PILOT scores each logged candidate on the hidden suite and the report shows the gap, who agreed
with whom, and the reasoning tokens. The hidden suites stay in the pilot: the pipeline never sees them, and the unit report holds no verdict about correctness.
Everything is a SIMULATION (fake provider, no network, no key)."""
import hashlib
import json
import time

import pytest
from test_solve_http import BUGGY, EX, GOOD, TASK, P, default_behaviour, fence, registry, truth
from test_wip1113_paid_trio import ALT, ENV, FAMS, MODELS, Net, arm, trio

from hvp import pilot as pilot_mod
from hvp.ame.client import ChatClient, SpendTracker
from hvp.ame.router import AME
from hvp.pilot import render_report, run_pilot
from hvp.solve import _usage, solve

INS = [[100, 3], [10, 4], [0, 2], [5, 0], [999, 10], [7, 7], [1, 3]]  # [999, 10] is where ALT and GOOD differ


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class ScenarioNet(Net):
    """The fake fleet of the trio tests, but what a model WRITES depends on a marker in the task's spec: table[marker][family] = (code for gen, code for repair).
    Every reply reports its reasoning tokens when `reasoning` is given."""

    def __init__(self, table, reasoning=None, cost=0.0004):
        super().__init__(cost=cost)
        self.table, self.reasoning = table, reasoning
        base = default_behaviour(GOOD)
        for fam in FAMS:
            def behave(role, prompt, n, fam=fam):
                if role in ("gen", "repair"):
                    for marker, per in self.table.items():
                        if marker in prompt:
                            return 200, {}, fence(per[fam][0 if role == "gen" else 1])
                return base(role, prompt, n)
            self.fake.behaviours[MODELS[fam][0]] = behave

    def __call__(self, url, headers, body, timeout):
        status, hdrs, raw = super().__call__(url, headers, body, timeout)
        if self.reasoning is not None:
            obj = json.loads(raw)
            obj["usage"]["completion_tokens_details"] = {"reasoning_tokens": self.reasoning}
            raw = json.dumps(obj).encode()
        return status, hdrs, raw


def same(code, repair=GOOD):
    return {f: (code, repair) for f in FAMS}


TABLE = {
    "[S1]": {"haiku": (ALT, GOOD), "luna": (ALT, GOOD), "ember": (GOOD, GOOD)},  # two agree on the WRONG behaviour, one is right
    "[S2]": same(ALT),                                                          # all agree on the wrong behaviour
    "[S3]": same(GOOD),                                                         # all right
    "[S4]": same(BUGGY),                                                        # all fail the golden examples, the first repair is right
}


def scenario_tasks(tmp_path, markers):
    (tmp_path / "tasks").mkdir(exist_ok=True)
    (tmp_path / "hidden").mkdir(exist_ok=True)
    for i, m in enumerate(markers, 1):
        (tmp_path / "tasks" / f"t{i}.task.json").write_text(json.dumps({**TASK, "spec": TASK["spec"] + f"\n{m}"}))
        (tmp_path / "hidden" / f"t{i}.hidden.json").write_text(json.dumps(
            {"id": f"t{i}", "function": "split_bill", "lang": "python", "inputs": [{"args": a} for a in INS], "expected": [truth(a) for a in INS]}))


def solve_marker(tmp_path, marker, reasoning=None):
    net = ScenarioNet(TABLE, reasoning=reasoning)
    chat = ChatClient(AME(trio(), P["ame"], time.time), ENV, net, spend=SpendTracker(0.5))
    task = {**TASK, "spec": TASK["spec"] + f"\n{marker}"}
    code, rep = solve(task, None, P, tmp_path, chat_client=chat, executor=EX, require_net_isolation=False, tiers={"workers": list(FAMS), "thinker": "haiku"},
                      profile="vote", paid_workers=FAMS)
    return code, rep, net


# ---- 1. reasoning tokens ------------------------------------------------------------------------------------------------------------------
def ask(usage):
    def http(url, headers, body, timeout):
        return 200, {}, json.dumps({"choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}], "usage": usage}).encode()
    chat = ChatClient(AME(registry(1), P["ame"], time.time), {"KEY_P1": "sk-test-key-one-aaaaaaaaaaaaaaaa", "KEY_P2": "sk-test-key-two-bbbbbbbbbbbbbbbb",
                                                              "KEY_P3": "sk-test-key-three-cccccccccccccc"}, http)
    assert chat.complete("hello", "famA", "rid") == "hi"
    return chat.calls[-1]


def test_the_client_records_the_reasoning_tokens_a_reply_reports():
    c = ask({"prompt_tokens": 40, "completion_tokens": 900, "completion_tokens_details": {"reasoning_tokens": 700}})
    assert c["outcome"] == "ok" and c["usage"] == {"in": 40, "out": 900, "reasoning": 700}


@pytest.mark.parametrize("usage", [
    {"prompt_tokens": 40, "completion_tokens": 9},                                                     # not reported
    {"prompt_tokens": 40, "completion_tokens": 9, "completion_tokens_details": None},
    {"prompt_tokens": 40, "completion_tokens": 9, "completion_tokens_details": {"reasoning_tokens": None}},
    {"prompt_tokens": 40, "completion_tokens": 9, "completion_tokens_details": {"reasoning_tokens": "many"}},
    {"prompt_tokens": 40, "completion_tokens": 9, "completion_tokens_details": {"reasoning_tokens": True}},
    {"prompt_tokens": 40, "completion_tokens": 9, "completion_tokens_details": {"reasoning_tokens": -3}},
])
def test_a_missing_or_malformed_reasoning_figure_is_left_out_never_invented(usage):
    assert ask(usage)["usage"] == {"in": 40, "out": 9}


def test_usage_sums_the_reasoning_tokens_of_the_calls_that_reported_them():
    calls = [{"provider": "p", "model": "m", "outcome": "ok", "usage": {"in": 10, "out": 100, "reasoning": 60}},
             {"provider": "p", "model": "m", "outcome": "ok", "usage": {"in": 10, "out": 50, "reasoning": 20}},
             {"provider": "p", "model": "m", "outcome": "ok", "usage": {"in": 10, "out": 30}}]
    u = _usage(calls, None)
    assert u["tokens_reasoning"] == 80 and u["reasoning_calls"] == 2 and u["reasoning_max"] == 60 and u["tokens_out"] == 180
    none = _usage([{"provider": "p", "model": "m", "outcome": "ok", "usage": {"in": 1, "out": 2}}], None)
    assert none["tokens_reasoning"] == 0 and none["reasoning_calls"] == 0 and none["reasoning_max"] == 0


# ---- 2. the candidate log ------------------------------------------------------------------------------------------------------------------
def test_every_candidate_is_logged_with_its_family_gate_verdict_group_and_code(tmp_path):
    code, rep, net = solve_marker(tmp_path, "[S1]")
    assert rep["state"] == "VERIFIED" and rep["selection"] == "majority"
    log = rep["candidates"]
    uid = rep["unit"]
    assert [e["id"] for e in log] == [f"{uid}#c0", f"{uid}#c1", f"{uid}#c2"] and [e["family"] for e in log] == list(FAMS)
    assert all(e["stage"] == "candidate" and e["passed"] is True and e["failed_gate"] is None for e in log)
    assert [e["group"] for e in log] == [0, 0, 1]  # the two ALT candidates behave alike on the differential inputs, the right one differs
    for e in log:
        text = (tmp_path / e["file"]).read_text()
        assert sha(text) == e["code_hash"]
        assert ("n > 8" in text) == (e["family"] != "ember")
    assert (tmp_path / "candidate.py").read_text() == (tmp_path / log[0]["file"]).read_text()  # the majority's code is what was delivered


def test_a_candidate_the_gates_rejected_is_logged_without_a_group_and_a_repair_is_logged_as_one(tmp_path):
    code, rep, net = solve_marker(tmp_path, "[S4]")
    assert rep["state"] == "VERIFIED" and rep["selection"] == "repaired"
    log = rep["candidates"]
    first, later = log[:3], log[3:]
    assert all(e["stage"] == "candidate" and e["passed"] is False and e["failed_gate"] == "acceptance" and e["group"] is None for e in first)
    assert later and later[-1]["stage"] == "repair" and later[-1]["passed"] is True and later[-1]["id"].split("#")[-1].startswith("r")
    assert sha((tmp_path / later[-1]["file"]).read_text()) == rep["code_sha256"]  # the delivered code is the repair that passed


def test_the_unit_report_holds_no_verdict_from_the_hidden_suite(tmp_path):
    code, rep, net = solve_marker(tmp_path, "[S1]")
    assert all("correct" not in e for e in rep["candidates"])
    on_disk = json.loads((tmp_path / "report.json").read_text())
    assert on_disk["candidates"] == rep["candidates"] and "correct" not in json.dumps(on_disk["candidates"])


# ---- 3. the pilot scores the candidates and the report shows the gap -------------------------------------------------------------------------
def pilot(tmp_path, markers, reasoning=None, arms=None):
    scenario_tasks(tmp_path, markers)
    (tmp_path / "reg.json").write_text(json.dumps(trio()))
    net = ScenarioNet(TABLE, reasoning=reasoning)
    cfg = {"tasks_dir": "tasks", "hidden_dir": "hidden", "repeats": 1, "arms": arms or [arm(max_spend_usd=0.5)]}
    rows = run_pilot(cfg, tmp_path / "out", base_dir=tmp_path, env={**ENV, "HVP_MAX_SPEND_USD": "1"}, http=net, executor=EX, require_net_isolation=False,
                     sleep=lambda s: None)
    return rows, cfg, (tmp_path / "out" / "report.md").read_text(encoding="utf-8")


def test_rows_say_whether_a_correct_candidate_existed_and_who_agreed_with_whom(tmp_path):
    rows, cfg, md = pilot(tmp_path, ["[S1]", "[S2]", "[S3]"])
    s1, s2, s3 = rows
    assert [r["state"] for r in rows] == ["VERIFIED"] * 3
    # S1: two candidates agree on the wrong behaviour and win the vote; the third was right
    assert s1["correct"] is False and s1["cand_correct_exists"] is True and s1["cand_gap"] is True and s1["cand_gap_select"] is True and s1["cand_gap_gates"] is False
    assert s1["wrong_majority"] is True and s1["unanimous_wrong"] is False
    assert s1["cand_groups"] == [["haiku:c0", "luna:c1"], ["ember:c2"]]
    assert {c["label"]: c["correct"] for c in s1["cands"]} == {"haiku:c0": False, "luna:c1": False, "ember:c2": True}
    # S2: all agree on the wrong behaviour: nothing correct to select
    assert s2["cand_correct_exists"] is False and s2["cand_gap"] is False and s2["wrong_majority"] is False and s2["unanimous_wrong"] is True
    assert s2["cand_groups"] == [["haiku:c0", "luna:c1", "ember:c2"]]
    # S3: all right
    assert s3["correct"] is True and s3["cand_correct_exists"] is True and s3["cand_gap"] is False and s3["unanimous_wrong"] is False and s3["wrong_majority"] is False
    assert all("cands" in r and "hidden" not in json.dumps(r["cands"]) for r in rows)


def test_the_report_shows_the_gap_the_wrong_majority_and_the_units_to_look_at(tmp_path):
    rows, cfg, md = pilot(tmp_path, ["[S1]", "[S2]", "[S3]"])
    sec = md[md.index("## 6"):]
    assert "C-0" in sec and "فجوة الاختيار" in sec
    assert "| A5_paid_workers | 3 | 2 | 1 | 1 (33.3%) | 1 | 0 | 1 | 1 |" in sec  # logged, a correct one existed, delivered right, gap, selected, gates, wrong majority, all wrong
    lines = [ln for ln in sec.splitlines() if ln.startswith("- A5_paid_workers · ")]
    by_task = {ln.split(" · ")[1]: ln for ln in lines}
    assert set(by_task) == {"t1", "t2"}                                  # a unit where everything agreed and was right is not worth the reader's time
    assert "[haiku:c0✗ luna:c1✗] [ember:c2✓]" in by_task["t1"]           # the unit with a gap, and who agreed with whom
    assert "[haiku:c0✗ luna:c1✗ ember:c2✗]" in by_task["t2"]             # the unanimous-but-wrong unit is listed too


def test_the_report_has_no_new_section_for_rows_without_a_candidate_log():
    old = {"arm": "A", "task": "t", "repeat": 0, "state": "VERIFIED", "correct": True, "delivered": True, "flagged": False, "error": None, "calls": 3, "cost_usd": 0.0,
           "tokens_in": 1, "tokens_out": 1, "unpriced_calls": 0, "seconds": 1.0}
    md = render_report([old], {"arms": [{"name": "A"}], "repeats": 1})
    assert "## 6" not in md and "## 7" not in md and "فجوة الاختيار" not in md


def test_gap_stats_split_a_correct_candidate_the_gates_rejected_from_one_that_lost_the_vote():
    def row(**kw):
        return {"arm": "A", "task": "t", "repeat": 0, "correct": False, "cands": [{"label": "x:c0", "stage": "candidate", "passed": True, "gate": None, "group": 0, "correct": False}],
                "cand_groups": [["x:c0"]], "cand_correct_exists": False, "cand_gap": False, "cand_gap_select": False, "cand_gap_gates": False,
                "wrong_majority": False, "unanimous_wrong": False, **kw}
    rows = [row(cand_correct_exists=True, cand_gap=True, cand_gap_select=True),            # lost the vote
            row(cand_correct_exists=True, cand_gap=True, cand_gap_gates=True),             # the gates rejected the only correct one
            row(cand_correct_exists=True, correct=True),                                   # found and delivered
            row(),                                                                         # nothing correct anywhere
            {"arm": "A", "task": "old", "repeat": 0, "correct": True}]                     # a row without a log is not counted
    s = pilot_mod.selection_gap_stats(rows)
    assert s == {"logged": 4, "exists": 3, "delivered_correct": 1, "gap": 2, "gap_select": 1, "gap_gates": 1, "wrong_majority": 0, "unanimous_wrong": 0}


def test_the_stage_of_a_repair_counts_as_a_candidate_and_a_correct_repair_closes_the_gap(tmp_path):
    rows, cfg, md = pilot(tmp_path, ["[S4]"])
    r = rows[0]
    assert r["correct"] is True and r["state"] == "VERIFIED" and r["cand_gap"] is False and r["cand_correct_exists"] is True
    assert [c["stage"] for c in r["cands"]][:3] == ["candidate"] * 3 and r["cands"][-1]["stage"] == "repair" and r["cands"][-1]["correct"] is True
    assert [c["passed"] for c in r["cands"][:3]] == [False] * 3 and r["cand_groups"] == []


def test_a_single_model_arm_has_no_candidate_log(tmp_path):
    single = {"name": "S_haiku", "mode": "single", "registry": "reg.json", "family": "haiku", "max_spend_usd": 0.5}
    rows, cfg, md = pilot(tmp_path, ["[S3]"], arms=[single])
    assert "cands" not in rows[0] and "cand_gap" not in rows[0] and "## 6" not in md


# ---- 4. reasoning tokens in the rows and the report ----------------------------------------------------------------------------------------
def test_rows_and_report_carry_the_reasoning_tokens(tmp_path):
    rows, cfg, md = pilot(tmp_path, ["[S3]"], reasoning=30)  # every reply reports 30 reasoning tokens out of 50
    r = rows[0]
    assert r["reasoning_calls"] == r["calls"] == 3 and r["tokens_reasoning"] == 90 and r["reasoning_max"] == 30
    sec = md[md.index("## 7"):]
    assert "| A5_paid_workers | 3 | 30 | 30 | 60.0% |" in sec  # calls that reported, mean per call, largest call, share of the output tokens


def test_no_reasoning_section_when_nothing_reported_it(tmp_path):
    rows, cfg, md = pilot(tmp_path, ["[S3]"])
    assert rows[0]["reasoning_calls"] == 0 and "## 7" not in md
