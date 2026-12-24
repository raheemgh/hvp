"""Read a pilot run over the 20 units of BOLTANE-LONG (prepare_run.py) and compare it with the single long answers scored by score_long.py (CR-047).
    python bench/boltane_long/analyze_long.py out_long1/ --external bench/boltane_long/answers/*.json
Prints per arm: runs, units correct, delivered, silent wrong (delivered wrong without a flag: the dangerous kind), flagged wrong, run errors, calls, cost, cost per
correct unit and the units correct in each full pass of the 20 units; then a unit x arm matrix and, for the external answers, units correct out of 20.
Run errors (network, quota, route) are counted apart from wrong answers, as in the pilot report."""
import argparse
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import build_long as B  # noqa: E402

ORDER = [t["function"] for _, t in B.load_units()]


def load_rows(path):
    p = os.path.join(path, "results.jsonl") if os.path.isdir(path) else path
    return [json.loads(line) for line in open(p, encoding="utf-8") if line.strip()]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pilot_out", nargs="?", default=None)
    ap.add_argument("--external", nargs="*", default=[])
    a = ap.parse_args(argv)
    rows = load_rows(a.pilot_out) if a.pilot_out else []
    by = collections.defaultdict(list)
    for r in rows:
        by[r["arm"]].append(r)
    if rows:
        print(f"\n{'arm':14s} {'runs':>4s} {'correct':>8s} {'deliv':>5s} {'silent':>6s} {'flagged':>7s} {'errors':>6s} {'calls/run':>9s} {'usd':>8s} {'usd/correct':>11s}  correct per pass of 20")
        for arm, rr in by.items():
            n = len(rr)
            deliv = [r for r in rr if r["delivered"]]
            wrong = [r for r in deliv if not r["correct"]]
            silent = [r for r in wrong if not r.get("flagged")]
            ok = sum(r["correct"] for r in rr)
            usd = sum(r.get("paid_usd") or 0 for r in rr)
            passes = collections.Counter(r["repeat"] for r in rr if r["correct"])
            per_pass = [passes.get(k, 0) for k in sorted({r["repeat"] for r in rr})]
            print(f"{arm:14s} {n:4d} {ok:4d}/{n:<3d} {len(deliv):5d} {len(silent):6d} {len(wrong) - len(silent):7d} {sum(r['state'] == 'ERROR' for r in rr):6d} "
                  f"{sum(r['calls'] for r in rr) / n:9.1f} {usd:8.4f} {(usd / ok if ok else float('nan')):11.4f}  {per_pass}")
        print("\nsilent = سُلِّم خاطئاً بلا تعليم (الأخطر) · flagged = سُلِّم خاطئاً لكن معلَّماً · errors = شبكة/سقف/مسار لا خطأ نموذج")
        arms = list(by)
        print(f"\n{'unit':18s} " + " ".join(f"{x[:12]:>12s}" for x in arms))
        for fn in ORDER:
            cells = []
            for arm in arms:
                rr = [r for r in by[arm] if r["task"] == fn]
                cells.append(f"{sum(r['correct'] for r in rr)}/{len(rr)}" + (f" E{sum(r['state'] == 'ERROR' for r in rr)}" if any(r["state"] == "ERROR" for r in rr) else ""))
            print(f"{fn:18s} " + " ".join(f"{c:>12s}" for c in cells))
    ext = [json.load(open(f, encoding="utf-8")) for f in a.external]
    ext = [e for e in ext if "rows" in e]
    if ext:
        print("\n== ردود طويلة منفردة (محاولة واحدة، الاختبارات المخفية نفسها) ==")
        for e in sorted(ext, key=lambda x: -x["units_ok"]):
            print(f"{e['name'][:30]:30s} {e['units_ok']:3d}/{e['units']:<3d} الوحدات | {100 * e['cases_passed'] / e['cases_total']:5.1f}% من الحالات | الخاطئة: "
                  + (", ".join(r["unit"] for r in e["rows"] if not r["ok"]) or "لا شيء"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
