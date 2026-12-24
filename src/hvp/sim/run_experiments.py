"""Run all experiments and write reports/results.json (deterministic: fixed seeds, common random numbers)."""
from __future__ import annotations

import json
import math
import sys
import time
from collections import Counter
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from hvp.core.config import load_params

from .analysis import calibrate, pareto, reason_lift, run_level, wilson
from .faultinject import ARMS, FREE, Arm, Data, SimParams, TrialResult, run_arm, summarize
from .tasks import TASKS

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "reports" / "results.json"
P12 = load_params()
P11 = load_params(override={"phase3": {"thr_unit": 0.5}})
P12_NOESC = load_params(override={"phase3": {"topk": {"escalate": False}}})


def params_for(arm: Arm) -> dict[str, Any]:
    return P11 if arm.policy == "v1.1" else P12


def with_ci(rows: list[TrialResult]) -> dict[str, Any]:
    s: dict[str, Any] = dict(summarize(rows))
    n = len(rows)
    deliv = [r for r in rows if r.delivered]
    s["success_ci"] = wilson(sum(r.correct for r in rows), n)
    s["silent_ci"] = wilson(sum(1 for r in deliv if not r.correct and not r.flagged), n)
    s["warn_ci"] = wilson(sum(r.flagged for r in deliv), n)
    return s


def by_difficulty(rows: list[TrialResult]) -> dict[str, dict[str, float]]:
    out = {}
    d = {t.id: t.difficulty for t in TASKS}
    for name, lo, hi in (("easy(<0.45)", 0, 0.45), ("mid(0.45-0.6)", 0.45, 0.6), ("hard(>=0.6)", 0.6, 1.01)):
        sub = [r for r in rows if lo <= d[r.task] < hi]
        s = summarize(sub)
        out[name] = {k: s[k] for k in ("n", "success", "silent_failure", "warn_rate", "blocked", "calls")}
    return out


