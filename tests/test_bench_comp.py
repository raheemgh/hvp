"""wip11.19 / CR-054 (P7): the BOLTANE-COMP pack, offline. Six composite functions built from BOLTANE-ORDERS functions plus new interacting rules; references, hidden
suites (edge cases, seeded random inputs and the inputs the pipeline's directed search found), a decomposition into sub-functions and a glue, scripts to prepare a run, to
assemble delivered pieces and to run the bias test (other AI models against the reference). Nothing here calls a model: the pilot runs against a fake provider."""
import copy
import hashlib
import importlib.util
import json
import sys
import time
from pathlib import Path

import pytest
from helpers import Scripted
from test_solve_http import EX, fence
from test_wip1113_paid_trio import ENV, trio

from hvp.phase2.differential import select
from hvp.phase2.models import Candidate, CandReport, Pool
from hvp.phase2.pipeline import Features, build_unit
from hvp.pilot import run_pilot
from hvp.solve import load_task

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "bench" / "boltane_comp"
sys.path.insert(0, str(PACK))
import comp_tools as T  # noqa: E402
import comp_units as U  # noqa: E402


def script(name):
    spec = importlib.util.spec_from_file_location(f"comp_{name}", PACK / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


SRC = T.reference_source()
HIDDEN = {fn: json.loads((PACK / "hidden" / f"{fn}.hidden.json").read_text(encoding="utf-8")) for fn in U.ORDER}


def load(source):
    ns = {"__name__": "mut"}
    exec(compile(source, "mut", "exec"), ns)
    return ns


REF = load(SRC)


def run(ns, fn, args):
    try:
        return {"ok": ns[fn](*args)}
    except ValueError:
        return {"exc": "ValueError"}
    except Exception as e:  # a mutant may crash: that is a difference too
        return {"crash": type(e).__name__}


def mutant(fn, name):
    return next(m for m in U.MUTANTS[fn] if m["name"] == name)


# ---- the pack on disk ----------------------------------------------------------------------------------------------------------------------
def test_the_manifest_matches_every_file_of_the_pack():
    man = json.loads((PACK / "BENCH_MANIFEST.json").read_text(encoding="utf-8"))
    assert man["units"] == U.ORDER and len(man["files"]) >= 6 * 4
    for rel, digest in man["files"].items():
        assert hashlib.sha256((PACK / rel).read_bytes()).hexdigest() == digest, rel
    assert hashlib.sha256(SRC.encode()).hexdigest() == man["files"]["comp_reference.py"]


def test_the_builder_regenerates_one_composite_byte_for_byte_directed_search_included():
    build = script("build_comp")
    files = build.generate(only="hours_report", search=True)
    assert set(files) >= {"tasks/hours_report.task.json", "hidden/hours_report.hidden.json", "decomp/hours_report.glue.task.json", "decomp/hours_report.json"}
    for rel, text in files.items():
        assert (PACK / rel).read_text(encoding="utf-8") == text, rel


def test_the_reference_starts_with_a_verbatim_copy_of_the_orders_reference():
    orders = (ROOT / "bench" / "boltane_orders" / "reference.py").read_text(encoding="utf-8")
    body = orders[orders.index("import re"):orders.index("ALL = {f.__name__")].rstrip()
    assert body in SRC
    assert SRC.index("PART 2") > SRC.index(body[:40])


# ---- every task is a valid unit and the rules are covered -------------------------------------------------------------------------------------
@pytest.mark.parametrize("fn", U.ORDER)
def test_every_task_and_glue_task_loads_with_the_pipeline_loader(fn):
    for path in (PACK / "tasks" / f"{fn}.task.json", PACK / "decomp" / f"{fn}.glue.task.json"):
        unit, spec = load_task(json.loads(path.read_text(encoding="utf-8")))
        assert unit.fn == fn and unit.params == U.PARAMS[fn] and len(unit.acceptance) >= 6 and len(unit.spec_numbers) > 5 and spec
    unit, _ = load_task(json.loads((PACK / "decomp" / "subs" / "delivery_fee_m.task.json").read_text(encoding="utf-8")))
    assert unit.fn == "delivery_fee_m"


@pytest.mark.parametrize("fn", U.ORDER)
def test_every_composite_has_three_to_five_sub_functions_and_at_least_two_new_rules(fn):
    assert 3 <= len(U.SUBS[fn]) <= 5
    rules = [m["name"] for m in U.MUTANTS[fn] if m["name"].startswith("rule_")]
    assert len(rules) >= 2 and all(f"NEW RULE {r[5]}" in U.SPEC[fn] for r in rules)


@pytest.mark.parametrize("fn", U.ORDER)
def test_each_new_rule_has_a_golden_example_that_notices_when_the_rule_is_switched_off(fn):
    gold = U.GOLDEN[fn]
    ref = [run(REF, fn, a) for a in gold]
    for m in U.MUTANTS[fn]:
        if m["name"].startswith("rule_"):
            ns = load(U.apply_mutant(SRC, m))
            assert any(run(ns, fn, a) != r for a, r in zip(gold, ref, strict=True)), f"{fn}: no golden example needs {m['name']}"


@pytest.mark.parametrize("fn", U.ORDER)
def test_every_mutant_is_caught_by_the_hidden_suite(fn):
    ins = [i["args"] for i in HIDDEN[fn]["inputs"]]
    ref = [run(REF, fn, a) for a in ins]
    assert not any("crash" in r for r in ref)
    survivors = [m["name"] for m in U.MUTANTS[fn] if not any(run(load(U.apply_mutant(SRC, m)), fn, a) != r for a, r in zip(ins, ref, strict=True))]
    assert survivors == []


def test_the_directed_search_gave_the_hidden_suite_teeth_that_golden_and_random_inputs_lack():
    fn, name = "quote_v3", "member_threshold_one_late"  # free delivery one unit late: it hides behind a threshold on the total AFTER the redemption
    ns = load(U.apply_mutant(SRC, mutant(fn, name)))
    base = U.hidden_inputs(fn)
    assert not any(run(ns, fn, a) != run(REF, fn, a) for a in U.GOLDEN[fn] + base + U.extra_inputs(fn))
    ins = [i["args"] for i in HIDDEN[fn]["inputs"]]
    assert len(ins) > len(base)
    assert sum(1 for a in ins if run(ns, fn, a) != run(REF, fn, a)) >= 1


@pytest.mark.parametrize("fn", U.ORDER)
def test_the_hidden_suite_is_the_reference_output_and_never_a_visible_input(fn):
    h = HIDDEN[fn]
    assert all(run(REF, fn, i["args"]) == e for i, e in zip(h["inputs"], h["expected"], strict=True))
    task = json.loads((PACK / "tasks" / f"{fn}.task.json").read_text(encoding="utf-8"))
    visible = {repr(i["args"]) for i in task["extra_inputs"]} | {repr(g["args"]) for g in task["golden"]}
    assert not visible & {repr(i["args"]) for i in h["inputs"]}
    assert len(h["inputs"]) >= 150 and sum(1 for e in h["expected"] if "exc" in e) < 0.35 * len(h["inputs"])


def test_an_excluded_case_never_enters_a_hidden_suite(tmp_path, monkeypatch):
    build = script("build_comp")
    case = U.EDGE["slot_plan"][0]
    assert repr(case) in {repr(a) for a in U.hidden_inputs("slot_plan")}
    (tmp_path / "comp_exclusions.json").write_text(json.dumps({"slot_plan": [case]}))
    monkeypatch.setattr(build, "HERE", str(tmp_path))
    assert repr(case) not in {repr(a) for a in build.hidden_args("slot_plan", EX, search=False)}


# ---- the specifications ----------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("fn", U.ORDER)
def test_the_specification_carries_the_sub_function_rules_verbatim(fn):
    spec = U.SPEC[fn]
    for name in U.SUBS[fn]:
        if name in U.MODIFIED_SUBS:
            continue
        text = {"parse_item_line": U.OU.PARSE_RULES, "price_cart": U.OU.PRICE_RULES, "delivery_fee": U.OU.FEE_RULES, "is_open": U.OU.OPEN_RULES}.get(name, U.OU.SPEC[name])
        assert text in spec, f"{fn}: the rules of {name} are not verbatim in the spec"
    assert U.OU.FEE_RULES in U.SPEC["quote_v3"]  # the modified copy states its change as a NEW RULE on top of the verbatim delivery rules


def test_the_glue_specification_gives_the_helpers_as_code_and_not_as_rule_texts():
    for fn in U.ORDER:
        spec = T.glue_spec(fn)
        assert T.BEGIN in spec and T.END in spec and T.helper_block(fn) in spec and U.COMMON not in spec
        assert all(f"- {name}(" in spec for name in U.SUBS[fn]) and "NEW RULE" in spec
        assert U.OU.PARSE_RULES not in spec and U.OU.PRICE_RULES not in spec


# ---- invariants of the references, checked against the sub-functions' own semantics -----------------------------------------------------------
def test_hours_report_agrees_with_is_open_minute_by_minute_and_with_a_brute_force_longest_closed_stretch():
    checked = 0
    for i in HIDDEN["hours_report"]["inputs"]:
        hours, weekday, minute = i["args"]
        try:
            out = REF["hours_report"](hours, weekday, minute)
        except ValueError:
            continue
        opened = [REF["is_open"](hours, d, m) for d in range(7) for m in range(1440)]
        norm = out["normalized"]
        member = [any(s <= m < e for s, e in norm.get(str(d), [])) for d in range(7) for m in range(1440)]
        assert member == opened and out["weekly_minutes"] == sum(opened)
        if not any(opened):
            longest = 7 * 1440
        elif all(opened):
            longest = 0
        else:
            start = opened.index(True)
            rot = opened[start:] + opened[:start]
            longest = run_len = 0
            for v in rot:
                run_len = 0 if v else run_len + 1
                longest = max(longest, run_len)
        assert out["longest_closed"] == longest
        checked += 1
        if checked >= 25:
            break
    assert checked >= 20


def test_quote_v3_totals_obey_the_cash_rounding_and_the_redemption_limits():
    n = 0
    for i in HIDDEN["quote_v3"]["inputs"]:
        out = run(REF, "quote_v3", i["args"])
        if "ok" not in out or not out["ok"].get("ok"):
            continue
        r = out["ok"]
        assert r["total_due"] % 50 == 0 and -25 <= r["rounding"] <= 25 and r["delivery"] >= 0 and r["redeemed"] >= 0 and r["points_left"] >= 0
        assert r["total_due"] - r["rounding"] == r["subtotal"] - r["discount"] - r["redeemed"] + r["delivery"]
        assert r["redeemed"] <= (r["subtotal"] - r["discount"]) * 20 // 100
        assert i["args"][8] or r["redeemed"] == 0
        n += 1
    assert n > 100


def test_slot_plan_respects_the_lane_capacities_and_its_busy_windows_are_merged():
    n = 0
    for i in HIDDEN["slot_plan"]["inputs"]:
        out = run(REF, "slot_plan", i["args"])
        if "ok" not in out:
            continue
        orders, slot_minutes, capacity, min_gap, _w = i["args"]
        r = out["ok"]
        assert len(r["slots"]) + len(r["dropped"]) == len(orders)
        kept = [orders[k] for k in range(len(orders)) if k not in set(r["dropped"])]
        assert [s[0] for s in r["slots"]] == [o[0] for o in kept] and all(s[1] >= o[1] and s[1] % slot_minutes == 0 for s, o in zip(r["slots"], kept, strict=True))
        for lane_cap, is_express in ((1, True), (capacity, False)):
            per = {}
            for s in r["slots"]:
                if s[0].startswith("x-") == is_express:
                    per[s[1]] = per.get(s[1], 0) + 1
            assert all(c <= lane_cap for c in per.values())
        assert all(a[1] + min_gap < b[0] for a, b in zip(r["busy"], r["busy"][1:], strict=False)) and all(0 <= s < e <= 1440 for s, e in r["busy"])
        n += 1
    assert n > 100


def test_refund_quote_balances_and_a_full_return_before_delivery_gives_the_fee_back():
    seen_negative = seen_full = 0
    for i in HIDDEN["refund_quote"]["inputs"]:
        out = run(REF, "refund_quote", i["args"])
        if "ok" not in out:
            continue
        r = out["ok"]
        assert r["refund_total"] == r["goods_refund"] + r["delivery_refund"] and r["goods_refund"] >= 0 and r["points_clawback"] >= 0
        lines, _prices, _c, dist, hour, member, returned, delivered = i["args"]
        if i["args"][7] is False and sum(q for _, q in lines) == sum(q for _, q in returned):
            assert r["delivery_refund"] == REF["delivery_fee"](dist, REF["price_cart"](lines, i["args"][1], i["args"][2], 15)["total"], hour, member)
            seen_full += 1
        seen_negative += r["delivery_refund"] < 0
    assert seen_negative >= 1 and seen_full >= 1  # the hidden suite does contain the "owes the difference" case and the full return


# ---- decomposition: glue, assembly, preparation ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("fn", U.ORDER)
def test_the_reference_glue_with_reference_helpers_assembles_back_to_the_reference(fn):
    assemble = script("assemble_comp")
    code = T.assemble(fn, assemble.reference_glue(fn), {})
    ns = load(code)
    assert T.given_block_intact(fn, assemble.reference_glue(fn))
    ins = [i["args"] for i in HIDDEN[fn]["inputs"]][:60]
    assert all(run(ns, fn, a) == run(REF, fn, a) for a in ins)


def test_assemble_scores_perfect_pieces_100_percent_and_a_wrong_sub_function_below(tmp_path, capsys):
    assemble = script("assemble_comp")
    assert assemble.main(["accept_order", "--glue", "reference", "--fill-with-reference", "--score"]) == 0
    assert "composite CORRECT" in capsys.readouterr().out
    bad = tmp_path / "bad.py"
    bad.write_text("def is_open(hours, weekday, minute):\n    return True\n")
    assert assemble.main(["accept_order", "--glue", "reference", "--sub", f"is_open={bad}", "--fill-with-reference", "--score"]) == 1
    assert "composite WRONG" in capsys.readouterr().out


def test_assemble_reads_the_pieces_from_a_pilot_run_directory_and_refuses_what_is_missing(tmp_path, capsys):
    assemble = script("assemble_comp")
    fn = "slot_plan"
    run_dir = tmp_path / "out" / "A5"
    for name in T.helper_names(fn):
        (run_dir / f"{name}-0").mkdir(parents=True)
        (run_dir / f"{name}-0" / "candidate.py").write_text(T.sub_reference_code(name))
    (run_dir / f"{fn}__glue-0").mkdir(parents=True)
    (run_dir / f"{fn}__glue-0" / "candidate.py").write_text(assemble.reference_glue(fn))
    assert assemble.main([fn, "--from-run", str(run_dir), "--rep", "0", "--score"]) == 0
    (run_dir / "merge_slots-0" / "candidate.py").unlink()
    assert assemble.main([fn, "--from-run", str(run_dir), "--score"]) == 2 and "merge_slots" in capsys.readouterr().err
    assert assemble.main([fn, "--from-run", str(run_dir), "--fill-with-reference", "--score"]) == 0
    assert "merge_slots: not delivered" in capsys.readouterr().out


def test_a_glue_without_its_markers_cannot_be_assembled(tmp_path, capsys):
    assemble = script("assemble_comp")
    g = tmp_path / "g.py"
    g.write_text(T.glue_reference_code("hours_report"))
    assert assemble.main(["hours_report", "--glue", str(g), "--fill-with-reference", "--score"]) == 2
    assert "marker" in capsys.readouterr().err


def test_prepare_comp_materializes_the_whole_and_the_decomposed_runs(tmp_path):
    prep = script("prepare_comp")
    arms = tmp_path / "arms.json"
    arms.write_text(json.dumps({"prices": "p.json", "tasks_dir": "x", "hidden_dir": "y", "repeats": 2, "only_tasks": ["a"], "arms": [{"name": "S", "mode": "single", "family": "f", "registry": "r.json"}]}))
    assert prep.main(["--work", str(tmp_path / "w"), "--arms-from", str(arms), "--out", str(tmp_path / "whole.json"), "--mode", "whole"]) == 0
    cfg = json.loads((tmp_path / "whole.json").read_text())
    assert cfg["tasks_dir"] == str(tmp_path / "w" / "whole" / "tasks") and "only_tasks" not in cfg and cfg["repeats"] == 2 and cfg["arms"][0]["name"] == "S"
    assert sorted(p.name for p in (tmp_path / "w" / "whole" / "tasks").iterdir()) == [f"{fn}.task.json" for fn in sorted(U.ORDER)]
    assert prep.main(["--work", str(tmp_path / "w"), "--arms-from", str(arms), "--out", str(tmp_path / "decomp.json"), "--mode", "decomp"]) == 0
    tasks = sorted(p.name.replace(".task.json", "") for p in (tmp_path / "w" / "decomp" / "tasks").iterdir())
    assert len(tasks) == 6 + 11 and "quote_v3__glue" in tasks and "delivery_fee_m" in tasks and "parse_item_line" in tasks
    hidden = json.loads((tmp_path / "w" / "decomp" / "hidden" / "quote_v3__glue.hidden.json").read_text())
    assert hidden["id"] == "quote_v3__glue" and hidden["inputs"] == HIDDEN["quote_v3"]["inputs"]  # the glue has the composite's signature and suite
    assert prep.main(["--work", str(tmp_path / "w2"), "--arms-from", str(arms), "--out", str(tmp_path / "d2.json"), "--mode", "decomp", "--only", "hours_report"]) == 0
    only = sorted(p.name.replace(".task.json", "") for p in (tmp_path / "w2" / "decomp" / "tasks").iterdir())
    assert only == ["hours_report__glue", "is_open", "merge_slots", "next_open"]


def test_prepare_comp_refuses_what_it_cannot_do(tmp_path, capsys):
    prep = script("prepare_comp")
    arms = tmp_path / "arms.json"
    arms.write_text(json.dumps({"arms": []}))
    assert prep.main(["--work", str(tmp_path / "w"), "--arms-from", str(arms), "--out", str(tmp_path / "o.json"), "--mode", "whole"]) == 2
    arms.write_text(json.dumps({"arms": [{"name": "S"}]}))
    assert prep.main(["--work", str(tmp_path / "w"), "--arms-from", str(arms), "--out", str(tmp_path / "o.json"), "--mode", "whole", "--only", "nope"]) == 2
    assert "unknown composite" in capsys.readouterr().err and not (tmp_path / "o.json").exists()


# ---- the bias test ---------------------------------------------------------------------------------------------------------------------------
def fenced(source):
    return "Here is my solution.\n```python\n" + source + "\n```\nHope it helps."


def mutated(*names):
    src = SRC
    for fn_name in names:
        fn, name = fn_name.split(":")
        src = U.apply_mutant(src, mutant(fn, name))
    return src


def compare(tmp_path, answers, **kw):
    cmp_ = script("compare_external")
    files = []
    for name, text in answers.items():
        (tmp_path / f"{name}.txt").write_text(text, encoding="utf-8")
        files.append(f"{name}={tmp_path / (name + '.txt')}")
    args = ["--answers", *files, "--out", str(tmp_path / "report.md"), "--json", str(tmp_path / "report.json"), "--exclusions", str(tmp_path / "excl.json")]
    return cmp_.main(args), json.loads((tmp_path / "report.json").read_text()), (tmp_path / "report.md").read_text(encoding="utf-8")


def test_one_wrong_model_among_correct_ones_is_a_model_error_and_flags_nothing(tmp_path):
    code, rep, md = compare(tmp_path, {"gemini": fenced(SRC), "deepseek": fenced(mutated("quote_v3:rule_D_off")), "third": fenced(SRC)})
    q = rep["functions"]["quote_v3"]
    assert q["counts"]["MODEL_ERROR"] > 0 and q["counts"]["REF_REVIEW"] == q["counts"]["AMBIGUITY"] == 0 and q["matches"]["deepseek"] < q["inputs"] == q["matches"]["gemini"]
    assert code == 0 and "MODEL_ERROR" in md and rep["proposed_exclusions"] == {}


def test_models_that_agree_with_each_other_against_the_reference_are_a_reference_review(tmp_path):
    wrong = fenced(mutated("accept_order:lookahead_13_minutes"))
    code, rep, md = compare(tmp_path, {"a": wrong, "b": wrong, "c": fenced(SRC)})
    r = rep["functions"]["accept_order"]
    assert r["counts"]["REF_REVIEW"] > 0 and r["counts"]["AMBIGUITY"] == 0 and code == 1 and "REF_REVIEW" in md and r["examples"]["REF_REVIEW"]


def test_models_that_disagree_with_each_other_and_the_reference_are_an_ambiguity_and_propose_an_exclusion(tmp_path):
    # no cash rounding at all, and rounding always down: on a total that is not a multiple of 50 the two give different wrong answers
    code, rep, md = compare(tmp_path, {"a": fenced(mutated("quote_v3:rule_D_off")), "b": fenced(mutated("quote_v3:rounding_down")), "c": fenced(SRC)})
    r = rep["functions"]["quote_v3"]
    assert r["counts"]["AMBIGUITY"] > 0 and code == 1
    proposed = rep["proposed_exclusions"]["quote_v3"]
    assert proposed and json.loads((tmp_path / "excl.json").read_text())["quote_v3"] == proposed
    inputs = {repr(i["args"]) for i in HIDDEN["quote_v3"]["inputs"]}
    assert all(repr(p) in inputs for p in proposed)  # a proposal is always a real hidden input


def test_a_single_model_cannot_be_told_apart_and_a_plain_file_without_fences_works(tmp_path):
    code, rep, md = compare(tmp_path, {"only": mutated("hours_report:never_open_is_zero")})
    r = rep["functions"]["hours_report"]
    assert r["counts"]["REVIEW_SINGLE"] > 0 and code == 1 and all(rep["functions"][f]["matches"]["only"] == rep["functions"][f]["inputs"] for f in U.ORDER if f != "hours_report")


def test_a_reply_that_is_not_python_is_reported_as_not_runnable_for_every_input(tmp_path):
    code, rep, md = compare(tmp_path, {"a": "I cannot help with that.", "b": fenced(SRC)})
    assert all(r["matches"]["a"] == 0 and r["counts"]["MODEL_ERROR"] == r["inputs"] for r in rep["functions"].values())


def test_extract_code_takes_the_largest_fenced_block():
    cmp_ = script("compare_external")
    assert cmp_.extract_code("x\n```python\nshort\n```\ny\n```\nthe longer block here\n```") == "the longer block here\n"
    assert cmp_.extract_code("def f():\n    pass\n") == "def f():\n    pass\n"


def test_the_external_prompt_holds_all_six_specifications_and_their_golden_examples():
    prompt = (PACK / "PROMPT_EXTERNAL.md").read_text(encoding="utf-8")
    for fn in U.ORDER:
        assert f"def {fn}({', '.join(U.PARAMS[fn])}):" in prompt and U.SPEC[fn] in prompt
    assert prompt.count("Examples:") == 6 and "ONE Python file" in prompt and "hidden" in prompt  # tells the model the checking is hidden, never what it is
    assert "reference" not in prompt.lower().replace("reference implementations", "")


# ---- the pipeline on the pack: the directed search and a pilot run ---------------------------------------------------------------------------------
def models_for(*codes):
    return Scripted(dict(zip(("fa", "fb", "fc"), codes, strict=False)))


def test_the_directed_search_turns_agreed_into_a_majority_on_a_composite_whose_wrong_version_hides_behind_a_derived_threshold():
    fn = "quote_v3"
    unit, _ = load_task(json.loads((PACK / "tasks" / f"{fn}.task.json").read_text(encoding="utf-8")))
    wrong = U.apply_mutant(SRC, mutant(fn, "member_threshold_one_late"))
    pool = Pool(families=["fa", "fb", "fc"], strong_family="fa")

    def rep(code, fam, i):
        return CandReport(Candidate(f"{fn}#c{i}", fam, "from_spec", "m", code, "python"))
    passing = [rep(SRC, "fa", 0), rep(wrong, "fb", 1), rep(SRC + "\n# same behaviour\n", "fc", 2)]
    assert select(EX, unit, passing, pool, unit.diff_inputs).state == "agreed"  # on every input the pyramid knows the two behaviours are the same
    off = build_unit(unit, models_for(SRC, wrong, SRC + "\n# same behaviour\n"), pool, EX, Features(n_candidates=3))
    on = build_unit(copy.copy(unit), models_for(SRC, wrong, SRC + "\n# same behaviour\n"), pool, EX, Features(n_candidates=3, split_search_inputs=1500))
    assert off.selection_state == "agreed" and on.selection_state == "majority" and on.state == "VERIFIED" and on.code == SRC and on.split_search["found"] >= 1


def test_the_pilot_scores_a_perfect_and_a_wrong_model_on_the_six_composites(tmp_path):
    prep = script("prepare_comp")
    reg = tmp_path / "reg.json"
    reg.write_text(json.dumps(trio()))
    arms = tmp_path / "arms.json"
    arms.write_text(json.dumps({"tasks_dir": "x", "hidden_dir": "y", "repeats": 1, "arms": [
        {"name": "S_good", "mode": "single", "registry": str(reg), "family": "haiku", "max_spend_usd": 0.5},
        {"name": "S_bad", "mode": "single", "registry": str(reg), "family": "luna", "max_spend_usd": 0.5}]}))
    assert prep.main(["--work", str(tmp_path / "w"), "--arms-from", str(arms), "--out", str(tmp_path / "cfg.json"), "--mode", "whole"]) == 0
    from test_wip1113_paid_trio import MODELS
    bad_src = mutated("quote_v3:rule_D_off", "accept_order:rule_C_off", "hours_report:rule_B_off")
    replies = {MODELS["haiku"][0]: fence(SRC), MODELS["luna"][0]: fence(bad_src)}

    def http(url, headers, body, timeout):
        b = json.loads(body)
        obj = {"choices": [{"message": {"content": replies[b["model"]]}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 100, "completion_tokens": 50, "cost": 0.0004}}
        return 200, {}, json.dumps(obj).encode()
    cfg = json.loads((tmp_path / "cfg.json").read_text())
    rows = run_pilot(cfg, tmp_path / "out", base_dir=Path("."), env={**ENV, "HVP_MAX_SPEND_USD": "1"}, http=http, executor=EX, require_net_isolation=False, sleep=lambda s: None)
    by = {(r["arm"], r["task"]): r for r in rows}
    assert all(by[("S_good", fn)]["correct"] is True for fn in U.ORDER)
    wrong = {fn for fn in U.ORDER if by[("S_bad", fn)]["correct"] is not True}
    assert wrong == {"quote_v3", "accept_order", "hours_report"}  # exactly the three composites whose rule was switched off
    assert (tmp_path / "out" / "S_good" / "quote_v3-0" / "candidate.py").exists()


# ---- the documentation of the pack ------------------------------------------------------------------------------------------------------------
def test_the_readme_names_the_commands_of_every_step():
    text = (PACK / "README_AR.md").read_text(encoding="utf-8")
    for needle in ("build_comp.py", "prepare_comp.py", "assemble_comp.py", "compare_external.py", "PROMPT_EXTERNAL.md", "comp_exclusions.json", "cd ~/hp/hvp-hp && . .venv/bin/activate"):
        assert needle in text, needle


def test_building_the_pack_is_not_slow_enough_to_matter_for_the_owner():
    t = time.time()
    script("build_comp").generate(only="slot_plan", search=False)
    assert time.time() - t < 20
