"""wip11.1 / CR-035. Found by the first paid smoke run: the pilot started a paid arm although the paid key was not in the environment.
Every paid call then failed quietly (`environment variable ... is not set`), a gated arm degraded to free-only (`paid_blocked`), and the report
showed paid-arm numbers that were really free-model numbers (spent $0.0000, no section 5). A paid arm without its key must stop the run before
anything is sent, and a run in which no paid call completed must say so in the report."""
import json

import pytest
from test_budget import four_providers
from test_pilot_parallel import PILOT, cfg

from hvp.ame.client import ProviderUnavailable
from hvp.pilot import paid_key_problems, render_report, run_pilot

ENV_FREE = {"KEY_P1": "sk-1-aaaaaaaaaaaaaaaaaaaa", "KEY_P2": "sk-2-bbbbbbbbbbbbbbbbbbbb", "KEY_P3": "sk-3-cccccccccccccccccccc"}
ENV_ALL = {**ENV_FREE, "KEY_P4": "sk-4-dddddddddddddddddddd"}


def write_reg(tmp_path):
    (tmp_path / "reg.json").write_text(json.dumps(four_providers(1)))


def arms_cfg():
    c = cfg(only=("split_bill",), repeats=1)
    c["arms"] = [{"name": "A3p", "mode": "hvp", "profile": "full", "registry": "reg.json", "workers": ["famA", "famB", "famC"], "thinker": "famA",
                  "paid": "famP", "paid_gates": ["danger"]},
                 {"name": "S_paid", "mode": "single", "registry": "reg.json", "family": "famP"},
                 {"name": "S_free", "mode": "single", "registry": "reg.json", "family": "famA"}]
    return c


def test_a_missing_paid_key_is_reported_per_arm(tmp_path):
    write_reg(tmp_path)
    probs = paid_key_problems(arms_cfg(), tmp_path, ENV_FREE)
    assert len(probs) == 2 and all("KEY_P4" in p for p in probs)
    assert any(p.startswith("arm A3p") for p in probs) and any(p.startswith("arm S_paid") for p in probs)  # the single arm on a priced family counts too
    assert not any("S_free" in p for p in probs)  # free arms never need it
    assert paid_key_problems(arms_cfg(), tmp_path, ENV_ALL) == []


def test_the_pilot_refuses_to_start_without_the_paid_key(tmp_path):
    write_reg(tmp_path)
    (tmp_path / "prices.json").write_text("{}")
    out = tmp_path / "o"
    with pytest.raises(ProviderUnavailable) as e:
        run_pilot(arms_cfg() | {"tasks_dir": str(PILOT / "tasks"), "hidden_dir": str(PILOT / "hidden")}, out, base_dir=tmp_path, env=ENV_FREE,
                  require_net_isolation=False, sleep=lambda s: None)
    assert "KEY_P4" in str(e.value) and "sk-" not in str(e.value)
    assert not (out / "results.jsonl").exists() or (out / "results.jsonl").read_text() == ""  # nothing was run


def row(**kw):
    base = {"arm": "A3p", "task": "t", "repeat": 0, "state": "VERIFIED", "correct": False, "delivered": True, "flagged": False, "error": None, "calls": 5,
            "cost_usd": 0.0, "tokens_in": 10, "tokens_out": 10, "unpriced_calls": 0, "seconds": 1.0, "paid_calls": 0, "paid_usd": 0.0,
            "paid_rung": False, "paid_gates": [], "paid_blocked": None}
    return {**base, **kw}


def test_the_report_warns_when_a_paid_arm_never_reached_the_paid_model():
    rows = [row(task="a", paid_blocked="paid family unreachable: openrouter-think: environment variable OPENROUTER_PAID_KEY is not set"), row(task="b")]
    md = render_report(rows, {"arms": [{"name": "A3p", "paid": "famP"}], "repeats": 1})
    assert "## 5" in md and "لم يُنجز أي نداء مدفوع" in md  # the section exists even though no paid call completed
    assert "OPENROUTER_PAID_KEY is not set" in md  # and says why
