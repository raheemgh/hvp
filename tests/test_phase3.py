"""Risk score, flagging and verdict (spec 04 section 4) - v1.1 reference behaviour and the CR-006 fix."""
import pytest

from hvp.core.config import load_params
from hvp.phase2.pipeline import UnitRecord
from hvp.phase3.risk import decide, flag_reasons, risk

P = load_params()  # v1.2 calibrated defaults
# the first CR-006 proposal (before empirical calibration): every evidence gap flags on its own
P_INIT = load_params(override={"phase3": {"thr_unit": 0.5, "flagging": {"single_pass": True, "diff_disagreement": True, "repaired_min": 1,
                                                                        "hard_difficulty": 0.75, "tests_disputed": True}}})
W = P["phase3"]["risk_weights"]


def rec(uid="u", d=0.5, n_pass=3, diff=False, repairs=0, tests="trusted", **kw):
    r = UnitRecord(uid, state="VERIFIED", difficulty=d, n_pass=n_pass, diff_dis=diff, tests_state=tests, **kw)
    r.repairs = [{"rung": "alt_free", "passed": True}] * repairs
    return r


@pytest.mark.parametrize("kw,expected", [
    (dict(d=0.3), 0.135), (dict(d=0.5), 0.225), (dict(d=0.8), 0.36),
    (dict(d=0.5, n_pass=1), 0.425), (dict(d=0.5, diff=True), 0.425),
    (dict(d=0.5, n_pass=1, repairs=1), 0.525), (dict(d=0.5, n_pass=1, diff=True, repairs=2), 0.825),
])
def test_risk_terms(kw, expected):
    assert risk(rec(**kw), W) == pytest.approx(expected)
    assert risk(rec(d=0.5, tests="oracle_suspect"), W) == pytest.approx(0.425)
    assert risk(rec(d=0.5), W, {"novel": True}) == pytest.approx(0.525)
    assert risk(rec(d=0.5), W, {"plan_dispute": True}) == pytest.approx(0.375)


def test_repairs_term_is_capped_at_three():
    assert risk(rec(d=0, repairs=9, n_pass=3), W) == pytest.approx(0.3)


def test_v11_misses_evidence_gaps_v12_flags_them():
    """The measured defect that motivated CR-006."""
    for kw, reason in [(dict(d=0.8), "hard_unit"), (dict(d=0.5, n_pass=1), "single_pass"), (dict(d=0.5, diff=True), "differential_disagreement")]:
        r = rec(**kw)
        s = risk(r, W)
        assert flag_reasons(r, s, P_INIT["phase3"], "v1.1", n_units=3, rank=0) == []  # unflagged in v1.1
        assert reason in flag_reasons(r, s, P_INIT["phase3"], "v1.2", n_units=3, rank=0)
    assert flag_reasons(rec(d=0.2), risk(rec(d=0.2), W), P_INIT["phase3"], "v1.2", 3, 0) == []  # a clean easy unit stays clean


def test_calibrated_defaults_flag_only_what_has_measured_lift():
    """Fault-injection calibration: single_pass / hard / disputed alone do not flag; differential disagreement does."""
    f = lambda r: flag_reasons(r, risk(r, W), P["phase3"], "v1.2", 3, 0)  # noqa: E731
    assert f(rec(d=0.8)) == [] and f(rec(d=0.5, n_pass=1)) == [] and f(rec(d=0.2, tests="disputed")) == []
    assert "differential_disagreement" in f(rec(d=0.5, diff=True))
    assert "same_family_agreement" in f(rec(d=0.2, same_family_only=True))


def test_flag_toggles_are_configurable():
    p3 = {**P_INIT["phase3"], "flagging": {"single_pass": False, "hard_difficulty": None, "repaired_min": 0}}
    r = rec(d=0.6, n_pass=1)  # risk 0.47 < thr_unit, so only the toggled rules could flag it
    assert flag_reasons(r, risk(r, W), p3, "v1.2", 3, 0) == []
    assert "single_pass" in flag_reasons(r, risk(r, W), P_INIT["phase3"], "v1.2", 3, 0)


