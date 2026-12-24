"""Fault-injection experiment with REAL code execution (see reports/FAULT_INJECTION.md).

What is real: the pipeline (gates, differential, oracle-suspect, repair ladder, risk/flags), every candidate's
outputs (executed in the sandbox), the hidden tests. What is modelled: the *models* - a model either returns the
reference solution or a realistic wrong one (AST mutant / syntax slip / hallucinated import), with an explicit error
rate, error correlation across models and test-writer errors. All assumptions live in SimParams.
"""
from __future__ import annotations

import ast
import json
import math
import random
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from hvp.core.canon import canonical_json, sha256_hex
from hvp.phase2.gates import GateRunner
from hvp.phase2.models import Candidate, Case, Pool, UnitSpec
from hvp.phase2.oracle import author_tests
from hvp.phase2.pipeline import CallBudget, Features, build_unit
from hvp.phase3.risk import flag_reasons, risk
from hvp.runner.executor import Executor

from .build_data import DATA
from .tasks import BY_ID, TASKS, TaskDef

FREE = ["f1", "f2", "f3", "f4", "f5"]


def ref_code(td: TaskDef) -> str:
    """Reference text in the SAME normal form as the mutants (ast.unparse). Without this, code length/formatting would reveal
    which candidate is unmutated and bias any length-based tie-break (found in the first full run; see reports)."""
    return ast.unparse(ast.parse(td.ref)) + "\n"


def phi(z: float) -> float:
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


@dataclass(frozen=True)
class SimParams:
    rho_event: float = 0.30  # Gaussian-copula correlation of "this model errs on this task" across models
    rho_mut: float = 0.40  # P(a wrong answer is the shared wrong answer rather than an independent one)
    alpha_subtle: float = 1.0  # wrong answers weighted 1/killcount**alpha (LLM bugs skew subtle/edge-case)
    p_syntax: float = 0.08
    p_import: float = 0.05
    free_a: tuple[float, ...] = (0.12, 0.16, 0.20, 0.24, 0.28)
    slope: float = 0.50  # error grows with difficulty: a + slope*(d-0.3)
    strong_a: float = 0.03
    strong_slope: float = 0.20
    gamma_repair: float = 0.50  # failure evidence halves the error probability (different family)
    gamma_same: float = 0.80  # ... but helps less when the same model repairs its own bug
    stuck: float = 0.50  # P(a failed repair returns the previous wrong code unchanged)
    writer_err0: float = 0.03
    writer_slope: float = 0.12
    edge_mult: float = 2.0
    rho_writer: float = 0.40
    rho_writer_val: float = 0.50  # two wrong writers produce the same wrong value
    edge_rate: float = 0.25
    k_writer_inputs: int = 6
    arbiter_acc: float = 0.85
    flaky_rate: float = 0.0
    golden_n: int = 3
    review_note: str = "human/Claude review is NOT modelled; flagged-wrong counts as caught"


@dataclass(frozen=True)
class Arm:
    name: str
    kind: str = "pipeline"  # oneshot | pipeline
    families: tuple[str, ...] = ("f1",)
    n_candidates: int = 1
    differential: bool = False
    writers: bool = False
    ladder: tuple[str, ...] = ("alt_free", "alt_free", "alt_free")
    max_rungs: int = 3
    flaky_reruns: int = 0
    tie_break: str = "shortest"
    agreed_distinct: bool = False
    oracle_rule: bool = False
    policy: str | None = None  # None | "v1.1" | "v1.2"
    quarantine: bool = False
    golden_auth: bool = False
    fallback: bool = False
    writers_min_difficulty: float = 0.0  # H15: LLM-written tests only for units at least this difficult
    strong: str | None = None
    rungs_available: tuple[str, ...] = ("alt_free", "strong_free")


