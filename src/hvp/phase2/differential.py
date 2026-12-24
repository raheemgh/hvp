"""Differential selection among passing candidates (spec 03 section 7, with CR-008 fixes).

CR-008 changes vs v1.1:
 * tie-break is (lint warnings, family rank, index) - never "shortest code" (a length bias with no quality meaning);
 * unanimous agreement counts as `agreed` only if the agreeing candidates come from >= 2 distinct families
   (same-lineage agreement is weak evidence); otherwise `same_family_only=True` raises risk.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from hvp.core.canon import canon_out, canonical_json, same_out, sha256_hex
from hvp.runner.executor import Executor

from .models import CandReport, Pool, UnitSpec


@dataclass
class Selection:
    state: str  # agreed | majority | single | split | none
    chosen: CandReport | None
    agreed: bool = False
    diff_dis: bool = False
    same_family_only: bool = False
    n_pass: int = 0
    groups: list[list[str]] = field(default_factory=list)
    diverging_inputs: list[dict[str, Any]] = field(default_factory=list)
    # only for an unresolved `split`: what a reviewer needs to decide between the behaviours (see claude_packet)
    divergence: dict[str, Any] = field(default_factory=dict)


def output_vector(ex: Executor, unit: UnitSpec, rep: CandReport, inputs: list[dict[str, Any]]) -> tuple[str, list[Any]]:
    r = ex.eval(rep.cand.lang, rep.cand.code, unit.fn, inputs)
    return sha256_hex(canonical_json(canon_out(r.outs))), r.outs


def _pick(group: list[CandReport], pool: Pool, tie_break: str) -> CandReport:
    if tie_break == "shortest":  # legacy v1.1 behaviour, kept only for ablation
        return min(group, key=lambda r: (r.static_score, len(r.cand.code)))
    order = {id(r): i for i, r in enumerate(group)}
    return min(group, key=lambda r: (r.static_score, pool.rank(r.cand.family), order[id(r)]))


def select(ex: Executor, unit: UnitSpec, passing: list[CandReport], pool: Pool, inputs: list[dict[str, Any]],
           tie_break: str = "lint_then_family_rank", require_distinct_families: bool = True) -> Selection:
    n = len(passing)
    if n == 0:
        return Selection("none", None)
    if n == 1:
        return Selection("single", passing[0], n_pass=1)
    vecs: dict[str, tuple[str, list[Any]]] = {r.cand.id: output_vector(ex, unit, r, inputs) for r in passing}
    by_hash: dict[str, list[CandReport]] = {}
    for r in passing:
        by_hash.setdefault(vecs[r.cand.id][0], []).append(r)
    groups = sorted(by_hash.values(), key=len, reverse=True)
    names = [[r.cand.id for r in g] for g in groups]
    if len(groups) == 1:
        fams = {r.cand.family for r in groups[0]}
        agreed = len(fams) >= 2 or not require_distinct_families
        return Selection("agreed", _pick(groups[0], pool, tie_break), agreed=agreed, same_family_only=not agreed,
                         n_pass=n, groups=names)
    # several behaviours: find diverging inputs (first few) for a repair packet / audit
    first = vecs[groups[0][0].cand.id][1]
    div: list[dict[str, Any]] = []
    div_idx: list[int] = []
    for g in groups[1:]:
        other = vecs[g[0].cand.id][1]
        idx = [i for i, (a, b) in enumerate(zip(first, other, strict=True)) if not same_out(a, b)][:3]
        div_idx += idx
        div += [inputs[i] for i in idx]
    if n >= 3 and len(groups[0]) >= 2 and len(groups[0]) > len(groups[1]):
        return Selection("majority", _pick(groups[0], pool, tie_break), agreed=False, diff_dis=True, n_pass=n,
                         groups=names, diverging_inputs=div[:6])
    return Selection("split", None, diff_dis=True, n_pass=n, groups=names, diverging_inputs=div[:6],
                     divergence=_divergence(groups, vecs, inputs, list(dict.fromkeys(div_idx))[:4]))


def _divergence(groups: list[list[CandReport]], vecs: dict[str, tuple[str, list[Any]]], inputs: list[dict[str, Any]],
                idx: list[int]) -> dict[str, Any]:
    """Behaviour groups (A, B, ...) with a representative code each, and what every group returns on the diverging inputs."""
    labels = [chr(ord("A") + i) for i in range(len(groups))]
    return {
        "behaviours": [{"label": lab, "candidates": [r.cand.id for r in g], "code": g[0].cand.code} for lab, g in zip(labels, groups, strict=True)],
        "inputs": [{"input": inputs[i], "outputs": {lab: vecs[g[0].cand.id][1][i] for lab, g in zip(labels, groups, strict=True)}} for i in idx],
    }
