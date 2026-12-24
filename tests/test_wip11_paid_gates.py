"""wip11 / CR-034: the paid model (GLM) may also enter at three gates, each bounded and each reported by name.
Default OFF: `paid_gates=()` is byte-for-byte the wip10.2 behaviour (the paid model is only the last repair rung).

danger        a unit built on ONE passing candidate, difficulty >= 0.45: ask the paid model for an independent second candidate.
              Agreement -> delivered as `agreed`; disagreement -> ESCALATED with the divergence (never delivered silently).
availability  fewer than 2 healthy free candidates (providers lost), or the unit exceeded `unit_deadline_s`: the paid model does the job.
repeat        the same failure signature twice: the remaining free repair rungs are skipped and the paid rung runs next.
At most `paid_max_calls` (3) paid calls per unit across all gates and the repair rung; a refused spend ceiling degrades to free-only."""
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest
from helpers import BUGGY, GOOD, Scripted, add_unit
from test_catalog_probe_pilot import EX as PEX
from test_catalog_probe_pilot import labs  # noqa: F401  (labs is a fixture)
from test_pilot_parallel import KEYED, cfg, setup
from test_solve_http import ENV, P, registry

from hvp.ame.client import ChatClient, ProviderUnavailable, SpendCapReached, SpendTracker
from hvp.ame.router import AME
from hvp.phase2.models import Pool
from hvp.phase2.pipeline import Features, build_unit
from hvp.runner.executor import Executor

ROOT = Path(__file__).resolve().parents[1]
EX = Executor()
WRONG = "def add(a, b):\n    return a + b if a < 10 else a - b\n"  # passes both golden cases; differs from GOOD only on {"args": [20, 1]}
RUNGS = ("alt_free", "strong_free", "paid_mid")
POOL = Pool(families=["fa", "fb", "fc"], strong_family="fa", rungs_available=RUNGS, paid_family="glm")
FREE_ONLY = Pool(families=["fa", "fb", "fc"], strong_family="fa", rungs_available=("alt_free", "strong_free"))


def unit(difficulty=0.7):
    return add_unit(difficulty=difficulty, diff_inputs=[*add_unit().diff_inputs, {"args": [20, 1]}])


class Sim(Scripted):
    """Scripted models where some families are unreachable and some are blocked by the spend ceiling."""

    def __init__(self, gen, repairs=None, down=(), capped=()):
        super().__init__(gen, repairs)
        self.down, self.capped = set(down), set(capped)

    def _check(self, family):
        if family in self.capped:
            raise SpendCapReached("spend cap reached")
        if family in self.down:
            raise ProviderUnavailable(f"{family} is down")

    def generate(self, unit, family, strategy, attempt):
        self._check(family)
        return super().generate(unit, family, strategy, attempt)

    def repair(self, unit, code, packet, rung, family, attempt):
        self.calls.append(("repair", rung, family, str(attempt)))
        self._check(family)
        return self.repairs.get(rung, code)


def feat(*gates, **kw):
    return Features(**{"n_candidates": 3, "paid_gates": tuple(gates), **kw})


def paid_calls(models):
    return [c for c in models.calls if "glm" in c]


SINGLE = {"fa": WRONG, "fb": BUGGY, "fc": BUGGY, "glm": GOOD}  # one free candidate passes the golden cases, and it is wrong elsewhere


# ---- default off -------------------------------------------------------------------------------------------------------------------------
def test_without_gates_nothing_changes():
    m = Sim(SINGLE)
    rec = build_unit(unit(), m, POOL, EX, feat())
    assert rec.state == "VERIFIED" and rec.selection_state == "single" and rec.code == WRONG  # the wrong single candidate is still delivered
    assert not paid_calls(m) and rec.paid_calls == 0 and rec.paid_gates == []


def test_gates_are_inert_without_a_paid_family():
    m = Sim(SINGLE)
    rec = build_unit(unit(), m, FREE_ONLY, EX, feat("danger", "availability", "repeat"))
    assert rec.state == "VERIFIED" and rec.selection_state == "single" and rec.paid_calls == 0 and not paid_calls(m)


