"""Acceptance criteria of spec 03 section 13 plus the CR-006..CR-008 behaviours, using scripted models."""
import pytest
from helpers import BUGGY, GOOD, Scripted, add_unit, needs_node

from hvp.phase2.differential import select
from hvp.phase2.gates import GateRunner
from hvp.phase2.models import TRUNCATED_MARKER, Candidate, Case, Pool
from hvp.phase2.oracle import author_tests, suspect_tests
from hvp.phase2.pipeline import BudgetExceeded, CallBudget, Features, FrozenError, build_project, build_unit
from hvp.prompts import templates
from hvp.runner.executor import Executor

POOL = Pool(families=["fa", "fb", "fc"], strong_family="fa")
EX = Executor()


def feat(**kw):
    return Features(**{"n_candidates": 3, **kw})


def cand(fam, code, i=0, lang="python"):
    return Candidate(f"c{i}-{fam}", fam, "from_spec", "m", code, lang)


# ---- criterion 1: syntax error never reaches acceptance --------------------------------------------------------
def test_syntax_error_never_reaches_acceptance():
    rep = GateRunner(EX).run_all(add_unit(), cand("fa", "def add(a, b)\n    return a + b\n"))
    assert rep.failed_gate == "parse" and [g.name for g in rep.gates] == ["parse"]


# ---- criterion 2: import outside allowlist fails lint_types --------------------------------------------------------
def test_import_outside_allowlist_fails_lint():
    rep = GateRunner(EX).run_all(add_unit(), cand("fa", "import requests\n" + GOOD))
    assert rep.failed_gate == "lint_types" and rep.gates[-1].info["modules"] == ["requests"]


def test_undefined_name_fails_lint_and_forbidden_calls_fail_sast():
    assert GateRunner(EX).run_all(add_unit(), cand("fa", "def add(a, b):\n    return a + c\n")).failed_gate == "lint_types"
    assert GateRunner(EX).run_all(add_unit(), cand("fa", "def add(a, b):\n    return eval('a+b')\n")).failed_gate == "sast_secrets"
    assert GateRunner(EX).run_all(add_unit(), cand("fa", "K = 'sk-abcdefghijklmnop1234'\n" + GOOD)).failed_gate == "sast_secrets"


def test_lint_gate_calls_ruff_by_absolute_path(monkeypatch):
    """Regression: ruff installed only inside a venv was 'not found' on the job's stripped PATH, so the gate silently
    passed everything (undefined names included). The gate must call the path the parent resolved."""
    import shutil
    if shutil.which("ruff") is None:
        pytest.skip("ruff is not installed")
    ex = Executor()
    seen: list[str] = []
    limits: list = []
    real = ex.sandbox.run

    def spy(files, argv, *a, **k):
        seen.append(argv[0])
        limits.append(a[0] if a else k.get("limits"))
        return real(files, argv, *a, **k)

    monkeypatch.setattr(ex.sandbox, "run", spy)
    r = GateRunner(ex).lint_types(add_unit(), cand("fa", "def add(a, b):\n    return a + c\n"))
    assert seen and seen[0].startswith("/") and not r.passed and r.info["codes"] == ["F821"]
    # ruff is multi-threaded: under the sandbox's 512 MB address-space cap it crashed on a 12-thread CPU ("Ruff crashed"), which
    # silently disabled the lint gate on the real machine (a 1-CPU test box never shows it)
    assert limits[0].limit_as is False


def test_lint_gate_records_its_absence_instead_of_hiding_it(monkeypatch):
    import hvp.phase2.gates as gates_mod
    ex = Executor()
    monkeypatch.setattr(gates_mod, "_ruff_available", lambda: False)
    r = GateRunner(ex).lint_types(add_unit(), cand("fa", GOOD))
    assert r.passed and r.info["lint"] == "unavailable" and "not installed" in ex.static_cache["lint_unavailable"]
    # ruff exists but cannot run inside the job: still recorded, never cached as a pass
    ex2 = Executor()
    monkeypatch.setattr(gates_mod, "_ruff_available", lambda: True)
    monkeypatch.setattr(gates_mod, "resolve_tool", lambda name: "/nonexistent/ruff")
    r2 = GateRunner(ex2).lint_types(add_unit(), cand("fa", "def add(a, b):\n    return a + c\n"))
    assert r2.passed and r2.info["lint"] == "unavailable" and ex2.static_cache["lint_unavailable"]
    assert not ex2.static_cache.get("lint")


def test_resolve_tool_gives_absolute_paths_and_falls_back_to_the_bare_name():
    from hvp.runner.sandbox import resolve_tool
    assert resolve_tool("python3").startswith("/")
    assert resolve_tool("definitely-not-a-real-tool-xyz") == "definitely-not-a-real-tool-xyz"


