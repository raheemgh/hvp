"""Score ANY model's answer to PROMPT_EXTERNAL.md against the hidden suites, with the same sandboxed executor and the same output
comparison the pyramid's pilot uses. Usage (from the project root, venv active):

    python bench/boltane_orders/score_external.py answers/claude_opus_1.txt --name "Claude Opus 5.5" --json answers/claude_opus_1.json

The answer file is the model's raw reply (the code block is extracted) or a plain .py file. Add --allow-no-netns if the sandbox cannot
isolate the network (the same flag the pilot has).
"""
import argparse
import ast
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, HERE)

import units as U  # noqa: E402

from hvp.core.canon import same_out  # noqa: E402
from hvp.runner.executor import Executor  # noqa: E402

FENCE = re.compile(r"```[ \t]*(?:python|py|python3)?[ \t]*\r?\n(.*?)```", re.S | re.I)


def extract_code(text):
    blocks = [b for b in FENCE.findall(text) if "def " in b]
    if blocks:
        return "\n\n".join(blocks)
    return text if "def " in text else ""


def imports_of(code):
    mods = set()
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return mods
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module.split(".")[0])
    return mods


def score_unit(code, fn, ex):
    hid = json.load(open(os.path.join(HERE, "hidden", f"{fn}.hidden.json"), encoding="utf-8"))
    r = ex.eval("python", code, fn, hid["inputs"], use_cache=False)
    n = len(hid["inputs"])
    if r.load_error is not None or r.job_failed is not None:
        return {"unit": fn, "passed": 0, "total": n, "ok": False, "problem": f"load/job error: {r.load_error or r.job_failed}", "first_fail": None}
    bad = [i for i in range(n) if not same_out([r.outs[i]], [hid["expected"][i]])]
    first = None
    if bad:
        i = bad[0]
        first = {"args": hid["inputs"][i]["args"], "expected": hid["expected"][i], "got": r.outs[i]}
    return {"unit": fn, "passed": n - len(bad), "total": n, "ok": not bad, "problem": None, "first_fail": first}


def score(code, ex):
    return [score_unit(code, fn, ex) for fn in U.ORDER]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("answer")
    ap.add_argument("--name", default="(unnamed)")
    ap.add_argument("--json", default=None)
    ap.add_argument("--allow-no-netns", action="store_true")
    a = ap.parse_args(argv)
    raw = open(a.answer, encoding="utf-8").read()
    code = extract_code(raw)
    if not code:
        print("no code found in the answer file", file=sys.stderr)
        return 2
    bad_imports = sorted(m for m in imports_of(code) if m not in U.ALLOWED_IMPORTS)
    rows = score(code, Executor(require_net_isolation=not a.allow_no_netns))
    ok_units = sum(1 for r in rows if r["ok"])
    passed, total = sum(r["passed"] for r in rows), sum(r["total"] for r in rows)
    print(f"\n{a.name}: units fully correct {ok_units}/{len(rows)} | hidden cases {passed}/{total} ({100 * passed / total:.1f}%)")
    if bad_imports:
        print(f"WARNING: imports outside the allowed list: {bad_imports} (the pyramid's lint gate would reject this)")
    for r in rows:
        mark = "OK " if r["ok"] else "FAIL"
        print(f"  {mark} {r['unit']:16s} {r['passed']:3d}/{r['total']:3d}" + (f"   {r['problem']}" if r["problem"] else ""))
        if r["first_fail"]:
            ff = json.dumps(r["first_fail"], ensure_ascii=False)
            print("       first failing case:", ff[:260])
    if a.json:
        out = {"name": a.name, "units_ok": ok_units, "units": len(rows), "cases_passed": passed, "cases_total": total, "bad_imports": bad_imports,
               "rows": rows}
        open(a.json, "w", encoding="utf-8").write(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if ok_units == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
