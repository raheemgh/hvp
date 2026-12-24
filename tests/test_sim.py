"""Tests of the experiment machinery itself: data integrity, no leakage, fault-model sanity, analysis maths."""
import json
import random

import pytest

from hvp.core.canon import canonical_json
from hvp.core.config import load_params
from hvp.sim.analysis import pareto, policy_eval, run_level, wilson
from hvp.sim.build_data import DATA
from hvp.sim.mutate import mutants
from hvp.sim.tasks import TASKS

pytestmark = pytest.mark.skipif(not DATA.exists(), reason="run build_data first")


def _norm(x):
    return json.loads(json.dumps(x))


def _run_ref(code, fn, args):
    ns: dict = {}
    exec(compile(code, "ref", "exec"), ns)  # trusted: our own reference solutions and our own mutants
    try:
        return {"ok": _norm(ns[fn](*args))}
    except Exception as e:  # noqa: BLE001
        return {"exc": type(e).__name__}


def test_wilson_interval_known_values():
    lo, hi = wilson(50, 100)
    assert 0.40 < lo < 0.41 and 0.59 < hi < 0.60
    assert wilson(0, 0)[0] != wilson(0, 0)[0]  # nan
    lo, hi = wilson(0, 50)
    assert lo == 0.0 and hi < 0.08


def test_pareto_front_is_non_dominated():
    pts = [{"silent": 0.05, "warn": 0.0}, {"silent": 0.02, "warn": 0.2}, {"silent": 0.03, "warn": 0.3}, {"silent": 0.02, "warn": 0.1}]
    front = pareto(pts)
    assert [(p["silent"], p["warn"]) for p in front] == [(0.05, 0.0), (0.02, 0.1)]


def test_mutation_operators_produce_valid_distinct_python():
    src = "def f(a, b):\n    if a < b and not b == 3:\n        return a + b * 2\n    return -1\n"
    ms = mutants(src)
    assert len(ms) >= 10 and len({c for _, c in ms}) == len(ms)
    for _, code in ms:
        compile(code, "m", "exec")
        assert code != src


def test_data_integrity_and_no_leakage():
    raw = json.loads(DATA.read_text())["tasks"]
    assert set(raw) == {t.id for t in TASKS}
    for t in TASKS:
        d = raw[t.id]
        keys = [canonical_json(a) for a in d["universe"]]
        assert len(keys) == len(set(keys))
        hidden = {keys[i] for i in d["hidden_idx"]}
        diff = {canonical_json(a) for a in d["diff"]}
        assert hidden.isdisjoint(diff), t.id  # differential/fuzz inputs never coincide with the hidden suite
        assert all(canonical_json(a) in hidden for a in d["golden"])  # user examples are a subset of the hidden suite
        assert len(d["diff"]) >= 100 and len(d["hidden_idx"]) >= 30
        assert any(m["killed_hidden"] for m in d["mutants"])


def test_stored_outputs_match_independent_in_process_execution():
    """The sandbox-produced data is consistent with a second, independent execution path (sampled)."""
    raw = json.loads(DATA.read_text())["tasks"]
    rnd = random.Random(3)
    checked = 0
    for t in TASKS:
        d = raw[t.id]
        for i in rnd.sample(range(len(d["universe"])), 12):
            assert _run_ref(t.ref, t.fn, d["universe"][i]) == d["ref_outs"][i], (t.id, i)
            checked += 1
        for m in rnd.sample(d["mutants"], min(3, len(d["mutants"]))):
            for i in rnd.sample(range(len(d["universe"])), 8):
                assert _run_ref(m["code"], t.fn, d["universe"][i]) == m["outs"][i], (t.id, m["desc"], i)
                checked += 1
    assert checked > 400


def test_common_random_numbers_and_error_correlation():
    from hvp.sim.faultinject import BY_ID, Data, SimParams, TrialModel, ref_code
    data = Data()
    td = BY_ID["chunk_message"]
    sp0, sp9 = SimParams(rho_event=0.0, rho_mut=0.0), SimParams(rho_event=0.95, rho_mut=0.95)

    def gens(sp, seed):
        m = TrialModel(td, data, sp, seed)
        return [m.generate(None, f, "from_spec", 0) for f in ("f1", "f2", "f3")]  # type: ignore[arg-type]

    assert gens(sp0, "s1") == gens(sp0, "s1")  # same draws -> identical (paired design)
    joint = {0.0: 0, 0.95: 0}
    for rho, sp in ((0.0, sp0), (0.95, sp9)):
        for n in range(400):
            g = gens(sp, f"t{n}")
            joint[rho] += sum(c != ref_code(td) for c in g) == 3  # all three families wrong on the same trial
    assert joint[0.95] > 3 * joint[0.0]  # copula correlation really correlates failures


def test_run_level_is_deterministic_and_respects_verdict_rules():
    from hvp.sim.faultinject import TrialResult
    P = load_params()
    rows = [TrialResult("t", "H", True, i % 7 != 0, False, "VERIFIED", 5, False,
                        {"n_pass": 3, "diff_dis": i % 11 == 0, "agreed": True, "same_family_only": False, "repairs": 0, "flaky": 0,
                         "difficulty": 0.4, "tests_state": "trusted", "selection": "agreed", "known_failing": 0}) for i in range(200)]
    a = run_level(rows, P, 3, "v1.2", P["phase3"]["flagging"], n_runs=300)
    b = run_level(rows, P, 3, "v1.2", P["phase3"]["flagging"], n_runs=300)
    assert a == b and abs(sum(a[s] for s in ("SHIP", "SHIP_WARN", "ESCALATE", "BLOCK") if s in a) - 1) < 1e-9
    m = policy_eval(rows, P, {"diff_disagreement": True})
    assert 0 <= m["silent"] <= m["wrong"] <= 1 and m["warn"] > 0


def test_normalised_reference_is_behaviourally_identical_to_the_original():
    """The experiment uses ast.unparse(reference) so reference and mutants share one formatting (no length/format leakage)."""
    from hvp.sim.faultinject import ref_code
    raw = json.loads(DATA.read_text())["tasks"]
    rnd = random.Random(9)
    for t in TASKS:
        d = raw[t.id]
        for i in rnd.sample(range(len(d["universe"])), 25):
            assert _run_ref(ref_code(t), t.fn, d["universe"][i]) == d["ref_outs"][i], (t.id, i)
        assert ref_code(t) != t.ref or t.ref.endswith("\n")


def test_unparse_normal_form_removes_the_length_signal_between_reference_and_equivalent_code():
    from hvp.sim.faultinject import ref_code
    for t in TASKS:
        import ast
        assert ast.unparse(ast.parse(ref_code(t))) + "\n" == ref_code(t)  # idempotent: same normal form as every mutant
