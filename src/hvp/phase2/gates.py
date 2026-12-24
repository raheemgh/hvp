"""Deterministic gates (spec 03 section 6): parse, lint_types, signature, sast_secrets, acceptance, property_fuzz.
Order is by cost; the first failing gate stops the candidate for this round."""
from __future__ import annotations

import ast
import json
import re
import shutil
from typing import Any

from hvp.core.canon import same_out, sha256_hex
from hvp.core.redact import find_secrets
from hvp.runner.executor import Executor
from hvp.runner.sandbox import Limits, resolve_tool, tool_available

from .hardcode import hardcoded_cases
from .models import TRUNCATED_MARKER, Candidate, CandReport, GateResult, UnitSpec

DEFAULT_ALLOWED_IMPORTS = frozenset({
    "re", "math", "json", "datetime", "collections", "itertools", "functools", "decimal", "fractions", "string",
    "typing", "dataclasses", "enum", "operator", "statistics", "textwrap", "unicodedata", "hashlib", "base64",
    "heapq", "bisect", "copy", "abc", "numbers", "__future__"})
FORBIDDEN_CALLS = frozenset({"eval", "exec", "compile", "__import__", "open", "input", "breakpoint", "globals", "locals", "vars"})
FORBIDDEN_ATTRS = frozenset({"system", "popen", "fork", "execv", "execve", "spawn", "rmtree", "remove", "unlink"})
FATAL_LINT = re.compile(r"^(F821|F822|F823|E9\d\d|F7\d\d|F63\d)$")
JS_FORBIDDEN = re.compile(r"\b(require|import|process|eval|Function|fetch|XMLHttpRequest|WebSocket|child_process|globalThis|constructor\.constructor)\b|Math\.random|Date\.now|new\s+Date\s*\(")


def _ruff_available() -> bool:
    return shutil.which("ruff") is not None