def main(trials_main: int = 300, trials_sweep: int = 80) -> None:
    t0 = time.time()
    data = Data()
    ex = data.seeded_executor()
    res: dict[str, Any] = {"sim_params_default": asdict(SimParams()), "trials_main": trials_main, "trials_sweep": trials_sweep,
                           "n_tasks": len(TASKS), "n_wrong_implementations": sum(len(data.tasks[t.id]["wrong"]) for t in TASKS)}
    sp = SimParams()

    # ---- E1 ablation ladder ----------------------------------------------------------------------------------------
    rows_by_arm: dict[str, list[TrialResult]] = {}
    res["E1_ablation"], res["E1_by_difficulty"] = {}, {}
    for name, arm in ARMS.items():
        rows = run_arm(arm, data, sp, ex, params_for(arm), trials_main, seed="main")
        rows_by_arm[name] = rows
        res["E1_ablation"][name] = with_ci(rows)
        res["E1_by_difficulty"][name] = by_difficulty(rows)
        print(f"[E1] {name:24s} success={res['E1_ablation'][name]['success']:.3f} silent={res['E1_ablation'][name]['silent_failure']:.3f}"
              f" warn={res['E1_ablation'][name]['warn_rate']:.3f} blocked={res['E1_ablation'][name]['blocked']:.3f}  [{time.time() - t0:.0f}s]", flush=True)

    def paired(a: str, b: str) -> dict[str, Any]:
        ra, rb = rows_by_arm[a], rows_by_arm[b]
        x = sum(1 for p, q in zip(ra, rb, strict=True) if p.correct and not q.correct)  # a right, b wrong
        y = sum(1 for p, q in zip(ra, rb, strict=True) if q.correct and not p.correct)
        z = (x - y) / math.sqrt(x + y) if x + y else 0.0
        return {"a_only_correct": x, "b_only_correct": y, "n": len(ra), "z": round(z, 2)}

    res["E1_paired"] = {f"{a} vs {b}": paired(a, b) for a, b in [("H15_adaptive_oracle", "H14_v1.2_final"), ("H15_adaptive_oracle", "S1_strong_loop"), ("H14_v1.2_final", "S1_strong_loop"), ("H14_v1.2_final", "C3_plus_differential"),
                                                                 ("C3_plus_differential", "S1_strong_loop"), ("C1_free_loop", "S1_strong_loop"),
                                                                 ("H14_v1.2_final", "H11_full_v1.1")]}
    res["E1_wrong_by_path"] = {n: dict(Counter(r.signals["selection"] for r in rows_by_arm[n] if r.delivered and not r.correct))
                               for n in ("C3_plus_differential", "H11_full_v1.1", "H14_v1.2_final", "H15_adaptive_oracle")}
    res["E1_blocked_by_note"] = {n: dict(Counter((r.note or r.state)[:40] for r in rows_by_arm[n] if not r.delivered).most_common(5))
                                 for n in ("H11_full_v1.1", "H14_v1.2_final")}
    # ---- E2 flag calibration (on the final arm) ------------------------------------------------------------------------------
    final = rows_by_arm["H14_v1.2_final"]
    res["E2_reason_lift"] = reason_lift(final, P12)
    res["E2_pareto"] = pareto(calibrate(final, P12))
    res["E2_wrong_signals"] = {}
    # ---- E3 run level (multi-unit) -------------------------------------------------------------------------------------------
    res["E3_run_level"] = {}
    for k in (1, 3, 5, 8):
        res["E3_run_level"][str(k)] = {
            "v1.1": run_level(rows_by_arm["H11_full_v1.1"], P11, k, "v1.1"),
            "v1.2": run_level(final, P12, k, "v1.2", P12["phase3"]["flagging"]),
            "v1.2_topk_noescalate": run_level(final, P12_NOESC, k, "v1.2", P12["phase3"]["flagging"]),
            "no_flags_C3": {"run_has_wrong_unit": run_level(rows_by_arm["C3_plus_differential"], P12, k, "v1.1")["run_has_wrong_unit"]},
            "no_flags_S1": {"run_has_wrong_unit": run_level(rows_by_arm["S1_strong_loop"], P12, k, "v1.1")["run_has_wrong_unit"]},
        }
    print(f"[E3] done [{time.time() - t0:.0f}s]", flush=True)
    OUT.write_text(json.dumps(res, indent=1, default=list))

    # ---- E4 sensitivity sweeps -----------------------------------------------------------------------------------------------
    base_arms = ["C3_plus_differential", "H14_v1.2_final", "S1_strong_loop"]

    def shift(sp0: SimParams, d: float) -> SimParams:
        return replace(sp0, free_a=tuple(round(a + d, 3) for a in sp0.free_a))

    scenarios: list[tuple[str, str, SimParams, list[str]]] = []
    for r in (0.0, 0.3, 0.6, 0.9):
        scenarios.append(("error_correlation", f"rho={r}", replace(sp, rho_event=r, rho_mut=r), base_arms))
    for g in (1, 2, 3, 5):
        scenarios.append(("golden_examples", f"n={g}", replace(sp, golden_n=g), base_arms))
    for d in (-0.08, 0.0, 0.08, 0.16):
        scenarios.append(("free_model_skill", f"error_shift={d:+.2f}", shift(sp, d), base_arms))
    for a in (0.01, 0.03, 0.06, 0.10):
        scenarios.append(("strong_competitor", f"strong_a={a}", replace(sp, strong_a=a), base_arms))
    for a in (0.0, 1.0, 2.0):
        scenarios.append(("bug_subtlety", f"alpha={a}", replace(sp, alpha_subtle=a), base_arms))
    for a in (0.6, 0.85, 0.95):
        scenarios.append(("arbiter_accuracy", f"acc={a}", replace(sp, arbiter_acc=a), ["H11_full_v1.1", "H14_v1.2_final"]))
    for f in (0.0, 0.05, 0.15):
        scenarios.append(("flaky_environment", f"rate={f}", replace(sp, flaky_rate=f), ["H11_full_v1.1", "H14_v1.2_final"]))
    for k in (3, 6, 12, 24):
        scenarios.append(("writer_test_count", f"k={k}", replace(sp, k_writer_inputs=k), ["H11_full_v1.1", "H14_v1.2_final"]))
    scenarios.append(("prompt_effect", "v1.1 wording (k=6, edge=0.25)", replace(sp, k_writer_inputs=6, edge_rate=0.25), ["H14_v1.2_final"]))
    scenarios.append(("prompt_effect", "v1.2 wording (k=14, edge=0.40)", replace(sp, k_writer_inputs=14, edge_rate=0.40), ["H14_v1.2_final"]))
    scenarios.append(("prompt_effect", "v1.2 wording + abstain (k=14, edge=0.40, writer_err x0.5)", replace(sp, k_writer_inputs=14, edge_rate=0.40, writer_err0=sp.writer_err0 / 2, writer_slope=sp.writer_slope / 2), ["H14_v1.2_final"]))
    for e in (0.1, 0.25, 0.5):
        scenarios.append(("writer_edge_rate", f"edge_rate={e}", replace(sp, edge_rate=e, k_writer_inputs=12), ["H14_v1.2_final"]))
    res["E4_sweeps"] = []
    for fam, label, spx, arms in scenarios:
        row: dict[str, Any] = {"family": fam, "label": label, "arms": {}}
        for name in arms:
            rows = run_arm(ARMS[name], data, spx, ex, params_for(ARMS[name]), trials_sweep, seed="sweep")
            s = summarize(rows)
            row["arms"][name] = {k: s[k] for k in ("success", "silent_failure", "warn_rate", "blocked", "false_block", "calls", "wrong_delivery")}
        res["E4_sweeps"].append(row)
        print(f"[E4] {fam}:{label} [{time.time() - t0:.0f}s]", flush=True)
        OUT.write_text(json.dumps(res, indent=1, default=list))
    # candidates count (families f1..fn)
    res["E4_candidates"] = {}
    for n in (1, 2, 3, 5):
        arm = replace(ARMS["H14_v1.2_final"], name=f"H14_n{n}", n_candidates=n, families=tuple(FREE[:max(1, n)]))
        rows = run_arm(arm, data, sp, ex, P12, trials_sweep, seed="sweep")
        s = summarize(rows)
        res["E4_candidates"][str(n)] = {k: s[k] for k in ("success", "silent_failure", "warn_rate", "blocked", "calls", "wrong_delivery")}
    res["elapsed_s"] = round(time.time() - t0)
    OUT.write_text(json.dumps(res, indent=1, default=list))
    print("DONE", res["elapsed_s"], "s", file=sys.stderr, flush=True)


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 300, int(sys.argv[2]) if len(sys.argv) > 2 else 80)