def test_secret_scan_does_not_reject_a_variable_named_token_but_still_rejects_literals():
    """Regression: `token = parts[0]` (a parser's loop variable) was flagged as a secret, so a correct candidate could
    never pass `sast_secrets`."""
    ok = "def add(a, b):\n    parts = [a, b]\n    token = parts[0]\n    return token + parts[1]\n"
    assert GateRunner(EX).sast_secrets(add_unit(), cand("fa", ok)).passed
    assert GateRunner(EX).run_all(add_unit(), cand("fa", ok)).failed_gate is None
    bad = 'def add(a, b):\n    password = "hunter2hunter2"\n    return a + b\n'
    assert not GateRunner(EX).sast_secrets(add_unit(), cand("fa", bad)).passed
    js = 'function add(a, b) {\n  const token = "abcd1234efgh5678";\n  return a + b;\n}\nmodule.exports = { add };\n'
    assert not GateRunner(EX).sast_secrets(add_unit(), cand("fa", js, lang="javascript")).passed


def test_acceptance_and_vote_share_one_definition_of_same_output():
    """Regression: acceptance used == (True == 1 == 1.0) while the vote hashed canonical JSON (three different values),
    so two candidates that both passed acceptance could be reported as a 'split' only because one returned 3.0 not 3."""
    unit = add_unit()
    as_float = "def add(a, b):\n    return float(a + b)\n"
    ra, rb = GateRunner(EX).run_all(unit, cand("fa", GOOD, 0)), GateRunner(EX).run_all(unit, cand("fb", as_float, 1))
    assert ra.passed and rb.passed  # an integral float equals the int
    sel = select(EX, unit, [ra, rb], POOL, unit.diff_inputs)
    assert sel.state == "agreed" and sel.chosen is not None and len(sel.groups) == 1 and sel.diverging_inputs == []
    # but bool is not a number: returning True where the example says 1 is a failure, not a pass
    unit2 = add_unit(acceptance=[Case("t1", {"args": [1, 1]}, {"ok": 1})])
    assert GateRunner(EX).run_all(unit2, cand("fa", "def add(a, b):\n    return a == b\n")).failed_gate == "acceptance"


def test_dual_writers_do_not_agree_that_true_is_one():
    def writer(unit, family, inputs):
        return [({"args": [1, 1]}, {"w1": {"ok": 1}, "w2": {"ok": True}, "w3": {"ok": 2}}[family])]

    cases, stats = author_tests(add_unit(), ["w1", "w2", "w3"], writer)
    assert cases == [] and stats["dropped"] == 1 and stats["agreed"] == 0


def test_signature_gate():
    assert GateRunner(EX).run_all(add_unit(), cand("fa", "def add(x, y):\n    return x + y\n")).failed_gate == "signature"
    assert GateRunner(EX).run_all(add_unit(), cand("fa", "def plus(a, b):\n    return a + b\n")).failed_gate == "signature"


# ---- criterion 3: differential detects behavioural difference that acceptance tests cannot see ------------------------
EDGE_DIFF = "def add(a, b):\n    if a < -2:\n        return 0\n    return a + b\n"


def test_differential_detects_difference_hidden_from_acceptance():
    g = GateRunner(EX)
    u = add_unit()
    reps = [g.run_all(u, cand("fa", GOOD, 0)), g.run_all(u, cand("fb", GOOD, 1)), g.run_all(u, cand("fc", EDGE_DIFF, 2))]
    assert all(r.passed for r in reps)  # all pass the 2 acceptance tests
    sel = select(EX, u, reps, POOL, u.diff_inputs)
    assert sel.state == "majority" and sel.diff_dis and not sel.agreed
    assert sel.chosen.cand.code == GOOD and sel.diverging_inputs


def test_selection_table():
    g, u = GateRunner(EX), add_unit()
    r = lambda fam, code, i: g.run_all(u, cand(fam, code, i))  # noqa: E731
    assert select(EX, u, [], POOL, u.diff_inputs).state == "none"
    assert select(EX, u, [r("fa", GOOD, 0)], POOL, u.diff_inputs).state == "single"
    two_diff = select(EX, u, [r("fa", GOOD, 0), r("fb", EDGE_DIFF, 1)], POOL, u.diff_inputs)
    assert two_diff.state == "split" and two_diff.chosen is None  # exactly 2 passers that differ -> no majority
    third = "def add(a, b):\n    if a > 2:\n        return 0\n    return a + b\n"
    all_diff = select(EX, u, [r("fa", GOOD, 0), r("fb", EDGE_DIFF, 1), r("fc", third, 2)], POOL, u.diff_inputs)
    assert all_diff.state == "split" and all_diff.chosen is None


def test_same_family_agreement_is_not_counted_as_agreed():  # CR-008
    g, u = GateRunner(EX), add_unit()
    reps = [g.run_all(u, cand("fa", GOOD, 0)), g.run_all(u, cand("fa", GOOD + "# v2\n", 1))]
    sel = select(EX, u, reps, POOL, u.diff_inputs)
    assert sel.state == "agreed" and not sel.agreed and sel.same_family_only
    sel_legacy = select(EX, u, reps, POOL, u.diff_inputs, require_distinct_families=False)
    assert sel_legacy.agreed


