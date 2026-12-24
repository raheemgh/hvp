"""Phase 2 unit builder (spec 03): candidates -> gates -> differential selection -> oracle-suspect -> repair ladder.
Plus incremental integration with frozen units (spec 03 section 10)."""
from __future__ import annotations

import copy
import time
from dataclasses import dataclass, field
from typing import Any

from hvp.ame.client import ProviderUnavailable, SpendCapReached
from hvp.core.canon import sha256_hex
from hvp.runner.executor import Executor

from .differential import Selection, _pick, select
from .gates import GateRunner
from .models import Candidate, CandReport, ModelClient, Pool, UnitSpec
from .oracle import suspect_tests
from .split_search import find_splitting_inputs

STRATEGIES = ("from_spec", "tests_first", "template_adapt")
PAID_GATES = ("danger", "availability", "repeat")  # CR-034: where the paid family may be called besides the last repair rung


class BudgetExceeded(Exception):
    pass


class FrozenError(Exception):
    pass


@dataclass
class CallBudget:
    max_calls: int
    used: int = 0

    def use(self, n: int = 1) -> None:
        if self.used + n > self.max_calls:
            raise BudgetExceeded(f"LLM call budget {self.max_calls} exhausted")
        self.used += n


@dataclass(frozen=True)
class Features:
    n_candidates: int = 3
    use_differential: bool = True
    tie_break: str = "lint_then_family_rank"
    agreed_requires_distinct_families: bool = True
    oracle_suspect_rule: bool = True
    repair_ladder: tuple[str, ...] = ("alt_free", "strong_free", "paid_mid", "claude")
    max_rungs: int = 4
    flaky_reruns: int = 3
    use_lint: bool = True
    regenerate_truncated: bool = True
    quarantine_unresolved: bool = False  # CR-011: an unresolved LLM-written test is dropped + unit flagged, not blocked
    golden_authoritative: bool = False  # CR-012: user examples/fixtures are never arbitrated; conflicts are escalated only after repair
    fallback_best_golden: bool = False  # CR-012: if only LLM-written tests still fail, deliver the best golden-passing candidate, flagged
    hardcode_gate: bool = False  # CR-014: reject candidates that special-case test inputs
    paid_gates: tuple[str, ...] = ()  # CR-034: subset of PAID_GATES; empty = the paid family is only the last repair rung (wip10.2 behaviour)
    paid_max_calls: int = 3  # CR-034: paid calls per unit across every gate and the repair rung
    danger_difficulty: float = 0.45  # CR-034: the "danger" gate only looks at units at least this difficult
    unit_deadline_s: float = 600.0  # CR-034: after this the "availability" gate sends the repair straight to the paid rung
    # CR-053: when two or more passing candidates agree on every differential input, search (locally, no model) for inputs that split them. 0 = off.
    split_search_inputs: int = 0  # the size of the swept sample every candidate runs on
    split_search_found: int = 20  # at most this many splitting inputs join `diff_inputs`
    split_search_deadline_s: float = 30.0
    split_search_seed: int = 20261204

    @staticmethod
    def from_params(p: dict[str, Any]) -> Features:
        p2 = p["phase2"]
        diff = p2.get("differential", {})
        return Features(
            n_candidates=p2["candidates"],
            tie_break=diff.get("tie_break", "shortest"),
            agreed_requires_distinct_families=diff.get("agreed_requires_distinct_families", False),
            repair_ladder=tuple(p2["repair"]["ladder"]),
            max_rungs=p2["repair"]["max_rungs"],
            flaky_reruns=p2.get("tests", {}).get("flaky_reruns", 0),
            quarantine_unresolved=p2.get("tests", {}).get("quarantine_unresolved", False),
            golden_authoritative=p2.get("tests", {}).get("golden_authoritative", False),
            fallback_best_golden=p2.get("tests", {}).get("fallback_best_golden", False),
            hardcode_gate=p2.get("tests", {}).get("hardcode_gate", False),
            split_search_inputs=int(diff.get("split_search", {}).get("max_inputs", 0)),
            split_search_found=int(diff.get("split_search", {}).get("max_found", 20)),
            split_search_deadline_s=float(diff.get("split_search", {}).get("deadline_s", 30.0)),
            split_search_seed=int(diff.get("split_search", {}).get("seed", 20261204)),
        )


