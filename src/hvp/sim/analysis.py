"""Post-hoc analysis on trial records: flag-reason lift, flag-policy calibration, run-level (multi-unit) verdicts."""
from __future__ import annotations

import itertools
import math
import random
from typing import Any

from hvp.phase2.pipeline import UnitRecord
from hvp.phase3.risk import DEFAULT_FLAGGING, decide, flag_reasons, risk

from .faultinject import TrialResult


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def rebuild(r: TrialResult) -> UnitRecord:
    g = r.signals
    rec = UnitRecord(r.task, state="VERIFIED" if r.delivered else "FAILED", difficulty=g["difficulty"], n_pass=g["n_pass"],
                     diff_dis=g["diff_dis"], agreed=g["agreed"], same_family_only=g["same_family_only"],
                     tests_state=g["tests_state"], selection_state=g["selection"], golden_conflict=g.get("golden_conflict", False))
    rec.repairs = [{"rung": "x"}] * g["repairs"]
    rec.flaky_tests = ["f"] * g["flaky"]
    rec.n_cases = g.get("n_cases", 0)
    rec.known_failing = ["k"] * g.get("known_failing", 0)
    return rec


def reason_lift(rows: list[TrialResult], params: dict[str, Any]) -> list[dict[str, Any]]:
    """For each v1.2 flag reason: how often it fires, and P(wrong delivery | fires) vs the base rate."""
    deliv = [r for r in rows if r.delivered]
    base = sum(not r.correct for r in deliv) / max(1, len(deliv))
    p3 = params["phase3"]
    out = []
    by: dict[str, list[TrialResult]] = {}
    for r in deliv:
        for why in flag_reasons(rebuild(r), risk(rebuild(r), p3["risk_weights"]), p3, "v1.2", 1, 0):
            by.setdefault(why, []).append(r)
    for why, rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        w = sum(not r.correct for r in rs)
        out.append({"reason": why, "fires": len(rs) / max(1, len(deliv)), "p_wrong_given": w / len(rs), "base": base,
                    "lift": (w / len(rs)) / base if base else float("nan"), "wrong_caught": w})
    return out


def policy_eval(rows: list[TrialResult], params: dict[str, Any], flagging: dict[str, Any], thr_unit: float | None = None) -> dict[str, float]:
    p3 = {**params["phase3"], "flagging": {**DEFAULT_FLAGGING, **flagging}}
    if thr_unit is not None:
        p3["thr_unit"] = thr_unit
    n = len(rows)
    silent = caught = warn = 0
    for r in rows:
        if not r.delivered:
            continue
        rec = rebuild(r)
        flagged = bool(flag_reasons(rec, risk(rec, p3["risk_weights"]), p3, "v1.2", 1, 0))
        warn += flagged
        if not r.correct:
            caught += flagged
            silent += not flagged
    wrong = silent + caught
    return {"silent": silent / n, "warn": warn / n, "recall": caught / wrong if wrong else float("nan"),
            "precision": caught / warn if warn else float("nan"), "wrong": wrong / n}


def calibrate(rows: list[TrialResult], params: dict[str, Any]) -> list[dict[str, Any]]:
    """Grid over which evidence-gap rules flag a unit on their own. Returns all points (caller picks the Pareto front)."""
    grid: dict[str, list[Any]] = {"single_pass": [True, False], "diff_disagreement": [True, False], "repaired_min": [0, 1, 2],
            "flaky": [True], "same_family_agreement": [True, False], "tests_disputed": [True], "known_failing": [True],
            "hard_difficulty": [None, 0.75, 0.6]}
    out = []
    keys = list(grid)
    for vals in itertools.product(*grid.values()):
        f = dict(zip(keys, vals, strict=True))
        for thr in (0.5, 0.65):
            m = policy_eval(rows, params, f, thr)
            out.append({"flagging": f, "thr_unit": thr, **m})
    return out


def pareto(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Non-dominated in (silent asc, warn asc)."""
    front = []
    for p in points:
        if not any((q["silent"] <= p["silent"] and q["warn"] <= p["warn"] and (q["silent"] < p["silent"] or q["warn"] < p["warn"])) for q in points):
            front.append(p)
    uniq: dict[tuple[float, float], dict[str, Any]] = {}
    for p in front:
        uniq.setdefault((round(p["silent"], 5), round(p["warn"], 5)), p)
    return sorted(uniq.values(), key=lambda x: x["warn"])


def run_level(rows: list[TrialResult], params: dict[str, Any], k: int, policy: str, flagging: dict[str, Any] | None = None,
              n_runs: int = 3000, seed: int = 11) -> dict[str, float]:
    """Bootstrap runs of k units from unit-level records; apply the real Phase 3 `decide` (incl. top-k)."""
    rnd = random.Random(seed)
    p = {**params, "phase3": {**params["phase3"], "flagging": {**DEFAULT_FLAGGING, **(flagging or {})}}}
    pool = rows
    verdicts: dict[str, int] = {}
    silent_runs = wrong_runs = flagged_units = 0
    for _ in range(n_runs):
        picked = [rnd.choice(pool) for _ in range(k)]
        recs = {f"u{i}": rebuild(r) for i, r in enumerate(picked)}
        v = decide(recs, p, policy)
        verdicts[v.state] = verdicts.get(v.state, 0) + 1
        wrong = [f"u{i}" for i, r in enumerate(picked) if r.delivered and not r.correct]
        wrong_runs += bool(wrong)
        flagged_units += len(v.flagged)
        if v.state in ("SHIP", "SHIP_WARN") and any(u not in v.flagged for u in wrong):
            silent_runs += 1
    out = {s: c / n_runs for s, c in verdicts.items()}
    out.update({"run_has_wrong_unit": wrong_runs / n_runs, "run_silent_failure": silent_runs / n_runs, "flagged_units_per_run": flagged_units / n_runs})
    return out