HLADDER = ("alt_free", "strong_free", "paid_mid", "claude")
ARMS: dict[str, Arm] = {a.name: a for a in [
    Arm("C0_free_oneshot", kind="oneshot"),
    Arm("C1_free_loop"),
    Arm("C2_best_of_3", families=("f1", "f2", "f3"), n_candidates=3, ladder=("alt_free", "strong_free", "alt_free"), strong="f1", tie_break="lint_then_family_rank"),
    Arm("C3_plus_differential", families=("f1", "f2", "f3"), n_candidates=3, differential=True, ladder=("alt_free", "strong_free", "alt_free"), strong="f1",
        tie_break="lint_then_family_rank"),
    Arm("H11_full_v1.1", families=("f1", "f2", "f3"), n_candidates=3, differential=True, writers=True, ladder=HLADDER, max_rungs=4,
        oracle_rule=True, policy="v1.1", strong="f1", tie_break="lint_then_family_rank"),
    Arm("P1_probe_shortest_tiebreak", families=("f1", "f2", "f3"), n_candidates=3, differential=True, ladder=("alt_free", "strong_free", "alt_free"), strong="f1",
        tie_break="shortest"),
    Arm("H12_full_v1.2", families=("f1", "f2", "f3"), n_candidates=3, differential=True, writers=True, ladder=HLADDER, max_rungs=4,
        flaky_reruns=3, tie_break="lint_then_family_rank", agreed_distinct=True, oracle_rule=True, policy="v1.2", strong="f1"),
    Arm("H13_v1.2+quarantine", families=("f1", "f2", "f3"), n_candidates=3, differential=True, writers=True, ladder=HLADDER, max_rungs=4,
        flaky_reruns=3, tie_break="lint_then_family_rank", agreed_distinct=True, oracle_rule=True, policy="v1.2", strong="f1", quarantine=True),
    Arm("H14_v1.2_final", families=("f1", "f2", "f3"), n_candidates=3, differential=True, writers=True, ladder=HLADDER, max_rungs=4,
        flaky_reruns=3, tie_break="lint_then_family_rank", agreed_distinct=True, oracle_rule=True, policy="v1.2", strong="f1",
        quarantine=True, golden_auth=True, fallback=True),
    Arm("H15_adaptive_oracle", families=("f1", "f2", "f3"), n_candidates=3, differential=True, writers=True, ladder=HLADDER, max_rungs=4,
        flaky_reruns=3, tie_break="lint_then_family_rank", agreed_distinct=True, oracle_rule=True, policy="v1.2", strong="f1",
        quarantine=True, golden_auth=True, fallback=True, writers_min_difficulty=0.45),
    Arm("S0_strong_oneshot", kind="oneshot", families=("S",)),
    Arm("S1_strong_loop", families=("S",), strong="S"),
]}


class Data:
    def __init__(self) -> None:
        raw = json.loads(DATA.read_text())
        self.tasks: dict[str, dict[str, Any]] = raw["tasks"]
        for tid, t in self.tasks.items():
            t["idx"] = {canonical_json(a): i for i, a in enumerate(t["universe"])}
            t["wrong"] = [m for m in t["mutants"] if m["killed_hidden"]]
            t["hidden_inputs"] = [{"args": t["universe"][i]} for i in t["hidden_idx"]]
            t["hidden_expected"] = [t["ref_outs"][i] for i in t["hidden_idx"]]
            t["edge_keys"] = {canonical_json(a) for a in BY_ID[tid].edge}

    def seeded_executor(self) -> Executor:
        ex = Executor()
        ex.replay_mode = True
        for td in TASKS:
            t = self.tasks[td.id]
            inputs = [{"args": a} for a in t["universe"]]
            ex.seed("python", ref_code(td), td.fn, inputs, t["ref_outs"])
            for m in t["mutants"]:
                ex.seed("python", m["code"], td.fn, inputs, m["outs"])
        return ex


