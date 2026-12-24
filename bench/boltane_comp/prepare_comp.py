"""Prepare a pilot run on the BOLTANE-COMP composites: link the task and hidden files into a work directory and re-target an existing arms config at it.

    python bench/boltane_comp/prepare_run.py ...                      # (or any way you made arms: bench/boltane_long/prepare_run.py, make_arms.py, pilot arms)
    python bench/boltane_comp/prepare_comp.py --work work_comp --arms-from arms.trio1.json --out arms.comp_whole.json --mode whole
    python bench/boltane_comp/prepare_comp.py --work work_comp --arms-from arms.trio1.json --out arms.comp_decomp.json --mode decomp
    python -m hvp.cli pilot run --config arms.comp_whole.json --out out_comp_whole --workers 1

--mode whole   the six composites as units: every arm of the config runs on them (a `single` arm = one model, one attempt; an `hvp` arm = the pyramid).
--mode decomp  the decomposition: the sub-function units (modified copies from this pack, the others from bench/boltane_orders) and the glue unit of every composite
               (`<function>__glue`: the same composite, written against GIVEN helpers). Score the pieces together with assemble_comp.py.
--only a,b     restrict to those composites (the sub-functions of the others are left out in decomp mode).
The arms (and repeats, prices, caps) are copied from --arms-from unchanged: only tasks_dir and hidden_dir (and only_tasks) change. Nothing is sent anywhere.
"""
import argparse
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import comp_units as U  # noqa: E402


def put(src, dst, new_id=None):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if new_id is None:
        shutil.copyfile(src, dst)
        return
    with open(src, encoding="utf-8") as f:
        obj = json.load(f)
    obj["id"] = new_id
    with open(dst, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")


def whole(work, fns):
    t, h = os.path.join(work, "whole", "tasks"), os.path.join(work, "whole", "hidden")
    for fn in fns:
        put(os.path.join(HERE, "tasks", f"{fn}.task.json"), os.path.join(t, f"{fn}.task.json"))
        put(os.path.join(HERE, "hidden", f"{fn}.hidden.json"), os.path.join(h, f"{fn}.hidden.json"))
    return t, h


def decomp(work, fns):
    t, h = os.path.join(work, "decomp", "tasks"), os.path.join(work, "decomp", "hidden")
    done = set()
    for fn in fns:
        with open(os.path.join(HERE, "decomp", f"{fn}.json"), encoding="utf-8") as f:
            d = json.load(f)
        gid = d["glue"]["id"]
        put(os.path.join(HERE, d["glue"]["task"]), os.path.join(t, f"{gid}.task.json"))
        put(os.path.join(HERE, d["glue"]["hidden"]), os.path.join(h, f"{gid}.hidden.json"), new_id=gid)  # the glue has the composite's signature: same hidden suite
        for s in d["subs"]:
            if s["name"] in done:
                continue
            done.add(s["name"])
            put(os.path.normpath(os.path.join(HERE, s["task"])), os.path.join(t, f"{s['name']}.task.json"))
            put(os.path.normpath(os.path.join(HERE, s["hidden"])), os.path.join(h, f"{s['name']}.hidden.json"))
    return t, h


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", required=True)
    ap.add_argument("--arms-from", required=True, help="an existing arms config (its arms, repeats, prices and caps are kept)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--mode", choices=["whole", "decomp"], required=True)
    ap.add_argument("--only", default="", help="comma list of composites (default: all six)")
    a = ap.parse_args(argv)
    fns = [f for f in a.only.split(",") if f] or list(U.ORDER)
    bad = [f for f in fns if f not in U.ORDER]
    if bad:
        print(f"error: unknown composite(s) {bad}; the composites are {U.ORDER}", file=sys.stderr)
        return 2
    try:
        with open(a.arms_from, encoding="utf-8") as f:
            cfg = json.load(f)
        if not cfg.get("arms"):
            raise ValueError("the arms config has no arms")
        shutil.rmtree(os.path.join(a.work, a.mode), ignore_errors=True)  # a fresh directory for this mode
        t, h = (whole if a.mode == "whole" else decomp)(a.work, fns)
    except (OSError, ValueError, KeyError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    cfg["tasks_dir"], cfg["hidden_dir"] = t, h
    cfg.pop("only_tasks", None)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)
        f.write("\n")
    n = len([x for x in os.listdir(t) if x.endswith(".task.json")])
    print(f"{a.mode}: {n} units in {t}; arms {[x['name'] for x in cfg['arms']]} x repeats {cfg.get('repeats', 1)} = {n * len(cfg['arms']) * cfg.get('repeats', 1)} runs -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