@dataclass
class UnitRecord:
    unit_id: str
    state: str = "FAILED"  # VERIFIED | FAILED | ESCALATED
    code: str | None = None
    lang: str = "python"
    n_pass: int = 0
    diff_dis: bool = False
    agreed: bool = False
    same_family_only: bool = False
    repairs: list[dict[str, Any]] = field(default_factory=list)
    tests_state: str = "trusted"
    flaky_tests: list[str] = field(default_factory=list)
    llm_calls: int = 0
    difficulty: float = 0.5
    monolithic: bool = False
    oracle_llm_only: bool = False
    selection_state: str = "none"
    note: str = ""
    known_failing: list[str] = field(default_factory=list)
    n_cases: int = 0
    best_code: str | None = None  # best failing candidate (for the Claude packet)
    last_failing: list[tuple[Any, Any]] = field(default_factory=list)
    golden_conflict: bool = False
    divergence: dict[str, Any] = field(default_factory=dict)  # unresolved split: behaviours + their outputs (for the Claude packet)
    lost: int = 0  # CR-034: free candidate generations that could not be reached
    paid_calls: int = 0  # CR-034: paid calls attempted for this unit (a call refused by the spend ceiling is not counted)
    paid_gates: list[str] = field(default_factory=list)  # CR-034: which gate made each paid call: danger | availability | repeat | repair
    paid_blocked: str = ""  # CR-034: why the paid family could not be used (spend ceiling, unreachable)
    paid_hashes: list[str] = field(default_factory=list)  # CR-036: sha256 of every code the paid family wrote for this unit (candidate or repair)
    # CR-049: every candidate that entered the selection and every repair attempt (id, family, gate verdict, behaviour group, code hash) and its code. Bookkeeping
    # for the pilot's scoring against the hidden suite: no decision reads either field.
    cand_log: list[dict[str, Any]] = field(default_factory=list, repr=False, compare=False)
    cand_codes: dict[str, str] = field(default_factory=dict, repr=False, compare=False)
    split_search: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)  # CR-053: what the directed search did (empty when it did not run)
    started: float = field(default_factory=time.monotonic, repr=False, compare=False)

    @property
    def code_hash(self) -> str | None:
        return sha256_hex(self.code) if self.code is not None else None


def _fb(models: ModelClient, cand: Candidate, outcome: str) -> None:
    """Report the downstream verdict on a candidate (accepted | rejected_by_gate | rejected_by_vote) back to the model transport,
    which feeds the router's EWMA and probation promotion (spec 05). Optional - fakes and replays have no `feedback` - and
    best effort: telemetry must never break a build."""
    fn = getattr(models, "feedback", None)
    if callable(fn):
        try:
            fn(cand, outcome)
        except Exception:  # noqa: BLE001 - unknown/expired lease, gateway down: the verdict is simply not recorded
            pass


def _search_splits(unit: UnitSpec, ex: Executor, reports: list[CandReport], pool: Pool, feat: Features, rec: UnitRecord, sel: Selection) -> tuple[UnitSpec, Selection]:
    """CR-053: the passing candidates agree on every differential input (or form a majority). Look for inputs that split them; whatever is found joins `diff_inputs` for
    the rest of the unit and the selection is taken again, so a disagreement the known inputs could not show reaches the escalation / repair / arbiter machinery."""
    res = find_splitting_inputs(ex, unit, [r for r in reports if r.passed], max_inputs=feat.split_search_inputs, max_found=feat.split_search_found,
                                deadline_s=feat.split_search_deadline_s, seed=feat.split_search_seed)
    rec.split_search = {"ran": res.ran, "seeds": res.seeds, "hot": res.hot, "sampled": res.sampled, "found": len(res.found), "timed_out": res.timed_out,
                        "skipped_jobs": res.skipped, "state_before": sel.state, "inputs": res.found}
    if not res.found:
        return unit, sel
    extended = copy.copy(unit)
    extended.diff_inputs = [*(unit.diff_inputs or [c.input for c in unit.all_cases()]), *res.found]
    after = _select(extended, ex, reports, pool, feat)
    rec.split_search["state_after"] = after.state
    return extended, after


