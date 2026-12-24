"""wip10.1 (CR-032): a model's reply can carry NaN / Infinity (the delivery-fee spec even mentions NaN, so test-writers like to try it).
json.loads accepts those constants, but the pipeline's canonical JSON refuses them, which used to kill the WHOLE unit with
"Out of range float values are not JSON compliant: nan" (seen in the first real BOLTANE-ORDERS run, arm A3). A reply carrying a
non-finite number is a contract violation like any other malformed reply."""
import json
import os
import re
import sys

import pytest
from test_solve_http import ENV, EX, P, fence, registry, server  # noqa: F401  (server is a pytest fixture)

from hvp.prompts.parse import parse_answers, parse_inputs, parse_verdict
from hvp.solve import solve

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bench", "boltane_orders")
sys.path.insert(0, os.path.abspath(HERE))
import build_bench as BB  # noqa: E402
import units as U  # noqa: E402

REF_SRC = open(os.path.join(HERE, "reference.py"), encoding="utf-8").read()
BAD = ["NaN", "Infinity", "-Infinity", "1e999", "-1e999"]


@pytest.mark.parametrize("tok", BAD)
def test_inputs_with_a_non_finite_number_are_a_contract_violation(tok):
    assert parse_inputs('{"args": [1]}\n{"args": [' + tok + ']}\nHVP:END') is None
    assert parse_inputs('{"args": [1]}\nHVP:END') == [{"args": [1]}]


@pytest.mark.parametrize("tok", BAD)
def test_answers_and_verdicts_with_a_non_finite_number_are_rejected(tok):
    assert parse_answers('0: {"ok": ' + tok + '}\nHVP:END', 1) is None
    assert parse_verdict('VERDICT: FIX {"ok": ' + tok + '}\nHVP:END') == ("unknown", None)
    assert parse_answers('0: {"ok": 2}\nHVP:END', 1) == {0: {"ok": 2}}


def test_a_writer_reply_with_nan_does_not_kill_the_unit(server, tmp_path):  # noqa: F811
    fn = "delivery_fee"
    good = [a for a in (U.GEN[fn](__import__("random").Random(i)) for i in range(60)) if "ok" in U.expected_for(fn, a)][:16]

    def behave(role, prompt, n):
        if role in ("gen", "repair"):
            return 200, {}, fence(REF_SRC + "\n")
        if role == "inputs":
            lines = [json.dumps({"args": a}) for a in good] + ['{"args": [NaN, 100, 12, false]}']
            return 200, {}, "\n".join(lines) + "\nHVP:END"
        if role == "answers":
            rows = re.findall(r"^(\d+): (\{.*\})$", prompt, re.M)
            return 200, {}, "\n".join(f"{i}: {json.dumps(U.expected_for(fn, json.loads(x)['args']))}" for i, x in rows) + "\nHVP:END"
        return 200, {}, "VERDICT: KEEP\nHVP:END"

    for m in ("m1", "m2", "m3"):
        server.behaviours[m] = behave
    code, rep = solve(BB.task_for(fn), registry(server.port), P, tmp_path, env=ENV, executor=EX, require_net_isolation=False)
    assert rep["state"] == "VERIFIED", rep.get("error") or rep
