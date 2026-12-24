"""BOLTANE-LONG: the twenty units of BOLTANE-ORDERS (11), BOLTANE-HARD (6) and BOLTANE-HARD2 (3) as ONE long request (CR-046).
The pyramid solves each unit as a separate task (its workers never see the long text); a single model gets the whole request in one reply. The two are
scored per unit against the same hidden suites, so 'units correct out of 20' is comparable. Nothing is duplicated: the specs, the golden examples and the
hidden suites are read from the three packs. Run from anywhere:  python bench/boltane_long/build_long.py"""
import glob
import hashlib
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
BENCH = os.path.abspath(os.path.join(HERE, ".."))
PACKS = ["boltane_orders", "boltane_hard", "boltane_hard2"]
ALLOWED = ["re", "math", "itertools", "functools", "collections", "bisect", "string", "datetime", "heapq", "fractions"]  # the union of the three packs


def load_units():
    """-> [(pack, task dict)] in the order of the prompt: each pack's own order (the order of its units.py ORDER, kept in BENCH_MANIFEST.json)"""
    out = []
    for pack in PACKS:
        man = json.load(open(os.path.join(BENCH, pack, "BENCH_MANIFEST.json"), encoding="utf-8"))
        names = list(man["units"])  # the pack's own order
        for fn in names:
            out.append((pack, json.load(open(os.path.join(BENCH, pack, "tasks", f"{fn}.task.json"), encoding="utf-8"))))
    return out


def _show(v):
    return json.dumps(v, ensure_ascii=False)


def prompt_text():
    units = load_units()
    n = len(units)
    head = (
        "# Task: the complete back-end library of a WhatsApp restaurant bot\n\n"
        f"You are a senior Python engineer. A restaurant software company needs the {n} pure functions below for the back-end of its WhatsApp ordering bot "
        "(order parsing, pricing, opening hours, kitchen planning, loyalty, spreadsheets and workflow helpers). Implement ALL of them in ONE Python file. "
        "The functions are independent of each other: none calls another.\n\n"
        "## Rules\n"
        "- Python 3.11, standard library only. Allowed modules: " + ", ".join(ALLOWED) + ". Nothing else may be imported.\n"
        "- Use exactly the function names and parameter names given. Every function is pure and deterministic: no input/output, no printing, no global "
        "mutable state, no randomness, no reading the clock.\n"
        "- Inputs and outputs are plain JSON-like values (str, int, float, bool, None, list, dict). Return lists (never tuples) wherever a list is described, "
        "and dicts with exactly the keys described.\n"
        "- Money is always an integer number of minor units (for example halalas or cents); never use floating point for money.\n"
        "- Where a specification says ValueError, raise exactly ValueError (not a subclass, not another exception type).\n"
        "- The specifications are complete: every behaviour that will be checked is determined by the text and the examples. Follow them literally, "
        "including the order in which checks are made.\n"
        "- Your code will be run against a large hidden test-suite for each function (ordinary inputs, boundary values and invalid inputs). "
        "Correctness on that suite is the only thing that counts, function by function: one wrong function does not spoil the others, and a missing function counts as wrong.\n"
        "- The examples are authoritative. If your reading of the text ever disagrees with an example, the example wins.\n\n"
        "## Answer format\n"
        f"Reply with exactly ONE fenced code block (```python ... ```) containing the complete file with all {n} functions, and nothing outside the "
        "block. No explanations, no test code, no usage examples. One attempt: you cannot ask questions. The file is long: write all of it.\n\n"
        f"## The {n} functions\n")
    parts = [head]
    for i, (_, t) in enumerate(units, start=1):
        fn = t["function"]
        sig = f"def {fn}({', '.join(t['params'])}):"
        ex = []
        for g in t["golden"]:
            e = g["expected"]
            res = "raises ValueError" if "exc" in e else _show(e["ok"])
            ex.append(f"- {fn}({', '.join(_show(x) for x in g['args'])})  ->  {res}")
        parts.append(f"### {i}. `{fn}`\n\n```python\n{sig}\n```\n\n{t['spec']}\n\nExamples:\n" + "\n".join(ex) + "\n")
    parts.append(f"## Reminder\nOne ```python block. All {n} functions. Standard library only. No text outside the block.\n")
    return "\n".join(parts)


def sources_digest():
    h = hashlib.sha256()
    for pack in PACKS:
        for f in sorted(glob.glob(os.path.join(BENCH, pack, "tasks", "*.json")) + glob.glob(os.path.join(BENCH, pack, "hidden", "*.json"))):
            h.update(os.path.relpath(f, BENCH).encode() + b"\0" + open(f, "rb").read())
    return h.hexdigest()


def main():
    text = prompt_text()
    units = load_units()
    with open(os.path.join(HERE, "PROMPT_LONG.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    man = {"units": [{"pack": p, "function": t["function"]} for p, t in units], "prompt_sha256": hashlib.sha256(text.encode()).hexdigest(), "sources_sha256": sources_digest()}
    with open(os.path.join(HERE, "LONG_MANIFEST.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(man, indent=1) + "\n")
    print(f"wrote PROMPT_LONG.md ({len(text)} chars, {len(units)} functions) and LONG_MANIFEST.json")


if __name__ == "__main__":
    main()