def _log_candidate(rec: UnitRecord, cand: Candidate, rep: CandReport, stage: str, group: int | None) -> None:
    """CR-049: bookkeeping only. A candidate with no code (an unreachable family, an empty reply) is logged without a hash."""
    rec.cand_log.append({"id": cand.id, "family": cand.family, "strategy": cand.strategy, "stage": stage, "passed": bool(rep.passed), "failed_gate": rep.failed_gate,
                         "group": group, "code_hash": sha256_hex(cand.code) if cand.code else None})
    if cand.code:
        rec.cand_codes[cand.id] = cand.code


def _log_selection(rec: UnitRecord, reports: list[CandReport], sel: Selection) -> None:
    """CR-049: log the candidates that entered the selection with their behaviour group (0 = the largest group of candidates that agree on every differential
    input). A single passing candidate is its own group 0; a candidate that failed a gate has no group."""
    group_of = {cid: gi for gi, g in enumerate(sel.groups) for cid in g}
    if sel.state == "single" and sel.chosen is not None:
        group_of[sel.chosen.cand.id] = 0
    for r in reports:
        _log_candidate(rec, r.cand, r, "candidate", group_of.get(r.cand.id))


def _feedback_selection(models: ModelClient, cands: list[Candidate], reports: list[CandReport], sel: Selection) -> None:
    """Verdicts for the first-round candidates once the selection is final. An unresolved `split` gets none: the vote is undecided."""
    top = set(sel.groups[0]) if sel.state == "majority" and sel.groups else set()
    for c, r in zip(cands, reports, strict=True):
        if not r.passed:
            _fb(models, c, "rejected_by_gate")
        elif sel.state in ("agreed", "single"):
            _fb(models, c, "accepted")
        elif sel.state == "majority":
            _fb(models, c, "accepted" if c.id in top else "rejected_by_vote")


def _take_disputes(models: ModelClient, unit_id: str) -> list[tuple[str, str]]:
    fn = getattr(models, "take_disputes", None)
    return list(fn(unit_id)) if callable(fn) else []


def _make_candidates(unit: UnitSpec, models: ModelClient, pool: Pool, feat: Features, budget: CallBudget, rec: UnitRecord) -> list[Candidate]:
    cands: list[Candidate] = []
    lost: list[ProviderUnavailable] = []
    fams = [pool.families[i % len(pool.families)] for i in range(feat.n_candidates)]
    for i, fam in enumerate(fams):
        strat = STRATEGIES[i % len(STRATEGIES)]
        budget.use()
        rec.llm_calls += 1
        try:
            code = models.generate(unit, fam, strat, 0)
        except ProviderUnavailable as e:  # CR-025: one unreachable family must not abort the unit; its empty reply fails the parse gate
            lost.append(e)
            code = ""
        if code and fam in pool.paid_workers:
            rec.paid_hashes.append(sha256_hex(code))  # CR-039: a declared paid worker's code is attributed to the paid model
        cands.append(Candidate(f"{unit.id}#c{i}", fam, strat, f"{fam}-model", code, unit.lang, getattr(models, "last_lease", None)))
    rec.lost = len(lost)
    if lost and len(lost) == len(cands):
        raise lost[-1]  # nothing was obtained at all: that is an outage, not a model failure
    return cands


def _paid_ok(pool: Pool, feat: Features, rec: UnitRecord) -> bool:
    """May this unit still call the paid family? (declared, under the per-unit cap, not refused or unreachable earlier in this unit)"""
    return pool.paid_family is not None and rec.paid_calls < feat.paid_max_calls and not rec.paid_blocked