def test_tie_break_is_family_rank_not_shortest():  # CR-008
    g, u = GateRunner(EX), add_unit()
    short_bad_rank = "def add(a,b):return a+b\n"
    long_good_rank = "def add(a, b):\n    total = a + b\n    return total\n"
    reps = [g.run_all(u, cand("fc", short_bad_rank, 0)), g.run_all(u, cand("fa", long_good_rank, 1))]
    reps[0].static_score = reps[1].static_score = 0
    assert select(EX, u, reps, POOL, u.diff_inputs).chosen.cand.family == "fa"
    assert select(EX, u, reps, POOL, u.diff_inputs, tie_break="shortest").chosen.cand.family == "fc"  # legacy


# ---- criterion 4: a deliberately wrong oracle triggers oracle_suspect ----------------------------------------------
WRONG = Case("g1", {"args": [2, 2]}, {"ok": 5}, "llm_written")  # 2+2 != 5


def test_wrong_test_triggers_oracle_suspect_not_code_change():
    u = add_unit(generated=[WRONG])
    models = Scripted({"fa": GOOD, "fb": GOOD + "# b\n", "fc": GOOD + "# c\n"}, arbiter=("fix", Case("g1", {"args": [2, 2]}, {"ok": 4}, "llm_written")))
    rec = build_unit(u, models, POOL, EX, feat())
    assert rec.state == "VERIFIED" and rec.repairs == []  # tests fixed, code NOT bent toward the wrong test
    assert not any(c[0] == "repair" for c in models.calls) and ("arbitrate", "g1") in models.calls


def test_oracle_suspect_unresolved_escalates():
    u = add_unit(generated=[WRONG])
    models = Scripted({"fa": GOOD, "fb": GOOD + "# b\n", "fc": GOOD + "# c\n"}, arbiter=("unknown", None))
    rec = build_unit(u, models, POOL, EX, feat())
    assert rec.state == "ESCALATED" and rec.tests_state == "oracle_suspect"


def test_user_example_contradicted_by_independent_candidates_escalates_not_repaired():
    u = add_unit(acceptance=[Case("t1", {"args": [2, 2]}, {"ok": 5}, "golden")])
    models = Scripted({"fa": GOOD, "fb": GOOD + "# b\n", "fc": GOOD + "# c\n"}, arbiter=("unknown", None))
    rec = build_unit(u, models, POOL, EX, feat())
    assert rec.state == "ESCALATED" and not any(c[0] == "repair" for c in models.calls)  # v1.1 behaviour
    # CR-012: examples are authoritative -> no arbiter call; repair is tried first; the escalation says the example may be wrong
    models = Scripted({"fa": GOOD, "fb": GOOD + "# b\n", "fc": GOOD + "# c\n"}, arbiter=("fix", None))
    rec = build_unit(u, models, POOL, EX, feat(golden_authoritative=True))
    assert rec.state == "ESCALATED" and "possible_golden_error" in rec.note and not any(c[0] == "arbitrate" for c in models.calls)
    assert any(c[0] == "repair" for c in models.calls) and rec.golden_conflict


def test_fallback_delivers_best_golden_passing_candidate_flagged_not_blocked():  # CR-012
    """A wrong LLM-written test must not block code that passes every user example."""
    wrong = Case("g1", {"args": [2, 2]}, {"ok": 5}, "llm_written")
    u = add_unit(generated=[wrong])
    models = Scripted({"fa": GOOD, "fb": BUGGY, "fc": BUGGY}, arbiter=("keep", None))  # arbiter wrongly keeps the wrong test
    rec = build_unit(u, models, POOL, EX, feat())
    assert rec.state == "ESCALATED"  # v1.1: blocked although fa's code is correct
    rec = build_unit(u, models, POOL, EX, feat(fallback_best_golden=True))
    assert rec.state == "VERIFIED" and rec.selection_state == "fallback" and rec.tests_state == "unsatisfied"
    assert rec.known_failing == ["g1"] and rec.code == GOOD
    # but a candidate that fails a GOLDEN test is never delivered by the fallback
    g = add_unit(acceptance=[Case("t1", {"args": [1, 2]}, {"ok": 99}, "golden")])
    assert build_unit(g, Scripted({"fa": GOOD, "fb": GOOD, "fc": GOOD}), POOL, EX, feat(fallback_best_golden=True)).state != "VERIFIED"


