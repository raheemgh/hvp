"""Consensus audit (CR-045): run several models' saved answers on every hidden input and list the cases where ALL of them give the same output and that
output differs from the expectation. A case like that is a SUSPECT EXPECTATION, not a model error: several independent models do not make the same mistake
by chance (the first run of BOLTANE-HARD2 had one: min(1) expected TypeError because Python's min() was misused in the reference). Free: no model is called.
    python bench/boltane_hard2/audit_answers.py answers/ember_1.txt answers/luna_1.txt answers/gpt6.txt
A reported case needs a human look at the spec: if the spec agrees with the models, fix the reference, rebuild and re-score the saved answers."""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, HERE)

import score_external as SE  # noqa: E402
import units as U  # noqa: E402

from hvp.core.canon import same_out  # noqa: E402
from hvp.runner.executor import Executor  # noqa: E402


def audit(answers, ex, limit=10):
    """-> (suspects, usable) where suspects is a list of dicts {unit, args, expected, consensus, answers}"""
    codes = {}
    for path in answers:
        code = SE.extract_code(open(path, encoding="utf-8").read())
        if code:
            codes[os.path.basename(path)] = code
    suspects = []
    for fn in U.ORDER:
        hid = json.load(open(os.path.join(HERE, "hidden", f"{fn}.hidden.json"), encoding="utf-8"))
        runs = {}
        for name, code in codes.items():
            r = ex.eval("python", code, fn, hid["inputs"], use_cache=False)
            if r.load_error is None and r.job_failed is None:
                runs[name] = r.outs
        if len(runs) < 2:
            continue
        for i, exp in enumerate(hid["expected"]):
            outs = [o[i] for o in runs.values()]
            if all(same_out([o], [outs[0]]) for o in outs) and not same_out([outs[0]], [exp]):
                suspects.append({"unit": fn, "args": hid["inputs"][i]["args"], "expected": exp, "consensus": outs[0], "answers": sorted(runs)})
    return suspects[:limit] if limit else suspects, len(codes)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("answers", nargs="+")
    ap.add_argument("--allow-no-netns", action="store_true")
    ap.add_argument("--limit", type=int, default=10)
    a = ap.parse_args(argv)
    if len(a.answers) < 2:
        print("give at least two answers: a lone model's disagreement proves nothing", file=sys.stderr)
        return 2
    suspects, usable = audit(a.answers, Executor(require_net_isolation=not a.allow_no_netns), a.limit)
    print(f"answers with code: {usable} of {len(a.answers)}")
    if not suspects:
        print("no case where every answer agrees against the expectation")
        return 0
    print(f"SUSPECT EXPECTATIONS ({len(suspects)} shown): every answer gives the same output and it differs from the expected one")
    for s in suspects:
        print(f"  {s['unit']}: args={json.dumps(s['args'], ensure_ascii=False)[:160]}\n      expected={json.dumps(s['expected'], ensure_ascii=False)[:100]} consensus={json.dumps(s['consensus'], ensure_ascii=False)[:100]}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
