"""wip11.18 / CR-053 (P6). When two or more passing candidates agree on EVERY input the selection uses (the golden examples and `extra_inputs`), the pyramid has no way to
tell the right one from the wrong one: on `quote_order` a candidate that reads the free-delivery clause literally ("free at 10000 in any hour" instead of "10000 usually,
15000 at the peak") agreed with the reference on all 55 known inputs, and a random mutation of those inputs found 0 splitting inputs in 400 because the threshold applies
to a DERIVED value (the cart total). `hvp.phase2.split_search` finds them without any model call: it mutates the known inputs into seeds, runs ONE candidate on them, keeps the
seeds whose OUTPUT holds a number within 1 of a numeric constant of the specification (>= 100), sweeps every numeric top-level argument of those seeds over small values
and the specification's constants +-1, draws a uniform sample and runs EVERY passing candidate on it. Whatever splits them joins `diff_inputs` and the existing selection
(escalation, repair, arbiter) takes over. Local, deterministic (fixed seed), time-capped, never reads a hidden suite. The stand-in for a wrong candidate is the reference with
that clause read literally. Everything here is offline."""
import builtins
import copy
import io
import json
import random
from pathlib import Path

import pytest
from helpers import Scripted
from test_solve_http import EX, P

from hvp.phase2.differential import select
from hvp.phase2.models import Candidate, CandReport, Pool
from hvp.phase2.pipeline import Features, build_unit
from hvp.solve import load_task

ROOT = Path(__file__).resolve().parents[1]
REF = (ROOT / "bench" / "boltane_orders" / "reference.py").read_text(encoding="utf-8")
LITERAL = REF.replace("if subtotal >= (15000 if surge else 10000):", "if subtotal >= 10000:")
assert LITERAL != REF
POOL = Pool(families=["fa", "fb", "fc"], strong_family="fa")
UNITS = ("delivery_fee", "quote_order")


def search():
    from hvp.phase2 import split_search
    return split_search


def real_unit(fn, agreeing=False):
    """The real task. With `agreeing`, only the known inputs on which the reference and the literal reading give the same output are kept (for delivery_fee one golden
    example already splits them: that is the example that caught the literal reading, so the 'agreed' premise needs it removed)."""
    unit, _ = load_task(json.loads((ROOT / "bench" / "boltane_orders" / "tasks" / f"{fn}.task.json").read_text(encoding="utf-8")))
    if agreeing:
        a, b = EX.eval("python", REF, fn, unit.diff_inputs, use_cache=False), EX.eval("python", LITERAL, fn, unit.diff_inputs, use_cache=False)
        keep = [i for i, (x, y) in enumerate(zip(a.outs, b.outs, strict=True)) if x == y]
        unit = copy.copy(unit)
        unit.diff_inputs = [unit.diff_inputs[i] for i in keep]
    return unit


def rep(fn, code, family, i, lang="python"):
    return CandReport(Candidate(f"{fn}#c{i}", family, "from_spec", "m", code, lang))


class Counting:
    """Wraps the executor and counts the jobs the search sends."""

    def __init__(self, ex=EX):
        self.ex, self.jobs, self.inputs = ex, 0, 0

    def eval(self, lang, code, fn, inputs, *a, **k):
        self.jobs += 1
        self.inputs += len(inputs)
        return self.ex.eval(lang, code, fn, inputs, *a, **k)


# ---- the acceptance criteria -----------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("fn", UNITS)
def test_two_candidates_that_agree_on_every_known_input_are_split_by_the_search(fn):
    unit = real_unit(fn, agreeing=True)
    passing = [rep(fn, REF, "fa", 0), rep(fn, LITERAL, "fb", 1)]
    assert select(EX, unit, passing, POOL, unit.diff_inputs).state == "agreed"  # what the pyramid sees today
    res = search().find_splitting_inputs(EX, unit, passing)
    assert res.ran and 1 <= len(res.found) <= 20 and res.sampled <= 1500 and not res.timed_out
    u2 = copy.copy(unit)
    u2.diff_inputs = unit.diff_inputs + res.found
    after = select(EX, u2, passing, POOL, u2.diff_inputs)
    assert after.state == "split" and after.chosen is None  # two behaviours and no majority: the existing mechanism (escalation, repair, arbiter) takes over
    a, b = (EX.eval("python", c, fn, res.found, use_cache=False).outs for c in (REF, LITERAL))
    assert all(x != y for x, y in zip(a, b, strict=True))   # every reported input really splits the two


