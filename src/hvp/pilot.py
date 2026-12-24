"""Pilot runner: run the SAME tasks through several arms (system configurations) on REAL providers and measure, against hidden tests the
pipeline never sees: success, silent failure, calls, tokens, cost, time. Spec 07 A7.1.

Arm modes: hvp (profile full | vote | loop; workers and thinker tiers) and single (one model, first output that parses).
Your three planned configurations map to three `hvp` arms that differ only in the registry/tiers:
  A all free · B thinker = cheap paid, workers free · C thinker = top-tier paid, workers cheap paid."""
from __future__ import annotations

import json
import math
import os
import threading
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from hvp.ame.client import (
    ChatClient,
    HttpPost,
    ProviderUnavailable,
    SpendTracker,
    call_timeout_s,
    spend_cap_usd,
    urllib_post,
)
from hvp.ame.gateway_client import GatewayChat
from hvp.ame.paid import paid_workers_unusable
from hvp.ame.router import AME
from hvp.core.canon import same_out
from hvp.core.config import load_params
from hvp.phase2.models import UnitSpec
from hvp.prompts import parse, templates
from hvp.runner.executor import Executor
from hvp.solve import _usage, load_task, solve

RETRY_MARKERS = ("no eligible endpoint with quota", "rate limited", "quota", "no endpoint available")


def load_dir(d: Path, suffix: str) -> dict[str, dict[str, Any]]:
    return {p.name[: -len(suffix)]: json.loads(p.read_text(encoding="utf-8")) for p in sorted(d.glob(f"*{suffix}"))}


def prices_template(registry: dict[str, Any], free_provider_ids: set[str] | None = None) -> dict[str, dict[str, float | None]]:
    """0.0 for providers of the free catalog, null (= unpriced, you must fill it) for anything else."""
    if free_provider_ids is None:
        from hvp.ame.catalog import load_snapshot
        free_provider_ids = {p["id"] for p in load_snapshot()["providers"]}
    out: dict[str, dict[str, float | None]] = {}
    for p in registry["providers"]:
        for m in p["models"]:
            out[f"{p['id']}/{m['id']}"] = {"in": 0.0, "out": 0.0} if p["id"] in free_provider_ids else {"in": None, "out": None}
    return out


def suggest_arms(registry: dict[str, Any], registry_path: str, repeats: int = 1, tasks: list[str] | None = None, tasks_dir: str = "pilot/tasks",
                 hidden_dir: str = "pilot/hidden", prices: str = "pilot/prices.json") -> dict[str, Any]:
    """Configuration A (all free) from a PROBED registry: families ranked by canary pass rate; workers = top 3, thinker = best."""
    best: dict[str, float] = {}
    order: list[str] = []
    for p in registry["providers"]:
        if p.get("state") not in ("active",):
            continue
        for m in p["models"]:
            if m.get("status") != "active" or m.get("price"):  # a priced (paid) endpoint is never part of the all-free arms
                continue
            fam = m["family"]
            if fam not in best:
                order.append(fam)
            best[fam] = max(best.get(fam, 0.0), float((m.get("canary") or {}).get("pass_rate") or 0.0))
    if not order:
        raise ValueError("no active endpoint in this registry: run `hvp probe` first and check its table")
    fams = sorted(order, key=lambda f: (-best[f], order.index(f)))
    top = fams[:3]
    arms: list[dict[str, Any]] = [{"name": "A0_free_single", "mode": "single", "registry": registry_path, "family": fams[0]},
                                  {"name": "A1_free_loop", "mode": "hvp", "profile": "loop", "registry": registry_path, "workers": [fams[0]], "thinker": fams[0]}]
    if len(fams) >= 2:
        arms += [{"name": "A2_free_vote", "mode": "hvp", "profile": "vote", "registry": registry_path, "workers": top, "thinker": fams[0]},
                 {"name": "A3_free_full", "mode": "hvp", "profile": "full", "registry": registry_path, "workers": top, "thinker": fams[0]}]
    cfg: dict[str, Any] = {"tasks_dir": tasks_dir, "hidden_dir": hidden_dir, "repeats": repeats, "prices": prices, "arms": arms}
    if tasks:
        cfg["only_tasks"] = tasks
    return cfg


def _single(task: dict[str, Any], chat: ChatClient | GatewayChat, family: str, run_id: str) -> tuple[str | None, str]:
    unit, spec = load_task(task)
    prompt = templates.candidate_prompt(unit, spec)
    for _attempt in range(2):  # a person would retry once on a visibly broken reply
        reply = chat.complete(prompt, family, run_id)
        r = parse.extract_code(reply, unit.lang)
        if r.status == "ok" and r.code:
            return r.code, "ok"
    return None, "no usable reply"