def test_correlated_model_error_is_repaired_when_arbiter_confirms_the_test():
    """All families make the SAME mistake: indistinguishable from a wrong oracle without the arbiter (finding F-2)."""
    models = Scripted({"fa": BUGGY, "fb": BUGGY + "# b\n", "fc": BUGGY + "# c\n"}, repairs={"alt_free": GOOD}, arbiter=("keep", None))
    rec = build_unit(add_unit(), models, POOL, EX, feat())
    assert rec.state == "VERIFIED" and rec.repairs[0]["rung"] == "alt_free" and ("arbitrate", "t1") in models.calls
    models = Scripted({"fa": BUGGY, "fb": BUGGY + "# b\n", "fc": BUGGY + "# c\n"}, repairs={"alt_free": GOOD}, arbiter=("unknown", None))
    assert build_unit(add_unit(), models, POOL, EX, feat()).state == "ESCALATED"  # conservative when the arbiter cannot tell


def test_suspect_requires_two_families():
    g, u = GateRunner(EX), add_unit(generated=[WRONG])
    reps = [g.run_all(u, cand("fa", GOOD, 0)), g.run_all(u, cand("fa", GOOD + "#x\n", 1))]
    assert suspect_tests(EX, u, reps, u.diff_inputs) == []
    reps = [g.run_all(u, cand("fa", GOOD, 0)), g.run_all(u, cand("fb", GOOD + "#x\n", 1))]
    assert suspect_tests(EX, u, reps, u.diff_inputs) == ["g1"]


# ---- repair ladder -----------------------------------------------------------------------------------------------
def test_repair_ladder_stops_at_first_success():
    models = Scripted({"fa": BUGGY, "fb": BUGGY, "fc": BUGGY}, repairs={"alt_free": BUGGY, "strong_free": GOOD})
    rec = build_unit(add_unit(), models, POOL, EX, feat())
    assert rec.state == "VERIFIED" and [r["rung"] for r in rec.repairs] == ["alt_free", "strong_free"] and rec.repairs[-1]["passed"]
    assert rec.n_pass == 1 and rec.selection_state == "repaired"


def test_ladder_never_exceeds_length_and_claude_is_manual():
    models = Scripted({"fa": BUGGY, "fb": BUGGY, "fc": BUGGY})
    rec = build_unit(add_unit(), models, POOL, EX, feat())
    assert rec.state == "ESCALATED" and len(rec.repairs) == 2 and "Claude" in rec.note  # zero-budget pool: paid_mid skipped
    rec2 = build_unit(add_unit(), models, POOL, EX, feat(repair_ladder=("alt_free", "strong_free"), max_rungs=1))
    assert rec2.state == "FAILED" and len(rec2.repairs) == 1


def test_identical_failure_twice_forces_family_change():
    pool = Pool(families=["fa", "fb", "fc"], strong_family="fa", rungs_available=("alt_free", "strong_free", "paid_mid"))
    models = Scripted({"fa": BUGGY, "fb": BUGGY, "fc": BUGGY})
    rec = build_unit(add_unit(), models, pool, EX, feat(repair_ladder=("alt_free", "alt_free", "alt_free"), max_rungs=3))
    fams = [r["family"] for r in rec.repairs]
    assert len(fams) == 3 and len(set(fams)) >= 2 and all(a != b for a, b in zip(fams, fams[1:], strict=False))


# ---- truncated output, budget, n_pass signals --------------------------------------------------------------------
def test_truncated_output_is_regenerated_once():
    models = Scripted({("fa", 0): "def add(a, b):\n    return (a +", ("fa", 1): GOOD, "fb": GOOD, "fc": GOOD})
    rec = build_unit(add_unit(), models, POOL, EX, feat())
    assert rec.state == "VERIFIED" and rec.llm_calls == 4 and rec.n_pass == 3
    models = Scripted({"fa": "def add(a, b):\n    return (a +", "fb": "def add(", "fc": "x ="})
    rec = build_unit(add_unit(), models, POOL, EX, feat(repair_ladder=("claude",)))
    assert sum(1 for c in models.calls if c[0] == "gen") == 6  # 3 + exactly one regeneration each


def test_call_budget_is_respected():
    models = Scripted({"fa": BUGGY, "fb": BUGGY, "fc": BUGGY})
    b = CallBudget(4)
    rec = build_unit(add_unit(), models, POOL, EX, feat(), b)
    assert rec.state == "FAILED" and b.used <= 4 and "budget" in rec.note
    with pytest.raises(BudgetExceeded):
        CallBudget(1).use(2)


def test_signals_single_pass_and_clean_agreement():
    rec = build_unit(add_unit(), Scripted({"fa": GOOD, "fb": GOOD + "# b\n", "fc": BUGGY}), POOL, EX, feat())
    assert rec.state == "VERIFIED" and rec.n_pass == 2 and rec.agreed and not rec.diff_dis
    rec = build_unit(add_unit(), Scripted({"fa": GOOD, "fb": BUGGY, "fc": BUGGY}), POOL, EX, feat())
    assert rec.state == "VERIFIED" and rec.n_pass == 1


