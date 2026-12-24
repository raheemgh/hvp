"""CR-014 anti-hard-coding gate: measured false-positive rate on all reference solutions and wrong mutants, and detection rate on
synthetic special-casing."""
import json

import pytest

from hvp.phase2.hardcode import _distinctive, hardcoded_cases
from hvp.phase2.models import Case
from hvp.sim.build_data import DATA
from hvp.sim.tasks import TASKS

pytestmark = pytest.mark.skipif(not DATA.exists(), reason="run `python -m hvp.sim.build_data` first")


def load():
    raw = json.loads(DATA.read_text())["tasks"]
    out = {}
    for t in TASKS:
        d = raw[t.id]
        cases = [Case(f"h{n}", {"args": d["universe"][i]}, d["ref_outs"][i], "golden") for n, i in enumerate(d["hidden_idx"])]
        out[t.id] = (t, d, cases)
    return out


def test_no_false_positives_on_references_and_mutants():
    n_code = fp = 0
    for _tid, (t, d, cases) in load().items():
        for code in [t.ref, *[m["code"] for m in d["mutants"]]]:
            n_code += 1
            fp += bool(hardcoded_cases(code, cases))
    assert n_code > 150 and fp == 0


def test_detects_special_casing_of_distinctive_cases():
    eligible = detected = 0
    for _tid, (t, _d, cases) in load().items():
        for c in cases:
            exp = c.expected.get("ok")
            if not any(_distinctive(a if not isinstance(a, tuple) else list(a)) for a in c.input["args"]) or exp is None or not _distinctive(exp):
                continue
            eligible += 1
            args = json.dumps(c.input["args"])
            hard = f"{t.ref}\n_orig = {t.fn}\n\ndef {t.fn}({', '.join(t.params)}):\n    if [{', '.join(t.params)}] == {args}:\n        return {json.dumps(exp)}\n    return _orig({', '.join(t.params)})\n"
            # json true/false/null differ from python only for bool/None, which are never distinctive literals here
            detected += bool(c.id in hardcoded_cases(hard.replace("null", "None").replace("true", "True").replace("false", "False"), [c]))
    assert eligible >= 40 and detected / eligible >= 0.9, (eligible, detected)


def test_lookup_table_hardcoding_is_detected():
    c = Case("x", {"args": ["+966 55 123 4567", "966"]}, {"ok": "+966551234567"})
    code = "def normalize_phone(raw, cc):\n    table = {'+966 55 123 4567': '+966551234567'}\n    return table[raw]\n"
    assert hardcoded_cases(code, [c]) == ["x"]
    honest = "def normalize_phone(raw, cc):\n    digits = ''.join(ch for ch in raw if ch.isdigit())\n    return '+' + digits\n"
    assert hardcoded_cases(honest, [c]) == []


def test_syntax_error_and_trivial_values_are_ignored():
    assert hardcoded_cases("def f(:", [Case("a", {"args": [1000]}, {"ok": 1000})]) == []
    assert hardcoded_cases("def f(x):\n    return x\n", [Case("a", {"args": [1, 2]}, {"ok": 3})]) == []
