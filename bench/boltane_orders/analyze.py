"""Compare the pyramid arms (pilot_out/results.jsonl) with the external models you scored (answers/*.json) on BOLTANE-ORDERS.

    python bench/boltane_orders/analyze.py pilot_out/ --external bench/boltane_orders/answers/*.json

Prints: per-arm table (units correct, silent failures, run errors, calls, cost), a task x arm matrix, the external models' per-unit marks,
and the 'selection gap' proxy (tasks where SOME run of SOME arm was correct but an arm failed). Run errors (network/quota) are counted apart
from wrong answers, as in the pilot report.
"""
import argparse
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import units as U  # noqa: E402


def load_rows(path):
    p = os.path.join(path, "results.jsonl") if os.path.isdir(path) else path
    return [json.loads(line) for line in open(p, encoding="utf-8") if line.strip()]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("pilot_out", nargs="?", default=None)
    ap.add_argument("--external", nargs="*", default=[])
    a = ap.parse_args(argv)
    rows = load_rows(a.pilot_out) if a.pilot_out else []
    by = collections.defaultdict(list)
    for r in rows:
        by[r["arm"]].append(r)
    if rows:
        print("\n== الأذرع (الهرم) ==")
        print(f"{'arm':16s} {'runs':>4s} {'correct':>8s} {'delivered':>9s} {'silent_wrong':>12s} {'flagged_wrong':>13s} {'run_errors':>10s} {'calls/run':>9s} {'usd':>8s} {'paid_served':>11s}")
        for arm, rr in by.items():
            n = len(rr)
            err = sum(r["state"] == "ERROR" for r in rr)
            deliv = [r for r in rr if r["delivered"]]
            wrong = [r for r in deliv if not r["correct"]]
            silent = [r for r in wrong if not r.get("flagged")]
            print(f"{arm:16s} {n:4d} {sum(r['correct'] for r in rr):4d}/{n:<3d} {len(deliv):9d} {len(silent):12d} {len(wrong) - len(silent):13d} {err:10d} "
                  f"{sum(r['calls'] for r in rr) / n:9.1f} {sum(r['cost_usd'] for r in rr):8.4f} {sum(1 for r in rr if r.get('paid_calls')):11d}")
        print("\nsilent_wrong = سُلِّم خاطئاً بلا تعليم (الأخطر) · flagged_wrong = سُلِّم خاطئاً لكن معلَّماً · run_errors = شبكة/حصص لا خطأ نموذج")
        print("\n== مصفوفة المهام × الأذرع (صحيح/تشغيلات؛ E = أخطاء تشغيل) ==")
        arms = list(by)
        print(f"{'task':16s} " + " ".join(f"{x[:12]:>12s}" for x in arms))
        for fn in U.ORDER:
            cells = []
            for arm in arms:
                rr = [r for r in by[arm] if r["task"] == fn]
                cells.append(f"{sum(r['correct'] for r in rr)}/{len(rr)}" + (f" E{sum(r['state'] == 'ERROR' for r in rr)}" if any(r["state"] == "ERROR" for r in rr) else ""))
            print(f"{fn:16s} " + " ".join(f"{c:>12s}" for c in cells))
        any_ok = {fn for fn in U.ORDER if any(r["correct"] for r in rows if r["task"] == fn)}
        print(f"\nمهام نجح فيها أي تشغيل في أي ذراع: {len(any_ok)}/{len(U.ORDER)}")
        for arm, rr in by.items():
            miss = [fn for fn in any_ok if not any(r["correct"] for r in rr if r["task"] == fn)]
            if miss:
                print(f"  {arm}: لم ينجح قط في {len(miss)} مهمة كان ممكناً حلها: {', '.join(sorted(miss))}")
    ext = [json.load(open(f, encoding="utf-8")) for f in a.external]
    if ext:
        print("\n== النماذج الخارجية (محاولة واحدة، الاختبارات المخفية نفسها) ==")
        print(f"{'model':28s} {'units_ok':>9s} {'cases%':>7s}  " + " ".join(f"{fn[:6]:>6s}" for fn in U.ORDER))
        for e in ext:
            marks = {r["unit"]: r for r in e["rows"]}
            print(f"{e['name'][:28]:28s} {e['units_ok']:4d}/{e['units']:<4d} {100 * e['cases_passed'] / e['cases_total']:6.1f}  "
                  + " ".join(f"{('OK' if marks[fn]['ok'] else str(marks[fn]['passed']) + '/' + str(marks[fn]['total'])):>6s}" for fn in U.ORDER))
    return 0


if __name__ == "__main__":
    sys.exit(main())
