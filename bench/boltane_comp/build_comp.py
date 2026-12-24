"""Generate the BOLTANE-COMP benchmark files from comp_units.py + comp_reference.py (+ the directed search of the pipeline for the hidden suites):
  tasks/<id>.task.json            what the pyramid sees: the composite's specification, golden examples and extra inputs
  hidden/<id>.hidden.json         what only the scorer sees: inputs and the reference's outputs (edge cases, seeded random inputs AND the inputs the directed search found)
  decomp/<id>.glue.task.json      the same composite as a GLUE over given helpers (see comp_tools.py)
  decomp/<id>.json                the decomposition: which sub-function units and which glue unit make up the composite
  decomp/subs/<name>.{task,hidden}.json   the sub-function units that are modified copies (the unmodified ones are the units of bench/boltane_orders)
  PROMPT_EXTERNAL.md              the ONE prompt to paste into other AI models (same specs and golden examples the pyramid sees)
  BENCH_MANIFEST.json             sha256 of every generated file: freeze it before the first run
comp_exclusions.json (optional): {function: [args, ...]} cases the text does not determine (v1.1 policy); they never enter a hidden suite. The bias test writes proposals.
    python bench/boltane_comp/build_comp.py            # write everything
    python bench/boltane_comp/build_comp.py --check    # exit 1 when a file on disk differs from what would be generated
    python bench/boltane_comp/build_comp.py --only quote_v3 [--no-search]   # one composite (development)
"""
import argparse
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
import comp_tools as T  # noqa: E402
import comp_units as U  # noqa: E402

SEARCH_SEED = 20261204
SEARCH_PER_MUTANT = 3


def _dump(obj, compact=False):
    if compact:  # the hidden suites are large and nobody reads them
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
    return json.dumps(obj, ensure_ascii=False, indent=1) + "\n"


def exclusions(fn):
    path = os.path.join(HERE, "comp_exclusions.json")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return json.load(f).get(fn, [])


def task_for(fn):
    golden = [{"id": f"g{i}", "args": a, "expected": U.expected_for(fn, a)} for i, a in enumerate(U.GOLDEN[fn], start=1)]
    return {"schema_version": "1.0", "id": fn, "lang": "python", "function": fn, "params": U.PARAMS[fn], "spec": U.SPEC[fn], "difficulty": U.DIFFICULTY[fn],
            "allowed_imports": U.ALLOWED_IMPORTS, "allowed_exceptions": ["ValueError"], "golden": golden,
            "extra_inputs": [{"args": a} for a in U.extra_inputs(fn)]}


def glue_task_for(fn):
    t = task_for(fn)
    t["id"], t["spec"] = f"{fn}__glue", T.glue_spec(fn)
    return t


def sub_task_for(name):
    golden = [{"id": f"g{i}", "args": a, "expected": U.expected_for(name, a)} for i, a in enumerate(U.GOLDEN_SUB[name], start=1)]
    return {"schema_version": "1.0", "id": name, "lang": "python", "function": name, "params": U.SUB_PARAMS[name], "spec": U.SPEC_SUB[name],
            "difficulty": U.SUB_DIFFICULTY[name], "allowed_imports": U.ALLOWED_IMPORTS, "allowed_exceptions": ["ValueError"], "golden": golden,
            "extra_inputs": [{"args": a} for a in U.extra_inputs(name, n=30, gen=U.GEN_SUB[name], edge=U.EDGE_SUB[name])]}


def search_inputs(fn, ex):
    """Inputs on which the reference and a realistic wrong version differ, found by the pipeline's directed search (hvp.phase2.split_search), which looks at what the
    pyramid sees (golden + extra inputs) and never at the hidden suite. They make the hidden suite catch mistakes that hide behind a threshold on a DERIVED value."""
    from hvp.phase2.models import Candidate, CandReport
    from hvp.phase2.split_search import find_splitting_inputs
    from hvp.solve import load_task
    unit, _ = load_task(task_for(fn))
    src = T.reference_source()

    def rep(code, i):
        return CandReport(Candidate(f"{fn}#c{i}", f"f{i}", "from_spec", "m", code, "python"))
    found = []
    for m in U.MUTANTS[fn]:
        if m["name"].startswith("rule_"):
            continue  # a switched-off rule is caught by the golden examples alone
        res = find_splitting_inputs(ex, unit, [rep(src, 0), rep(U.apply_mutant(src, m), 1)], max_inputs=1500, max_found=SEARCH_PER_MUTANT, deadline_s=120.0, seed=SEARCH_SEED)
        found += [i["args"] for i in res.found]
    return found


def hidden_args(fn, ex, search=True):
    base = U.hidden_inputs(fn, extra_excluded=exclusions(fn))
    seen = {repr(a) for a in base} | {repr(g) for g in U.GOLDEN[fn]} | {repr(a) for a in U.extra_inputs(fn)} | {repr(a) for a in exclusions(fn)}
    out = list(base)
    for a in (search_inputs(fn, ex) if search else []):
        if repr(a) not in seen:
            seen.add(repr(a))
            out.append(a)
    return out


def hidden_for(fn, ex, search=True):
    ins = hidden_args(fn, ex, search)
    return {"id": fn, "function": fn, "lang": "python", "inputs": [{"args": a} for a in ins], "expected": [U.expected_for(fn, a) for a in ins]}


def sub_hidden_for(name):
    ins = U.hidden_inputs(name, edge=U.EDGE_SUB[name], gen=U.GEN_SUB[name])
    return {"id": name, "function": name, "lang": "python", "inputs": [{"args": a} for a in ins], "expected": [U.expected_for(name, a) for a in ins]}


