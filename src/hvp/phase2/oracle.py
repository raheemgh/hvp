"""Oracle-suspect rule (spec 03 section 8) and the dual-writer test-authoring protocol (spec 02 section 6, step 6).

Dual-writer protocol used here: two writers of different families each propose inputs; BOTH then answer the expected
output for the union of inputs blind (without seeing each other's answers). Agreement -> accepted test. Disagreement
-> a third writer arbitrates (majority). No majority -> the test is dropped (never guessed).
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from hvp.core.canon import same_out
from hvp.runner.executor import Executor

from .differential import output_vector
from .models import CandReport, Case, UnitSpec

Writer = Callable[[UnitSpec, str, list[dict[str, Any]] | None], list[tuple[dict[str, Any], dict[str, Any] | None]]]  # None = UNSURE


def suspect_tests(ex: Executor, unit: UnitSpec, reports: list[CandReport], inputs: list[dict[str, Any]]) -> list[str]:
    """Tests that >=2 candidates of >=2 families fail identically while also agreeing on all differential inputs."""
    failing = [r for r in reports if r.failed_gate == "acceptance" and r.failed_tests]
    sus: set[str] = set()
    tests = {t for r in failing for t in r.failed_tests}
    for t in tests:
        grp = [r for r in failing if t in r.failed_tests]
        if len({r.cand.family for r in grp}) < 2:
            continue
        by_vec: dict[str, list[CandReport]] = {}
        for r in grp:
            by_vec.setdefault(output_vector(ex, unit, r, inputs)[0], []).append(r)
        if any(len({x.cand.family for x in g}) >= 2 for g in by_vec.values()):
            sus.add(t)
    return sorted(sus)


def author_tests(unit: UnitSpec, writers: list[str], write: Writer, prefix: str = "g") -> tuple[list[Case], dict[str, int]]:
    """Run the dual-writer protocol with 2 primary writers + 1 arbiter (writers[0], writers[1], writers[2])."""
    if len(writers) < 3:
        raise ValueError("dual-writer protocol needs 3 distinct writer families")
    w1, w2, w3 = writers[:3]
    a = write(unit, w1, None)
    b = write(unit, w2, None)
    inputs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for inp, _ in [*a, *b]:
        k = repr(sorted(inp.items(), key=lambda kv: kv[0]))
        if k not in seen:
            seen.add(k)
            inputs.append(inp)
    ans1 = dict(zip(seen_keys(inputs), [e for _, e in write(unit, w1, inputs)], strict=True))
    ans2 = dict(zip(seen_keys(inputs), [e for _, e in write(unit, w2, inputs)], strict=True))
    stats = {"agreed": 0, "arbitrated": 0, "dropped": 0, "abstained": 0}
    cases: list[Case] = []
    third: dict[str, dict[str, Any] | None] | None = None
    for i, inp in enumerate(inputs):
        k = seen_keys([inp])[0]
        e1, e2 = ans1[k], ans2[k]
        if e1 is not None and e2 is not None and same_out(e1, e2):
            stats["agreed"] += 1
            cases.append(Case(f"{prefix}{i}", inp, e1, "llm_written"))
            continue
        if e1 is None and e2 is None:
            stats["abstained"] += 1  # nobody is sure: no test (a gap is better than a wrong oracle)
            continue
        if third is None:
            third = {kk: e for kk, (_, e) in zip(seen_keys(inputs), write(unit, w3, inputs), strict=True)}
        e3 = third[k]
        answered = [e for e in (e1, e2) if e is not None]
        if e3 is not None and any(same_out(e3, e) for e in answered):
            stats["arbitrated"] += 1
            cases.append(Case(f"{prefix}{i}", inp, e3, "llm_written"))
        else:
            stats["dropped"] += 1
    return cases, stats


def seen_keys(inputs: list[dict[str, Any]]) -> list[str]:
    return [repr(sorted(i.items(), key=lambda kv: kv[0])) for i in inputs]