# ---- flaky tests (CR-007) -----------------------------------------------------------------------------------------
class FlakyOnce(Executor):
    """First evaluation of input [1,2] reports a wrong value; reruns are correct -> a flaky test environment."""

    def __init__(self):
        super().__init__()
        self.seen = 0

    def eval(self, lang, code, fn, inputs, case_timeout_s=2.0, use_cache=True, tag=""):
        r = super().eval(lang, code, fn, inputs, case_timeout_s, use_cache, tag)
        if use_cache and any(i == {"args": [1, 2]} for i in inputs) and self.seen == 0:
            self.seen = 1
            r.outs = [{"ok": 999} if i == {"args": [1, 2]} else o for i, o in zip(inputs, r.outs, strict=True)]
        return r


def test_flaky_test_is_quarantined_with_reruns_and_fails_without():
    c = cand("fa", GOOD)
    rep = GateRunner(FlakyOnce(), flaky_reruns=3).run_all(add_unit(), c)
    assert rep.passed and rep.flaky_tests == ["t1"]
    rep = GateRunner(FlakyOnce(), flaky_reruns=0).run_all(add_unit(), c)
    assert not rep.passed and rep.failed_tests == ["t1"]  # v1.1 behaviour: a flaky test condemns a correct candidate


# ---- frozen units / integration ---------------------------------------------------------------------------------------
def test_repairing_b_never_changes_frozen_a():
    a = add_unit(id="a")
    b = add_unit(id="b", deps=["a"])
    models = Scripted({"fa": GOOD, "fb": GOOD, "fc": GOOD})
    models_b = Scripted({"fa": BUGGY, "fb": BUGGY, "fc": BUGGY}, repairs={"alt_free": GOOD})

    class Router(Scripted):
        def generate(self, unit, family, strategy, attempt):
            return (models if unit.id == "a" else models_b).generate(unit, family, strategy, attempt)

        def repair(self, unit, code, packet, rung, family, attempt):
            return models_b.repair(unit, code, packet, rung, family, attempt)

    recs, store = build_project([a, b], Router({}), POOL, EX, feat())
    ha = store.hash_of("a")
    assert recs["b"].repairs and recs["b"].state == "VERIFIED" and store.hash_of("a") == ha
    with pytest.raises(FrozenError):
        store.freeze("a", BUGGY)


def test_dependency_cycle_rejected():
    from hvp.phase2.pipeline import levels
    with pytest.raises(ValueError):
        levels([add_unit(id="x", deps=["y"]), add_unit(id="y", deps=["x"])])


# ---- JavaScript path (CR-009) -------------------------------------------------------------------------------------------
@needs_node
def test_javascript_gates_end_to_end():
    from hvp.phase2.models import UnitSpec
    u = UnitSpec(id="jsadd", fn="add", params=["a", "b"], lang="javascript",
                 acceptance=[Case("t1", {"args": [1, 2]}, {"ok": 3})], diff_inputs=[{"args": [i, i + 1]} for i in range(5)])
    g = GateRunner(EX)
    ok = Candidate("j0", "fa", "from_spec", "m", "function add(a, b) { return a + b; }\nmodule.exports = { add };\n", "javascript")
    assert g.run_all(u, ok).passed
    assert g.run_all(u, Candidate("j1", "fb", "from_spec", "m", "function add(a, b) { return a + ; }\n", "javascript")).failed_gate == "parse"
    assert g.run_all(u, Candidate("j2", "fb", "from_spec", "m", "const fs = require('fs');\nfunction add(a, b) { return a + b; }\nmodule.exports = { add };\n", "javascript")).failed_gate == "sast_secrets"
    assert g.run_all(u, Candidate("j3", "fb", "from_spec", "m", "function add(a) { return a; }\nmodule.exports = { add };\n", "javascript")).failed_gate == "signature"
    wrong = Candidate("j4", "fb", "from_spec", "m", "function add(a, b) { return a - b; }\nmodule.exports = { add };\n", "javascript")
    assert g.run_all(u, wrong).failed_gate == "acceptance"
    models = Scripted({"fa": ok.code, "fb": ok.code + "// b\n", "fc": wrong.code})
    rec = build_unit(u, models, POOL, EX, feat())
    assert rec.state == "VERIFIED" and rec.lang == "javascript" and rec.n_pass == 2


# ---- dual-writer protocol --------------------------------------------------------------------------------------------
def test_dual_writer_drops_unresolvable_and_arbitrates():
    u = add_unit()

    def write(unit, fam, inputs):
        truth = lambda a, b: a + b  # noqa: E731
        if inputs is None:
            return [({"args": [1, 1]}, {"ok": 2}), ({"args": [2, 3]}, {"ok": 5})] if fam == "w1" else [({"args": [2, 3]}, {"ok": 5}), ({"args": [4, 4]}, {"ok": 8})]
        out = []
        for inp in inputs:
            a, b = inp["args"]
            exp = truth(a, b)
            if fam == "w1" and (a, b) == (4, 4):
                exp = 9  # w1 wrong on this input -> w3 arbitrates (agrees with w2)
            if fam == "w2" and (a, b) == (1, 1):
                exp = 3  # w2 wrong on this input -> w3 arbitrates (agrees with w1)
            if fam == "w3" and (a, b) == (2, 3):
                exp = 5
            out.append((inp, {"ok": exp}))
        return out

    cases, stats = author_tests(u, ["w1", "w2", "w3"], write)
    assert stats["agreed"] == 1 and stats["arbitrated"] == 2 and stats["dropped"] == 0
    assert all(c.expected == {"ok": c.input["args"][0] + c.input["args"][1]} for c in cases)
    with pytest.raises(ValueError):
        author_tests(u, ["w1", "w2"], write)


