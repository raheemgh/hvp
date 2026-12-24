"""Integrity of the BOLTANE-HARD2 benchmark (bench/boltane_hard2): same guarantees as the v1 pack, for three harder units.

  * the reference and an independent second implementation (written from the spec text) agree on thousands of inputs  -> the specs are determinate
  * every hidden suite kills every injected bug (mutation check)                                                         -> the suites have teeth
  * the pyramid loads every task, every spec fits the prompt cap, the external prompt carries the same specs and examples -> the comparison is fair
  * the generated files are exactly what build_bench.py produces and nothing in them was edited by hand
  * the external scorer gives 6/6 to the reference and fails a buggy answer
The pack shares module names (units, reference, ...) with bench/boltane_orders, so it is loaded in isolation and the v1 modules are restored."""
import hashlib
import json
import os
import random
import sys

import pytest

HERE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bench", "boltane_hard2"))
_NAMES = ("units", "reference", "second_impl", "mutants", "build_bench", "score_external")


def _load_pack():
    saved = {n: sys.modules.pop(n) for n in _NAMES if n in sys.modules}
    sys.path.insert(0, HERE)
    try:
        import build_bench
        import mutants
        import reference
        import score_external
        import second_impl
        import units
        return build_bench, mutants, reference, score_external, second_impl, units
    finally:
        sys.path.remove(HERE)
        for n in _NAMES:
            sys.modules.pop(n, None)
        sys.modules.update(saved)


BB, M, R, SE, S, U = _load_pack()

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
        assert len(h) >= 100, fn
        outs = {_j(U.expected_for(fn, a)) for a in h}
        assert len(outs) >= 20, fn  # the cases are not all the same answer
        assert any("exc" in U.expected_for(fn, a) for a in h), f"{fn} has no invalid-input case"
        assert sum("ok" in U.expected_for(fn, a) for a in h) >= 60, f"{fn}: too few valid cases"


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
    leaked = [(fn, a) for fn in U.ORDER for a in U.hidden_inputs(fn) if _j(a) not in golden[fn]
              and f"{fn}({', '.join(json.dumps(x, ensure_ascii=False) for x in a)})" in prompt]
    assert not leaked
    assert "three" in prompt and "```python" in prompt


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
    old = "p = max(cand)"
    assert src.count(old) == 1
    bad = tmp_path / "bad.txt"
    bad.write_text("```python\n" + src.replace(old, "p = min(cand)") + "\n```", encoding="utf-8")
    out = tmp_path / "bad.json"
    assert SE.main([str(bad), "--name", "buggy", "--allow-no-netns", "--json", str(out)]) == 1
    res = json.loads(out.read_text(encoding="utf-8"))
    assert res["units_ok"] == 2 and [r["unit"] for r in res["rows"] if not r["ok"]] == ["wa_chunk"]
    nothing = tmp_path / "none.txt"
    nothing.write_text("I cannot help with that.", encoding="utf-8")
    assert SE.main([str(nothing), "--allow-no-netns"]) == 2


def test_the_reference_answers_the_whole_hidden_suite_quickly():
    """A correct solution has to answer every hidden case; none of them may be slow for the straightforward algorithm of the spec."""
    import time
    t0 = time.time()
    for fn in U.ORDER:
        for a in U.hidden_inputs(fn):
            _run(R, fn, a)
    assert time.time() - t0 < 20.0


def _walk(x):
    yield x
    if isinstance(x, dict):
        for k, v in x.items():
            yield k
            yield from _walk(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from _walk(v)


@pytest.mark.parametrize("fn", U.ORDER)
def test_every_input_survives_the_json_round_trip_exactly(fn):
    """The executor feeds candidates canonical JSON: a tuple becomes a list, an int dict key a str, an integral float an int. A hidden case that
    relied on any of those would be unfair to a correct solution (it was found when the reference itself failed 4 hidden cases)."""
    for a in U.hidden_inputs(fn) + U.GOLDEN[fn] + U.extra_inputs(fn):
        assert repr(json.loads(json.dumps(a))) == repr(a), (fn, a)
        for x in _walk(a):
            assert not isinstance(x, tuple), (fn, a)
            assert not (isinstance(x, float) and x == int(x)), (fn, a)


def test_no_hidden_expectation_in_any_pack_is_an_exception_other_than_valueerror():
    """CR-045: the first run of this pack expected TypeError for min(1) (Python's min() misused in the reference) and six independent models were scored
    wrong for obeying the spec. The spec only ever asks for ValueError, so any other exception type in an expectation is a bug of the reference."""
    import glob
    odd = []
    for f in glob.glob(os.path.join(HERE, "..", "*", "hidden", "*.hidden.json")):
        d = json.load(open(f, encoding="utf-8"))
        odd += [(os.path.basename(f), a["args"]) for a, e in zip(d["inputs"], d["expected"], strict=True) if isinstance(e, dict) and e.get("exc") not in (None, "ValueError")]
    assert odd == []


def test_single_argument_min_max_are_the_argument_itself():
    for fn in ("min", "max"):
        assert R.expr_eval(f"{fn}(7)", {}) == 7 and S.expr_eval(f"{fn}(-3)", {}) == -3
    assert any(a[0] == "min(1)" for a in U.hidden_inputs("expr_eval"))


def _write(tmp_path, name, code):
    p = tmp_path / name
    p.write_text("```python\n" + code + "\n```\n", encoding="utf-8")
    return str(p)


def test_the_consensus_audit_flags_a_case_where_every_answer_disagrees_with_the_expectation(tmp_path):
    import subprocess
    import sys
    ref = open(os.path.join(HERE, "reference.py"), encoding="utf-8").read()
    bugged = ref.replace("p = max(cand)", "p = min(cand)")  # the same bug in two independent "answers": a consensus against the expectation
    audit = os.path.join(HERE, "audit_answers.py")
    flagged = subprocess.run([sys.executable, audit, _write(tmp_path, "a.txt", bugged), _write(tmp_path, "b.txt", bugged), "--allow-no-netns"], capture_output=True, text=True, timeout=300)
    assert flagged.returncode == 1 and "SUSPECT EXPECTATIONS" in flagged.stdout and "wa_chunk" in flagged.stdout, flagged.stdout + flagged.stderr
    clean = subprocess.run([sys.executable, audit, _write(tmp_path, "c.txt", ref), _write(tmp_path, "d.txt", ref), "--allow-no-netns"], capture_output=True, text=True, timeout=300)
    assert clean.returncode == 0 and "no case where every answer agrees" in clean.stdout, clean.stdout + clean.stderr
    alone = subprocess.run([sys.executable, audit, _write(tmp_path, "e.txt", ref)], capture_output=True, text=True, timeout=60)
    assert alone.returncode == 2
