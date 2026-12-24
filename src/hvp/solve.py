"""`hvp solve`: run the whole v1.2 pipeline for ONE pure-function task against real (or fake) OpenAI-compatible providers.

Exit codes: 0 verified and unflagged | 10 verified with warnings | 20 escalated (a Claude packet is written) | 30 failed |
            40 configuration/provider error."""
from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import jsonschema

from hvp.ame.client import (
    ChatClient,
    HttpPost,
    ProviderUnavailable,
    call_timeout_s,
    thinking_exhausted,
    urllib_post,
)
from hvp.ame.gateway_client import GatewayChat
from hvp.ame.router import AME, NoQualifyingProvider
from hvp.core.canon import sha256_hex
from hvp.core.config import SPEC_DIR
from hvp.core.ledger import Ledger
from hvp.core.redact import redact_obj, redact_text
from hvp.phase2.llm_client import LLMClient
from hvp.phase2.models import Case, Pool, UnitSpec
from hvp.phase2.oracle import author_tests
from hvp.phase2.pipeline import PAID_GATES, CallBudget, Features, build_unit
from hvp.phase2.split_search import spec_numbers_of
from hvp.phase3.risk import decide
from hvp.prompts import templates
from hvp.runner.executor import Executor
from hvp.runner.guard import get_guard

EXIT = {"VERIFIED": 0, "VERIFIED_WARN": 10, "ESCALATED": 20, "FAILED": 30, "ERROR": 40}


def load_task(task: dict[str, Any]) -> tuple[UnitSpec, str]:
    schema = json.loads((SPEC_DIR / "schemas" / "unit_task.schema.json").read_text())
    jsonschema.Draft202012Validator(schema).validate(task)
    cases = [Case(g["id"], {"args": g["args"]}, g["expected"], "golden") for g in task["golden"]]
    extra = [{"args": e["args"]} for e in task.get("extra_inputs", [])]
    unit = UnitSpec(
        id=task["id"], fn=task["function"], params=task["params"], lang=task["lang"], difficulty=task.get("difficulty", 0.5),
        acceptance=cases, allowed_imports=frozenset(task.get("allowed_imports", [])),
        allowed_exceptions=frozenset(task.get("allowed_exceptions", ["ValueError", "TypeError", "KeyError", "IndexError", "ZeroDivisionError"])),
        diff_inputs=[c.input for c in cases] + extra, fuzz_inputs=extra[:30], oracle_sources=["golden_examples"], spec_numbers=spec_numbers_of(task["spec"]))
    return unit, task["spec"]


def _families(ame: AME) -> list[str]:
    best: dict[str, float] = {}
    for ep in ame.eps.values():
        if ame.provider_state(ep) in ("active", "probation") and ame.model_status(ep) in ("active", "probation"):
            best[ep.model["family"]] = max(best.get(ep.model["family"], 0.0), ep.ewma)
    return [f for f, _ in sorted(best.items(), key=lambda kv: -kv[1])]


def _usage(calls: list[dict[str, Any]], prices: dict[str, dict[str, float]] | None) -> dict[str, Any]:
    """Token and cost accounting from the client's audit trail. A call without provider-reported usage is estimated (~4 chars/token)."""
    tin = tout = unpriced = est = 0
    reasoning = reasoning_calls = reasoning_max = 0  # CR-049: only calls that REPORTED a figure are counted
    cost = 0.0
    by: dict[str, dict[str, float]] = {}
    for c in calls:
        key = c.get("endpoint") or f"{c.get('provider')}/{c.get('model')}"
        reported = c.get("cost_usd")  # CR-037: the provider's own figure (priced endpoints); it also covers billed replies we could not read
        if c.get("outcome") != "ok" or "usage" not in c:
            if reported is not None:
                cost += float(reported)
                by.setdefault(key, {"calls": 0, "in": 0, "out": 0, "cost_usd": 0.0})["cost_usd"] += float(reported)
            continue
        u = c["usage"]
        est += int(bool(u.get("estimated")))
        tin, tout = tin + int(u["in"]), tout + int(u["out"])
        if isinstance(u.get("reasoning"), int):
            reasoning, reasoning_calls, reasoning_max = reasoning + u["reasoning"], reasoning_calls + 1, max(reasoning_max, u["reasoning"])
        row = by.setdefault(key, {"calls": 0, "in": 0, "out": 0, "cost_usd": 0.0})
        row["calls"] += 1
        row["in"] += int(u["in"])
        row["out"] += int(u["out"])
        if reported is not None:  # the reported figure wins over the price table, and is never added twice
            cost += float(reported)
            row["cost_usd"] += float(reported)
            continue
        price = (prices or {}).get(key)
        if price is None or price.get("in") is None or price.get("out") is None:
            unpriced += 1
            continue
        usd = (u["in"] * price.get("in", 0.0) + u["out"] * price.get("out", 0.0)) / 1_000_000
        cost += usd
        row["cost_usd"] += usd
    exhausted = [c for c in calls if thinking_exhausted(c)]  # CR-051: every ATTEMPT counts, readable or not (an unreadable one is billed too)
    return {"calls": sum(int(r["calls"]) for r in by.values()), "tokens_in": tin, "tokens_out": tout, "cost_usd": round(cost, 6),
            "unpriced_calls": unpriced, "estimated_usage_calls": est, "tokens_reasoning": reasoning, "reasoning_calls": reasoning_calls,
            "reasoning_max": reasoning_max, "length_hits": sum(1 for c in calls if c.get("finish") == "length"), "thinking_exhausted": len(exhausted),
            "exhausted_usd": round(sum(float(c.get("cost_usd") or 0.0) for c in exhausted), 6), "doubled_retries": sum(1 for c in calls if c.get("retry") == "enlarged"),
            "retry_blocked": sum(1 for c in calls if c.get("retry") == "blocked_arm_cap"), "by_model": by}