class GateRunner:
    def __init__(self, ex: Executor, flaky_reruns: int = 3, determinism_check: bool = False, use_lint: bool = True,
                 use_hardcode: bool = False) -> None:
        self.ex, self.flaky_reruns, self.determinism_check, self.use_lint = ex, flaky_reruns, determinism_check, use_lint
        self.use_hardcode = use_hardcode
        self._lint_cache: dict[str, tuple[bool, int, list[str]]] = ex.static_cache.setdefault("lint", {})
        self._js_parse_cache: dict[str, tuple[bool, str]] = ex.static_cache.setdefault("jsparse", {})

    # ---- 1 parse -------------------------------------------------------------------------------------------
    def parse(self, cand: Candidate) -> GateResult:
        if cand.code == TRUNCATED_MARKER:
            return GateResult("parse", False, {"error": "truncated model reply"})
        if cand.lang == "python":
            try:
                ast.parse(cand.code)
            except SyntaxError as e:
                return GateResult("parse", False, {"error": f"SyntaxError line {e.lineno}"})
            except (ValueError, RecursionError, MemoryError) as e:
                return GateResult("parse", False, {"error": type(e).__name__})
            return GateResult("parse", True)
        if not tool_available("node"):
            return GateResult("parse", False, {"error": "node is not installed (needed for JavaScript units): sudo apt install nodejs"})
        h = sha256_hex(cand.code)
        if h not in self._js_parse_cache:
            r = self.ex.sandbox.run({"candidate.js": cand.code}, [resolve_tool("node"), "--check", "candidate.js"],
                                    Limits(limit_as=False, wall_s=10))
            self._js_parse_cache[h] = (r.ok, (r.stderr or "")[-300:])
        ok, err = self._js_parse_cache[h]
        return GateResult("parse", ok, {} if ok else {"error": err})

    # ---- 2 lint_types (python only: ruff + import allowlist) ------------------------------------------------
    def lint_types(self, unit: UnitSpec, cand: Candidate) -> GateResult:
        if cand.lang != "python":
            return GateResult("lint_types", True, {"note": "no linter configured for javascript", "warnings": 0})
        tree = ast.parse(cand.code)
        allowed = DEFAULT_ALLOWED_IMPORTS | unit.allowed_imports
        bad: list[str] = []
        for node in ast.walk(tree):
            mods: list[str] = []
            if isinstance(node, ast.Import):
                mods = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mods = [(node.module or "").split(".")[0]] if node.level == 0 else ["<relative>"]
            bad += [m for m in mods if m not in allowed]
        if bad:
            return GateResult("lint_types", False, {"error": "import outside allowlist", "modules": sorted(set(bad))})
        warnings = 0
        fatal: list[str] = []
        if self.use_lint:
            if not _ruff_available():
                self._lint_unavailable("ruff is not installed")
                return GateResult("lint_types", True, {"warnings": 0, "lint": "unavailable"})
            h = sha256_hex(cand.code)
            if h not in self._lint_cache:
                # the job's PATH is stripped (sandbox._JOB_PATH): call ruff by the absolute path the parent resolved,
                # otherwise a ruff that lives only in the venv is "not found" inside the job and nothing is checked
                r = self.ex.sandbox.run(
                    {"candidate.py": cand.code},
                    [resolve_tool("ruff"), "check", "--isolated", "--no-cache", "--output-format", "json", "--select", "F,E,W,B,SIM,C4", "--ignore", "E501", "candidate.py"],
                    # no address-space cap: ruff is multi-threaded Rust and one thread per CPU thread overran the 512 MB cap on a
                    # 12-thread laptop ("Ruff crashed"), which silently turned the lint gate off. CPU, wall clock and nproc still apply.
                    Limits(wall_s=15, limit_as=False))
                items: Any = None
                if r.exit_code in (0, 1) and (r.stdout or "").strip():  # ruff: 0 = clean, 1 = findings, and it always prints a JSON list
                    try:
                        items = json.loads(r.stdout)
                    except json.JSONDecodeError:
                        items = None
                if not isinstance(items, list):
                    self._lint_unavailable(f"ruff did not run inside the sandbox ({(r.stderr or '').strip()[-120:] or f'exit {r.exit_code}'})")
                    return GateResult("lint_types", True, {"warnings": 0, "lint": "unavailable"})  # not cached: retried next time
                codes = [str(i.get("code")) for i in items]
                self._lint_cache[h] = (not any(FATAL_LINT.match(c) for c in codes), len(codes), [c for c in codes if FATAL_LINT.match(c)])
            ok, warnings, fatal = self._lint_cache[h]
            if not ok:
                return GateResult("lint_types", False, {"error": "fatal lint", "codes": fatal, "warnings": warnings})
        return GateResult("lint_types", True, {"warnings": warnings})

    def _lint_unavailable(self, why: str) -> None:
        """Absence of the linter is recorded for the report (spec 03 A3.4: absence is recorded, not hidden)."""
        self.ex.static_cache["lint_unavailable"] = why

    # ---- 3 signature ---------------------------------------------------------------------------------------
    def signature(self, unit: UnitSpec, cand: Candidate) -> GateResult:
        if cand.lang == "python":
            tree = ast.parse(cand.code)
            for node in tree.body:
                if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == unit.fn:
                    names = [a.arg for a in [*node.args.posonlyargs, *node.args.args]]
                    if names == unit.params and not node.args.vararg and not node.args.kwonlyargs:
                        return GateResult("signature", True)
                    return GateResult("signature", False, {"error": "parameters differ", "got": names, "want": unit.params})
            return GateResult("signature", False, {"error": "function missing"})
        m = re.search(r"function\s+" + re.escape(unit.fn) + r"\s*\(([^)]*)\)", cand.code) or re.search(
            r"(?:const|let|var)\s+" + re.escape(unit.fn) + r"\s*=\s*(?:async\s*)?\(?([^)=]*)\)?\s*=>", cand.code)
        if not m:
            return GateResult("signature", False, {"error": "function missing"})
        got = [p.strip().split("=")[0].strip() for p in m.group(1).split(",") if p.strip()]
        return GateResult("signature", got == unit.params, {} if got == unit.params else {"error": "parameters differ", "got": got})

    # ---- 4 sast_secrets ------------------------------------------------------------------------------------
    def sast_secrets(self, unit: UnitSpec, cand: Candidate) -> GateResult:
        problems: list[str] = []
        if find_secrets(cand.code, code=True):
            problems.append("secret-like string")
        if cand.lang == "python":
            for node in ast.walk(ast.parse(cand.code)):
                if isinstance(node, ast.Call):
                    f = node.func
                    if isinstance(f, ast.Name) and f.id in FORBIDDEN_CALLS:
                        problems.append(f"forbidden call {f.id}")
                    if isinstance(f, ast.Attribute) and f.attr in FORBIDDEN_ATTRS:
                        problems.append(f"forbidden call .{f.attr}")
                elif isinstance(node, ast.Attribute) and node.attr in {"__subclasses__", "__globals__", "__builtins__", "__code__"}:
                    problems.append(f"introspection {node.attr}")
        else:
            problems += [f"forbidden construct {m.group(0)}" for m in JS_FORBIDDEN.finditer(cand.code)]
        return GateResult("sast_secrets", not problems, {"problems": sorted(set(problems))} if problems else {})

    # ---- 5 acceptance (with flaky-test policy, CR-007) -------------------------------------------------------
    def acceptance(self, unit: UnitSpec, cand: Candidate, cases: list[Any] | None = None) -> GateResult:
        cases = unit.all_cases() if cases is None else cases
        if not cases:
            return GateResult("acceptance", False, {"error": "no acceptance tests"})
        r = self.ex.eval(cand.lang, cand.code, unit.fn, [c.input for c in cases], tag="acceptance")
        if r.load_error:
            return GateResult("acceptance", False, {"error": f"load: {r.load_error}", "failed": [c.id for c in cases]})
        if r.job_failed:
            return GateResult("acceptance", False, {"error": f"job: {r.job_failed}", "failed": [c.id for c in cases]})
        if r.net_attempts or r.violations:
            return GateResult("acceptance", False, {"error": "policy violation", "network_attempts": r.net_attempts, "violations": r.violations})
        failing = [c for c, o in zip(cases, r.outs, strict=True) if not same_out(o, c.expected)]
        flaky: list[str] = []
        failed_ids: list[str] = [c.id for c in failing]
        if failing and self.flaky_reruns > 0:
            # CR-007: a failure is only real if it reproduces. Re-run the failing cases k times, uncached.
            passes = {c.id: 0 for c in failing}
            for _ in range(self.flaky_reruns):
                rr = self.ex.eval(cand.lang, cand.code, unit.fn, [c.input for c in failing], use_cache=False, tag="acceptance")
                for c, o in zip(failing, rr.outs, strict=True):
                    passes[c.id] += int(same_out(o, c.expected))
            failed_ids = []
            for c in failing:
                p = passes[c.id]
                if p == 0:
                    failed_ids.append(c.id)  # reproducible failure
                else:
                    flaky.append(c.id)  # inconsistent: quarantined, reported, never used for repair/oracle rules
                    if p <= self.flaky_reruns / 2:
                        failed_ids.append(c.id)  # mostly failing: still a failure (conservative)
        info: dict[str, Any] = {"failed": failed_ids, "n_cases": len(cases)}
        if flaky:
            info["flaky"] = flaky
        return GateResult("acceptance", not failed_ids, info)

    # ---- 6 property_fuzz (pure units) --------------------------------------------------------------------------
    def property_fuzz(self, unit: UnitSpec, cand: Candidate) -> GateResult:
        if not unit.pure or not unit.fuzz_inputs:
            return GateResult("property_fuzz", True, {"skipped": True})
        r = self.ex.eval(cand.lang, cand.code, unit.fn, unit.fuzz_inputs)
        bad: list[str] = []
        for i, (inp, o) in enumerate(zip(unit.fuzz_inputs, r.outs, strict=True)):
            if "exc" in o and (o["exc"] not in unit.allowed_exceptions):
                bad.append(f"#{i}:{o['exc']}")
            elif "ok" in o:
                for inv in unit.invariants:
                    try:
                        if not inv(inp, o):
                            bad.append(f"#{i}:invariant")
                            break
                    except Exception:  # noqa: BLE001 - invariant code is trusted but may not cover an input
                        continue
        if self.determinism_check and not bad:
            r2 = self.ex.eval(cand.lang, cand.code, unit.fn, unit.fuzz_inputs, use_cache=False)
            if r2.outs != r.outs:
                bad.append("nondeterministic")
        return GateResult("property_fuzz", not bad, {"problems": bad[:5]} if bad else {})

    # ---- pipeline of gates -----------------------------------------------------------------------------------
    def run_all(self, unit: UnitSpec, cand: Candidate, extra_cases: list[Any] | None = None) -> CandReport:
        rep = CandReport(cand)

        def step(g: GateResult) -> bool:
            rep.gates.append(g)
            if not g.passed and rep.failed_gate is None:
                rep.failed_gate = g.name
                rep.failed_tests = list(g.info.get("failed", []))
            if g.name == "lint_types":
                rep.static_score = int(g.info.get("warnings", 0))
            if g.name == "acceptance":
                rep.flaky_tests = list(g.info.get("flaky", []))
            return g.passed

        if not step(self.parse(cand)):
            return rep
        if not step(self.lint_types(unit, cand)):
            return rep
        if not step(self.signature(unit, cand)):
            return rep
        if not step(self.sast_secrets(unit, cand)):
            return rep
        if self.use_hardcode and cand.lang == "python":
            hits = hardcoded_cases(cand.code, unit.all_cases())
            if not step(GateResult("hardcode", not hits, {"cases": hits} if hits else {})):
                return rep
        if not step(self.acceptance(unit, cand, extra_cases)):
            return rep
        step(self.property_fuzz(unit, cand))
        return rep
