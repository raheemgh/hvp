"""Prepare a pilot run over the TWENTY units of BOLTANE-LONG as separate tasks, the divide-and-verify side of the comparison (CR-047).
The pilot reads one tasks directory and one hidden directory, so this makes a work directory with links to the 20 task files and the 20 hidden files (nothing
is copied into the repository) and writes an arms config for it from an existing config (the arms.hard.json of the last runs, which names the prices file).
    python bench/boltane_long/prepare_run.py --work work_long --base arms.hard.json --out arms.long1.json --repeats 1 \
        --arm S_glm=registry.paid.mt16k.json:0.05 --arm S_luna=registry.paid.luna.json:0.12
Every --arm is a single-model arm NAME=REGISTRY[:MAX_SPEND_USD[:FAMILY]] (FAMILY defaults to glm-think, as in the registries built by hvp.ame.paid without --family;
a registry with several paid models, built with --family, needs the family named; a named family is checked against the registry).

CR-048: --hvp-arm NAME=REGISTRY:MAX_SPEND_USD:FAMILY1,FAMILY2[,...][:PROFILE] adds ONE pyramid arm whose workers are those PRICED families (candidates spread
over them; PROFILE full, the default, also lets them write the tests; vote does not). The cap is required. Nothing is written if anything is unsafe.
    python bench/boltane_long/prepare_run.py --work work_long --base arms.hard.json --out arms.long2.json --repeats 1 \\
        --arm S_haiku=registry.trio.json:0.05:haiku --hvp-arm A5_trio=registry.trio.json:0.20:haiku,luna,ember:vote"""
import argparse
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import build_long as B  # noqa: E402

from hvp.ame.paid import paid_workers_arm, paid_workers_unusable  # noqa: E402


def link_or_copy(src, dst):
    if os.path.lexists(dst):
        os.remove(dst)
    try:
        os.symlink(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", required=True)
    ap.add_argument("--base", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--arm", action="append", default=[], help="NAME=REGISTRY[:MAX_SPEND_USD[:FAMILY]]")
    ap.add_argument("--hvp-arm", action="append", default=[], help="NAME=REGISTRY:MAX_SPEND_USD:FAMILY1,FAMILY2[,...][:PROFILE]  (CR-048)")
    a = ap.parse_args(argv)
    if not (a.arm or a.hvp_arm) or a.repeats < 1:
        print("give at least one --arm or --hvp-arm, and --repeats >= 1", file=sys.stderr)
        return 2
    cfg = json.load(open(a.base, encoding="utf-8"))
    arms = []
    for spec in a.arm:
        name, _, rest = spec.partition("=")
        parts = rest.split(":")
        reg, cap, fam = parts[0], (parts[1] if len(parts) > 1 else ""), (parts[2] if len(parts) > 2 else "")
        try:
            bad = not name or not reg or len(parts) > 3 or (cap and float(cap) <= 0)
        except ValueError:
            bad = True
        if bad:
            print(f"bad --arm {spec!r}: use NAME=REGISTRY[:MAX_SPEND_USD[:FAMILY]] with a positive cap", file=sys.stderr)
            return 2
        if fam:  # a family that is named is checked against the registry (the old form without it is left as it was)
            try:
                problems = paid_workers_unusable(json.load(open(reg, encoding="utf-8")), [fam])
            except (OSError, ValueError) as e:
                problems = [f"cannot read the registry {reg}: {e}"]
            if problems:
                print(f"bad --arm {spec!r}: {'; '.join(problems)}", file=sys.stderr)
                return 2
        arm = {"name": name, "mode": "single", "registry": reg, "family": fam or "glm-think"}
        if cap:
            arm["max_spend_usd"] = float(cap)
        arms.append(arm)
    for spec in a.hvp_arm:
        name, _, rest = spec.partition("=")
        parts = rest.split(":")
        try:
            if not name or len(parts) not in (3, 4):
                raise ValueError("use NAME=REGISTRY:MAX_SPEND_USD:FAMILY1,FAMILY2[,...][:PROFILE]")
            reg, cap, fams = parts[:3]
            with open(reg, encoding="utf-8") as fh:
                arms.append(paid_workers_arm(name, json.load(fh), reg, [f for f in fams.split(",") if f], cap=float(cap) if cap else None,
                                             profile=parts[3] if len(parts) == 4 else "full"))
        except (OSError, ValueError) as e:
            print(f"bad --hvp-arm {spec!r}: {e}", file=sys.stderr)
            return 2
    names = [x["name"] for x in arms]
    if len(set(names)) != len(names):
        print(f"arm names must be unique, got {names}", file=sys.stderr)
        return 2
    for sub in ("tasks", "hidden"):
        os.makedirs(os.path.join(a.work, sub), exist_ok=True)
    units = B.load_units()
    for pack, t in units:
        fn = t["function"]
        link_or_copy(os.path.join(B.BENCH, pack, "tasks", f"{fn}.task.json"), os.path.join(a.work, "tasks", f"{fn}.task.json"))
        link_or_copy(os.path.join(B.BENCH, pack, "hidden", f"{fn}.hidden.json"), os.path.join(a.work, "hidden", f"{fn}.hidden.json"))
    cfg.update(tasks_dir=os.path.join(a.work, "tasks"), hidden_dir=os.path.join(a.work, "hidden"), arms=arms, repeats=a.repeats)
    cfg.pop("only_tasks", None)
    json.dump(cfg, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{len(units)} units linked into {a.work}; wrote {a.out}: arms {[(x['name'], x.get('max_spend_usd')) for x in arms]} x {a.repeats} = {len(units) * len(arms) * a.repeats} runs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