def _write_candidates(outdir: Path, lang: str, rec: Any) -> list[dict[str, Any]]:
    """CR-049: the code of every candidate the pipeline produced goes under `cands/`, and the returned log entries point at the files. Bookkeeping for the
    pilot's scoring only: nothing here is read by a decision, and the entries hold no verdict about correctness (that needs the hidden suite, which the
    pipeline never sees)."""
    if not rec.cand_log:
        return []
    d = outdir / "cands"
    d.mkdir(parents=True, exist_ok=True)
    out: list[dict[str, Any]] = []
    for e in rec.cand_log:
        entry = dict(e)
        code = rec.cand_codes.get(e["id"])
        if code:
            name = re.sub(r"[^A-Za-z0-9._-]", "_", e["id"]) + (".py" if lang == "python" else ".js")
            (d / name).write_text(code, encoding="utf-8")
            entry["file"] = f"cands/{name}"
        out.append(entry)
    return out


def priced_families(ame: AME) -> set[str]:
    """Families that have at least one endpoint carrying a `price` (paid). They are kept out of every free role."""
    return {ep.model["family"] for ep in ame.eps.values() if ep.model.get("price")}


def paid_not_ready(ame: AME, family: str) -> list[str]:
    """Endpoints of the paid family that are not 'active'. A probation endpoint is only eligible for P2 traffic and capped at a fraction
    of leases, and repairs run at P1, so it could never serve the paid rung (CR-031)."""
    return sorted(f"{ep.provider['id']}/{ep.model['id']}" for ep in ame.eps.values()
                  if ep.model["family"] == family and (ep.provider.get("state") != "active" or ep.model.get("status") != "active"))