def _tally(calls: list[dict[str, Any]]) -> tuple[dict[str, int], dict[str, int]]:
    """(served, failed): completed calls per `provider/model`, and failed attempts per `provider/model:outcome` (CR-033)."""
    served: dict[str, int] = {}
    failed: dict[str, int] = {}
    for c in calls:
        key = f"{c.get('provider')}/{c.get('model')}"
        if c.get("outcome") == "ok":
            served[key] = served.get(key, 0) + 1
        else:
            k = f"{key}:{c.get('outcome')}"
            failed[k] = failed.get(k, 0) + 1
    return served, failed


def _bad_replies(calls: list[dict[str, Any]]) -> list[str]:
    """Distinct reasons of the unreadable replies of a run (CR-036), at most three."""
    return sorted({str(c["detail"]) for c in calls if c.get("outcome") == "bad_response" and c.get("detail")})[:3]


def _net_errors(calls: list[dict[str, Any]]) -> list[str]:
    """Distinct kinds of network error of a run (CR-041): a timeout is not a dropped connection. At most four."""
    return sorted({str(c["detail"]) for c in calls if c.get("outcome") == "network_error" and c.get("detail")})[:4]


def _evaluate(ex: Executor, unit: UnitSpec, code: str, hidden: dict[str, Any]) -> bool:
    r = ex.eval(unit.lang, code, unit.fn, hidden["inputs"], use_cache=False)
    return r.load_error is None and r.job_failed is None and same_out(r.outs, hidden["expected"])


