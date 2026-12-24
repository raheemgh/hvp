"""Integrity of the BOLTANE-ORDERS benchmark (bench/boltane_orders): the hidden truth is trustworthy and the benchmark is fair.

  * the reference and an independent second implementation (written from the spec text) agree on thousands of inputs  -> the specs are determinate
  * every hidden suite kills every injected bug (mutation check)                                                         -> the suites have teeth
  * the pyramid loads every task, every spec fits the prompt cap, the external prompt carries the same specs and examples -> the comparison is fair
  * the generated files are exactly what build_bench.py produces and nothing in them was edited by hand
  * the external scorer gives 11/11 to the reference and fails a buggy answer
"""
import hashlib
import json
import os
import random
import sys

import pytest

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bench", "boltane_orders")
sys.path.insert(0, os.path.abspath(HERE))

import build_bench as BB  # noqa: E402
import mutants as M  # noqa: E402
import reference as R  # noqa: E402
import score_external as SE  # noqa: E402
import second_impl as S  # noqa: E402
import units as U  # noqa: E402

from hvp.prompts.templates import MAX_EVIDENCE_CHARS  # noqa: E402
from hvp.solve import load_task  # noqa: E402


def _run(mod, fn, args):
    try:
        return {"ok": mod.ALL[fn](*args)}
    except Exception as e:  # noqa: BLE001
        return {"exc": type(e).__name__}


def _j(x):
    return json.dumps(x, sort_keys=True, default=str, ensure_ascii=False)


@pytest.mark.parametrize("fn", U.ORDER)
def test_two_independent_implementations_agree(fn):
    r = random.Random("agree:" + fn)
    cases = U.hidden_inputs(fn) + U.extra_inputs(fn) + U.GOLDEN[fn] + [U.GEN[fn](r) for _ in range(500)]
    bad = [a for a in cases if _j(_run(R, fn, a)) != _j(_run(S, fn, a))]
    assert not bad, f"{fn}: the spec is ambiguous or one implementation is wrong on {bad[:2]}"


def test_every_hidden_suite_kills_every_mutant():
    survivors = []
    for fn, name in M.all_mutants():
        mf = M.build(fn, name)
        killed = False
        for a in U.hidden_inputs(fn):
            try:
                got = {"ok": mf(*a)}
            except Exception as e:  # noqa: BLE001
                got = {"exc": type(e).__name__}
            if _j(got) != _j(U.expected_for(fn, a)):
                killed = True
                break
        if not killed:
            survivors.append((fn, name))
    assert not survivors, f"hidden suites that cannot tell these bugs from the reference: {survivors}"
    assert len(M.all_mutants()) >= 55


def test_hidden_suites_cover_each_function_well():
    for fn in U.ORDER:
        h = U.hidden_inputs(fn)
        assert len(h) >= 55, fn
        outs = {_j(U.expected_for(fn, a)) for a in h}
        assert len(outs) >= 3, fn
        assert any("exc" in U.expected_for(fn, a) for a in h), f"{fn} has no invalid-input case"


@pytest.mark.parametrize("fn", U.ORDER)
def test_the_pyramid_loads_the_task_and_the_spec_fits_its_prompt(fn):
    task = BB.task_for(fn)
    unit, spec = load_task(task)
    assert unit.fn == fn and len(unit.acceptance) >= 3
    assert len(spec) <= MAX_EVIDENCE_CHARS, "the pyramid would truncate this spec in its prompt (head+tail), which would be unfair"
    for c in unit.acceptance:  # the golden examples are exactly what the reference does
        assert _j(c.expected) == _j(U.expected_for(fn, c.input["args"]))


def test_extra_inputs_never_leak_the_hidden_suite():
    for fn in U.ORDER:
        hidden = {_j(a) for a in U.hidden_inputs(fn)}
        assert not hidden & {_j(a) for a in U.extra_inputs(fn)}, fn


def test_the_external_prompt_carries_the_same_specs_and_examples_and_no_hidden_input():
    prompt = BB.prompt_text()
    for fn in U.ORDER:
        assert U.SPEC[fn] in prompt
        for a in U.GOLDEN[fn]:
            assert f"{fn}({', '.join(json.dumps(x, ensure_ascii=False) for x in a)})" in prompt
    golden = {fn: {_j(a) for a in U.GOLDEN[fn]} for fn in U.ORDER}
    leaked = [(fn, a) for fn in U.ORDER for a in U.hidden_inputs(fn)[len(U.EDGE[fn]):] if _j(a) not in golden[fn]
              and f"{fn}({', '.join(json.dumps(x, ensure_ascii=False) for x in a)})" in prompt]
    assert not leaked
    assert "eleven" in prompt and "```python" in prompt