def _add_paid(unit: UnitSpec, models: ModelClient, pool: Pool, gates: GateRunner, feat: Features, budget: CallBudget, rec: UnitRecord,
              cands: list[Candidate], reports: list[CandReport], gate: str) -> bool:
    """CR-034: one independent candidate from the paid family, through the SAME gates as any free candidate. A truncated reply is retried once
    (counted). A refused spend ceiling or an unreachable paid endpoint degrades to free-only for the rest of the unit."""
    for _ in range(2):
        if not _paid_ok(pool, feat, rec):
            return False
        budget.use()
        rec.llm_calls += 1
        rec.paid_calls += 1
        fam = pool.paid_family or ""
        try:
            code = models.generate(unit, fam, "from_spec", 0)
        except SpendCapReached as e:
            rec.paid_calls -= 1  # nothing was sent
            rec.paid_blocked = str(e)[:160]
            return False
        except ProviderUnavailable as e:
            rec.paid_blocked = f"paid family unreachable: {str(e)[:120]}"
            return False
        rec.paid_gates.append(gate)
        rec.paid_hashes.append(sha256_hex(code))
        cand = Candidate(f"{unit.id}#p{rec.paid_calls}", fam, "from_spec", f"{fam}-model", code, unit.lang, getattr(models, "last_lease", None))
        rep = gates.run_all(unit, cand)
        if rep.failed_gate == "parse" and len(rec.paid_gates) < 2 and _paid_ok(pool, feat, rec):
            _fb(models, cand, "rejected_by_gate")  # the truncated first attempt is replaced: its verdict is final
            continue
        cands.append(cand)
        reports.append(rep)
        return True
    return False


def _regenerate_truncated(unit: UnitSpec, models: ModelClient, gates: GateRunner, cands: list[Candidate], reports: list[CandReport],
                          budget: CallBudget, rec: UnitRecord, skip_family: str | None = None) -> None:
    """Spec 03 section 4: truncated output (parse failure) is regenerated once. The paid family is never regenerated here: its own retry is counted."""
    for i, rep in enumerate(reports):
        if rep.failed_gate == "parse" and cands[i].family != skip_family:
            c = cands[i]
            budget.use()
            rec.llm_calls += 1
            _fb(models, c, "rejected_by_gate")  # the truncated first attempt is replaced: its verdict is final
            try:
                code = models.generate(unit, c.family, c.strategy, 1)
            except ProviderUnavailable:
                code = ""  # CR-025: the regeneration could not be reached; the candidate stays failed
            new = Candidate(c.id + "r", c.family, c.strategy, c.model, code, c.lang, getattr(models, "last_lease", None))
            cands[i], reports[i] = new, gates.run_all(unit, new)


def _repair_family(pool: Pool, base_family: str, used: list[str], rung: str, must_change: bool) -> str:
    if rung == "strong_free":
        return pool.strong_family or pool.families[0]
    if rung == "paid_mid" and pool.paid_family:
        return pool.paid_family
    order = [f for f in pool.families if f != base_family] or pool.families
    fresh = [f for f in order if f not in used]
    return (fresh or order)[0]


