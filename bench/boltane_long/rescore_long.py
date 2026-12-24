"""Re-score the candidates a pilot run over the 20 units delivered (prepare_run.py), against the CURRENT hidden suites, with no model call (CR-047).
    python bench/boltane_long/rescore_long.py out_long1/ [--details] [--allow-no-netns]
A single-model arm keeps `<out>/<arm>/<unit>-<n>/candidate.py` since wip11.8 and the pyramid arms keep their VERIFIED code; this re-evaluates each and, with
--details, prints the FIRST failing hidden case of every wrong candidate: the evidence of whether two models fail on the same case."""
import argparse
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import build_long as B  # noqa: E402
import score_long as SL  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--allow-no-netns", action="store_true")
    ap.add_argument("--details", action="store_true")
    a = ap.parse_args(argv)
    ex = SL.Executor(require_net_isolation=not a.allow_no_netns)
    pack_of = {t["function"]: p for p, t in B.load_units()}
    tally = collections.defaultdict(lambda: [0, 0, 0, 0])  # candidates, correct then, correct now, flipped
    for d in a.dirs:
        old = {}
        res = os.path.join(d, "results.jsonl")
        if os.path.exists(res):
            for line in open(res, encoding="utf-8"):
                if line.strip():
                    r = json.loads(line)
                    old[(r["arm"], r["task"], r["repeat"])] = bool(r["correct"])
        for arm in sorted(x for x in os.listdir(d) if os.path.isdir(os.path.join(d, x))):
            for run in sorted(os.listdir(os.path.join(d, arm))):
                path = os.path.join(d, arm, run, "candidate.py")
                if not os.path.exists(path) or "-" not in run:
                    continue
                task, rep = run.rsplit("-", 1)
                if task not in pack_of:
                    continue
                row = SL.score_unit(open(path, encoding="utf-8").read(), pack_of[task], task, ex)
                was = old.get((arm, task, int(rep)))
                t = tally[arm]
                t[0] += 1
                t[1] += 1 if was else 0
                t[2] += 1 if row["ok"] else 0
                t[3] += 1 if (was is not None and was != row["ok"]) else 0
                if was is not None and was != row["ok"]:
                    print(f"  FLIPPED {arm}/{task}-{rep}: was {'correct' if was else 'wrong'}, now {'correct' if row['ok'] else 'wrong'} ({row['passed']}/{row['total']})")
                if a.details and not row["ok"]:
                    print(f"  WRONG   {arm}/{task}-{rep}: {row['passed']}/{row['total']} first failing case: {json.dumps(row['first_fail'], ensure_ascii=False)[:230]}")
    print(f"\n{'arm':16s} {'candidates':>10s} {'correct_then':>12s} {'correct_now':>11s} {'flipped':>8s}")
    for arm, (n, o, c, f) in tally.items():
        print(f"{arm:16s} {n:10d} {o:12d} {c:11d} {f:8d}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