def test_monolithic_and_llm_only_oracle_always_flag():
    for kw in (dict(monolithic=True), dict(oracle_llm_only=True)):
        r = rec(d=0.1, **kw)
        assert flag_reasons(r, risk(r, W), P["phase3"], "v1.1", 1, 0)


def test_top_k_only_from_min_units():
    recs = {f"u{i}": rec(f"u{i}", d=0.3 + i * 0.01) for i in range(8)}
    v = decide(recs, P, "v1.1")
    assert sum("top_k" in w for w in v.flagged.values()) == 2  # ceil(0.25 * 8)
    small = {f"u{i}": rec(f"u{i}", d=0.3) for i in range(5)}
    assert decide(small, P, "v1.1").flagged == {}


def test_verdict_table():
    clean = {"a": rec("a", d=0.2), "b": rec("b", d=0.3)}
    assert decide(clean, P).state == "SHIP" and decide(clean, P).flagged == {}
    warn = {"a": rec("a", d=0.2), "b": rec("b", d=0.5, diff=True)}
    v = decide(warn, P)
    assert v.state == "SHIP_WARN" and list(v.flagged) == ["b"]
    hot = {"a": rec("a", d=0.8, n_pass=1, diff=True, repairs=2)}
    assert decide(hot, P).state == "ESCALATE" and decide(hot, P).run_risk >= P["phase3"]["thr_run"]
    blocked = {"a": rec("a"), "b": UnitRecord("b", state="FAILED")}
    v = decide(blocked, P)
    assert v.state == "BLOCK" and v.partial and v.failed_units == ["b"]
    assert decide({"a": UnitRecord("a", state="ESCALATED")}, P).state == "BLOCK"


def test_ship_never_has_flagged_unit_and_warn_lists_them():
    import random
    rnd = random.Random(7)
    for _ in range(200):
        recs = {f"u{i}": rec(f"u{i}", d=rnd.random(), n_pass=rnd.choice([1, 2, 3]), diff=rnd.random() < 0.2, repairs=rnd.choice([0, 0, 1])) for i in range(rnd.randint(1, 8))}
        for pol in ("v1.1", "v1.2"):
            v = decide(recs, P, pol)
            if v.state == "SHIP":
                assert v.flagged == {}
            if v.state == "SHIP_WARN":
                assert v.flagged


def test_disputed_tests_flag_in_v12_only():
    r = rec(d=0.2, tests="disputed")
    assert "tests_disputed" in flag_reasons(r, risk(r, W), P_INIT["phase3"], "v1.2", 3, 0)  # toggle on
    assert flag_reasons(r, risk(r, W), P_INIT["phase3"], "v1.1", 3, 0) == []
    assert flag_reasons(r, risk(r, W), P["phase3"], "v1.2", 3, 0) == []  # calibrated default: no measured lift -> off


def test_known_failing_tests_always_flag_and_raise_risk():
    r = rec(d=0.2, tests="unsatisfied")
    r.known_failing = ["g1"]
    assert "known_failing_tests" in flag_reasons(r, risk(r, W), P["phase3"], "v1.2", 3, 0)
    assert risk(r, W) == pytest.approx(0.09 + 0.2)


def test_flaky_flag_needs_widespread_flakiness():
    """Found by the flaky_environment sweep: flagging ANY flaky test flagged 88% of units at 5% environment noise."""
    few = rec(d=0.2)
    few.flaky_tests, few.n_cases = ["t1"], 12
    many = rec(d=0.2)
    many.flaky_tests, many.n_cases = ["t1", "t2", "t3"], 12
    assert flag_reasons(few, risk(few, W), P["phase3"], "v1.2", 3, 0) == []
    assert "flaky_tests" in flag_reasons(many, risk(many, W), P["phase3"], "v1.2", 3, 0)
