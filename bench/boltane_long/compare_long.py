"""Compare saved score_long.py results (the .json files) in one table (CR-047). Free: nothing is executed and no model is called.
    python bench/boltane_long/compare_long.py bench/boltane_long/answers/*.json
Rows are the 20 functions, columns the models: 'ok', or passed/total for a wrong function, 'MISSING' for a function that was not written.
Below the table: the functions that EVERY model got wrong (suspect: re-read the spec and the expectation before blaming the models, as with min(1) in
BOLTANE-HARD2) and the functions that only some got wrong."""
import argparse
import json
import sys


def table(results):
    names = [r["name"] for r in results]
    units = [(row["pack"][8:], row["unit"]) for row in results[0]["rows"]]
    by = [{(row["pack"][8:], row["unit"]): row for row in r["rows"]} for r in results]
    lines = [f"{'function':26s}" + "".join(f"{n[:16]:>18s}" for n in names)]
    for u in units:
        cells = []
        for d in by:
            row = d[u]
            cells.append("ok" if row["ok"] else ("MISSING" if row["problem"] == "function missing" else f"{row['passed']}/{row['total']}"))
        lines.append(f"{u[0] + '/' + u[1]:26s}" + "".join(f"{c:>18s}" for c in cells))
    lines.append(f"{'functions correct':26s}" + "".join(f"{r['units_ok']:>15d}/{r['units']:<2d}" for r in results))
    all_bad = [u for u in units if all(not d[u]["ok"] for d in by)]
    some_bad = [u for u in units if any(not d[u]["ok"] for d in by) and u not in all_bad]
    return lines, all_bad, some_bad, units


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("results", nargs="+")
    a = ap.parse_args(argv)
    results = [json.load(open(p, encoding="utf-8")) for p in a.results]
    results = [r for r in results if "rows" in r]
    if len(results) < 1:
        print("no score_long.py result files given", file=sys.stderr)
        return 2
    lines, all_bad, some_bad, units = table(results)
    print("\n".join(lines))
    if len(results) >= 2:
        print("\nwrong in EVERY model (suspect: check the spec and the expectation): " + (", ".join(f"{p}/{u}" for p, u in all_bad) or "none"))
        print("wrong in some models only: " + (", ".join(f"{p}/{u}" for p, u in some_bad) or "none"))
        print(f"never wrong in any model: {len(units) - len(all_bad) - len(some_bad)} of {len(units)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