def solve(task: dict[str, Any], registry: dict[str, Any] | None, params: dict[str, Any], outdir: Path, *, http: HttpPost = urllib_post,
          env: Mapping[str, str] | None = None, clock: Callable[[], float] = time.time, executor: Executor | None = None,
          writers_min_difficulty: float = 0.45, require_net_isolation: bool = True, run_id: str | None = None,
          gateway: GatewayChat | None = None, chat_client: ChatClient | None = None, tiers: dict[str, Any] | None = None,
          profile: str = "full", prices: dict[str, dict[str, float]] | None = None,
          paid_gates: tuple[str, ...] = (), paid_workers: tuple[str, ...] = ()) -> tuple[int, dict[str, Any]]:
    """tiers = {"workers": [families], "thinker": family}: workers write candidates and tests; the thinker arbitrates and is the strong repair rung.
    profile: "full" (v1.2), "vote" (3 candidates + differential, no LLM-written tests), "loop" (one candidate + test-and-repair loop).
    paid_gates (CR-034): where the paid family may be called besides the last repair rung: "danger" | "availability" | "repeat" (needs tiers["paid"]).
    paid_workers (CR-039): PRICED families the owner opens as ordinary workers/thinker; every call is still under the spend ceilings and a priced
    family is still never answered by a free model."""
    outdir.mkdir(parents=True, exist_ok=True)
    run_id = run_id or f"run-{uuid.uuid4().hex[:10]}"
    ledger = Ledger(outdir / "ledger.jsonl")
    tests_degraded: str | None = None  # CR-033: why the LLM-written tests are missing although the profile wanted them
    try:
        unit, spec_text = load_task(task)
        chat: ChatClient | GatewayChat
        if gateway is not None:  # keys live in the gateway process; this process never sees them
            chat, fams = gateway, gateway.families()
        elif chat_client is not None:  # shared across tasks of one arm: quotas and breakers persist
            chat, fams = chat_client, _families(chat_client.ame)
        else:
            if registry is None:
                raise ProviderUnavailable("either a registry or a gateway is required")
            ame = AME(registry, params["ame"], clock, ledger=ledger)
            fams = _families(ame)
            chat = ChatClient(ame, env, http, timeout_s=call_timeout_s(env))
        paid_fams = priced_families(chat.ame) if isinstance(chat, ChatClient) else set()
        paid = (tiers or {}).get("paid") or None
        gate_names = tuple(paid_gates)
        if (unknown := [g for g in gate_names if g not in PAID_GATES]):
            raise ProviderUnavailable(f"unknown paid gate(s) {unknown}; valid gates: {list(PAID_GATES)}")
        if gate_names and not paid:
            raise ProviderUnavailable("paid_gates need a paid tier: declare tiers['paid'] (a priced family) so the spend ceiling protects every paid call")
        if paid and gateway is not None:
            raise ProviderUnavailable("the paid rung needs the in-process client (it enforces the spend ceiling); the gateway does not")
        if paid and paid not in paid_fams:
            raise ProviderUnavailable(f"paid family {paid!r} is not a priced family of the registry (priced: {sorted(paid_fams)}); "
                                      "every paid endpoint must carry a `price` so the spend ceiling can protect it")
        if paid and isinstance(chat, ChatClient):
            if chat.spend.cap_usd is None and chat.spend.total_cap_usd is None:
                raise ProviderUnavailable("a paid tier is declared but no spend ceiling is configured: set HVP_MAX_SPEND_USD and HVP_TOTAL_SPEND_USD "
                                          "(0 forbids paid calls)")
            if (waiting := paid_not_ready(chat.ame, paid)):
                raise ProviderUnavailable(f"paid endpoint(s) {waiting} are not 'active' (a probation endpoint can never serve a repair call): "
                                          "run `python -m hvp.cli probe` on the paid registry first")
        open_fams = tuple(paid_workers)
        if open_fams:
            if gateway is not None or not isinstance(chat, ChatClient):
                raise ProviderUnavailable("paid_workers need the in-process client (it enforces the spend ceiling); the gateway does not")
            if (not_priced := [f for f in open_fams if f not in paid_fams]):
                raise ProviderUnavailable(f"paid_workers {not_priced} are not a priced family of the registry (priced: {sorted(paid_fams)}); "
                                          "a free family needs no declaration")
            if chat.spend.cap_usd is None and chat.spend.total_cap_usd is None:
                raise ProviderUnavailable("paid_workers are declared but no spend ceiling is configured: set HVP_MAX_SPEND_USD and HVP_TOTAL_SPEND_USD "
                                          "(0 forbids paid calls)")
            if (waiting_w := [w for f in open_fams for w in paid_not_ready(chat.ame, f)]):
                raise ProviderUnavailable(f"paid worker endpoint(s) {waiting_w} are not 'active': run `python -m hvp.cli probe` on the paid registry first")
        fams = [f for f in fams if f not in paid_fams or f in open_fams]  # a priced family is a worker only when the owner declared it (CR-039)
        if not fams:
            raise ProviderUnavailable("no active provider/model available")
        workers = [f for f in (tiers or {}).get("workers", []) if f in fams] or list(fams)
        thinker = (tiers or {}).get("thinker") if (tiers or {}).get("thinker") in fams else fams[0]
        ex = executor or Executor(require_net_isolation=require_net_isolation)
        llm: LLMClient

        def complete(prompt: str, family: str) -> str:
            prio = "P1" if llm.current_role in ("repair", "arbitrate") else "P2"
            return chat.complete(prompt, thinker if family == "arbiter" else family, run_id, priority=prio)

        llm = LLMClient(complete, lambda u: spec_text, lease_of=chat.last_lease, feedback_fn=chat.feedback)
        feat = replace(Features.from_params(params), hardcode_gate=True, paid_gates=gate_names)
        notes: list[str] = [f"profile={profile}; workers={workers}; thinker={thinker}; paid_last_rung={paid}; paid_gates={list(gate_names)}; paid_workers={list(open_fams)}"]
        if tiers and set(tiers.get("workers", [])) - set(fams):
            notes.append(f"requested worker families not available right now: {sorted(set(tiers['workers']) - set(fams))}; using {workers}")
        if tiers and tiers.get("thinker") and tiers["thinker"] not in fams:
            notes.append(f"requested thinker family {tiers['thinker']!r} not available right now; using {thinker!r}")
        rungs = ("alt_free", "strong_free") + (("paid_mid",) if paid else ())
        if profile == "loop":
            pool = Pool(families=[workers[0]], strong_family=workers[0], rungs_available=("alt_free", "strong_free") + (("paid_mid",) if paid else ()), paid_family=paid, paid_workers=open_fams)
            ladder = ("alt_free", "alt_free", "alt_free") + (("paid_mid",) if paid else ())
            feat = replace(feat, n_candidates=1, use_differential=False, oracle_suspect_rule=False, repair_ladder=ladder, max_rungs=len(ladder))
        else:
            pool = Pool(families=workers, strong_family=thinker, rungs_available=rungs, paid_family=paid, paid_workers=open_fams)
        if profile == "full" and unit.difficulty >= writers_min_difficulty and len(set(workers)) >= 2:
            writers = [workers[i % len(workers)] for i in range(len(workers) - 1, len(workers) + 2)] if len(workers) < 3 else [workers[-1], workers[-2], workers[-3]]
            try:
                gen, stats = author_tests(unit, writers, llm.write)
            except ProviderUnavailable as e:  # CR-033: a writer outage must not discard a unit the candidate pool can still solve
                tests_degraded = redact_text(str(e))[:200]
                notes.append(f"LLM-written tests UNAVAILABLE ({tests_degraded}): continuing with the golden examples only; "
                             "the unit is flagged 'tests_unavailable' (weaker evidence)")
            else:
                unit.generated = gen
                unit.oracle_sources = ["golden_examples", "llm_written"]
                unit.diff_inputs = [*unit.diff_inputs, *[c.input for c in gen if c.input not in unit.diff_inputs]]
                notes.append(f"LLM-written tests: {stats}")
        else:
            notes.append("LLM-written tests skipped (profile, difficulty below threshold, or fewer than 2 worker families)")
        t0 = time.time()
        rec = build_unit(unit, llm, pool, ex, feat, CallBudget(params["budgets"]["normal"]["max_llm_calls"]))
        guard = get_guard()
        if guard is not None and guard.stats()["gave_up"]:
            notes.append(f"resource guard: the machine stayed short of RAM/CPU for the whole wait {int(guard.stats()['gave_up'])} time(s); "
                         "jobs ran anyway (lower HVP_MAX_JOBS or raise HVP_GUARD_MAX_WAIT_S)")
        if ex.static_cache.get("lint_unavailable"):  # absence of a gate is recorded, never hidden (spec 03 A3.4)
            notes.append(f"lint gate unavailable ({ex.static_cache['lint_unavailable']}): undefined names and fatal lint were NOT checked")
        verdict = decide({unit.id: rec}, params, "v1.2")
    except (ProviderUnavailable, NoQualifyingProvider) as e:
        rep = {"state": "ERROR", "error": redact_obj(str(e)), "run_id": run_id, "providers_used": redact_obj(_trail(locals().get("chat"), run_id))}
        (outdir / "report.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False))
        return EXIT["ERROR"], rep
    except (jsonschema.ValidationError, RuntimeError, ValueError) as e:
        rep = {"state": "ERROR", "error": redact_obj(str(e))[:500], "run_id": run_id, "providers_used": redact_obj(_trail(locals().get("chat"), run_id))}
        (outdir / "report.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False))
        return EXIT["ERROR"], rep

    mine = [c for c in chat.calls if c.get("run_id") == run_id]  # per-run attribution: safe under concurrency
    ledger.append("solve", "finished", {"unit": unit.id, "state": rec.state, "verdict": verdict.state, "calls": rec.llm_calls})
    ledger.verify()
    flagged = [*verdict.flagged.get(unit.id, []), *(["tests_unavailable"] if tests_degraded else [])]
    if rec.state == "VERIFIED" and rec.code is not None:
        (outdir / ("candidate.py" if unit.lang == "python" else "candidate.js")).write_text(rec.code, encoding="utf-8")
    cand_entries = _write_candidates(outdir, unit.lang, rec)
    packet_path = None
    if rec.state in ("ESCALATED", "FAILED") or verdict.state == "ESCALATE":
        packet = templates.claude_packet(unit, spec_text, rec.code or rec.best_code, rec.repairs, rec.last_failing, golden_conflict=rec.golden_conflict,
                                         divergence=rec.divergence)
        packet_path = outdir / "claude_packet.md"
        packet_path.write_text(packet, encoding="utf-8")
    report = {
        "run_id": run_id, "unit": unit.id, "state": rec.state, "verdict": verdict.state, "flagged": flagged, "run_risk": round(verdict.run_risk, 3),
        "tests_degraded": tests_degraded, "paid_gates": rec.paid_gates, "paid_calls": rec.paid_calls, "paid_delivered": bool(rec.code_hash and rec.code_hash in rec.paid_hashes), "paid_blocked": rec.paid_blocked or None, "selection": rec.selection_state, "n_pass": rec.n_pass, "agreed": rec.agreed, "diff_dis": rec.diff_dis, "tests_state": rec.tests_state,
        "known_failing": rec.known_failing, "flaky": rec.flaky_tests, "repairs": rec.repairs, "llm_calls": rec.llm_calls, "note": rec.note, "candidates": cand_entries, "split_search": rec.split_search,
        "code_sha256": rec.code_hash, "providers_used": mine, "usage": _usage(mine, prices), "notes": notes, "prompt_version": templates.PROMPT_VERSION,
        "sandbox": ex.sandbox.capabilities(), "seconds": round(time.time() - t0, 1), "claude_packet": str(packet_path) if packet_path else None,
        "ledger_head": sha256_hex((outdir / "ledger.jsonl").read_text())[:16],
        "caveat": "VERIFIED means: passed the gates and the supplied/LLM-written tests. It is not a proof of correctness.",
    }
    (outdir / "report.json").write_text(json.dumps(redact_obj(report), indent=1, ensure_ascii=False, default=str))
    (outdir / "report.md").write_text(_report_md(report), encoding="utf-8")
    warn = verdict.state in ("SHIP_WARN", "ESCALATE") or bool(tests_degraded)  # weaker evidence is never reported as a plain success
    code = EXIT["VERIFIED_WARN" if (warn and rec.state == "VERIFIED") else rec.state if rec.state in EXIT else "FAILED"]
    return code, report


def _trail(chat: Any, run_id: str) -> list[dict[str, Any]]:
    """The redacted per-attempt trail of THIS run (provider, model, outcome; never prompts or keys). It is kept even when the run
    ends in ERROR: before CR-033 an ERROR report held only the last message and the failed attempts were lost."""
    if chat is None:
        return []
    return [dict(c) for c in getattr(chat, "calls", []) if c.get("run_id") == run_id]


def _report_md(r: dict[str, Any]) -> str:
    ar = {"VERIFIED": "تم التحقق", "ESCALATED": "مُصعَّد (يحتاج مراجعة)", "FAILED": "فشل"}
    lines = [f"# نتيجة الوحدة `{r['unit']}`", "", f"- الحالة: **{ar.get(r['state'], r['state'])}** — الحكم: `{r['verdict']}`",
             f"- مسار الاختيار: `{r['selection']}` — عدد المرشحين الناجحين: {r['n_pass']} — استدعاءات النماذج: {r['llm_calls']}"]
    if r["flagged"]:
        lines.append(f"- **تحذيرات:** {', '.join(r['flagged'])}")
    if r.get("paid_gates"):
        lines.append(f"- **النموذج المدفوع استُدعي عبر:** {', '.join(r['paid_gates'])} ({r['paid_calls']} نداء)")
    if r.get("paid_blocked"):
        lines.append(f"- تعذّر استعمال المدفوع: {r['paid_blocked']}")
    if r.get("tests_degraded"):
        lines.append(f"- **الاختبارات التي يكتبها نموذج لم تتوفر** ({r['tests_degraded']}): تحقق بأمثلتك الذهبية فقط، فالدليل أضعف.")
    if r["known_failing"]:
        lines.append(f"- اختبارات ما زالت تفشل (كتبها نموذج): {', '.join(r['known_failing'])}")
    if r["claude_packet"]:
        lines.append(f"- رسالة جاهزة للصق في 'Claude': `{r['claude_packet']}`")
    lines += ["", f"> {r['caveat']}", f"> العزل المستخدم: `{r['sandbox']['backend']}` (ليس حدّاً إنتاجياً)."]
    return "\n".join(lines) + "\n"