def build_unit(unit: UnitSpec, models: ModelClient, pool: Pool, ex: Executor, feat: Features, budget: CallBudget | None = None) -> UnitRecord:
    budget = budget or CallBudget(10**9)
    gates = GateRunner(ex, flaky_reruns=feat.flaky_reruns, use_lint=feat.use_lint, use_hardcode=feat.hardcode_gate)
    rec = UnitRecord(unit.id, lang=unit.lang, difficulty=unit.difficulty, monolithic=unit.monolithic,
                     oracle_llm_only=set(unit.oracle_sources) == {"llm_written"})
    rec.tests_state = "trusted" if set(unit.oracle_sources) & {"golden_examples", "recorded_fixtures", "openapi_contract", "reproducer", "reference_impl"} else (
        "dual_agreed" if unit.generated else "single")
    rec.n_cases = len(unit.all_cases())
    try:
        paid_added = False
        try:
            cands = _make_candidates(unit, models, pool, feat, budget, rec)
            reports = [gates.run_all(unit, c) for c in cands]
        except ProviderUnavailable as outage:
            cands, reports = [], []
            if not ("availability" in feat.paid_gates and _add_paid(unit, models, pool, gates, feat, budget, rec, cands, reports, "availability")):
                raise outage from None
            paid_added = True  # CR-034: no free provider answered at all; the paid family supplies the candidate
        if feat.regenerate_truncated:
            _regenerate_truncated(unit, models, gates, cands, reports, budget, rec, skip_family=pool.paid_family)
        if "availability" in feat.paid_gates and not paid_added and len(cands) - rec.lost < 2:
            paid_added = _add_paid(unit, models, pool, gates, feat, budget, rec, cands, reports, "availability")  # fewer than 2 healthy free candidates
        sel = _select(unit, ex, reports, pool, feat)
        if ("danger" in feat.paid_gates and not paid_added and sel.state == "single" and unit.difficulty >= feat.danger_difficulty
                and _add_paid(unit, models, pool, gates, feat, budget, rec, cands, reports, "danger")):
            paid_added = True  # a unit resting on ONE passing candidate gets an independent second opinion
            sel = _select(unit, ex, reports, pool, feat)
        if feat.split_search_inputs > 0 and feat.use_differential and sel.state in ("agreed", "majority"):
            unit, sel = _search_splits(unit, ex, reports, pool, feat, rec, sel)
        if paid_added and sel.state == "split":
            # The independent candidate and the free one behave differently: that is not delivered silently (spec: fail closed).
            rec.n_pass, rec.selection_state, rec.divergence = sel.n_pass, sel.state, sel.divergence
            _log_selection(rec, reports, sel)
            free = [r for r in reports if r.passed and r.cand.family != pool.paid_family] or [r for r in reports if r.passed]
            rec.best_code = free[0].cand.code
            rec.state = "ESCALATED"
            rec.note = (f"paid gate '{rec.paid_gates[-1]}': the independent candidate disagrees with the free one on {len(sel.diverging_inputs)} "
                        "input(s); Claude packet (manual) required")
            return rec
        suspects: list[str] = []
        if sel.chosen is None and feat.oracle_suspect_rule:
            suspects = suspect_tests(ex, unit, reports, unit.diff_inputs or [c.input for c in unit.all_cases()])
            if suspects:
                unit, resolved, disputed = _resolve_suspects(unit, models, suspects, budget, rec, feat.quarantine_unresolved, feat.golden_authoritative)
                if disputed:
                    rec.tests_state = "disputed"
                if not resolved:
                    rec.state, rec.tests_state, rec.note = "ESCALATED", "oracle_suspect", f"oracle_suspect:{suspects}"
                    _log_selection(rec, reports, sel)
                    return rec
                reports = [gates.run_all(unit, c) for c in cands]
                sel = _select(unit, ex, reports, pool, feat)
        rec.n_pass, rec.selection_state = sel.n_pass, sel.state
        rec.divergence = sel.divergence
        _log_selection(rec, reports, sel)
        _feedback_selection(models, cands, reports, sel)
        rec.flaky_tests = sorted({t for r in reports for t in r.flaky_tests})
        if sel.chosen is not None:
            rec.state, rec.code = "VERIFIED", sel.chosen.cand.code
            rec.diff_dis, rec.agreed, rec.same_family_only = sel.diff_dis, sel.agreed, sel.same_family_only
            return rec
        return _repair(unit, models, pool, ex, feat, gates, reports, sel, budget, rec)
    except BudgetExceeded as e:
        rec.state, rec.note = "FAILED", str(e)
        return rec


def _select(unit: UnitSpec, ex: Executor, reports: list[CandReport], pool: Pool, feat: Features) -> Selection:
    passing = [r for r in reports if r.passed]
    if feat.use_differential:
        inputs = unit.diff_inputs or [c.input for c in unit.all_cases()]
        return select(ex, unit, passing, pool, inputs, feat.tie_break, feat.agreed_requires_distinct_families)
    if not passing:
        return Selection("none", None)
    return Selection("single" if len(passing) == 1 else "agreed", _pick(passing, pool, feat.tie_break), n_pass=len(passing))


