"""Build tasks/task_data.json: input partitions, reference outputs and every mutant's outputs, obtained by REAL
execution of the code in the sandbox (python3 as an unprivileged user, no network)."""
from __future__ import annotations

import json
import random
import sys
import time
from pathlib import Path
from typing import Any

from hvp.core.canon import canonical_json, sha256_hex
from hvp.runner.executor import Executor

from .mutate import mutants
from .tasks import TASKS, TaskDef

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "tasks" / "task_data.json"


def _dedupe(xs: list[list[Any]]) -> list[list[Any]]:
    seen, out = set(), []
    for a in xs:
        k = canonical_json(a)
        if k not in seen:
            seen.add(k)
            out.append(a)
    return out


def partitions(t: TaskDef) -> dict[str, list[list[Any]]]:
    hidden = _dedupe([*t.typical, *t.edge, *[t.gen(r) for r in [random.Random(1001)] for _ in range(40)]])
    # differential/fuzz inputs: independent random seeds; drop any that coincide with a hidden input
    hk = {canonical_json(a) for a in hidden}
    r = random.Random(2002)
    diff = [a for a in _dedupe([t.gen(r) for _ in range(220)]) if canonical_json(a) not in hk][:200]
    r = random.Random(3003)
    pool_extra = [t.gen(r) for _ in range(20)]
    pool = _dedupe([*t.typical, *t.edge, *pool_extra])  # inputs an LLM test-writer would plausibly invent
    golden = t.typical[:5]
    return {"hidden": hidden, "diff": diff, "pool": pool, "golden": golden}


def build(verbose: bool = True) -> dict[str, Any]:
    ex = Executor()
    out: dict[str, Any] = {"tasks": {}}
    t0 = time.time()
    for t in TASKS:
        parts = partitions(t)
        universe = _dedupe([a for k in ("hidden", "diff", "pool", "golden") for a in parts[k]])
        inputs = [{"args": a} for a in universe]
        ref = ex.eval("python", t.ref, t.fn, inputs, use_cache=False)
        assert ref.load_error is None and ref.job_failed is None, (t.id, ref)
        ref_outs = ref.outs
        hidden_idx = {canonical_json(a) for a in parts["hidden"]}
        hid_positions = [i for i, a in enumerate(universe) if canonical_json(a) in hidden_idx]
        muts: list[dict[str, Any]] = []
        seen_vec: dict[str, int] = {}
        for desc, code in mutants(t.ref):
            r = ex.eval("python", code, t.fn, inputs, use_cache=False)
            if r.load_error or r.job_failed:
                continue
            killed_hidden = [i for i in hid_positions if r.outs[i] != ref_outs[i]]
            vec = sha256_hex(canonical_json(r.outs))
            if vec in seen_vec:
                continue  # behaviourally identical to an earlier mutant
            seen_vec[vec] = 1
            muts.append({"desc": desc, "code": code, "outs": r.outs, "killed_hidden": killed_hidden,
                         "killed_all": [i for i in range(len(universe)) if r.outs[i] != ref_outs[i]]})
        out["tasks"][t.id] = {"universe": universe, "ref_outs": ref_outs, "hidden_idx": hid_positions,
                              "golden": parts["golden"], "diff": parts["diff"], "pool": parts["pool"],
                              "mutants": muts}
        if verbose:
            wrong = sum(1 for m in muts if m["killed_hidden"])
            print(f"{t.id:18s} universe={len(universe):4d} hidden={len(hid_positions):3d} mutants={len(muts):3d} "
                  f"wrong_on_hidden={wrong:3d} hidden_equivalent={len(muts) - wrong:3d}", flush=True)
    out["built_seconds"] = round(time.time() - t0, 1)
    DATA.parent.mkdir(exist_ok=True)
    DATA.write_text(json.dumps(out))
    if verbose:
        print("saved", DATA, f"({DATA.stat().st_size // 1024} KiB) in {out['built_seconds']}s", file=sys.stderr)
    return out


if __name__ == "__main__":
    build()