def test_quarantine_unresolved_generated_test_flags_instead_of_blocking():  # CR-011
    u = add_unit(generated=[WRONG])
    models = Scripted({"fa": GOOD, "fb": GOOD + "# b\n", "fc": GOOD + "# c\n"}, arbiter=("unknown", None))
    rec = build_unit(u, models, POOL, EX, feat(quarantine_unresolved=True))
    assert rec.state == "VERIFIED" and rec.tests_state == "disputed" and rec.repairs == []
    # the user's own example is never quarantined: it still escalates
    g = add_unit(acceptance=[Case("t1", {"args": [2, 2]}, {"ok": 5}, "golden")])
    assert build_unit(g, models, POOL, EX, feat(quarantine_unresolved=True)).state == "ESCALATED"


# ---- Fix 7: a repair that fails at an early gate must not replace the best candidate ----------------------------------
ALL_WRONG = "def add(a, b):\n    return 99\n"  # fails both examples
BROKEN = "def add(a, b):\n    return (a +"  # does not even parse


class RecordingRepairs(Scripted):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.repair_inputs: list[tuple[str, str]] = []

    def repair(self, unit, code, packet, rung, family, attempt):
        self.repair_inputs.append((rung, code))
        return super().repair(unit, code, packet, rung, family, attempt)


def test_failed_early_gate_in_repair_does_not_replace_the_best_candidate():
    """Regression: a repair attempt that failed parse/lint/signature counted as '0 failing tests', so it REPLACED the closest
    candidate (1 failing test) and the next rung was asked to repair broken code."""
    models = RecordingRepairs({"fa": BUGGY, "fb": ALL_WRONG, "fc": ALL_WRONG}, repairs={"alt_free": BROKEN, "strong_free": BUGGY})
    rec = build_unit(add_unit(), models, POOL, EX, feat())
    assert [c for _, c in models.repair_inputs] == [BUGGY, BUGGY]  # the closest candidate, both times (never the broken reply)
    assert rec.repairs[0]["gate"] == "parse" and rec.state in {"ESCALATED", "FAILED"}


def test_a_passing_split_candidate_is_never_displaced_by_a_broken_repair():
    # two passing candidates that disagree (split): base is a passing one; a broken repair must not replace it
    models = RecordingRepairs({"fa": GOOD, "fb": EDGE_DIFF}, repairs={"alt_free": BROKEN, "strong_free": BROKEN})
    rec = build_unit(add_unit(), models, POOL, EX, feat(n_candidates=2))
    assert rec.selection_state == "split" and [c for _, c in models.repair_inputs] == [GOOD, GOOD]


def test_acceptance_level_ties_still_prefer_the_newer_repair():
    # unchanged behaviour: among acceptance failures with equally many failing tests the newest attempt becomes the base
    newer = "def add(a, b):\n    return a * b\n"  # t1: 2 != 3 (fails), t2: 0 == 0 (passes) -> 1 failing test, like BUGGY
    models = RecordingRepairs({"fa": BUGGY, "fb": ALL_WRONG, "fc": ALL_WRONG}, repairs={"alt_free": newer, "strong_free": BUGGY})
    build_unit(add_unit(), models, POOL, EX, feat())
    assert [c for _, c in models.repair_inputs] == [BUGGY, newer]


# ---- Fix 8: an unresolved split carries the evidence needed to decide it -------------------------------------------------
def test_unresolved_split_escalates_with_the_diverging_behaviours():
    models = Scripted({"fa": GOOD, "fb": EDGE_DIFF})
    rec = build_unit(add_unit(), models, POOL, EX, feat(n_candidates=2, repair_ladder=("claude",)))
    assert rec.state == "ESCALATED" and rec.selection_state == "split" and rec.code is None
    dv = rec.divergence
    assert [b["label"] for b in dv["behaviours"]] == ["A", "B"] and {b["code"] for b in dv["behaviours"]} == {GOOD, EDGE_DIFF}
    assert dv["inputs"] and all(set(r["outputs"]) == {"A", "B"} and r["outputs"]["A"] != r["outputs"]["B"] for r in dv["inputs"])
    packet = templates.claude_packet(add_unit(), "add(a, b) returns the sum.", rec.best_code, rec.repairs, rec.last_failing, divergence=dv)
    assert "## Passing candidates that disagree" in packet and "SPEC_AMBIGUOUS" in packet and "A=" in packet and "B=" in packet
    assert "CODE_A" in packet and "CODE_B" in packet
    assert templates.claude_packet(add_unit(), "x", rec.best_code, rec.repairs, rec.last_failing) == templates.claude_packet(
        add_unit(), "x", rec.best_code, rec.repairs, rec.last_failing, divergence=None)  # no divergence -> the packet is unchanged
    assert "Passing candidates that disagree" not in templates.claude_packet(add_unit(), "x", GOOD, [], [])