@pytest.mark.parametrize("fn", UNITS)
def test_with_a_third_candidate_the_search_turns_agreed_into_a_majority_for_the_right_one(fn):
    unit = real_unit(fn, agreeing=True)
    passing = [rep(fn, REF, "fa", 0), rep(fn, LITERAL, "fb", 1), rep(fn, REF + "\n# same behaviour, other text\n", "fc", 2)]
    assert select(EX, unit, passing, POOL, unit.diff_inputs).state == "agreed"
    res = search().find_splitting_inputs(EX, unit, passing)
    u2 = copy.copy(unit)
    u2.diff_inputs = unit.diff_inputs + res.found
    after = select(EX, u2, passing, POOL, u2.diff_inputs)
    assert after.state == "majority" and after.chosen.cand.code.startswith(REF[:200]) and after.chosen.cand.code != LITERAL


@pytest.mark.parametrize("fn", UNITS)
def test_candidates_with_the_same_behaviour_are_never_split(fn):
    unit = real_unit(fn)
    passing = [rep(fn, REF, "fa", 0), rep(fn, "# only a comment differs\n" + REF, "fb", 1)]
    res = search().find_splitting_inputs(EX, unit, passing)
    assert res.ran and res.found == [] and res.sampled > 0 and res.seeds > 0


def test_a_single_passing_candidate_runs_nothing():
    counting = Counting()
    res = search().find_splitting_inputs(counting, real_unit("quote_order"), [rep("quote_order", REF, "fa", 0)])
    assert not res.ran and res.found == [] and counting.jobs == 0
    none = search().find_splitting_inputs(counting, real_unit("quote_order"), [])
    assert not none.ran and counting.jobs == 0


@pytest.mark.parametrize("fn", UNITS)
def test_the_result_is_deterministic_for_the_same_seed_and_the_seed_changes_the_sample(fn):
    unit = real_unit(fn, agreeing=True)
    passing = [rep(fn, REF, "fa", 0), rep(fn, LITERAL, "fb", 1)]
    first = search().find_splitting_inputs(EX, unit, passing, seed=5)
    again = search().find_splitting_inputs(EX, unit, passing, seed=5)
    other = search().find_splitting_inputs(EX, unit, passing, seed=6)
    assert first.found == again.found and (first.seeds, first.hot, first.sampled) == (again.seeds, again.hot, again.sampled)
    assert first.found != other.found and other.found  # a different seed explores differently, and still finds


@pytest.mark.parametrize("fn", UNITS)
def test_the_fixed_default_seed_finds_a_split_and_so_do_most_other_seeds(fn):
    unit = real_unit(fn, agreeing=True)
    passing = [rep(fn, REF, "fa", 0), rep(fn, LITERAL, "fb", 1)]
    hits = [bool(search().find_splitting_inputs(EX, unit, passing, seed=s).found) for s in range(8)]
    assert all(hits), hits  # measured over 30 seeds on both units: the detection is not an accident of one seed


# ---- the clock and the budget --------------------------------------------------------------------------------------------------------------
def test_an_expired_deadline_stops_the_search_at_once_and_says_so():
    ticks = iter(range(0, 10_000, 1000))  # every look at the clock is 1000 s later
    counting = Counting()
    unit = real_unit("quote_order", agreeing=True)
    res = search().find_splitting_inputs(counting, unit, [rep("quote_order", REF, "fa", 0), rep("quote_order", LITERAL, "fb", 1)], deadline_s=5.0, clock=lambda: next(ticks))
    assert res.timed_out and res.found == [] and counting.jobs <= 1


