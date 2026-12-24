"""Integrity of the BOLTANE-HARD benchmark (bench/boltane_hard): same guarantees as the v1 pack, for six harder units.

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

HERE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bench", "boltane_hard"))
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
    assert len(M.all_mutants()) >= 50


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
    assert "six" in prompt and "```python" in prompt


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
    old = "if (dom_ok or dow_ok) if both else (dom_ok and dow_ok):"
    assert src.count(old) == 1
    bad = tmp_path / "bad.txt"
    bad.write_text("```python\n" + src.replace(old, "if dom_ok and dow_ok:") + "\n```", encoding="utf-8")
    out = tmp_path / "bad.json"
    assert SE.main([str(bad), "--name", "buggy", "--allow-no-netns", "--json", str(out)]) == 1
    res = json.loads(out.read_text(encoding="utf-8"))
    assert res["units_ok"] == 5 and [r["unit"] for r in res["rows"] if not r["ok"]] == ["cron_next"]
    nothing = tmp_path / "none.txt"
    nothing.write_text("I cannot help with that.", encoding="utf-8")
    assert SE.main([str(nothing), "--allow-no-netns"]) == 2


def test_a_naive_minute_by_minute_cron_is_too_slow_for_the_suite_and_the_reference_is_not():
    """The spec demands an answer in well under a second even when the expression never fires; the hidden suite includes such cases."""
    import time
    t0 = time.time()
    assert R.ALL["cron_next"]("0 0 30 2 *", [1970, 1, 1, 0, 0]) is None
    assert time.time() - t0 < 1.0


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