# ---- danger ------------------------------------------------------------------------------------------------------------------------------
def test_danger_disagreement_escalates_instead_of_delivering_the_single_candidate():
    m = Sim(SINGLE)
    rec = build_unit(unit(), m, POOL, EX, feat("danger"))
    assert rec.state == "ESCALATED" and rec.selection_state == "split"
    assert rec.paid_gates == ["danger"] and rec.paid_calls == 1 and paid_calls(m) == [("gen", "glm", "from_spec", "0")]
    assert rec.best_code == WRONG and rec.divergence and "disagrees" in rec.note and "Claude" in rec.note


def test_danger_agreement_delivers_with_an_independent_family():
    m = Sim({**SINGLE, "fa": GOOD})
    rec = build_unit(unit(), m, POOL, EX, feat("danger"))
    assert rec.state == "VERIFIED" and rec.selection_state == "agreed" and rec.agreed and rec.paid_gates == ["danger"]


def test_danger_ignores_easy_units_and_units_already_agreed_by_two_free_families():
    m = Sim(SINGLE)
    rec = build_unit(unit(difficulty=0.2), m, POOL, EX, feat("danger"))
    assert rec.state == "VERIFIED" and rec.paid_calls == 0
    m2 = Sim({"fa": GOOD, "fb": GOOD, "fc": BUGGY, "glm": GOOD})
    rec2 = build_unit(unit(), m2, POOL, EX, feat("danger"))
    assert rec2.state == "VERIFIED" and rec2.selection_state == "agreed" and not paid_calls(m2)


def test_a_refused_spend_ceiling_degrades_to_the_free_result_and_is_recorded():
    m = Sim(SINGLE, capped={"glm"})
    rec = build_unit(unit(), m, POOL, EX, feat("danger"))
    assert rec.state == "VERIFIED" and rec.selection_state == "single" and rec.paid_calls == 0
    assert "spend cap" in rec.paid_blocked


# ---- availability ------------------------------------------------------------------------------------------------------------------------
def test_availability_adds_a_paid_candidate_when_free_families_are_lost():
    gen = {"fa": GOOD, "glm": GOOD}
    rec = build_unit(unit(), Sim(gen, down={"fb", "fc"}), POOL, EX, feat("availability"))
    assert rec.state == "VERIFIED" and rec.selection_state == "agreed" and rec.paid_gates == ["availability"]
    control = build_unit(unit(), Sim(gen, down={"fb", "fc"}), POOL, EX, feat())
    assert control.selection_state == "single" and control.paid_calls == 0


def test_availability_survives_a_total_free_outage_and_a_dead_pool_is_still_an_error():
    gen = {"glm": GOOD}
    down = {"fa", "fb", "fc"}
    with pytest.raises(ProviderUnavailable):
        build_unit(unit(), Sim(gen, down=down), POOL, EX, feat())  # control: wip10.2 behaviour
    m = Sim(gen, down=down)
    rec = build_unit(unit(), m, POOL, EX, feat("danger", "availability"))
    assert rec.state == "VERIFIED" and rec.paid_gates == ["availability"] and len(paid_calls(m)) == 1  # a lone paid candidate is not second-guessed again
    with pytest.raises(ProviderUnavailable):
        build_unit(unit(), Sim(gen, down=down | {"glm"}), POOL, EX, feat("availability"))


def test_unit_deadline_sends_the_repair_straight_to_the_paid_rung():
    gen = {"fa": BUGGY, "fb": BUGGY, "fc": BUGGY}
    rep = {"alt_free": BUGGY, "strong_free": BUGGY, "paid_mid": GOOD}
    control = build_unit(unit(), Sim(gen, rep), POOL, EX, feat())
    assert [r["rung"] for r in control.repairs] == ["alt_free", "strong_free", "paid_mid"]
    rec = build_unit(unit(), Sim(gen, rep), POOL, EX, feat("availability", unit_deadline_s=0.0))
    assert [r["rung"] for r in rec.repairs] == ["paid_mid"] and rec.state == "VERIFIED" and rec.paid_gates == ["availability"]


