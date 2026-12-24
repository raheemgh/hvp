"""Turn `hvp pilot arms` output into a config for THIS benchmark (task/hidden folders) and optionally add the paid arms (--paid-gates danger,availability,repeat opens the extra paid gates on A3p).

    python -m hvp.cli pilot arms --registry registry.free.probed.json --out arms.bench.json
    python bench/boltane_orders/make_arms.py arms.bench.json --paid-registry registry.paid.probed.json --paid-family glm-think

Adds (only when --paid-registry is given): A1p / A3p = the same loop / full pyramid with the paid GLM tier as the last repair rung (needs the
spend ceilings exported, see the runbook) and S_paid_single = the paid model alone, one attempt, as a reference arm.

CR-048: several PRICED models as the workers of ONE pyramid arm (the registry is built with `python -m hvp.ame.paid --family ...`, once per model):
    python bench/boltane_orders/make_arms.py arms.bench.json --paid-workers haiku,luna,ember --paid-workers-registry registry.trio.json --paid-workers-cap 0.12
adds A5_paid_workers: candidates spread over those families, the arm's own spend cap, nothing written if anything is unsafe.
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--paid-registry", default=None)
    ap.add_argument("--paid-family", default="glm-think")
    ap.add_argument("--repeats", type=int, default=None)
    ap.add_argument("--glm-open", action="store_true", help="also add A4_glm_open: the paid family as the ONLY worker/thinker (3 candidates + vote, CR-039)")
    ap.add_argument("--paid-gates", default="", help="comma list of danger,availability,repeat: lets the paid tier enter A3p at those gates (CR-034)")
    ap.add_argument("--paid-workers", default="", help="comma list of PRICED families of --paid-workers-registry: adds A5_paid_workers, one pyramid arm whose candidates (and, "
                    "with profile full, test writers) are spread over them (CR-048)")
    ap.add_argument("--paid-workers-registry", default=None, help="registry that holds those families (default: --paid-registry)")
    ap.add_argument("--paid-workers-cap", type=float, default=None, help="REQUIRED with --paid-workers: the arm's own spend cap in USD (max_spend_usd)")
    ap.add_argument("--paid-workers-profile", default="full", choices=["full", "vote"], help="full = the paid workers also write tests (more paid calls per unit); "
                    "vote = candidates + differential selection only")
    ap.add_argument("--paid-workers-thinker", default=None, help="repair / arbiter family (default: the first of --paid-workers)")
    a = ap.parse_args()
    cfg = json.load(open(a.config, encoding="utf-8"))
    cfg["tasks_dir"] = "bench/boltane_orders/tasks"
    cfg["hidden_dir"] = "bench/boltane_orders/hidden"
    cfg.pop("only_tasks", None)
    if a.repeats:
        cfg["repeats"] = a.repeats
    if a.paid_registry:
        by = {x["name"]: x for x in cfg["arms"]}
        for src, name in (("A1_free_loop", "A1p_loop_paid"), ("A3_free_full", "A3p_full_paid")):
            if src in by:
                arm = dict(by[src])
                arm.update(name=name, registry=a.paid_registry, paid=a.paid_family)
                if src == "A3_free_full" and a.paid_gates:
                    arm["paid_gates"] = [g for g in a.paid_gates.split(",") if g]
                cfg["arms"].append(arm)
        cfg["arms"].append({"name": "S_paid_single", "mode": "single", "registry": a.paid_registry, "family": a.paid_family})
        if a.glm_open:
            cfg["arms"].append({"name": "A4_glm_open", "mode": "hvp", "profile": "vote", "registry": a.paid_registry, "workers": [a.paid_family],
                                "thinker": a.paid_family, "paid_workers": [a.paid_family]})
    if a.paid_workers:
        reg_path = a.paid_workers_registry or a.paid_registry
        if not reg_path:
            sys.exit("error: --paid-workers needs --paid-workers-registry (or --paid-registry): the families must be checked against a registry")
        if a.paid_workers_cap is None:
            sys.exit("error: --paid-workers needs --paid-workers-cap USD: no paid arm without its own spend cap")
        if any(x["name"] == "A5_paid_workers" for x in cfg["arms"]):
            sys.exit("error: the config already has an arm A5_paid_workers")
        sys.path.insert(0, os.path.join(ROOT, "src"))
        from hvp.ame.paid import paid_workers_arm
        try:
            with open(reg_path, encoding="utf-8") as fh:
                reg = json.load(fh)
            cfg["arms"].append(paid_workers_arm("A5_paid_workers", reg, reg_path, [f for f in a.paid_workers.split(",") if f], cap=a.paid_workers_cap,
                                                profile=a.paid_workers_profile, thinker=a.paid_workers_thinker))
        except (OSError, ValueError) as e:
            sys.exit(f"error: {e}")
    open(a.config, "w", encoding="utf-8").write(json.dumps(cfg, ensure_ascii=False, indent=1) + "\n")
    print("arms:", [x["name"] for x in cfg["arms"]], "| tasks_dir:", cfg["tasks_dir"], "| repeats:", cfg.get("repeats"))


if __name__ == "__main__":
    main()
