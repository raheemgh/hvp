"""Live probe: does this endpoint answer, honour the output contract, and write correct tiny functions? (canary, spec 05 2.3)

Three micro-tasks per endpoint; pass_rate = passed/3. An endpoint passes (-> `active`) at >= 2/3 and is `disabled` otherwise.
The probe uses the SAME path as real runs (lease -> authorize -> HTTP -> parse -> gates), so it also validates base URL, key, model id
and response shape. It spends a few requests per endpoint: mind the free quotas (--max-per-provider)."""
from __future__ import annotations

import copy
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from hvp.core.config import load_params
from hvp.phase2.gates import GateRunner
from hvp.phase2.models import Candidate, Case, UnitSpec
from hvp.prompts import parse, templates
from hvp.runner.executor import Executor

from .client import ChatClient, HttpPost, ProviderUnavailable, urllib_post
from .router import AME

MINI: list[dict[str, Any]] = [
    {"id": "p_add", "fn": "add", "params": ["a", "b"], "spec": "add(a, b) returns the sum of the two integers a and b.",
     "cases": [([1, 2], 3), ([0, 0], 0), ([-5, 5], 0), ([10, -3], 7), ([100, 200], 300)]},
    {"id": "p_clamp", "fn": "clamp", "params": ["x", "lo", "hi"],
     "spec": "clamp(x, lo, hi) returns x limited to the closed range [lo, hi]: lo if x < lo, hi if x > hi, otherwise x. Assume lo <= hi.",
     "cases": [([5, 0, 10], 5), ([-1, 0, 10], 0), ([11, 0, 10], 10), ([0, 0, 10], 0), ([10, 0, 10], 10)]},
    {"id": "p_vowels", "fn": "count_vowels", "params": ["s"],
     "spec": "count_vowels(s) returns how many of the letters a, e, i, o, u occur in the string s, ignoring case. y is not a vowel.",
     "cases": [(["hello"], 2), (["XYZ"], 0), (["AEIOU"], 5), (["Rhythm"], 0), (["education"], 5)]},
]


@dataclass
class ProbeRow:
    endpoint: str
    provider: str
    model: str
    family: str
    passed: int = 0
    n: int = 0
    latency_ms: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    failures: list[str] = field(default_factory=list)

    @property
    def pass_rate(self) -> float:
        return self.passed / self.n if self.n else 0.0


def _unit(t: dict[str, Any]) -> tuple[UnitSpec, str]:
    cases = [Case(f"c{i}", {"args": a}, {"ok": e}, "golden") for i, (a, e) in enumerate(t["cases"])]
    return UnitSpec(id=t["id"], fn=t["fn"], params=t["params"], acceptance=cases, difficulty=0.2), t["spec"]


def probe_registry(registry: dict[str, Any], env: Mapping[str, str] | None = None, http: HttpPost = urllib_post, executor: Executor | None = None,
                   only: list[str] | None = None, max_per_provider: int = 3, pace: Callable[[float], None] = time.sleep, timeout_s: float = 90.0,
                   progress: Callable[[ProbeRow], None] | None = None) -> tuple[dict[str, Any], list[ProbeRow]]:
    """Returns (updated registry copy, rows). Models not probed keep their status."""
    params = load_params()
    ex = executor or Executor(require_net_isolation=False)
    gates = GateRunner(ex, flaky_reruns=0, use_lint=False)
    out = copy.deepcopy(registry)
    rows: list[ProbeRow] = []
    for prov in out["providers"]:
        if only and prov["id"] not in only:
            continue
        for model in prov["models"][:max_per_provider]:
            one = copy.deepcopy(prov)
            one["models"] = [{**copy.deepcopy(model), "status": "active", "limits": {**model.get("limits", {}), "rpm": 600, "rpd": None}}]
            one["state"] = "active"
            ame = AME({"schema_version": "1.0", "providers": [one]}, params["ame"], time.time)
            chat = ChatClient(ame, env, http, timeout_s=timeout_s, attempts=1)
            row = ProbeRow(f"{prov['id']}/{model['id']}", prov["id"], model["id"], model["family"])
            rpm = (model.get("limits") or {}).get("rpm") or 5
            for t in MINI:
                unit, spec = _unit(t)
                row.n += 1
                try:
                    reply = chat.complete(templates.candidate_prompt(unit, spec), model["family"], f"probe-{uuid.uuid4().hex[:6]}")  # by name: a priced endpoint is never "any family"
                except ProviderUnavailable as e:
                    row.failures.append(f"{t['id']}: {e}")
                    pace(60.0 / float(rpm) * 1.05)
                    continue
                cr = parse.extract_code(reply, "python")
                if cr.status != "ok" or not cr.code:
                    row.failures.append(f"{t['id']}: reply broke the output contract ({cr.status})")
                else:
                    rep = gates.run_all(unit, Candidate(f"{t['id']}-probe", "probe", "from_spec", model["id"], cr.code))
                    if rep.passed:
                        row.passed += 1
                    else:
                        row.failures.append(f"{t['id']}: failed gate {rep.failed_gate}")
                last = chat.calls[-1] if chat.calls else {}
                row.latency_ms += float(last.get("ms", 0))
                u = last.get("usage", {})
                row.tokens_in += int(u.get("in", 0))
                row.tokens_out += int(u.get("out", 0))
                pace(60.0 / float(rpm) * 1.05)
            if row.n:
                row.latency_ms /= row.n
            model["canary"] = {"pass_rate": round(row.pass_rate, 3), "last_run_at": time.time()}
            model["status"] = "active" if row.pass_rate >= 2 / 3 else "disabled"
            rows.append(row)
            if progress:
                progress(row)
        prov["state"] = "active" if any(m["status"] in ("active", "probation") for m in prov["models"]) else "disabled"
    return out, rows


def render_rows(rows: list[ProbeRow]) -> str:
    lines = ["| endpoint | family | passed | latency | tokens in/out | decision | failures |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        dec = "active" if r.pass_rate >= 2 / 3 else "disabled"
        lines.append(f"| `{r.endpoint}` | {r.family} | {r.passed}/{r.n} | {r.latency_ms / 1000:.1f}s | {r.tokens_in}/{r.tokens_out} | {dec} | {'; '.join(r.failures)[:140]} |")
    return "\n".join(lines)