class NoisyExecutor(Executor):
    """Wraps a base executor; flips a fraction of acceptance outputs on each call (a flaky environment)."""

    def __init__(self, base: Executor, rate: float, seed: str) -> None:
        self.base, self.rate, self._rng = base, rate, random.Random(seed)
        self.sandbox, self.static_cache = base.sandbox, base.static_cache

    def eval(self, lang, code, fn, inputs, case_timeout_s=2.0, use_cache=True, tag=""):
        r = self.base.eval(lang, code, fn, inputs, case_timeout_s, use_cache, tag)
        if tag == "acceptance" and self.rate > 0:
            r = replace(r, outs=[{"exc": "FlakyEnv"} if self._rng.random() < self.rate else o for o in r.outs])
        return r


class TrialModel:
    """Implements ModelClient + test writers for one (task, trial). Draws are keyed, so every arm sees the same latent
    luck for the same call (common random numbers => paired, low-variance comparisons)."""

    def __init__(self, td: TaskDef, data: Data, sp: SimParams, seed: str) -> None:
        self.td, self.t, self.sp, self.seed = td, data.tasks[td.id], sp, seed
        self.z0 = random.Random(f"{seed}|z0").gauss(0, 1)
        self.ref = ref_code(td)
        self.author: dict[str, str] = {}
        self.writer_calls = 0
        wrong = self.t["wrong"]
        self.w = [1.0 / (max(1, len(m["killed_hidden"])) ** sp.alpha_subtle) for m in wrong]
        self.shared = random.Random(f"{seed}|shared").choices(wrong, weights=self.w)[0]["code"]
        self._reported: dict[str, Any] = {}

    def r(self, *key: Any) -> random.Random:
        return random.Random(f"{self.seed}|" + "|".join(map(str, key)))

    def p_err(self, fam: str) -> float:
        d, sp = self.td.difficulty, self.sp
        if fam == "S":
            return min(0.9, max(0.01, sp.strong_a + sp.strong_slope * (d - 0.3)))
        return min(0.9, max(0.02, sp.free_a[FREE.index(fam)] + sp.slope * (d - 0.3)))

    def _errs(self, rng: random.Random, p: float) -> bool:
        z = math.sqrt(self.sp.rho_event) * self.z0 + math.sqrt(1 - self.sp.rho_event) * rng.gauss(0, 1)
        return phi(z) < p

    def _bad_code(self, rng: random.Random, avoid: str | None = None) -> str:
        sp, u = self.sp, rng.random()
        if u < sp.p_syntax:
            return self.ref.replace(":\n", "\n", 1)
        if u < sp.p_syntax + sp.p_import:
            return "import requests\n" + self.ref
        if rng.random() < sp.rho_mut:
            return self.shared
        wrong = self.t["wrong"]
        for _ in range(5):
            c = rng.choices(wrong, weights=self.w)[0]["code"]
            if c != avoid:
                return c
        return c

    # ---- ModelClient ----------------------------------------------------------------------------------------
    def generate(self, unit: UnitSpec, family: str, strategy: str, attempt: int) -> str:
        rng = self.r("gen", family, strategy, attempt)
        code = self._bad_code(rng) if self._errs(rng, self.p_err(family)) else self.ref
        self.author[code] = family
        return code

    def repair(self, unit: UnitSpec, code: str, packet: dict[str, Any], rung: str, family: str, attempt: int) -> str:
        rng = self.r("rep", rung, family, attempt, sha256_hex(code)[:12])  # NOT hash(): str hashing is randomised per process
        same = self.author.get(code) == family
        p = min(0.95, self.p_err(family) * (self.sp.gamma_same if same else self.sp.gamma_repair))
        if not self._errs(rng, p):
            new = self.ref
        elif rng.random() < self.sp.stuck and code != self.ref:
            new = code
        else:
            new = self._bad_code(rng, avoid=code)
        self.author[new] = family
        return new

    def _truth(self, inp: dict[str, Any]) -> dict[str, Any]:
        return self.t["ref_outs"][self.t["idx"][canonical_json(inp["args"])]]

    def arbitrate(self, unit: UnitSpec, case: Case) -> tuple[str, Case | None]:
        rng = self.r("arb", case.id, canonical_json(case.expected))
        truth = self._truth(case.input)
        ok = rng.random() < self.sp.arbiter_acc
        if case.expected == truth:  # the test is right
            return ("keep", None) if ok else ("unknown", None)
        if ok:
            return "fix", Case(case.id, case.input, truth, case.source)
        return ("keep", None) if rng.random() < 0.5 else ("unknown", None)

    # ---- test writers -----------------------------------------------------------------------------------------
    def write(self, unit: UnitSpec, family: str, inputs: list[dict[str, Any]] | None) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
        self.writer_calls += 1
        sp, td = self.sp, self.td
        if inputs is None:
            rng = self.r("wpick", family)
            typ = [a for a in self.t["pool"] if canonical_json(a) not in self.t["edge_keys"]]
            edg = [a for a in self.t["pool"] if canonical_json(a) in self.t["edge_keys"]]
            chosen: list[Any] = []
            while len(chosen) < sp.k_writer_inputs:
                src = edg if (rng.random() < sp.edge_rate and edg) else typ
                a = rng.choice(src)
                if a not in chosen:
                    chosen.append(a)
            inputs = [{"args": a} for a in chosen]
        out: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
        for inp in inputs:
            k = canonical_json(inp["args"])
            truth = self._truth(inp)
            p = sp.writer_err0 + sp.writer_slope * td.difficulty
            p = min(0.9, p * (sp.edge_mult if k in self.t["edge_keys"] else 1.0))
            zc = self.r("wz", k).gauss(0, 1)
            rng = self.r("w", family, k)
            z = math.sqrt(sp.rho_writer) * zc + math.sqrt(1 - sp.rho_writer) * rng.gauss(0, 1)
            if phi(z) < p:
                shared_val = self.r("wshared", k).random() < sp.rho_writer_val
                vrng = self.r("wval", k) if shared_val else self.r("wval", family, k)
                wrong = self.t["ref_outs"][vrng.randrange(len(self.t["ref_outs"]))]
                truth = wrong if wrong != truth else {"ok": "__wrong__"}
            out.append((inp, truth))
        return out


