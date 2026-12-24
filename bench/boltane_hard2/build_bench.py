"""Generate the BOLTANE-HARD2 benchmark files from units.py + reference.py:
  tasks/<id>.task.json     what the pyramid sees (spec + golden examples + extra inputs for differential voting)
  hidden/<id>.hidden.json  what only the scorer sees (inputs + expected outputs computed by the reference)
  PROMPT_EXTERNAL.md       the ONE prompt to paste into other AI models (same specs and same golden examples the pyramid sees)
  BENCH_MANIFEST.json      sha256 of every generated file: freeze it before the first run
Run from anywhere:  python bench/boltane_hard2/build_bench.py
"""
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import units as U  # noqa: E402


def _w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _dump(obj):
    return json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=False) + "\n"


def task_for(fn):
    golden = [{"id": f"g{i}", "args": a, "expected": U.expected_for(fn, a)} for i, a in enumerate(U.GOLDEN[fn], start=1)]
    return {"schema_version": "1.0", "id": fn, "lang": "python", "function": fn, "params": U.PARAMS[fn], "spec": U.SPEC[fn],
            "difficulty": U.DIFFICULTY[fn], "allowed_imports": U.ALLOWED_IMPORTS, "allowed_exceptions": ["ValueError"], "golden": golden,
            "extra_inputs": [{"args": a} for a in U.extra_inputs(fn)]}


def hidden_for(fn):
    ins = U.hidden_inputs(fn)
    return {"id": fn, "function": fn, "lang": "python", "inputs": [{"args": a} for a in ins], "expected": [U.expected_for(fn, a) for a in ins]}


def _show(v):
    return json.dumps(v, ensure_ascii=False)


def prompt_text():
    head = (
        "# Task: the order-processing back-end of a WhatsApp restaurant bot\n\n"
        "You are a senior Python engineer. A restaurant software company needs the three pure functions below for the back-end of its WhatsApp ordering bot "
        "(splitting long messages, refunds of partly returned orders and a small expression language for its workflows). "
        "Implement all three in ONE Python file.\n\n"
        "## Rules\n"
        "- Python 3.11, standard library only. Allowed modules: " + ", ".join(U.ALLOWED_IMPORTS) + ". Nothing else may be imported.\n"
        "- Use exactly the function names and parameter names given. Every function is pure and deterministic: no input/output, no printing, no global "
        "mutable state, no randomness, no reading the clock.\n"
        "- Inputs and outputs are plain JSON-like values (str, int, float, bool, None, list, dict). Return lists (never tuples) wherever a list is "
        "described, and dicts with exactly the keys described.\n"
        "- Money is always an integer number of minor units (for example halalas or cents); never use floating point for money.\n"
        "- Where a specification says ValueError, raise exactly ValueError (not a subclass, not another exception type).\n"
        "- The specifications are complete: every behaviour that will be checked is determined by the text and the examples. Follow them literally, "
        "including the order in which checks are made.\n"
        "- Your code will be run against a large hidden test-suite for each function (ordinary inputs, boundary values and invalid inputs). "
        "Correctness on that suite is the only thing that counts.\n"
        "- The examples are authoritative. If your reading of the text ever disagrees with an example, the example wins.\n\n"
        "## Answer format\n"
        "Reply with exactly ONE fenced code block (```python ... ```) containing the complete file with all three functions, and nothing outside the "
        "block. No explanations, no test code, no usage examples. One attempt: you cannot ask questions.\n\n"
        "## The three functions\n")
    parts = [head]
    for n, fn in enumerate(U.ORDER, start=1):
        sig = f"def {fn}({', '.join(U.PARAMS[fn])}):"
        ex = []
        for a in U.GOLDEN[fn]:
            e = U.expected_for(fn, a)
            res = "raises ValueError" if "exc" in e else _show(e["ok"])
            ex.append(f"- {fn}({', '.join(_show(x) for x in a)})  ->  {res}")
        parts.append(f"### {n}. `{fn}`\n\n```python\n{sig}\n```\n\n{U.SPEC[fn]}\n\nExamples:\n" + "\n".join(ex) + "\n")
    parts.append("## Reminder\nOne ```python block. All three functions. Standard library only. No text outside the block.\n")
    return "\n".join(parts)


def main():
    files = {}
    for fn in U.ORDER:
        files[f"tasks/{fn}.task.json"] = _dump(task_for(fn))
        files[f"hidden/{fn}.hidden.json"] = _dump(hidden_for(fn))
    files["PROMPT_EXTERNAL.md"] = prompt_text()
    for rel, text in files.items():
        _w(os.path.join(HERE, rel), text)
    man = {rel: hashlib.sha256(text.encode("utf-8")).hexdigest() for rel, text in sorted(files.items())}
    man_text = _dump({"benchmark": "BOLTANE-HARD2", "version": "1", "units": U.ORDER, "files": man})
    _w(os.path.join(HERE, "BENCH_MANIFEST.json"), man_text)
    hid = sum(len(hidden_for(f)["inputs"]) for f in U.ORDER)
    print(f"wrote {len(U.ORDER)} tasks, {len(U.ORDER)} hidden suites ({hid} hidden cases), PROMPT_EXTERNAL.md ({len(files['PROMPT_EXTERNAL.md'])} chars)")


if __name__ == "__main__":
    main()