def test_resolved_selections_carry_no_divergence_evidence():
    rec = build_unit(add_unit(), Scripted({"fa": GOOD, "fb": GOOD, "fc": EDGE_DIFF}), POOL, EX, feat())
    assert rec.selection_state == "majority" and rec.divergence == {}


# ---- Fix 9a: downstream verdicts reach the model transport ---------------------------------------------------------------
class Transport(Scripted):
    """Scripted models that also behave like LLMClient's transport side: every call has a lease; verdicts are recorded."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.last_lease: str | None = None
        self.n = 0
        self.verdicts: list[tuple[str, str | None, str]] = []

    def _lease(self):
        self.n += 1
        self.last_lease = f"L{self.n}"

    def generate(self, unit, family, strategy, attempt):
        code = super().generate(unit, family, strategy, attempt)
        self._lease()
        return code

    def repair(self, unit, code, packet, rung, family, attempt):
        out = super().repair(unit, code, packet, rung, family, attempt)
        self._lease()
        return out

    def feedback(self, cand, outcome):
        self.verdicts.append((cand.id, cand.lease, outcome))


def test_agreeing_candidates_are_all_reported_accepted():
    m = Transport({"fa": GOOD, "fb": GOOD, "fc": GOOD})
    assert build_unit(add_unit(), m, POOL, EX, feat()).state == "VERIFIED"
    assert m.verdicts == [("add#c0", "L1", "accepted"), ("add#c1", "L2", "accepted"), ("add#c2", "L3", "accepted")]


def test_gate_failures_and_vote_losers_are_reported_rejected():
    m = Transport({"fa": GOOD, "fb": GOOD, "fc": BUGGY})
    build_unit(add_unit(), m, POOL, EX, feat())
    assert dict((cid, o) for cid, _, o in m.verdicts) == {"add#c0": "accepted", "add#c1": "accepted", "add#c2": "rejected_by_gate"}
    m2 = Transport({"fa": GOOD, "fb": GOOD, "fc": EDGE_DIFF})  # passes every test but loses the differential vote
    build_unit(add_unit(), m2, POOL, EX, feat())
    assert dict((cid, o) for cid, _, o in m2.verdicts) == {"add#c0": "accepted", "add#c1": "accepted", "add#c2": "rejected_by_vote"}


def test_repair_candidates_are_reported_too_and_an_undecided_split_gets_no_verdict():
    m = Transport({"fa": BUGGY, "fb": BUGGY, "fc": BUGGY}, repairs={"alt_free": BUGGY, "strong_free": GOOD})
    assert build_unit(add_unit(), m, POOL, EX, feat()).selection_state == "repaired"
    assert [(c, o) for c, _, o in m.verdicts][-2:] == [("add#r1", "rejected_by_gate"), ("add#r2", "accepted")]
    assert all(lease for _, lease, _ in m.verdicts)  # every verdict names the lease that produced the candidate
    split = Transport({"fa": GOOD, "fb": EDGE_DIFF})
    build_unit(add_unit(), split, POOL, EX, feat(n_candidates=2, repair_ladder=("claude",)))
    assert split.verdicts == []  # the vote is undecided: neither accepted nor rejected


def test_truncated_first_attempt_is_reported_rejected_and_its_replacement_judged_on_its_own():
    m = Transport({("fa", 0): "def add(a, b):\n    return (a +", ("fa", 1): GOOD, "fb": GOOD, "fc": GOOD})
    build_unit(add_unit(), m, POOL, EX, feat())
    got = {cid: (lease, o) for cid, lease, o in m.verdicts}
    assert got["add#c0"][1] == "rejected_by_gate" and got["add#c0r"][1] == "accepted" and got["add#c0"][0] != got["add#c0r"][0]


def test_a_failing_feedback_channel_never_breaks_a_build():
    class Broken(Transport):
        def feedback(self, cand, outcome):
            raise RuntimeError("gateway down")

    rec = build_unit(add_unit(), Broken({"fa": GOOD, "fb": GOOD, "fc": GOOD}), POOL, EX, feat())
    assert rec.state == "VERIFIED" and rec.n_pass == 3


# ---- Fix 9b: a repairing model's TEST_WRONG dispute is adjudicated, not wasted -------------------------------------------
class Disputing(Scripted):
    """Repairs answer with a dispute (no code); arbitration verdicts come from a queue."""

    def __init__(self, gen, verdicts, dispute_ids=("g1",), **k):
        super().__init__(gen, **k)
        self.verdicts, self.dispute_ids, self.pending = list(verdicts), list(dispute_ids), []
        self.reported: list[tuple[str, str]] = []

    def repair(self, unit, code, packet, rung, family, attempt):
        self.calls.append(("repair", rung, family, str(attempt)))
        self.pending = [(cid, "the spec says otherwise") for cid in self.dispute_ids]
        return TRUNCATED_MARKER

    def arbitrate(self, unit, case):
        self.calls.append(("arbitrate", case.id))
        return self.verdicts.pop(0)

    def take_disputes(self, unit_id):
        out, self.pending = self.pending, []
        return out

    def feedback(self, cand, outcome):
        self.reported.append((cand.id, outcome))


WRONG_TEST = Case("g1", {"args": [2, 2]}, {"ok": 5}, "llm_written")  # 2 + 2 is not 5


def test_dispute_on_a_llm_written_test_is_arbitrated_and_a_corrected_test_verifies_the_code():
    fixed = Case("g1", {"args": [2, 2]}, {"ok": 4}, "llm_written")
    m = Disputing({"fa": GOOD, "fb": GOOD, "fc": GOOD}, [("keep", None), ("fix", fixed)])
    rec = build_unit(add_unit(generated=[WRONG_TEST]), m, POOL, EX, feat())
    assert rec.state == "VERIFIED" and rec.code == GOOD and rec.selection_state == "repaired"
    assert rec.repairs[0]["disputed"] == ["g1"] and [c for c in m.calls if c[0] == "arbitrate"] == [("arbitrate", "g1")] * 2
    assert all(cid != "add#r1" for cid, _ in m.reported)  # a dispute carries no code: it is not a candidate and gets no verdict


def test_unresolved_dispute_escalates_like_an_oracle_suspect():
    m = Disputing({"fa": GOOD, "fb": GOOD, "fc": GOOD}, [("keep", None), ("unknown", None)])
    rec = build_unit(add_unit(generated=[WRONG_TEST]), m, POOL, EX, feat())
    assert rec.state == "ESCALATED" and rec.note.startswith("oracle_suspect:") and rec.tests_state == "oracle_suspect"


def test_quarantined_dispute_flags_the_unit_instead_of_blocking_it():
    m = Disputing({"fa": GOOD, "fb": GOOD, "fc": GOOD}, [("keep", None), ("unknown", None)])
    rec = build_unit(add_unit(generated=[WRONG_TEST]), m, POOL, EX, feat(quarantine_unresolved=True))
    assert rec.state == "VERIFIED" and rec.tests_state == "disputed" and rec.code == GOOD


def test_dispute_of_a_golden_example_is_never_arbitrated_when_golden_is_authoritative():
    wrong_golden = [Case("t1", {"args": [1, 2]}, {"ok": 4}, "golden"), Case("t2", {"args": [0, 0]}, {"ok": 0}, "golden")]
    m = Disputing({"fa": GOOD, "fb": GOOD, "fc": GOOD}, [], dispute_ids=("t1",))
    rec = build_unit(add_unit(acceptance=wrong_golden), m, POOL, EX, feat(golden_authoritative=True))
    assert rec.state == "ESCALATED" and "possible_golden_error" in rec.note and rec.golden_conflict
    assert not [c for c in m.calls if c[0] == "arbitrate"]


def test_dispute_naming_an_unknown_test_is_ignored():
    m = Disputing({"fa": GOOD, "fb": GOOD, "fc": GOOD}, [("keep", None)], dispute_ids=("no-such-test",))
    rec = build_unit(add_unit(generated=[WRONG_TEST]), m, POOL, EX, feat())
    assert rec.state == "ESCALATED" and "disputed" not in rec.repairs[0] and [c for c in m.calls if c[0] == "arbitrate"] == [("arbitrate", "g1")]


def test_missing_node_is_reported_clearly_not_as_an_opaque_failure(monkeypatch):
    """Regression: without node installed every JavaScript job came back as 'JobFailed' with no hint why."""
    import shutil
    real = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: None if name == "node" else real(name, *a, **k))
    from hvp.phase2.models import UnitSpec
    u = UnitSpec(id="jsadd", fn="add", params=["a", "b"], lang="javascript", acceptance=[Case("t1", {"args": [1, 2]}, {"ok": 3})])
    js = Candidate("j0", "fa", "from_spec", "m", "function add(a, b) { return a + b; }\nmodule.exports = { add };\n", "javascript")
    rep = GateRunner(Executor()).run_all(u, js)
    assert rep.failed_gate == "parse" and "node is not installed" in next(g for g in rep.gates if g.name == "parse").info["error"]
    r = Executor().eval("javascript", js.code, "add", [{"args": [1, 2]}], use_cache=False)
    assert r.load_error == "node_not_installed" and r.job_failed is None