@dataclass
class TrialResult:
    task: str
    arm: str
    delivered: bool
    correct: bool
    flagged: bool
    state: str
    calls: int
    any_correct_generated: bool
    signals: dict[str, Any] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)
    note: str = ""


def _correct(ex: Executor, td: TaskDef, t: dict[str, Any], code: str) -> bool:
    r = ex.eval("python", code, td.fn, t["hidden_inputs"])
    return r.load_error is None and r.job_failed is None and r.outs == t["hidden_expected"]


def run_trial(arm: Arm, td: TaskDef, data: Data, sp: SimParams, ex: Executor, params: dict[str, Any], trial: int, seed: str = "exp") -> TrialResult:
    t = data.tasks[td.id]
    tseed = f"{seed}|{td.id}|{trial}"
    model = TrialModel(td, data, sp, tseed)
    exx: Executor = NoisyExecutor(ex, sp.flaky_rate, tseed + "|noise") if sp.flaky_rate > 0 else ex
    unit = UnitSpec(id=td.id, fn=td.fn, params=td.params, difficulty=td.difficulty,
                    allowed_exceptions=frozenset(td.allowed_exc), fuzz_inputs=[{"args": a} for a in t["diff"][:30]],
                    diff_inputs=[{"args": a} for a in t["diff"]])
    unit.acceptance = [Case(f"gold{i}", {"args": a}, model._truth({"args": a}), "golden") for i, a in enumerate(t["golden"][: sp.golden_n])]

    def tally(code: str | None) -> bool:
        return code is not None and _correct(ex, td, t, code)

    if arm.kind == "oneshot":
        gates = GateRunner(exx, use_lint=False)
        fam = arm.families[0]
        code = model.generate(unit, fam, "from_spec", 0)
        if not gates.parse(Candidate("x", fam, "s", "m", code)).passed:
            code = model.generate(unit, fam, "from_spec", 1)  # a human would regenerate on an obvious syntax error
        return TrialResult(td.id, arm.name, True, tally(code), False, "VERIFIED", 2 if code else 1, False)

    pool = Pool(families=list(arm.families), strong_family=arm.strong, rungs_available=arm.rungs_available)
    if arm.writers and td.difficulty >= arm.writers_min_difficulty:
        gen, _stats = author_tests(unit, ["f4", "f5", "f3"], model.write)
        unit.generated = gen
        unit.oracle_sources = ["golden_examples", "llm_written"]
    feat = Features(n_candidates=arm.n_candidates, use_differential=arm.differential, tie_break=arm.tie_break,
                    agreed_requires_distinct_families=arm.agreed_distinct, oracle_suspect_rule=arm.oracle_rule, quarantine_unresolved=arm.quarantine, golden_authoritative=arm.golden_auth, fallback_best_golden=arm.fallback,
                    repair_ladder=arm.ladder, max_rungs=arm.max_rungs, flaky_reruns=arm.flaky_reruns, use_lint=True)
    rec = build_unit(unit, model, pool, exx, feat, CallBudget(70))
    rec.llm_calls += model.writer_calls
    delivered = rec.state == "VERIFIED"
    correct = delivered and tally(rec.code)
    flagged, reasons = False, []
    if delivered and arm.policy:
        r = risk(rec, params["phase3"]["risk_weights"])
        reasons = flag_reasons(rec, r, params["phase3"], arm.policy, n_units=1, rank=0)
        flagged = bool(reasons)
    sig = {"n_pass": rec.n_pass, "diff_dis": rec.diff_dis, "agreed": rec.agreed, "same_family_only": rec.same_family_only,
           "repairs": len(rec.repairs), "flaky": len(rec.flaky_tests), "difficulty": rec.difficulty, "tests_state": rec.tests_state,
           "selection": rec.selection_state,
           "known_failing": len(rec.known_failing), "golden_conflict": rec.golden_conflict, "n_cases": rec.n_cases}
    anyc = any(tally(c) for c in model.author)
    return TrialResult(td.id, arm.name, delivered, correct, flagged, rec.state, rec.llm_calls, anyc, sig, reasons, rec.note[:60])