# ---- repeat ------------------------------------------------------------------------------------------------------------------------------
def test_the_same_failure_twice_skips_the_remaining_free_rungs():
    ladder = {"repair_ladder": ("alt_free", "alt_free", "alt_free", "paid_mid"), "max_rungs": 4}
    gen = {"fa": BUGGY, "fb": BUGGY, "fc": BUGGY}
    rep = {"alt_free": BUGGY, "paid_mid": GOOD}
    control = build_unit(unit(), Sim(gen, rep), POOL, EX, feat(**ladder))
    assert [r["rung"] for r in control.repairs] == ["alt_free", "alt_free", "alt_free", "paid_mid"]
    rec = build_unit(unit(), Sim(gen, rep), POOL, EX, feat("repeat", **ladder))
    assert [r["rung"] for r in rec.repairs] == ["alt_free", "alt_free", "paid_mid"] and rec.paid_gates == ["repeat"] and rec.state == "VERIFIED"


# ---- the per-unit cap --------------------------------------------------------------------------------------------------------------------
def test_at_most_paid_max_calls_per_unit():
    gen = {"fa": BUGGY, "glm": BUGGY}
    rep = {"alt_free": BUGGY, "strong_free": BUGGY, "paid_mid": GOOD}
    down = {"fa", "fb", "fc"}  # every free family is lost: the availability gate supplies the only candidate, which is wrong
    capped = build_unit(unit(), Sim(gen, rep, down=down), POOL, EX, feat("availability", paid_max_calls=1))
    assert capped.paid_calls == 1 and capped.state != "VERIFIED"  # the repair rung may not make a second paid call
    free = build_unit(unit(), Sim(gen, rep, down=down), POOL, EX, feat("availability", paid_max_calls=3))
    assert free.paid_calls == 2 and free.state == "VERIFIED" and free.paid_gates == ["availability", "repair"]


# ---- plumbing: solve, pilot, make_arms ---------------------------------------------------------------------------------------------------
from test_budget import four_providers  # noqa: E402
from test_solve_http import EX as SOLVE_EX  # noqa: E402
from test_solve_http import TASK, server  # noqa: E402,F401  (server is a pytest fixture)

from hvp.solve import solve  # noqa: E402

ENV4 = {**ENV, "KEY_P4": "sk-test-key-four-dddddddddddddd"}


def test_solve_refuses_gates_without_a_paid_tier(server, tmp_path):  # noqa: F811
    code, rep = solve(TASK, registry(server.port), P, tmp_path, env=ENV, executor=SOLVE_EX, require_net_isolation=False, paid_gates=("danger",))
    assert code == 40 and "paid_gates" in rep["error"]


def test_solve_rejects_an_unknown_gate_name(server, tmp_path):  # noqa: F811
    chat = ChatClient(AME(four_providers(server.port), P["ame"], time.time), ENV4, spend=SpendTracker(0.5))
    code, rep = solve(TASK, None, P, tmp_path, chat_client=chat, executor=SOLVE_EX, require_net_isolation=False, tiers={"paid": "famP"}, paid_gates=("magic",))
    assert code == 40 and "magic" in rep["error"]


def test_solve_reports_which_gate_called_the_paid_model(server, tmp_path):  # noqa: F811
    for m in ("m1", "m2", "m3"):
        server.behaviours[m] = lambda role, prompt, n: (503, {}, "")  # every free model is unreachable
    tr = SpendTracker(0.5)
    chat = ChatClient(AME(four_providers(server.port), P["ame"], time.time), ENV4, spend=tr)
    code, rep = solve(TASK, None, P, tmp_path, chat_client=chat, executor=SOLVE_EX, require_net_isolation=False, tiers={"paid": "famP"},
                      profile="vote", paid_gates=("availability",))
    assert rep["state"] == "VERIFIED", rep.get("error")
    assert rep["paid_gates"] == ["availability"] and rep["paid_calls"] == 1 and tr.spent_usd > 0
    assert "paid_gates=" in " ".join(rep["notes"])


