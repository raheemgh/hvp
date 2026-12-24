"""Write pilot/ (tasks, hidden suites, example arms, prices) from the 12 built-in tasks. Hidden suites NEVER go into task files."""
from __future__ import annotations

import json
from pathlib import Path

from hvp.sim.build_data import DATA
from hvp.sim.specs import SPECS
from hvp.sim.tasks import TASKS

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    raw = json.loads(DATA.read_text())["tasks"]
    (ROOT / "pilot" / "tasks").mkdir(parents=True, exist_ok=True)
    (ROOT / "pilot" / "hidden").mkdir(parents=True, exist_ok=True)
    for t in TASKS:
        d = raw[t.id]
        idx = {json.dumps(a, sort_keys=True): i for i, a in enumerate(d["universe"])}
        golden = [{"id": f"g{i + 1}", "args": a, "expected": d["ref_outs"][idx[json.dumps(a, sort_keys=True)]]} for i, a in enumerate(t.typical[:5])]
        task = {"schema_version": "1.0", "id": t.id, "lang": "python", "function": t.fn, "params": t.params, "spec": SPECS[t.id], "difficulty": t.difficulty,
                "allowed_imports": ["re"] if t.id == "extract_order_id" else [], "allowed_exceptions": ["ValueError"], "golden": golden,
                "extra_inputs": [{"args": a} for a in d["diff"][:60]]}
        hidden = {"id": t.id, "function": t.fn, "lang": "python", "inputs": [{"args": d["universe"][i]} for i in d["hidden_idx"]], "expected": [d["ref_outs"][i] for i in d["hidden_idx"]]}
        (ROOT / "pilot" / "tasks" / f"{t.id}.task.json").write_text(json.dumps(task, indent=1, ensure_ascii=False) + "\n")
        (ROOT / "pilot" / "hidden" / f"{t.id}.hidden.json").write_text(json.dumps(hidden, ensure_ascii=False) + "\n")
    print(f"wrote {len(TASKS)} tasks and hidden suites to pilot/")


if __name__ == "__main__":
    main()