def test_generated_files_are_exactly_what_the_builder_produces():
    man = json.load(open(os.path.join(HERE, "BENCH_MANIFEST.json"), encoding="utf-8"))
    for rel, digest in man["files"].items():
        with open(os.path.join(HERE, rel), encoding="utf-8", newline="") as f:
            assert hashlib.sha256(f.read().encode("utf-8")).hexdigest() == digest, f"{rel} was edited by hand or is stale: run build_bench.py"
    for fn in U.ORDER:
        assert man["files"][f"tasks/{fn}.task.json"] == hashlib.sha256(BB._dump(BB.task_for(fn)).encode("utf-8")).hexdigest()
        assert man["files"][f"hidden/{fn}.hidden.json"] == hashlib.sha256(BB._dump(BB.hidden_for(fn)).encode("utf-8")).hexdigest()
    assert man["files"]["PROMPT_EXTERNAL.md"] == hashlib.sha256(BB.prompt_text().encode("utf-8")).hexdigest()


def test_the_external_scorer_passes_the_reference_and_fails_a_buggy_answer(tmp_path):
    src = open(os.path.join(HERE, "reference.py"), encoding="utf-8").read()
    good = tmp_path / "good.txt"
    good.write_text("Sure!\n```python\n" + src + "\n```\n", encoding="utf-8")
    assert SE.main([str(good), "--name", "reference", "--allow-no-netns"]) == 0
    bad = tmp_path / "bad.txt"
    bad.write_text("```python\n" + src.replace("if 0 <= today - day <= 89:", "if 0 <= today - day <= 90:") + "\n```", encoding="utf-8")
    out = tmp_path / "bad.json"
    assert SE.main([str(bad), "--name", "buggy", "--allow-no-netns", "--json", str(out)]) == 1
    res = json.loads(out.read_text(encoding="utf-8"))
    assert res["units_ok"] == 10 and [r["unit"] for r in res["rows"] if not r["ok"]] == ["loyalty_points"]
    nothing = tmp_path / "none.txt"
    nothing.write_text("I cannot help with that.", encoding="utf-8")
    assert SE.main([str(nothing), "--allow-no-netns"]) == 2


def test_the_scorer_extracts_code_from_chatty_answers_and_flags_foreign_imports():
    text = "Here is part 1\n```python\nimport numpy as np\ndef f(x):\n    return x\n```\nand part 2\n```py\ndef g(y):\n    return y\n```"
    code = SE.extract_code(text)
    assert "def f" in code and "def g" in code
    assert SE.imports_of(code) == {"numpy"}
    assert SE.extract_code("no code here") == ""
    assert "def h" in SE.extract_code("def h():\n    return 1\n")


def test_reference_sanity_on_the_hardest_rules():
    assert R.is_open({"6": [[1380, 120]]}, 0, 60) is True  # Sunday's overnight span spills into Monday
    assert R.next_open({"1": [[600, 601]]}, 1, 602) == [1, 600]  # exactly one week minus two minutes ahead: still inside the horizon
    assert R.dedupe_events([["a", 0], ["a", 5], ["a", 10]], 6) == [0, 2]  # the window is anchored on the last KEPT event
    assert R.price_cart([["x", 1]], {"x": 4}, None, 60)["vat"] == 2  # 1.5 rounds half UP


def test_hidden_cases_the_spec_does_not_determine_are_excluded_v1_1():
    for fn, cases in U.EXCLUDED_V1_1.items():
        hidden = {_j(a) for a in U.hidden_inputs(fn)}
        assert not any(_j(c) in hidden for c in cases), fn
    # the specs that DO say a bool never counts as an int keep their bool cases
    assert any(a[2] is True or a[3] is True for a in U.hidden_inputs("delivery_fee") if isinstance(a[2], bool) or isinstance(a[1], bool))


def test_rescore_reevaluates_saved_candidates_against_the_current_hidden_suites(tmp_path, capsys):
    import rescore as RS
    d = tmp_path / "out"
    (d / "A1_free_loop" / "dedupe_events-0").mkdir(parents=True)
    (d / "A1_free_loop" / "dedupe_events-0" / "candidate.py").write_text(open(os.path.join(HERE, "reference.py"), encoding="utf-8").read(), encoding="utf-8")
    (d / "results.jsonl").write_text(json.dumps({"arm": "A1_free_loop", "task": "dedupe_events", "repeat": 0, "correct": False}) + "\n", encoding="utf-8")
    assert RS.main([str(d), "--allow-no-netns"]) == 0
    out = capsys.readouterr().out
    assert "FLIPPED A1_free_loop/dedupe_events-0: was wrong, now correct" in out
    assert "A1_free_loop" in out and " 1 " in out