def test_a_deadline_that_expires_midway_keeps_what_was_found_so_far():
    unit = real_unit("quote_order", agreeing=True)
    passing = [rep("quote_order", REF, "fa", 0), rep("quote_order", LITERAL, "fb", 1)]
    whole = Counting()
    full = search().find_splitting_inputs(whole, unit, passing, max_found=1000)
    assert whole.jobs > 8 and len(full.found) > 1
    counting = Counting()
    cut = search().find_splitting_inputs(counting, unit, passing, max_found=1000, deadline_s=5.0, clock=lambda: 0.0 if counting.jobs < whole.jobs - 4 else 1000.0)
    assert cut.timed_out and cut.sampled < full.sampled and counting.jobs < whole.jobs
    assert cut.found and cut.found == full.found[:len(cut.found)]


def test_the_budget_and_the_cap_on_found_inputs_are_respected():
    unit = real_unit("delivery_fee", agreeing=True)
    passing = [rep("delivery_fee", REF, "fa", 0), rep("delivery_fee", LITERAL, "fb", 1)]
    small = search().find_splitting_inputs(EX, unit, passing, max_inputs=200, max_found=3)
    assert small.sampled <= 200 and len(small.found) <= 3
    off = search().find_splitting_inputs(EX, unit, passing, max_inputs=0)
    assert not off.ran and off.found == []


def test_the_sample_is_uniform_over_the_whole_pool_and_never_just_its_first_part():
    pool = list(range(10_000))
    s = search().sample_uniform(pool, 1500, random.Random("x"))
    assert len(s) == len(set(s)) == 1500 and s != pool[:1500] and max(s) > 9000 and min(s) < 1000
    assert sum(1 for v in s if v >= 5000) > 500                  # both halves are represented
    assert s == sorted(s)                                        # kept in pool order: the order of what is reported is stable
    assert search().sample_uniform(pool[:10], 1500, random.Random("x")) == pool[:10]


# ---- the pieces ----------------------------------------------------------------------------------------------------------------------------
def test_only_an_output_near_a_large_specification_constant_makes_a_seed_hot():
    hot = search().is_hot
    assert hot({"ok": {"total": 9999}}, [10000, 15000]) and hot({"ok": [1, [10001]]}, [10000]) and hot({"ok": 15000.0}, [15000])
    assert not hot({"ok": {"total": 9990}}, [10000]) and not hot({"exc": "ValueError"}, [10000])
    assert not hot({"ok": 12}, [10]) and not hot({"ok": True}, [1, 100])   # constants below 100 and booleans never count
    assert not hot({"ok": 100}, [])


def test_seeds_keep_the_shape_of_the_inputs_they_come_from():
    unit = real_unit("quote_order")
    seeds = search().mutate_seeds(unit.diff_inputs, search().spec_constants(unit), random.Random("y"), 300)
    assert len(seeds) == 300 and len({json.dumps(s, sort_keys=True) for s in seeds}) > 100
    kinds = [{type(i["args"][k]) for i in unit.diff_inputs} for k in range(len(unit.params))]
    for s in seeds:
        assert len(s["args"]) == len(unit.params) and all(type(a) in kinds[k] for k, a in enumerate(s["args"]))


def test_the_specification_numbers_come_with_the_unit():
    unit = real_unit("delivery_fee")
    assert {10000, 15000, 500, 1.2} <= set(unit.spec_numbers) and unit.spec_numbers == tuple(sorted(set(unit.spec_numbers)))


def test_a_job_that_fails_is_left_out_and_never_read_as_a_difference():
    unit = real_unit("quote_order", agreeing=True)
    broken = "def quote_order(:\n    pass\n"  # does not even load
    res = search().find_splitting_inputs(EX, unit, [rep("quote_order", REF, "fa", 0), rep("quote_order", broken, "fb", 1)])
    assert res.ran and res.found == [] and res.skipped > 0 and not res.timed_out


# ---- never a hidden suite --------------------------------------------------------------------------------------------------------------------
def test_the_search_never_opens_a_path_with_hidden_in_it_and_its_source_never_names_one(monkeypatch):
    seen = []
    real_open = builtins.open

    def spy(file, *a, **k):
        seen.append(str(file))
        return real_open(file, *a, **k)
    monkeypatch.setattr(builtins, "open", spy)
    monkeypatch.setattr(io, "open", spy)
    unit = real_unit("quote_order", agreeing=True)
    search().find_splitting_inputs(EX, unit, [rep("quote_order", REF, "fa", 0), rep("quote_order", LITERAL, "fb", 1)])
    assert not [s for s in seen if "hidden" in s.lower()]
    assert "hidden" not in Path(search().__file__).read_text(encoding="utf-8").lower()