def _resolve_suspects(unit: UnitSpec, models: ModelClient, suspects: list[str], budget: CallBudget, rec: UnitRecord,
                      quarantine: bool = False, golden_authoritative: bool = False) -> tuple[UnitSpec, bool, bool]:
    """Ask the arbiter (third writer) about each suspect test. Returns (corrected unit, resolved?, disputed?).

    Finding F-2 (v1.2 test-suite): >=2 families agreeing while failing the same test is ALSO what a shared, correlated
    model mistake looks like, so agreement alone cannot decide "wrong test" vs "wrong code"; the arbiter decides.
    The user's own examples/fixtures are authoritative: never rewritten; if the arbiter does not confirm them the unit
    is escalated to the user. An unresolved LLM-written test is escalated (v1.1) or - with ``quarantine`` (CR-011) -
    dropped from the unit and the unit is marked disputed (flagged, not blocked).
    """
    u = copy.copy(unit)
    u.acceptance, u.generated = list(unit.acceptance), list(unit.generated)
    disputed = False
    for tid in suspects:
        case = next((c for c in unit.all_cases() if c.id == tid), None)
        if case is None:
            return unit, False, disputed
        if case.source in ("golden", "fixture") and golden_authoritative:
            # CR-012: an LLM arbiter shares the blind spot of the candidates that agree against the example, and the
            # user's example is the stronger evidence. Never arbitrate it: try the repair ladder first; if that fails
            # the escalation note says the example itself may be wrong.
            rec.golden_conflict = True
            continue
        budget.use()
        rec.llm_calls += 1
        try:
            verdict, fixed = models.arbitrate(unit, case)
        except ProviderUnavailable:  # CR-025: an arbiter that cannot be reached decides nothing ("unknown")
            verdict, fixed = "unknown", None
        if case.source in ("golden", "fixture"):
            if verdict != "keep":
                return unit, False, disputed  # spec 02 section 6: never rewritten; conflict goes to the user/Claude
            continue
        if verdict == "fix" and fixed is not None:
            u.generated = [fixed if c.id == tid else c for c in u.generated]
        elif verdict == "unknown":
            if not quarantine:
                return unit, False, disputed
            u.generated = [c for c in u.generated if c.id != tid]
            disputed = True
        # verdict == "keep": the test stands and repair proceeds
    return u, True, disputed


def _failing_evidence(unit: UnitSpec, ex: Executor, rep: CandReport) -> list[tuple[Any, Any]]:
    if rep.failed_gate != "acceptance" or not rep.failed_tests:
        return []
    fc = [c for c in unit.all_cases() if c.id in set(rep.failed_tests)]
    got = ex.eval(rep.cand.lang, rep.cand.code, unit.fn, [c.input for c in fc]).outs
    return list(zip(fc, got, strict=True))


