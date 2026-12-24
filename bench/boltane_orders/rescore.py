"""Re-score the candidates a pilot run already DELIVERED, against the CURRENT hidden suites, without any model call.

    python bench/boltane_orders/rescore.py out_smoke/ out_free1/ ... [--allow-no-netns]

The pyramid arms (A1/A2/A3) save `<out>/<arm>/<task>-<repeat>/candidate.py`; this re-evaluates each one and prints, per arm, how many are
correct now versus what results.jsonl recorded when the run was made. Arm A0 (single shot) does not keep its code and cannot be re-scored.
Use it after the hidden suites change (v1.1) or to read the FIRST failing hidden case of any delivered candidate.
"""
import argparse
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score_external as SE  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--allow-no-netns", action="store_true")
    ap.add_argument("--details", action="store_true", help="print the first failing hidden case of every wrong candidate")
    a = ap.parse_args(argv)
    ex = SE.Executor(require_net_isolation=not a.allow_no_netns)
    tally = collections.defaultdict(lambda: [0, 0, 0, 0])  # n, old correct, new correct, flipped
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
                row = SE.score_unit(open(path, encoding="utf-8").read(), task, ex)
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
