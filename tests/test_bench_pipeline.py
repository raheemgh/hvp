"""The benchmark tasks run through the REAL pipeline (solve over HTTP to a fake provider fleet that answers with the reference solution).

This proves the task files are accepted by the pyramid's schema, that the golden examples pass the gates, that the extra inputs and the dual
test-writers work with these tasks, and that a correct answer is delivered as VERIFIED and scores 100% on the hidden suite.
It says nothing about real models."""
import json
import os
import random
import re
import sys

import pytest
from test_solve_http import ENV, EX, P, fence, registry, server  # noqa: F401  (server is a pytest fixture)

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bench", "boltane_orders")
sys.path.insert(0, os.path.abspath(HERE))

import build_bench as BB  # noqa: E402
import units as U  # noqa: E402

from hvp.core.canon import same_out  # noqa: E402
from hvp.solve import solve  # noqa: E402

REF_SRC = open(os.path.join(HERE, "reference.py"), encoding="utf-8").read()


def _behaviour(fn):
    rnd = random.Random("pipeline:" + fn)
    valid = []
    while len(valid) < 18:
        a = U.GEN[fn](rnd)
        if "ok" in U.expected_for(fn, a):
            valid.append(a)

    def f(role, prompt, n):
        if role in ("gen", "repair"):
            return 200, {}, fence(REF_SRC + "\n")
        if role == "inputs":
            return 200, {}, "\n".join(json.dumps({"args": a}) for a in valid) + "\nHVP:END"
        if role == "answers":
            lines = re.findall(r"^(\d+): (\{.*\})$", prompt, re.M)
            return 200, {}, "\n".join(f"{i}: {json.dumps(U.expected_for(fn, json.loads(x)['args'])['ok'], ensure_ascii=False)}" for i, x in lines) + "\nHVP:END"
        return 200, {}, "VERDICT: KEEP\nHVP:END"
    return f


@pytest.mark.parametrize("fn", U.ORDER)
def test_a_correct_answer_is_verified_and_passes_the_hidden_suite(server, tmp_path, fn):  # noqa: F811
    for m in ("m1", "m2", "m3"):
        server.behaviours[m] = _behaviour(fn)
    task = BB.task_for(fn)
    code, rep = solve(task, registry(server.port), P, tmp_path, env=ENV, executor=EX, require_net_isolation=False)
    assert code in (0, 10) and rep["state"] == "VERIFIED", rep.get("error") or rep
    delivered = (tmp_path / "candidate.py").read_text(encoding="utf-8")
    hid = BB.hidden_for(fn)
    r = EX.eval("python", delivered, fn, hid["inputs"], use_cache=False)
    assert r.load_error is None and all(same_out([o], [e]) for o, e in zip(r.outs, hid["expected"], strict=True))