def _repair(unit: UnitSpec, models: ModelClient, pool: Pool, ex: Executor, feat: Features, gates: GateRunner,
            reports: list[CandReport], sel: Selection, budget: CallBudget, rec: UnitRecord) -> UnitRecord:
    base = min(reports, key=lambda r: (len(r.failed_tests) if r.failed_gate == "acceptance" else 99, pool.rank(r.cand.family)))
    gen_ids = {c.id for c in unit.generated}
    fallback: list[CandReport | None] = [None]

    def consider(r: CandReport) -> None:
        """Candidate that passes every golden/fixture test and fails only LLM-written ones."""
        if r.failed_gate == "acceptance" and r.failed_tests and set(r.failed_tests) <= gen_ids:
            cur = fallback[0]
            if cur is None or len(r.failed_tests) < len(cur.failed_tests):
                fallback[0] = r

    def finish_with_fallback(note: str) -> UnitRecord | None:
        fb = fallback[0]
        if feat.fallback_best_golden and fb is not None:
            rec.state, rec.code, rec.n_pass, rec.selection_state = "VERIFIED", fb.cand.code, 1, "fallback"
            rec.tests_state, rec.known_failing, rec.note = "unsatisfied", list(fb.failed_tests), note
            return rec
        return None

    for r0 in reports:
        consider(r0)
    used: list[str] = []
    last_sig: tuple[Any, ...] | None = None
    rungs = 0
    force_paid = False  # CR-034 "repeat": the same failure twice
    pending_gate: str | None = None  # CR-034: why the free rungs were skipped (labels the paid rung that follows)
    for rung in feat.repair_ladder:
        if rungs >= feat.max_rungs:
            break
        if rung not in ("paid_mid", "claude") and "paid_mid" in pool.rungs_available and _paid_ok(pool, feat, rec):
            if "availability" in feat.paid_gates and (time.monotonic() - rec.started) > feat.unit_deadline_s:
                pending_gate = "availability"
                continue
            if "repeat" in feat.paid_gates and force_paid:
                pending_gate = "repeat"
                continue
        if rung == "claude":
            done = finish_with_fallback("ladder exhausted; delivered best golden-passing candidate")
            if done:
                return done
            rec.best_code, rec.last_failing = base.cand.code, _failing_evidence(unit, ex, base)
            rec.state, rec.note = "ESCALATED", "ladder exhausted; Claude packet (manual) required" + ("; possible_golden_error" if rec.golden_conflict else "")
            return rec
        if rung not in pool.rungs_available:
            continue
        if rung == "paid_mid" and not _paid_ok(pool, feat, rec):
            continue  # CR-034: per-unit paid cap reached, or the paid family was refused/unreachable earlier in this unit
        rungs += 1
        fam = _repair_family(pool, base.cand.family, used, rung, must_change=last_sig is not None)
        used.append(fam)
        failing = _failing_evidence(unit, ex, base)
        packet = {"failed_tests": base.failed_tests, "failed_gate": base.failed_gate, "diverging_inputs": sel.diverging_inputs,
                  "gate_info": [g.info for g in base.gates if not g.passed], "failing": failing}
        budget.use()
        rec.llm_calls += 1
        if rung == "paid_mid":
            rec.paid_calls += 1
            rec.paid_gates.append(pending_gate or "repair")
        try:
            code = models.repair(unit, base.cand.code, packet, rung, fam, rungs)
        except SpendCapReached as e:
            if not feat.paid_gates or rung != "paid_mid":
                raise  # wip10.2 behaviour when no gate is enabled
            rec.paid_calls -= 1
            rec.paid_gates.pop()
            rec.paid_blocked = str(e)[:160]
            rec.repairs.append({"rung": rung, "family": fam, "passed": False, "failed": [], "gate": None, "unavailable": True})
            continue
        except ProviderUnavailable:  # CR-025: this rung is unreachable; the ladder moves on instead of aborting the unit
            rec.repairs.append({"rung": rung, "family": fam, "passed": False, "failed": [], "gate": None, "unavailable": True})
            continue
        if rung == "paid_mid" or fam in pool.paid_workers:
            rec.paid_hashes.append(sha256_hex(code))
        new = Candidate(f"{unit.id}#r{rungs}", fam, "repair", f"{fam}-model", code, unit.lang, getattr(models, "last_lease", None))
        rep = gates.run_all(unit, new)
        _log_candidate(rec, new, rep, "repair", None)
        rec.repairs.append({"rung": rung, "family": fam, "passed": rep.passed, "failed": rep.failed_tests, "gate": rep.failed_gate})
        # The repairing model may DISPUTE a test instead of guessing (spec 09 R5, reply `HVP:TEST_WRONG <id>: <reason>`). That reply
        # carries no code, so it is not a candidate and gets no verdict; the dispute itself goes to the same arbiter / golden-authority
        # rules as an oracle-suspect test (never a separate code path).
        raised = _take_disputes(models, unit.id)
        if not raised:
            _fb(models, new, "accepted" if rep.passed else "rejected_by_gate")
        if rep.passed:
            rec.state, rec.code, rec.n_pass, rec.selection_state = "VERIFIED", code, 1, "repaired"
            return rec
        consider(rep)
        disputed = [cid for cid, _why in raised if any(c.id == cid for c in unit.all_cases())]
        if disputed:
            rec.repairs[-1]["disputed"] = disputed
            fixed_unit, resolved, quarantined = _resolve_suspects(unit, models, disputed, budget, rec, feat.quarantine_unresolved, feat.golden_authoritative)
            if quarantined:
                rec.tests_state = "disputed"
            if not resolved:
                rec.best_code, rec.last_failing = base.cand.code, _failing_evidence(unit, ex, base)
                rec.state, rec.tests_state, rec.note = "ESCALATED", "oracle_suspect", f"oracle_suspect:{disputed}"
                return rec
            if fixed_unit.generated != unit.generated or fixed_unit.acceptance != unit.acceptance:  # the arbiter corrected or dropped a test
                unit = fixed_unit
                gen_ids.clear()
                gen_ids.update(c.id for c in unit.generated)
                again = gates.run_all(unit, base.cand)  # the current best may simply have been right all along
                if again.passed:
                    rec.state, rec.code, rec.n_pass, rec.selection_state = "VERIFIED", base.cand.code, 1, "repaired"
                    return rec
                base = again
        sig = (tuple(rep.failed_tests), rep.failed_gate)
        if sig == last_sig:  # progress monitor: same failure twice -> the next rung MUST use a different family
            used.append(fam)
            force_paid = True
        last_sig = sig
        # Only an attempt that failed ACCEPTANCE can be compared by its number of failing tests. A failure at any other gate (parse,
        # lint, signature, secrets, hardcode, fuzz) has failed_tests == [] and used to count as "0 failing tests": it won this
        # comparison and replaced the closest candidate as the base of the next rung.
        if rep.failed_gate == "acceptance" and len(rep.failed_tests) <= len(base.failed_tests):
            base = rep
    done = finish_with_fallback("repair ladder exhausted; delivered best golden-passing candidate")
    if done:
        return done
    rec.best_code, rec.last_failing = base.cand.code, _failing_evidence(unit, ex, base)
    rec.state, rec.note = "FAILED", "repair ladder exhausted" + ("; possible_golden_error" if rec.golden_conflict else "")
    return rec