def test_pilot_passes_the_arm_gates_to_solve(labs, monkeypatch, tmp_path):  # noqa: F811
    import hvp.pilot as pilot
    from hvp.pilot import run_pilot
    setup(labs, tmp_path)
    c = cfg(only=("split_bill",), repeats=1)
    c["arms"] = [{"name": "V_gate", "mode": "hvp", "profile": "vote", "registry": "reg.json", "workers": ["famA", "famB", "famC"], "thinker": "famA",
                  "paid_gates": ["danger"]}]
    seen = []
    real = pilot.solve

    def spy(*a, **k):
        seen.append(k.get("paid_gates"))
        return real(*a, **k)

    monkeypatch.setattr(pilot, "solve", spy)
    run_pilot(c, tmp_path / "o", base_dir=tmp_path, env=KEYED, executor=PEX, require_net_isolation=False, sleep=lambda s: None)
    assert seen == [("danger",)]  # the arm's list reaches solve() as a tuple (here solve then refuses it: the arm declares no paid tier)


def test_report_credits_rows_by_gate():
    from hvp.pilot import render_report
    rows = [
        {"arm": "A3p", "task": "t1", "repeat": 0, "state": "VERIFIED", "correct": True, "delivered": True, "flagged": False, "error": None, "calls": 5, "cost_usd": 0.0, "tokens_in": 10, "tokens_out": 10, "unpriced_calls": 0,
         "paid_calls": 1, "paid_usd": 0.0004, "paid_rung": False, "paid_gates": ["danger"], "seconds": 3.0},
        {"arm": "A3p", "task": "t2", "repeat": 0, "state": "VERIFIED", "correct": True, "delivered": True, "flagged": False, "error": None, "calls": 5, "cost_usd": 0.0, "tokens_in": 10, "tokens_out": 10, "unpriced_calls": 0,
         "paid_calls": 2, "paid_usd": 0.0008, "paid_rung": True, "paid_gates": ["availability", "repair"], "seconds": 3.0},
        {"arm": "A3p", "task": "t3", "repeat": 0, "state": "VERIFIED", "correct": True, "delivered": True, "flagged": False, "error": None, "calls": 5, "cost_usd": 0.0, "tokens_in": 10, "tokens_out": 10, "unpriced_calls": 0,
         "paid_calls": 0, "paid_usd": 0.0, "paid_rung": False, "paid_gates": [], "seconds": 3.0},
    ]
    md = render_report(rows, {"arms": [{"name": "A3p"}], "repeats": 1})
    assert "danger 1" in md and "availability 1" in md and "repair 1" in md  # per-gate attribution line
    assert "2/3" in md  # two of three units reached the paid model through any gate


def test_make_arms_can_declare_the_gates_on_the_paid_full_arm(tmp_path):
    cfg = {"tasks_dir": "x", "hidden_dir": "y", "repeats": 1, "arms": [{"name": "A1_free_loop", "mode": "hvp", "profile": "loop", "registry": "r.json"},
                                                                         {"name": "A3_free_full", "mode": "hvp", "profile": "full", "registry": "r.json"}]}
    p = tmp_path / "arms.json"
    p.write_text(json.dumps(cfg))
    subprocess.run([sys.executable, str(ROOT / "bench" / "boltane_orders" / "make_arms.py"), str(p), "--paid-registry", "rp.json",
                    "--paid-gates", "danger,availability,repeat"], check=True, capture_output=True, text=True)
    arms = {a["name"]: a for a in json.loads(p.read_text())["arms"]}
    assert arms["A3p_full_paid"]["paid_gates"] == ["danger", "availability", "repeat"]
    assert "paid_gates" not in arms["A1p_loop_paid"]  # the loop arm keeps the plain last-rung behaviour