# ---- inside the pipeline -------------------------------------------------------------------------------------------------------------------
def models_for(*codes):
    return Scripted({f: c for f, c in zip(("fa", "fb", "fc"), codes, strict=False)})


def feat(**kw):
    return Features(**{"n_candidates": 3, **kw})


def test_by_default_the_pipeline_is_unchanged_and_with_the_search_a_hidden_disagreement_becomes_visible():
    unit = real_unit("quote_order", agreeing=True)
    off = build_unit(unit, models_for(REF, LITERAL, REF), POOL, EX, feat())
    assert off.state == "VERIFIED" and off.selection_state == "agreed" and off.split_search == {}
    on = build_unit(unit, models_for(REF, LITERAL, REF), POOL, EX, feat(split_search_inputs=1500))
    assert on.selection_state == "majority" and on.state == "VERIFIED" and on.code == REF  # the two that behave alike win, and the odd one out is on record
    assert on.split_search["ran"] is True and on.split_search["found"] >= 1 and on.split_search["state_before"] == "agreed"


def test_two_candidates_that_the_search_splits_reach_the_existing_split_machinery():
    unit = real_unit("quote_order", agreeing=True)
    rec = build_unit(unit, models_for(REF, LITERAL), POOL, EX, feat(n_candidates=2, split_search_inputs=1500))
    assert rec.split_search["state_before"] == "agreed" and rec.split_search["state_after"] == "split" and rec.split_search["found"] >= 1
    assert rec.divergence and rec.repairs and rec.selection_state != "agreed"   # the escalation / repair machinery acted, with the disagreement on record
    plain = build_unit(unit, models_for(REF, LITERAL), POOL, EX, feat(n_candidates=2))
    assert plain.selection_state == "agreed" and plain.state == "VERIFIED" and plain.repairs == []  # without the search the pair went through, whichever was wrong


def test_one_passing_candidate_does_not_run_the_search():
    unit = real_unit("quote_order", agreeing=True)
    broken = "def quote_order(*a, **k):\n    raise RuntimeError('no')\n"
    one = build_unit(unit, models_for(REF, broken, broken), POOL, EX, feat(split_search_inputs=1500))
    assert one.n_pass == 1 and one.state == "VERIFIED" and one.split_search == {}


def test_the_search_is_configured_from_the_parameters_and_is_on_in_the_default_ones():
    f = Features.from_params(P)
    assert f.split_search_inputs == 1500 and f.split_search_found == 20 and f.split_search_deadline_s == 30.0 and isinstance(f.split_search_seed, int)
    assert Features().split_search_inputs == 0                      # a bare Features() keeps the old behaviour
    p = copy.deepcopy(P)
    p["phase2"]["differential"]["split_search"] = {"max_inputs": 0}
    assert Features.from_params(p).split_search_inputs == 0
    q = copy.deepcopy(P)
    del q["phase2"]["differential"]["split_search"]
    assert Features.from_params(q).split_search_inputs == 0


def test_the_unit_report_and_the_pilot_row_carry_what_the_search_did(tmp_path):
    from test_wip1113_paid_trio import Net, run_solve
    from test_wip1114_selection_gap import pilot

    from hvp.ame.client import SpendTracker
    code, rep = run_solve(tmp_path / "solve", Net(), SpendTracker(0.5))
    ss = rep["split_search"]
    assert rep["state"] == "VERIFIED" and ss["ran"] is True and ss["state_before"] == "agreed" and ss["found"] == 0 and ss["skipped_jobs"] == 0 and ss["inputs"] == []
    (tmp_path / "pilot").mkdir()
    rows, cfg, md = pilot(tmp_path / "pilot", ["[S3]"])
    assert rows[0]["split_found"] == 0 and rows[0]["selection"] == "agreed"
