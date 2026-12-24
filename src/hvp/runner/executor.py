"""Executor: evaluates a candidate on inputs inside the sandbox, with a per-input result cache.

This is the "worker client" used by the gates (spec 03 section 6). Results are cached by
(language, code hash, function, input) because evaluation is deterministic (spec 05 3.1 cache_key).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from importlib import resources
from typing import Any

from hvp.core.canon import canonical_json, sha256_hex

from .sandbox import JobResult, Limits, LocalSandbox, resolve_tool, tool_available

Out = dict[str, Any]


@dataclass
class EvalResult:
    outs: list[Out]
    load_error: str | None = None
    net_attempts: int = 0
    violations: list[str] = field(default_factory=list)
    job_failed: str | None = None  # timeout / signal / bad exit, if the whole job failed


def _runner_src(lang: str) -> str:
    name = "py_runner.py" if lang == "python" else "js_runner.js"
    return resources.files("hvp.runner").joinpath(name).read_text(encoding="utf-8")


class Executor:
    def __init__(self, sandbox: LocalSandbox | None = None, limits: Limits | None = None, require_net_isolation: bool = False) -> None:
        self.sandbox = sandbox or LocalSandbox()
        self.limits = limits or Limits()
        self.require_net_isolation = require_net_isolation
        self._cache: dict[str, Out] = {}
        self.static_cache: dict[str, Any] = {}  # shared by gates (lint / js parse results, keyed by code hash)
        self.jobs_run = 0
        self.cache_hits = 0
        self.replay_mode = False  # experiments: results were produced by real runs; never re-execute, reruns hit the cache

    def seed(self, lang: str, code: str, fn: str, inputs: list[dict[str, Any]], outs: list[Out]) -> None:
        """Pre-load results obtained from real executions (used to replay experiments quickly)."""
        h = sha256_hex(code)
        for i, o in zip(inputs, outs, strict=True):
            self._cache[self._key(lang, h, fn, i)] = o

    @staticmethod
    def _key(lang: str, code_h: str, fn: str, inp: dict[str, Any]) -> str:
        return f"{lang}:{code_h}:{fn}:{sha256_hex(canonical_json(inp))}"

    def _job(self, lang: str, code: str, fn: str, inputs: list[dict[str, Any]], case_timeout_s: float) -> EvalResult:
        self.jobs_run += 1
        job = json.dumps({"fn": fn, "inputs": inputs, "case_timeout_s": case_timeout_s})
        if lang == "python":
            files = {"candidate.py": code, "_job.json": job, "_runner.py": _runner_src("python")}
            argv = ["python3", "-I", "_runner.py"]
            lim = self.limits
        else:
            if not tool_available("node"):  # say so, instead of an opaque JobFailed on every case
                return EvalResult([{"exc": "LoadError"}] * len(inputs), load_error="node_not_installed")
            files = {"candidate.js": code, "_job.json": job, "_runner.js": _runner_src("javascript")}
            argv = [resolve_tool("node"), "--max-old-space-size=256", "_runner.js"]
            lim = Limits(**{**self.limits.__dict__, "limit_as": False})
        jr: JobResult = self.sandbox.run(files, argv, lim, collect=["_result.json"], require_net_isolation=self.require_net_isolation)
        if "_result.json" not in jr.files:
            why = "timeout" if jr.timed_out else (jr.killed_by_signal or f"exit_{jr.exit_code}")
            return EvalResult([{"exc": "JobFailed"}] * len(inputs), job_failed=why)
        data = json.loads(jr.files["_result.json"])
        return EvalResult(data["outs"], data.get("load_error"), data.get("net_attempts", 0), data.get("violations", []))

    def eval(self, lang: str, code: str, fn: str, inputs: list[dict[str, Any]], case_timeout_s: float = 2.0,
             use_cache: bool = True, tag: str = "") -> EvalResult:
        if self.replay_mode:
            use_cache = True
        code_h = sha256_hex(code)
        keys = [self._key(lang, code_h, fn, i) for i in inputs]
        if use_cache and all(k in self._cache for k in keys):
            self.cache_hits += len(keys)
            return EvalResult([self._cache[k] for k in keys])
        missing = [i for i, k in enumerate(keys) if not use_cache or k not in self._cache]
        r = self._job(lang, code, fn, [inputs[i] for i in missing], case_timeout_s)
        fresh: dict[int, Out] = dict(zip(missing, r.outs, strict=True))
        if use_cache and r.job_failed is None:
            for i, o in fresh.items():
                self._cache[keys[i]] = o
        outs = [fresh[i] if i in fresh else self._cache[keys[i]] for i in range(len(inputs))]
        return EvalResult(outs, r.load_error, r.net_attempts, r.violations, r.job_failed)