def _candidate_stats(ex: Executor, unit: UnitSpec, hidden_suite: dict[str, Any], rundir: Path, correct: bool) -> dict[str, Any]:
    """CR-049: score EVERY candidate the pipeline logged for this run against the hidden suite (here and nowhere else: the pipeline never sees it) and say
    whether a correct one existed, who agreed with whom, and what kind of loss a wrong delivery was. Identical code is run once. Nothing here feeds a decision.
    `gap` = a correct candidate existed and the delivered result was not correct; `gap_select` = that correct candidate had passed the gates (the selection
    or the escalation lost it, which is what an arbiter could fix); `gap_gates` = the gates rejected every correct one. `wrong_majority` = the delivered code
    came from a group of agreeing candidates and another group held a correct one; `unanimous_wrong` = at least two candidates agree on every differential
    input and none of the logged candidates is correct (nothing to select)."""
    try:
        rep = json.loads((rundir / "report.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    entries = [e for e in (rep.get("candidates") or []) if isinstance(e, dict)]
    if not entries:
        return {}
    verdict: dict[str, bool] = {}
    cands: list[dict[str, Any]] = []
    for e in entries:
        h, ok = e.get("code_hash"), False
        if h and e.get("file"):
            if h not in verdict:
                try:
                    verdict[h] = _evaluate(ex, unit, (rundir / e["file"]).read_text(encoding="utf-8"), hidden_suite)
                except Exception:  # noqa: BLE001 - a candidate that cannot even be run is simply not correct
                    verdict[h] = False
            ok = verdict[h]
        cands.append({"label": f"{e.get('family')}:{str(e.get('id')).split('#', 1)[-1]}", "stage": e.get("stage"), "passed": bool(e.get("passed")),
                      "gate": e.get("failed_gate"), "group": e.get("group"), "correct": ok})
    gids = sorted({c["group"] for c in cands if c["group"] is not None})
    groups = [[c["label"] for c in cands if c["group"] == g] for g in gids]
    exists = any(c["correct"] for c in cands)
    gap = exists and not correct
    gap_select = gap and any(c["correct"] and c["passed"] for c in cands)
    delivered = rep.get("code_sha256")
    chosen = next((c["group"] for c, e in zip(cands, entries, strict=True) if delivered and e.get("code_hash") == delivered and c["group"] is not None), None)
    return {"cands": cands, "cand_groups": groups, "cand_correct_exists": exists, "cand_gap": gap, "cand_gap_select": gap_select, "cand_gap_gates": gap and not gap_select,
            "wrong_majority": bool(delivered) and not correct and chosen is not None and any(c["correct"] and c["group"] not in (None, chosen) for c in cands),
            "unanimous_wrong": len(groups) == 1 and len(groups[0]) >= 2 and not exists}


ABORT_AFTER_ERRORS = 3  # CR-042: a priced single-model arm whose rows end in ERROR this many times in a row is stopped (nothing is sent for the rest)


class _ArmStopped(Exception):
    """CR-042: the arm was stopped by an earlier row (spend cap of the arm, or repeated errors); this row is recorded as ERROR without any call."""


def _paid_families(arm: dict[str, Any]) -> set[str]:
    return {f for f in [arm.get("paid"), *(arm.get("paid_workers") or []), arm.get("family") if arm.get("mode") == "single" else None] if f}


def paid_state_problems(cfg: dict[str, Any], base_dir: Path) -> list[str]:
    """CR-042: one message per arm whose PAID endpoint is not 'active' (provider state and model status). The router never leases such an endpoint to a
    pilot arm; wip11.6 then read the empty shortfall as a free-quota problem and slept 60 s five times per row: an hour of nothing."""
    out: list[str] = []
    for arm in cfg.get("arms", []):
        fams = _paid_families(arm)
        if not fams or not arm.get("registry"):
            continue
        reg = json.loads((base_dir / arm["registry"]).read_text(encoding="utf-8"))
        for prov in reg.get("providers", []):
            for m in prov.get("models", []):
                if m.get("family") in fams and m.get("price") and (prov.get("state") != "active" or m.get("status") != "active"):
                    out.append(f"arm {arm['name']}: the paid endpoint {prov['id']}/{m['id']} is not 'active' (provider state {prov.get('state')!r}, "
                               f"model status {m.get('status')!r}); it would never be leased")
    return out


def paid_worker_problems(cfg: dict[str, Any], base_dir: Path) -> list[str]:
    """CR-048: one message per arm whose `paid_workers` cannot work on its registry (an unknown family, a family without a price, a family that also has a
    free endpoint, a family listed twice). `solve` would refuse every task of such an arm with the same message, one ERROR row each; this stops the run
    before anything is sent."""
    out: list[str] = []
    for arm in cfg.get("arms", []):
        fams = list(arm.get("paid_workers") or [])
        if not fams or not arm.get("registry"):
            continue
        reg = json.loads((base_dir / arm["registry"]).read_text(encoding="utf-8"))
        out += [f"arm {arm['name']}: paid_workers {p}" for p in paid_workers_unusable(reg, fams)]
    return out


def paid_key_problems(cfg: dict[str, Any], base_dir: Path, env: Mapping[str, str]) -> list[str]:
    """CR-035: one message per arm whose PAID endpoint names an environment variable that is not set. An arm is paid when it declares `paid`
    (hvp mode) or is a single-model arm on a priced family. Without the key every paid call fails quietly, a gated arm degrades to free-only,
    and the report would show free-model numbers under a paid label."""
    out: list[str] = []
    for arm in cfg.get("arms", []):
        fams = _paid_families(arm)
        if not fams or not arm.get("registry"):
            continue
        reg = json.loads((base_dir / arm["registry"]).read_text(encoding="utf-8"))
        for prov in reg.get("providers", []):
            ref = str(prov.get("key_ref", ""))
            for m in prov.get("models", []):
                if m.get("family") in fams and m.get("price") and ref.startswith("env:") and not env.get(ref[4:]):
                    msg = f"arm {arm['name']}: the paid key {ref[4:]} is not set in this shell (endpoint {prov['id']}/{m['id']})"
                    if msg not in out:
                        out.append(msg)
    return out


def run_pilot(cfg: dict[str, Any], outdir: Path, *, base_dir: Path = Path("."), params: dict[str, Any] | None = None, env: Mapping[str, str] | None = None,
              http: HttpPost = urllib_post, executor: Executor | None = None, require_net_isolation: bool = True, quota_wait_s: float = 60.0,
              quota_retries: int = 5, sleep: Callable[[float], None] = time.sleep, progress: Callable[[dict[str, Any]], None] | None = None,
              gateway: GatewayChat | None = None, workers: int = 1, spend: SpendTracker | None = None) -> list[dict[str, Any]]:
    """gateway: every call goes through the local distribution server (this process then holds no provider key; arms' `registry` is ignored,
    the gateway's registry decides). workers: how many task runs of one arm execute in parallel (arms run one after another)."""
    params = params or load_params()
    if gateway is None and (problems := paid_key_problems(cfg, base_dir, env if env is not None else os.environ)):
        raise ProviderUnavailable("; ".join(problems) + ". Export it (read -rs NAME; export NAME) and start again: nothing was sent.")
    if gateway is None and (problems := paid_state_problems(cfg, base_dir)):
        raise ProviderUnavailable("; ".join(problems) + ". Build the registry with `python -m hvp.ame.paid ... --status active` once tools/paid_check.py "
                                  "succeeded for the model, or run `hvp probe` on it: nothing was sent.")
    if gateway is None and (problems := paid_worker_problems(cfg, base_dir)):
        raise ProviderUnavailable("; ".join(problems) + ". Fix the arm, or build the registry with `python -m hvp.ame.paid --family NAME --provider-id ID ...`: "
                                  "nothing was sent.")
    for arm in cfg.get("arms", []):
        if "max_spend_usd" in arm:
            try:
                valid = float(arm["max_spend_usd"]) > 0
            except (TypeError, ValueError):
                valid = False
            if not valid:
                raise ValueError(f"arm {arm['name']}: max_spend_usd must be a positive number, got {arm['max_spend_usd']!r}")
    outdir.mkdir(parents=True, exist_ok=True)
    tasks = load_dir(base_dir / cfg["tasks_dir"], ".task.json")
    hidden = load_dir(base_dir / cfg["hidden_dir"], ".hidden.json")
    if cfg.get("only_tasks"):
        tasks = {k: v for k, v in tasks.items() if k in cfg["only_tasks"]}
    missing = [t for t in tasks if t not in hidden]
    if missing:
        raise ValueError(f"no hidden suite for: {missing}")
    prices = json.loads((base_dir / cfg["prices"]).read_text()) if cfg.get("prices") else None
    ex = executor or Executor(require_net_isolation=require_net_isolation)
    results: list[dict[str, Any]] = []
    sink = outdir / "results.jsonl"
    sink.write_text("", encoding="utf-8")
    io_lock = threading.Lock()
    state_lock = threading.Lock()
    ctl: dict[str, dict[str, Any]] = {}  # per arm: priced single-model flag, consecutive errors, spent, and the reason the arm was stopped (if it was)

    def run_task(arm: dict[str, Any], chat: ChatClient | GatewayChat, tid: str, task: dict[str, Any], rep: int) -> dict[str, Any]:
        run_id = f"{arm['name']}-{tid}-{rep}"
        t0 = time.time()
        row: dict[str, Any] = {"arm": arm["name"], "task": tid, "repeat": rep, "mode": arm["mode"], "profile": arm.get("profile", "-")}
        unit, _ = load_task(task)
        code: str | None = None
        arm_ctl = ctl[arm["name"]]
        retries = 0 if arm_ctl["paid_single"] else quota_retries  # a priced endpoint has no free quota to wait for: waiting only hides a refusal
        for attempt in range(retries + 1):
            try:
                if arm_ctl["stop"]:
                    raise _ArmStopped(arm_ctl["stop"])
                if arm["mode"] == "single":
                    code, why = _single(task, chat, arm.get("family") or arm["workers"][0], run_id)
                    row.update(state="DELIVERED" if code else "FAILED", verdict="-", flagged=False, error=None if code else why)
                    if code:  # CR-043: keep what a single-model arm answered, right or wrong, where `rescore.py` looks for it (the pyramid keeps only VERIFIED code)
                        kept = outdir / arm["name"] / f"{tid}-{rep}"
                        kept.mkdir(parents=True, exist_ok=True)
                        (kept / ("candidate.py" if load_task(task)[0].lang == "python" else "candidate.js")).write_text(code, encoding="utf-8")
                else:
                    exit_code, rep_json = solve(task, None, params, outdir / arm["name"] / f"{tid}-{rep}",
                                                gateway=chat if isinstance(chat, GatewayChat) else None, chat_client=chat if isinstance(chat, ChatClient) else None,
                                                executor=ex, tiers={"workers": arm.get("workers"), "thinker": arm.get("thinker"), "paid": arm.get("paid")}, profile=arm.get("profile", "full"),
                                                prices=prices, run_id=run_id, require_net_isolation=require_net_isolation,
                                                paid_gates=tuple(arm.get("paid_gates") or ()), paid_workers=tuple(arm.get("paid_workers") or ()))
                    if rep_json["state"] == "ERROR":
                        raise RuntimeError(rep_json["error"])
                    ok = rep_json["state"] == "VERIFIED"
                    code = (outdir / arm["name"] / f"{tid}-{rep}" / "candidate.py").read_text() if ok else None
                    row.update(state=rep_json["state"], verdict=rep_json["verdict"], flagged=bool(rep_json["flagged"]) or rep_json["verdict"] in ("SHIP_WARN", "ESCALATE"),
                               error=None, exit_code=exit_code)
                    row["paid_gates"] = list(rep_json.get("paid_gates") or [])
                    row["paid_blocked"] = rep_json.get("paid_blocked")
                    row["paid_delivered"] = bool(rep_json.get("paid_delivered"))
                    row["paid_rung"] = any(isinstance(x, dict) and x.get("rung") == "paid_mid" for x in rep_json.get("repairs") or [])  # the last-resort rung was needed
                    row["selection"] = rep_json.get("selection")
                    row["split_found"] = (rep_json.get("split_search") or {}).get("found", 0)  # CR-053: inputs the directed search found that split the candidates
                break
            except Exception as e:  # noqa: BLE001 - one task's failure must not stop the pilot
                msg = str(e)
                if not isinstance(e, _ArmStopped) and attempt < retries and any(m in msg.lower() for m in RETRY_MARKERS):
                    sleep(quota_wait_s)  # free quotas refill with time
                    continue
                row.update(state="ERROR", verdict="-", flagged=False, error=msg[:200])
                break
        row["delivered"] = code is not None
        row["correct"] = code is not None and _evaluate(ex, unit, code, hidden[tid])
        if arm["mode"] != "single":  # CR-049: every logged candidate, scored on the hidden suite (the pyramid keeps no code but the delivered one in the row)
            row.update(_candidate_stats(ex, unit, hidden[tid], outdir / arm["name"] / f"{tid}-{rep}", bool(row["correct"])))
        mine = [c for c in chat.calls if c.get("run_id") == run_id]
        u = _usage(mine, prices)
        row["served"], row["failed"] = _tally(mine)
        row["bad_replies"] = _bad_replies(mine)
        row["net_errors"] = _net_errors(mine)  # which endpoints really answered (a fallback family must not hide behind the arm's label)
        paid = [c for c in chat.calls if c.get("run_id") == run_id and c.get("cost_usd") is not None]  # only calls to priced endpoints carry a cost
        row.setdefault("paid_rung", False)
        row.setdefault("paid_gates", [])
        row.setdefault("paid_blocked", None)
        row.setdefault("paid_delivered", False)
        row.update(paid_calls=len(paid), paid_usd=round(sum(float(c["cost_usd"]) for c in paid), 8))
        row.update(calls=u["calls"], tokens_in=u["tokens_in"], tokens_out=u["tokens_out"], cost_usd=u["cost_usd"], unpriced_calls=u["unpriced_calls"],
                   tokens_reasoning=u["tokens_reasoning"], reasoning_calls=u["reasoning_calls"], reasoning_max=u["reasoning_max"], length_hits=u["length_hits"],
                   thinking_exhausted=u["thinking_exhausted"], exhausted_usd=u["exhausted_usd"], doubled_retries=u["doubled_retries"], retry_blocked=u["retry_blocked"],
                   seconds=round(time.time() - t0, 1))
        with state_lock:
            if not arm_ctl["stop"]:
                arm_ctl["spent"] += float(row["paid_usd"])
                arm_ctl["consec"] = arm_ctl["consec"] + 1 if row["state"] == "ERROR" else 0
                cap = arm.get("max_spend_usd")
                if cap is not None and arm_ctl["spent"] >= float(cap):
                    arm_ctl["stop"] = f"arm spend cap ${float(cap):.4f} reached (spent ${arm_ctl['spent']:.4f}): the rest of this arm was skipped, nothing was sent"
                elif arm_ctl["paid_single"] and arm_ctl["consec"] >= ABORT_AFTER_ERRORS:
                    arm_ctl["stop"] = (f"arm aborted: {ABORT_AFTER_ERRORS} runs in a row ended in ERROR (last: {row.get('error')}); "
                                       f"the rest of this arm was skipped, nothing was sent")
        with io_lock:
            with sink.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            if progress:
                progress(row)
        return row

    tracker = spend if spend is not None else SpendTracker(spend_cap_usd(env))  # one ceiling for the whole pilot, not per arm
    for arm in cfg["arms"]:
        chat: ChatClient | GatewayChat
        if gateway is not None:
            chat = gateway
        else:
            registry = json.loads((base_dir / arm["registry"]).read_text(encoding="utf-8"))
            chat = ChatClient(AME(registry, params["ame"], time.time), env, http, timeout_s=call_timeout_s(env), spend=tracker)
            chat.arm_cap_usd = float(arm["max_spend_usd"]) if arm.get("max_spend_usd") else None  # CR-051: the enlarged retry of CR-039 respects it
        priced = {m.get("family") for p in registry.get("providers", []) for m in p.get("models", []) if m.get("price")} if gateway is None else set()
        ctl[arm["name"]] = {"paid_single": arm["mode"] == "single" and (arm.get("family") or arm["workers"][0]) in priced, "consec": 0, "spent": 0.0, "stop": None}
        jobs = [(tid, task, rep) for rep in range(int(cfg.get("repeats", 1))) for tid, task in tasks.items()]
        if workers > 1:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                results.extend(pool.map(lambda j, a=arm, c=chat: run_task(a, c, j[0], j[1], j[2]), jobs))
        else:
            results.extend(run_task(arm, chat, *j) for j in jobs)
    (outdir / "report.md").write_text(render_report(results, cfg), encoding="utf-8")
    return results


# ------------------------------------------------------------------------------------------------------------------------------------------
def _pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def summarize_arm(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    corr = sum(r["correct"] for r in rows)
    delivered = [r for r in rows if r["delivered"]]
    silent = sum(1 for r in delivered if not r["correct"] and not r["flagged"])
    caught = sum(1 for r in delivered if not r["correct"] and r["flagged"])
    cost = sum(r["cost_usd"] for r in rows)
    return {"n": n, "success": corr / n, "silent": silent / n, "caught": caught / n, "undelivered": 1 - len(delivered) / n,
            "errors": sum(r["state"] == "ERROR" for r in rows) / n, "calls": sum(r["calls"] for r in rows) / n, "tokens": sum(r["tokens_in"] + r["tokens_out"] for r in rows) / n,
            "cost": cost / n, "cost_per_correct": (cost / corr) if corr else float("nan"), "seconds": sum(r["seconds"] for r in rows) / n,
            "unpriced": sum(r["unpriced_calls"] for r in rows)}


def paired(rows_a: list[dict[str, Any]], rows_b: list[dict[str, Any]]) -> tuple[int, int, float]:
    ka = {(r["task"], r["repeat"]): r["correct"] for r in rows_a}
    kb = {(r["task"], r["repeat"]): r["correct"] for r in rows_b}
    common = ka.keys() & kb.keys()
    x = sum(1 for k in common if ka[k] and not kb[k])
    y = sum(1 for k in common if kb[k] and not ka[k])
    return x, y, ((x - y) / math.sqrt(x + y) if x + y else 0.0)


def selection_gap_stats(rows: list[dict[str, Any]]) -> dict[str, int]:
    """CR-049: counts for criterion C-0 over the rows that have a candidate log (single-model arms and rows from before CR-049 have none and are not counted)."""
    logged = [r for r in rows if r.get("cands")]

    def n(key: str) -> int:
        return sum(1 for r in logged if r.get(key))
    return {"logged": len(logged), "exists": n("cand_correct_exists"), "delivered_correct": sum(1 for r in logged if r.get("cand_correct_exists") and r.get("correct")),
            "gap": n("cand_gap"), "gap_select": n("cand_gap_select"), "gap_gates": n("cand_gap_gates"), "wrong_majority": n("wrong_majority"),
            "unanimous_wrong": n("unanimous_wrong")}


def _agreement_line(r: dict[str, Any]) -> str:
    """One unit of the agreement list: the groups of candidates that agree on every differential input, each candidate marked right (✓) or wrong (✗) on the hidden
    suite; ⊘ = rejected by the gates (not in any group); a repair is shown after them."""
    mark = {c["label"]: "✓" if c["correct"] else "✗" for c in r["cands"]}
    parts = ["[" + " ".join(f"{lb}{mark[lb]}" for lb in g) + "]" for g in r.get("cand_groups") or []]
    parts += [f"⊘{c['label']}{mark[c['label']]}" for c in r["cands"] if c["stage"] == "candidate" and not c["passed"]]
    parts += [f"إصلاح {c['label']}{mark[c['label']]}" for c in r["cands"] if c["stage"] == "repair"]
    out = "✓" if r.get("correct") else ("✗" if r.get("delivered") else "—")
    return f"- {r['arm']} · {r['task']} · تكرار {r['repeat']} — اختيار `{r.get('selection') or '-'}` — {' '.join(parts)} — سُلِّم: {out}"


def render_report(results: list[dict[str, Any]], cfg: dict[str, Any]) -> str:
    arms = [a["name"] for a in cfg["arms"]]
    by = {a: [r for r in results if r["arm"] == a] for a in arms}
    L = ["# تقرير التجربة الفعلية (pilot)\n", f"*{len(results)} تشغيلاً: {len(set(r['task'] for r in results))} مهمة × {cfg.get('repeats', 1)} تكرار × {len(arms)} ذراع. الاختبارات المخفية لم يرها أي نموذج.*\n",
         "## 1. ملخص الأذرع\n", "| الذراع | النجاح | فشل صامت | خطأ مُعلَّم | لم يُسلَّم | أخطاء تشغيل | استدعاءات | توكنات | تكلفة/تشغيل | تكلفة/حل صحيح | ثوانٍ |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    S = {a: summarize_arm(by[a]) for a in arms if by[a]}
    for a, s in S.items():
        cpc = "-" if s["cost_per_correct"] != s["cost_per_correct"] else f"${s['cost_per_correct']:.4f}"
        L.append(f"| {a} | {_pct(s['success'])} | {_pct(s['silent'])} | {_pct(s['caught'])} | {_pct(s['undelivered'])} | {_pct(s['errors'])} | {s['calls']:.1f} | {s['tokens']:.0f} | ${s['cost']:.4f} | {cpc} | {s['seconds']:.0f} |")
    if any(s["unpriced"] for s in S.values()):
        L.append("\n⚠️ بعض النداءات بلا سعر (`unpriced`) فالتكلفة أدنى من الحقيقة: املأ `prices.json`.\n")
    L.append("\n*نجاح* = كود صحيح على الاختبارات المخفية. *فشل صامت* = خاطئ ولم يُعلَّم. *أخطاء تشغيل* = تعذّر الوصول للمنصات (حصص/شبكة) وليست أخطاء نموذج.\n")
    L.append("## 2. حسب المهمة (صحيح/تشغيلات)\n")
    tasks = sorted({r["task"] for r in results})
    L.append("| المهمة | " + " | ".join(S) + " |\n|---|" + "---|" * len(S))
    for t in tasks:
        cells = []
        for a in S:
            rr = [r for r in by[a] if r["task"] == t]
            cells.append(f"{sum(r['correct'] for r in rr)}/{len(rr)}")
        L.append(f"| {t} | " + " | ".join(cells) + " |")
    if len(S) > 1:
        L.append("\n## 3. المقارنة المزدوجة (نفس المهمة والتكرار)\n")
        L.append("| A مقابل B | A فقط صحيح | B فقط صحيح | z |\n|---|---|---|---|")
        names = list(S)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                x, y, z = paired(by[a], by[b])
                L.append(f"| {a} / {b} | {x} | {y} | {z:.2f} |")
        L.append("\n|z| > 2 تقريباً = فرق غير ناتج عن الضجيج. **مع 12 مهمة فقط الفروق الصغيرة لا تُحسم**: زد التكرارات أو أضف مهامك الحقيقية.\n")
    L.append("## 4. كيف تقرأ هذا\n")
    L.append("- قارن **تكلفة الحل الصحيح** لا تكلفة التشغيل: ذراع رخيص يفشل كثيراً قد يكون الأغلى لكل حل صحيح.\n- الأذرع المجانية متأثرة بحصص المنصات وتقلب أدائها بين الأيام: كرّر التجربة في أيام مختلفة.\n- المهام الاثنتا عشرة دوال نقية صغيرة بمواصفات كاملة؛ لا تُعمَّم على كود الإنتاج قبل تجربة مهامك.\n")
    if any(r.get("paid_calls") or r.get("paid_rung") or r.get("paid_gates") or r.get("paid_blocked") for r in results) or any(a.get("paid") or a.get("paid_workers") for a in cfg.get("arms", [])):
        L.append("\n## 5. الاعتماد على الطبقة المدفوعة (أبوابها مسمّاة)\n")
        L.append("| الذراع | وحدات وصلت للرتبة المدفوعة | خدمها 'GLM' فعلاً | نداءات مدفوعة | إنفاق مدفوع | كودها سُلِّم من 'GLM' (صحيح/المسلَّم) |\n|---|---|---|---|---|---|")
        for a in S:
            rr = by[a]
            hit = [r for r in rr if r.get("paid_rung") or r.get("paid_gates")]
            served = [r for r in hit if r.get("paid_calls")]  # a paid call was completed: only these may be credited to the paid model (CR-031)
            # CR-036: only code the paid model WROTE counts as its success; a free fallback does not. Rows written before CR-036 have no
            # `paid_delivered`: for them the old reading (a completed paid call) is kept, since nothing better is known.
            wrote = [r for r in rr if r.get("paid_delivered", bool(r.get("paid_calls")))]
            fixed = sum(1 for r in wrote if r["correct"])
            L.append(f"| {a} | {len(hit)}/{len(rr)} | {len(served)}/{len(hit)} | {sum(r.get('paid_calls', 0) for r in rr)} | ${sum(r.get('paid_usd', 0.0) for r in rr):.4f} | {fixed}/{len(wrote)} |")
        by_gate: dict[str, int] = {}
        for r in results:
            for g in r.get("paid_gates") or []:
                by_gate[g] = by_gate.get(g, 0) + 1
        if not any(r.get("paid_calls") for r in results):
            L.append("\n> ⚠ **لم يُنجز أي نداء مدفوع في هذه الجولة**: نتائج الأذرع المدفوعة هنا هي نتائج النماذج المجانية، فلا تُقرأ كنتيجة للمدفوع.\n")
        blocked: dict[str, int] = {}
        for r in results:
            if r.get("paid_blocked"):
                blocked[str(r["paid_blocked"])[:120]] = blocked.get(str(r["paid_blocked"])[:120], 0) + 1
        bad: dict[str, int] = {}
        for r in results:
            for d in r.get("bad_replies") or []:
                bad[d] = bad.get(d, 0) + 1
        for d, n in sorted(bad.items()):
            L.append(f"- ردود غير مقروءة ({n} وحدة، تُحاسَب غالباً): {d}")
        for why, n in sorted(blocked.items()):
            L.append(f"- تعذّر المدفوع في {n} وحدة: {why}")
        if by_gate:
            L.append("\n**نداءات مدفوعة بحسب الباب:** " + " · ".join(f"{g} {n}" for g, n in sorted(by_gate.items())) + "\n")
        L.append("\nكل وحدة تصل هنا عجزت عنها الرتبتان المجانيتان؛ نسبتها **مقياس ضعف النماذج المجانية** على هذه المهام، وليست تكلفة مقبولة بحد ذاتها. المدفوع لا يُعفى من البوابات.\n")
    gaps = {a: g for a in S if (g := selection_gap_stats(by[a]))["logged"]}
    if gaps:
        L.append("\n## 6. فجوة الاختيار واتفاق المرشحين (المعيار C-0)\n")
        L.append("| الذراع | وحدات بسجل مرشحين | مرشح صحيح موجود | سُلِّم صحيحاً منها | الفجوة | بين الناجحين محلياً | رفضتها البوابات | أغلبية خاطئة | إجماع خاطئ |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        for a, g in gaps.items():
            L.append(f"| {a} | {g['logged']} | {g['exists']} | {g['delivered_correct']} | {g['gap']} ({_pct(g['gap'] / g['logged'])}) | {g['gap_select']} | "
                     f"{g['gap_gates']} | {g['wrong_majority']} | {g['unanimous_wrong']} |")
        L.append("\n*مرشح صحيح موجود* = بين كل ما ولّده الهرم (مرشحون وإصلاحات) كود ينجح في الاختبارات المخفية. *الفجوة* = موجود ولم يُسلَّم صحيحاً. "
                 "*بين الناجحين محلياً* = كان بين من اجتاز البوابات فأخطأ الاختيار أو صعّد (هذا وحده ما يعالجه محكّم). *رفضتها البوابات* = رُفض الصحيح قبل الاختيار "
                 "(مشكلة اختبارات لا اختيار). *أغلبية خاطئة* = المُسلَّم من مجموعة متفقة خاطئة وفي مجموعة أخرى مرشح صحيح. *إجماع خاطئ* = اتفق اثنان فأكثر على سلوك "
                 "خاطئ وليس بين المرشحين صحيح (لا ينفع معه اختيار).\n")
        L.append("**المعيار C-0:** فجوة ≥ 10 نقاط مئوية على المجموعة الصعبة، وإلا لا يُبنى المحكّم ولا المرجع الساذج. العينة صغيرة: اقرأ الأعداد قبل النسب.\n")
        look = [r for a in gaps for r in by[a] if r.get("cands") and (r.get("cand_gap") or len(r.get("cand_groups") or []) > 1 or r.get("unanimous_wrong")
                                                                      or r.get("wrong_majority"))]
        if look:
            L.append("**وحدات تستحق النظر** (✓ صحيح على المخفية، ✗ خاطئ، [ ] مرشحون متفقون، ⊘ رفضته البوابات):\n")
            L.extend(_agreement_line(r) for r in look[:30])
            if len(look) > 30:
                L.append(f"- … و{len(look) - 30} وحدة أخرى في `results.jsonl` (الحقل `cand_groups`)")
            L.append("")
    reasoning = {a: [r for r in by[a] if r.get("reasoning_calls")] for a in S}
    if any(reasoning.values()):
        L.append("\n## 7. توكنات التفكير\n")
        L.append("| الذراع | نداءات أبلغت عن التفكير | متوسط/نداء | أكبر نداء | حصة التفكير من توكنات الخرج |\n|---|---|---|---|---|")
        for a, rr in reasoning.items():
            if rr:
                calls, tot, out = sum(r["reasoning_calls"] for r in rr), sum(r["tokens_reasoning"] for r in rr), sum(r["tokens_out"] for r in rr)
                L.append(f"| {a} | {calls} | {tot / calls:.0f} | {max(r['reasoning_max'] for r in rr)} | {_pct(tot / out) if out else '-'} |")
        L.append("\n*الرقم من ردّ المنصة نفسه؛ نداء لم يُبلغ عن تفكيره لا يدخل في الحساب ولا يُقدَّر. التفكير جزء من توكنات الخرج وتُحاسَب عليه.*\n")
    cut = {a: [r for r in by[a] if r.get("length_hits") or r.get("doubled_retries") or r.get("retry_blocked")] for a in S}
    if any(cut.values()):
        L.append("\n## 8. استنزاف التفكير وسقف المضاعفة\n")
        L.append("| الذراع | نداءات انتهت بـ length | منها استنزاف تفكير | وحدات فيها استنزاف | كلفة المستنزِفة $ | مضاعفات الميزانية | مُنعت بسقف الذراع |\n|---|---|---|---|---|---|---|")
        for a, rr in cut.items():
            if rr:
                L.append(f"| {a} | {sum(r.get('length_hits', 0) for r in rr)} | {sum(r.get('thinking_exhausted', 0) for r in rr)} | "
                         f"{sum(1 for r in rr if r.get('thinking_exhausted'))} | {sum(r.get('exhausted_usd', 0.0) for r in rr):.4f} | "
                         f"{sum(r.get('doubled_retries', 0) for r in rr)} | {sum(r.get('retry_blocked', 0) for r in rr)} |")
        L.append("\n*الاستنزاف* = نداء انتهى بـ `length` وذهب ≥ 90% من `max_tokens` إلى التفكير: يُدفع ثمنه ولا يعطي رداً مقروءاً. *المضاعفة* = إعادة النداء مرة واحدة "
                 "بميزانية مضاعفة (CR-039)، وتُمنع إن كانت أسوأ كلفتها تُخرج الذراع عن `max_spend_usd` (تظهر الوحدة عندئذ ERROR بسبب مكتوب). نداء لم يُبلغ عن "
                 "تفكيره يظهر في العمود الأول فقط ولا يُصنَّف استنزافاً.\n")
    return "\n".join(L)
