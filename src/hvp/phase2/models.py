"""Data model and interfaces for Phase 2 (spec 03). Model access is injected (ModelClient) so that
everything is deterministic and testable without network (spec 08 [COMMON] rule 3)."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

Out = dict[str, Any]  # {"ok": value} | {"exc": "TypeName"}
TRUNCATED_MARKER = "\x00HVP_TRUNCATED\x00"  # a model reply that violated its output contract (sentinel missing etc.)


@dataclass(frozen=True)
class Case:
    id: str
    input: dict[str, Any]  # {"args": [...], "kwargs": {...}}
    expected: Out
    source: str = "golden"  # golden | fixture | llm_written


@dataclass
class UnitSpec:
    id: str
    fn: str
    params: list[str]
    lang: str = "python"
    difficulty: float = 0.5
    pure: bool = True
    monolithic: bool = False
    role_tag: str = "algo"
    acceptance: list[Case] = field(default_factory=list)  # authoritative (user examples / recorded fixtures)
    generated: list[Case] = field(default_factory=list)  # accepted LLM-written tests (after dual-writer protocol)
    fuzz_inputs: list[dict[str, Any]] = field(default_factory=list)
    diff_inputs: list[dict[str, Any]] = field(default_factory=list)
    allowed_imports: frozenset[str] = frozenset()
    allowed_exceptions: frozenset[str] = frozenset({"ValueError", "TypeError", "KeyError", "IndexError", "ZeroDivisionError"})
    invariants: list[Callable[[dict[str, Any], Out], bool]] = field(default_factory=list)
    oracle_sources: list[str] = field(default_factory=lambda: ["golden_examples"])
    deps: list[str] = field(default_factory=list)
    spec_numbers: tuple[float | int, ...] = ()  # CR-053: the numbers written in the specification (the directed search for splitting inputs aims at them)

    def all_cases(self) -> list[Case]:
        return [*self.acceptance, *self.generated]


@dataclass
class Candidate:
    id: str
    family: str
    strategy: str
    model: str
    code: str
    lang: str = "python"
    lease: str | None = None  # lease token of the completion that produced it (transport detail; only used to report the verdict back)


@dataclass
class GateResult:
    name: str
    passed: bool
    info: dict[str, Any] = field(default_factory=dict)


@dataclass
class CandReport:
    cand: Candidate
    gates: list[GateResult] = field(default_factory=list)
    failed_tests: list[str] = field(default_factory=list)
    flaky_tests: list[str] = field(default_factory=list)
    static_score: int = 0
    failed_gate: str | None = None

    @property
    def passed(self) -> bool:
        return self.failed_gate is None


class ModelClient(Protocol):
    """What the pipeline needs from models. A real implementation leases endpoints through AME."""

    def generate(self, unit: UnitSpec, family: str, strategy: str, attempt: int) -> str: ...

    def repair(self, unit: UnitSpec, code: str, packet: dict[str, Any], rung: str, family: str, attempt: int) -> str: ...

    def arbitrate(self, unit: UnitSpec, case: Case) -> tuple[str, Case | None]:
        """Third test writer on an oracle_suspect test: ("keep", None) | ("fix", corrected_case) | ("unknown", None)."""
        ...


@dataclass
class Pool:
    """Which families/rungs exist and how they rank (data, never code - spec 05 2.3)."""

    families: list[str]  # ordered by measured pass rate, best first
    strong_family: str | None = None
    rungs_available: tuple[str, ...] = ("alt_free", "strong_free")  # zero-budget default; "claude" is manual
    paid_family: str | None = None  # served ONLY by the "paid_mid" rung, which comes after every free rung and before the manual "claude" rung
    paid_workers: tuple[str, ...] = ()  # CR-039: priced families the owner declared as ordinary workers/thinker (still under the spend ceilings)

    def rank(self, family: str) -> int:
        return self.families.index(family) if family in self.families else len(self.families)