class FrozenStore:
    """Frozen units are immutable (spec 03 section 10): re-freezing with different content is an error."""

    def __init__(self) -> None:
        self._h: dict[str, str] = {}

    def freeze(self, unit_id: str, code: str) -> str:
        h = sha256_hex(code)
        if unit_id in self._h and self._h[unit_id] != h:
            raise FrozenError(f"unit {unit_id} is frozen with hash {self._h[unit_id][:12]}")
        self._h[unit_id] = h
        return h

    def hash_of(self, unit_id: str) -> str | None:
        return self._h.get(unit_id)


def levels(units: list[UnitSpec]) -> list[list[UnitSpec]]:
    by_id = {u.id: u for u in units}
    depth: dict[str, int] = {}

    def d(uid: str, stack: tuple[str, ...] = ()) -> int:
        if uid in stack:
            raise ValueError(f"dependency cycle at {uid}")
        if uid not in depth:
            depth[uid] = 1 + max((d(x, (*stack, uid)) for x in by_id[uid].deps), default=0)
        return depth[uid]

    for u in units:
        d(u.id)
    out: dict[int, list[UnitSpec]] = {}
    for u in units:
        out.setdefault(depth[u.id], []).append(u)
    return [out[k] for k in sorted(out)]


def build_project(units: list[UnitSpec], models: ModelClient, pool: Pool, ex: Executor, feat: Features,
                  budget: CallBudget | None = None) -> tuple[dict[str, UnitRecord], FrozenStore]:
    store, recs = FrozenStore(), {}
    for level in levels(units):
        for u in level:
            r = build_unit(u, models, pool, ex, feat, budget)
            recs[u.id] = r
            if r.state == "VERIFIED" and r.code is not None:
                store.freeze(u.id, r.code)
    return recs, store