def summarize(rows: list[TrialResult]) -> dict[str, float]:
    n = len(rows)
    deliv = [r for r in rows if r.delivered]
    wrong = [r for r in deliv if not r.correct]
    silent = [r for r in wrong if not r.flagged]
    caught = [r for r in wrong if r.flagged]
    flagged = [r for r in deliv if r.flagged]
    blocked = [r for r in rows if not r.delivered]
    false_block = [r for r in blocked if r.any_correct_generated]
    return {
        "n": n,
        "success": sum(r.correct for r in rows) / n,  # correct delivery (flagged or not)
        "clean_success": sum(r.correct and not r.flagged for r in rows) / n,
        "wrong_delivery": len(wrong) / n,
        "silent_failure": len(silent) / n,
        "caught_by_flag": len(caught) / n,
        "warn_rate": len(flagged) / n,
        "blocked": len(blocked) / n,
        "false_block": len(false_block) / n,
        "flag_recall": (len(caught) / len(wrong)) if wrong else float("nan"),
        "flag_precision": (len(caught) / len(flagged)) if flagged else float("nan"),
        "calls": sum(r.calls for r in rows) / n,
    }


def run_arm(arm: Arm, data: Data, sp: SimParams, ex: Executor, params: dict[str, Any], trials: int, seed: str = "exp",
            tasks: list[TaskDef] | None = None) -> list[TrialResult]:
    return [run_trial(arm, td, data, sp, ex, params, i, seed) for td in (tasks or TASKS) for i in range(trials)]


def params_dict(sp: SimParams) -> dict[str, Any]:
    return asdict(sp)
