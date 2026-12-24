"""Phase 3 risk score, flagging and verdict (spec 04 section 4) - v1.1 reference and v1.2 policy (CR-006).

CR-006 rationale (measured on the default weights, see reports/): with v1.1 a clean hard unit scores 0.36, a unit that
only one candidate passed scores 0.425 and a differential disagreement alone scores 0.425; all are below
thr_unit=0.5 and top-k never applies to runs of < 6 units, so such units shipped unflagged. v1.2 lets these *evidence
gaps* flag a unit on their own.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from hvp.phase2.pipeline import UnitRecord

DEFAULT_FLAGGING: dict[str, Any] = {
    "single_pass": True, "diff_disagreement": True, "repaired_min": 1, "flaky": True,
    "flaky_min_fraction": 0.25, "same_family_agreement": True, "tests_disputed": True, "known_failing": True, "hard_difficulty": 0.75, "llm_only_oracle": True, "monolithic": True,
}


def risk(rec: UnitRecord, w: dict[str, float], flags: dict[str, bool] | None = None) -> float:
    flags = flags or {}
    return (w["difficulty"] * rec.difficulty
            + w["single_candidate_passed"] * float(rec.n_pass <= 1)
            + w["differential_disagreement"] * float(rec.diff_dis)
            + w["per_repair"] * min(3, len(rec.repairs))
            + w["tests_disputed"] * float(rec.tests_state in ("disputed", "oracle_suspect", "unsatisfied"))
            + w["plan_dispute"] * float(flags.get("plan_dispute", False))
            + w["novel"] * float(flags.get("novel", False))
            - w["trusted_discount"] * float(flags.get("trusted_entry", False)))


def flag_reasons(rec: UnitRecord, r: float, p3: dict[str, Any], policy: str, n_units: int, rank: int) -> list[str]:
    why: list[str] = []
    if r >= p3["thr_unit"]:
        why.append("risk>=thr_unit")
    tk = p3["topk"]
    if n_units >= tk["min_units"] and rank < math.ceil(tk["frac"] * n_units):
        why.append("top_k")
    if rec.monolithic:
        why.append("monolithic")
    if rec.oracle_llm_only:
        why.append("llm_only_oracle")
    if policy == "v1.2":
        f = {**DEFAULT_FLAGGING, **p3.get("flagging", {})}
        if f["single_pass"] and rec.n_pass <= 1:
            why.append("single_pass")
        if f["diff_disagreement"] and rec.diff_dis:
            why.append("differential_disagreement")
        if f["repaired_min"] and len(rec.repairs) >= f["repaired_min"]:
            why.append("repaired")
        if f["flaky"] and rec.flaky_tests and len(rec.flaky_tests) / max(1, rec.n_cases) >= f["flaky_min_fraction"]:
            why.append("flaky_tests")
        if f["tests_disputed"] and rec.tests_state == "disputed":
            why.append("tests_disputed")
        if f["known_failing"] and rec.known_failing:
            why.append("known_failing_tests")
        if f["same_family_agreement"] and rec.same_family_only:
            why.append("same_family_agreement")
        if f["hard_difficulty"] is not None and rec.difficulty >= f["hard_difficulty"]:
            why.append("hard_unit")
    return why


@dataclass
class Verdict:
    state: str  # SHIP | SHIP_WARN | ESCALATE | BLOCK
    run_risk: float
    flagged: dict[str, list[str]] = field(default_factory=dict)
    risks: dict[str, float] = field(default_factory=dict)
    failed_units: list[str] = field(default_factory=list)
    partial: bool = False


def decide(recs: dict[str, UnitRecord], params: dict[str, Any], policy: str = "v1.2", run_flags: dict[str, bool] | None = None) -> Verdict:
    p3 = params["phase3"]
    ok = {k: r for k, r in recs.items() if r.state == "VERIFIED"}
    failed = [k for k, r in recs.items() if r.state != "VERIFIED"]
    risks = {k: risk(r, p3["risk_weights"], run_flags) for k, r in ok.items()}
    order = sorted(risks, key=lambda k: -risks[k])
    flagged: dict[str, list[str]] = {}
    for rank, k in enumerate(order):
        why = flag_reasons(ok[k], risks[k], p3, policy, len(recs), rank)
        if why:
            flagged[k] = why
    run_risk = max(risks.values(), default=0.0)
    if failed:
        return Verdict("BLOCK", run_risk, flagged, risks, failed, partial=bool(ok))
    tk = p3["topk"]
    if run_risk >= p3["thr_run"] or (len(recs) >= tk["min_units"] and tk["escalate"] and flagged):
        return Verdict("ESCALATE", run_risk, flagged, risks)
    return Verdict("SHIP_WARN" if flagged else "SHIP", run_risk, flagged, risks)