def decomposition_for(fn):
    subs = []
    for name in U.SUBS[fn]:
        if name in U.MODIFIED_SUBS:
            subs.append({"name": name, "pack": "boltane_comp", "task": f"decomp/subs/{name}.task.json", "hidden": f"decomp/subs/{name}.hidden.json"})
        else:
            subs.append({"name": name, "pack": "boltane_orders", "task": f"../boltane_orders/tasks/{name}.task.json", "hidden": f"../boltane_orders/hidden/{name}.hidden.json"})
    return {"composite": fn, "subs": subs, "glue": {"id": f"{fn}__glue", "task": f"decomp/{fn}.glue.task.json", "hidden": f"hidden/{fn}.hidden.json"},
            "given_block": {"begin": T.BEGIN, "end": T.END}}


def _show(v):
    return json.dumps(v, ensure_ascii=False)


def prompt_text():
    head = (
        "# Task: six composite functions of the back-end of a WhatsApp restaurant bot\n\n"
        "You are a senior Python engineer. A restaurant software company needs the six pure functions below for its WhatsApp ordering bot. Each of them combines "
        "several simpler rules (order lines, cart pricing, delivery fees, loyalty points, opening hours, slot scheduling, de-duplication) and adds new rules of its own; "
        "the rules of the simpler parts are written out in each specification. Implement all six in ONE Python file.\n\n"
        "## Rules\n"
        "- Python 3.11, standard library only. Allowed modules: " + ", ".join(U.ALLOWED_IMPORTS) + ". Nothing else may be imported.\n"
        "- Use exactly the function names and parameter names given. Every function is pure and deterministic: no input/output, no printing, no global "
        "mutable state, no randomness, no reading the clock. You may write private helper functions.\n"
        "- Inputs and outputs are plain JSON-like values (str, int, float, bool, None, list, dict). Return lists (never tuples) wherever a list is "
        "described, and dicts with exactly the keys described.\n"
        "- Money is always an integer number of minor units; never use floating point for money.\n"
        "- Where a specification says ValueError, raise exactly ValueError (not a subclass, not another exception type).\n"
        "- The specifications are complete: every behaviour that will be checked is determined by the text and the examples. Follow them literally, "
        "including the order in which checks are made.\n"
        "- Your code will be run against a large hidden test-suite for each function (ordinary inputs, boundary values and invalid inputs). "
        "Correctness on that suite is the only thing that counts.\n"
        "- The examples are authoritative. If your reading of the text ever disagrees with an example, the example wins.\n\n"
        "## Answer format\n"
        "Reply with exactly ONE fenced code block (```python ... ```) containing the complete file with all six functions, and nothing outside the "
        "block. No explanations, no test code, no usage examples. One attempt: you cannot ask questions.\n\n"
        "## The six functions\n")
    parts = [head]
    for n, fn in enumerate(U.ORDER, start=1):
        sig = f"def {fn}({', '.join(U.PARAMS[fn])}):"
        ex = []
        for a in U.GOLDEN[fn]:
            e = U.expected_for(fn, a)
            res = "raises ValueError" if "exc" in e else _show(e["ok"])
            ex.append(f"- {fn}({', '.join(_show(x) for x in a)})  ->  {res}")
        parts.append(f"### {n}. `{fn}`\n\n```python\n{sig}\n```\n\n{U.SPEC[fn]}\n\nExamples:\n" + "\n".join(ex) + "\n")
    return "\n".join(parts)


def generate(only=None, search=True):
    """{relative path: text} of every file of the pack."""
    from hvp.runner.executor import Executor
    ex = Executor(require_net_isolation=False)
    fns = [only] if only else U.ORDER
    files = {}
    for fn in fns:
        files[f"tasks/{fn}.task.json"] = _dump(task_for(fn))
        files[f"hidden/{fn}.hidden.json"] = _dump(hidden_for(fn, ex, search), compact=True)
        files[f"decomp/{fn}.glue.task.json"] = _dump(glue_task_for(fn))
        files[f"decomp/{fn}.json"] = _dump(decomposition_for(fn))
    for name in U.MODIFIED_SUBS:
        if only is None or any(name in U.SUBS[f] for f in fns):
            files[f"decomp/subs/{name}.task.json"] = _dump(sub_task_for(name))
            files[f"decomp/subs/{name}.hidden.json"] = _dump(sub_hidden_for(name), compact=True)
    if only is None:
        files["PROMPT_EXTERNAL.md"] = prompt_text()
        manifest = {"pack": "boltane_comp", "units": U.ORDER, "files": {k: hashlib.sha256(v.encode("utf-8")).hexdigest() for k, v in sorted(files.items())},
                    "note": f"reference.py is comp_reference.py; hidden suites include the directed-search inputs (seed {SEARCH_SEED}, {SEARCH_PER_MUTANT} per mutant)"}
        manifest["files"]["comp_reference.py"] = hashlib.sha256(T.reference_source().encode("utf-8")).hexdigest()
        files["BENCH_MANIFEST.json"] = _dump(manifest)
    return files


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="exit 1 when a generated file differs from the one on disk (nothing is written)")
    ap.add_argument("--only", choices=U.ORDER, help="one composite (development; no prompt and no manifest)")
    ap.add_argument("--no-search", action="store_true", help="leave the directed-search inputs out of the hidden suites (development)")
    a = ap.parse_args(argv)
    files = generate(a.only, search=not a.no_search)
    if a.check:
        bad = []
        for rel, text in files.items():
            path = os.path.join(HERE, rel)
            if not os.path.exists(path) or open(path, encoding="utf-8").read() != text:
                bad.append(rel)
        print("OK: every generated file equals the one on disk" if not bad else "DIFFERENT: " + ", ".join(bad))
        return 1 if bad else 0
    for rel, text in files.items():
        path = os.path.join(HERE, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    print(f"wrote {len(files)} files under {HERE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
