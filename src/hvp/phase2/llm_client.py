"""LLMClient: implements the ModelClient protocol on top of ANY text-completion callable (an AME lease in production,
a fake in tests). All wording lives in hvp.prompts; every reply is parsed by the strict parsers - a reply that breaks its
output contract becomes TRUNCATED_MARKER (regenerated once by the pipeline), never "best-effort" code."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from hvp.prompts import parse, templates

from .models import TRUNCATED_MARKER, Case, UnitSpec

Complete = Callable[[str, str], str]  # (prompt, family) -> reply text


class LLMClient:
    def __init__(self, complete: Complete, spec_of: Callable[[UnitSpec], str], lease_of: Callable[[], str | None] | None = None,
                 feedback_fn: Callable[[str, str], None] | None = None) -> None:
        self.complete, self.spec_of = complete, spec_of
        self.lease_of, self.feedback_fn = lease_of, feedback_fn  # optional: the transport's last_lease() / feedback()
        self.last_lease: str | None = None  # lease of the latest generate/repair call; the pipeline stores it on the candidate
        self.log: list[dict[str, Any]] = []
        self.disputes: list[tuple[str, str, str]] = []  # (unit id, case id, reason) raised by repairing models: append-only audit trail
        self._taken: set[int] = set()  # indices of `disputes` already handed to the pipeline
        self.current_role = ""  # read by the transport to choose a priority (repairs/arbitration use the reserved quota)

    def take_disputes(self, unit_id: str) -> list[tuple[str, str]]:
        """Disputes (case id, reason) raised against this unit's tests since the last call; the pipeline sends them to the arbiter."""
        mine: list[tuple[str, str]] = []
        for i, (u, c, r) in enumerate(self.disputes):
            if u == unit_id and i not in self._taken:
                self._taken.add(i)
                mine.append((c, r))
        return mine

    def feedback(self, cand: Any, outcome: str) -> None:
        """Downstream verdict on a candidate this client produced: accepted | rejected_by_gate | rejected_by_vote."""
        token = getattr(cand, "lease", None)
        if self.feedback_fn is not None and token:
            self.feedback_fn(token, outcome)

    def _code(self, unit: UnitSpec, prompt: str, family: str, role: str) -> str:
        self.current_role = role
        self.last_lease = None  # a failed call must not leave the previous call's lease behind
        reply = self.complete(prompt, family)
        self.last_lease = self.lease_of() if self.lease_of is not None else None
        r = parse.extract_code(reply, unit.lang)
        self.log.append({"role": role, "family": family, "unit": unit.id, "status": r.status})
        if r.status == "disputed" and r.dispute:
            self.disputes.append((unit.id, *r.dispute))
        return r.code if r.status == "ok" and r.code else TRUNCATED_MARKER

    def generate(self, unit: UnitSpec, family: str, strategy: str, attempt: int) -> str:
        return self._code(unit, templates.candidate_prompt(unit, self.spec_of(unit), strategy), family, "generate")

    def repair(self, unit: UnitSpec, code: str, packet: dict[str, Any], rung: str, family: str, attempt: int) -> str:
        p = templates.repair_prompt(unit, self.spec_of(unit), code, packet.get("failing", []),
                                    [str(i) for i in packet.get("gate_info", [])], packet.get("diverging_inputs"), attempt)
        return self._code(unit, p, family, "repair")

    def arbitrate(self, unit: UnitSpec, case: Case) -> tuple[str, Case | None]:
        self.current_role = "arbitrate"
        verdict, exp = parse.parse_verdict(self.complete(templates.arbiter_prompt(unit, self.spec_of(unit), case, []), "arbiter"))
        self.log.append({"role": "arbitrate", "unit": unit.id, "status": verdict})
        return verdict, (Case(case.id, case.input, exp, case.source) if verdict == "fix" and exp is not None else None)

    def write(self, unit: UnitSpec, family: str, inputs: list[dict[str, Any]] | None) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
        spec = self.spec_of(unit)
        self.current_role = "write"
        if inputs is None:
            inputs = parse.parse_inputs(self.complete(templates.test_inputs_prompt(unit, spec), family)) or []
        if not inputs:
            return []
        ans = parse.parse_answers(self.complete(templates.test_answers_prompt(unit, spec, inputs), family), len(inputs))
        self.log.append({"role": "write", "family": family, "unit": unit.id, "status": "ok" if ans is not None else "contract_violation"})
        if ans is None:  # malformed or truncated reply: the writer abstains on everything rather than guessing
            return [(i, None) for i in inputs]
        return [(inp, ans.get(i)) for i, inp in enumerate(inputs)]
