"""Command line.
  python -m hvp.cli key add NAME | key list | key rm NAME          private key store (~/.hvp/keys, mode 0600)
  python -m hvp.cli gateway --registry registry.json               local OpenAI-compatible API distribution server
  python -m hvp.cli solve task.json --registry R.json | --gateway URL --out out/
  python -m hvp.cli models --registry R.json | --gateway URL       the exact model names to put in .env
  python -m hvp.cli diagnose --registry R.json [--write R2.json]   why a provider fails + its LIVE model list (before probe)
Settings come from a `.env` file (./.env, or --env-file / HVP_ENV_FILE); see .env.example. Real environment variables win."""
from __future__ import annotations

import argparse
import getpass
import json
import os
import secrets
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from hvp.ame import diagnose
from hvp.ame.catalog import build_registry
from hvp.ame.client import ProviderUnavailable, SpendCapReached, SpendConfigError, spend_tracker_from_env
from hvp.ame.gateway import Gateway, unknown_egress_profiles
from hvp.ame.gateway_client import GatewayChat
from hvp.ame.keys import KeyResolver, KeyUnavailable
from hvp.ame.probe import probe_registry, render_rows
from hvp.ame.router import AME
from hvp.core.config import load_params
from hvp.core.envfile import load_env_file
from hvp.core.ledger import Ledger
from hvp.pilot import prices_template, run_pilot, suggest_arms
from hvp.runner.guard import get_guard
from hvp.solve import solve
from hvp.tiers import (
    ModelNameError,
    build_tiers,
    registry_endpoints,
    restrict_registry,
    select_endpoints,
    shared_family_warning,
    split_names,
)

HOME = Path.home() / ".hvp"


def admin_token(env_name: str, token_file: Path, create: bool) -> str:
    tok = os.environ.get(env_name, "").strip()
    if tok:
        return tok
    if token_file.exists():
        return token_file.read_text().strip()
    if not create:
        raise SystemExit(f"admin token not found: set {env_name} or create {token_file} by starting the gateway once")
    token_file.parent.mkdir(parents=True, exist_ok=True)
    tok = secrets.token_urlsafe(32)
    fd = os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(tok + "\n")
    return tok


def start_gateway(registry: dict, args: argparse.Namespace, block: bool = True) -> Gateway:
    out = Path(args.out)
    egress = json.loads(Path(args.egress).read_text()) if args.egress else {}
    gw = Gateway(AME(registry, load_params()["ame"], time.time, ledger=Ledger(out / "ame-ledger.jsonl")), KeyResolver(key_dir=args.key_dir),
                 admin_token(args.admin_token_env, out / "admin_token", True), host=args.host, port=args.port, egress=egress,
                 ledger=Ledger(out / "gateway-ledger.jsonl"), allow_remote=args.allow_remote)
    host, port = gw.start()
    print(f"gateway listening on http://{host}:{port}  (admin token: env {args.admin_token_env} or file {out / 'admin_token'})", flush=True)
    if block:
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            gw.stop()
    return gw


# What a real run (python -m hvp.cli ...) does about the machine when .env says nothing: at most 2 sandbox jobs at once, never start
# one with < 1 GB RAM free or a load above 90 % of the cores, lower priority. Set HVP_MAX_JOBS=0 HVP_MIN_FREE_MB=0 HVP_MAX_LOAD=0
# HVP_JOB_NICE=0 to switch it off. Library use and tests are unaffected (they never go through run()).
GUARD_DEFAULTS = {"HVP_MAX_JOBS": "2", "HVP_MIN_FREE_MB": "1000", "HVP_MAX_LOAD": "0.9", "HVP_JOB_NICE": "5"}


def _setup_environment(argv: list[str] | None) -> tuple[list[str], int | None]:
    """Loads the .env file, validates the settings, returns (remaining argv, exit code or None)."""
    pre = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    pre.add_argument("--env-file", default=None)
    known, rest = pre.parse_known_args(argv)
    explicit = known.env_file or os.environ.get("HVP_ENV_FILE")
    try:
        res = load_env_file(explicit or ".env")
        for w in res.warnings:
            print(f"warning: {w}", file=sys.stderr)
    except FileNotFoundError:
        if explicit:
            print(f"error: env file not found: {explicit}", file=sys.stderr)
            return rest, 2
    try:
        get_guard()
        int(os.environ.get("HVP_PILOT_WORKERS") or 4)
    except ValueError as e:
        print(f"error: bad setting: {e}", file=sys.stderr)
        return rest, 2
    return rest, None


def resolve_ok(text: str | None, eps: Sequence[Mapping[str, Any]]) -> bool:
    """True when ``text`` names something (and every name exists; unknown names raise ModelNameError)."""
    names = split_names(text)
    if names:
        build_tiers(text, None, eps)
    return bool(names)


def _endpoints(a: argparse.Namespace) -> Sequence[Mapping[str, Any]]:
    """Endpoint rows (endpoint, provider, model, family, ...) from the gateway, or from a registry file (in-process mode)."""
    if a.gateway:
        return GatewayChat(a.gateway, admin_token(a.admin_token_env, Path(a.admin_token_file), False)).endpoints()
    if a.registry:
        return AME(json.loads(Path(a.registry).read_text(encoding="utf-8")), load_params()["ame"], time.time).status()["endpoints"]
    raise SystemExit("give --registry (in-process) or --gateway")


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(argv)
    except SpendConfigError as e:  # CR-028: a malformed ceiling stops the command; it never means "no ceiling"
        print(f"error: {e}", file=sys.stderr)
        return 2


def _main(argv: list[str] | None = None) -> int:
    argv, bad = _setup_environment(argv)
    if bad is not None:
        return bad
    ap = argparse.ArgumentParser(prog="hvp")
    sub = ap.add_subparsers(dest="cmd", required=True)

    k = sub.add_parser("key", help="manage provider keys in the private key store")
    k.add_argument("action", choices=["add", "list", "rm"])
    k.add_argument("name", nargs="?")
    k.add_argument("--key-dir", default=None)
    k.add_argument("--overwrite", action="store_true")

    rb = sub.add_parser("registry", help="build a provider registry from the free-LLM-API catalog snapshot")
    rb.add_argument("action", choices=["build"])
    rb.add_argument("--out", required=True)
    rb.add_argument("--only", default=None, help="comma-separated provider ids (groq,gemini,mistral,nvidia,openrouter,kilo,ovh,llm7,cloudflare,zai,ollama)")
    rb.add_argument("--assume-active", action="store_true", help="skip the probe: mark everything active (not recommended)")
    rb.add_argument("--cloudflare-account", default=None)
    rb.add_argument("--catalog", default=None, help="catalog JSON in the bundled snapshot format (default: bundled snapshot)")

    pr = sub.add_parser("probe", help="live-test every endpoint (3 micro-tasks) and mark it active/disabled")
    pr.add_argument("--registry", required=True)
    pr.add_argument("--out", required=True)
    pr.add_argument("--only", default=None)
    pr.add_argument("--max-per-provider", type=int, default=3)

    pl = sub.add_parser("pilot", help="run the multi-arm pilot on real providers, or write a prices template")
    pl.add_argument("action", choices=["run", "prices", "arms"])
    pl.add_argument("--repeats", type=int, default=1)
    pl.add_argument("--tasks", default=None, help="comma-separated task ids (smoke test)")
    pl.add_argument("--config", default=None)
    pl.add_argument("--registry", default=None)
    pl.add_argument("--out", required=True)
    pl.add_argument("--allow-no-netns", action="store_true")
    pl.add_argument("--gateway", default=None, help="run every call through the local distribution server (recommended: this process holds no keys)")
    pl.add_argument("--admin-token-env", default="HVP_ADMIN_TOKEN")
    pl.add_argument("--admin-token-file", default=str(HOME / "gateway" / "admin_token"))
    pl.add_argument("--workers", type=int, default=int(os.environ.get("HVP_PILOT_WORKERS") or 4), help="parallel task runs inside one arm (default: HVP_PILOT_WORKERS or 4)")

    g = sub.add_parser("gateway", help="run the local API distribution server")
    g.add_argument("--registry", required=True)
    g.add_argument("--host", default="127.0.0.1")
    g.add_argument("--port", type=int, default=8787)
    g.add_argument("--out", default=str(HOME / "gateway"))
    g.add_argument("--key-dir", default=None)
    g.add_argument("--egress", default=None, help="JSON: {profile: {type: direct|http_proxy, url: ...}}")
    g.add_argument("--admin-token-env", default="HVP_ADMIN_TOKEN")
    g.add_argument("--allow-remote", action="store_true")

    s = sub.add_parser("solve", help="verify-and-build ONE pure function from a unit_task.json")
    s.add_argument("task")
    s.add_argument("--registry", default=None, help="in-process mode: provider registry JSON (keys read from env:/file:)")
    s.add_argument("--gateway", default=None, help="gateway URL; this process then never sees a provider key")
    s.add_argument("--admin-token-env", default="HVP_ADMIN_TOKEN")
    s.add_argument("--admin-token-file", default=str(HOME / "gateway" / "admin_token"))
    s.add_argument("--out", default="out")
    s.add_argument("--allow-no-netns", action="store_true", help="run even if the sandbox cannot isolate the network (NOT recommended)")
    s.add_argument("--worker-models", default=None, help="comma-separated model names for the workers (default: HVP_WORKER_MODELS); see `hvp models`")
    s.add_argument("--thinker-model", default=None, help="model name of the thinker/arbiter (default: HVP_THINKER_MODEL)")
    s.add_argument("--paid-family", default=None, help="priced family used as the last automated repair rung (default: HVP_PAID_FAMILY)")
    s.add_argument("--paid-workers", default="", help="comma list of PRICED families opened as ordinary workers (CR-039; needs the spend ceilings)")
    s.add_argument("--paid-gates", default="", help="comma list of danger,availability,repeat: where the paid family may ALSO be called (CR-034; needs --paid-family)")

    dg = sub.add_parser("diagnose", help="per provider: key, connection, live model list, one tiny chat call (run it before `probe`)")
    dg.add_argument("--registry", required=True)
    dg.add_argument("--only", default=None, help="comma-separated provider ids")
    dg.add_argument("--no-chat", action="store_true", help="skip the one-token chat call per provider")
    dg.add_argument("--write", default=None, help="write a registry whose models come from the LIVE lists")
    dg.add_argument("--max-models", type=int, default=6, help="models kept per provider with --write")
    dg.add_argument("--drop-failed", action="store_true", help="with --write: remove providers that are not reachable")
    dg.add_argument("--proxy", default=None, help="http(s) proxy URL, e.g. http://192.168.43.1:8080 (your phone)")
    dg.add_argument("--timeout", type=float, default=20.0)

    sub.add_parser("spend", help="show the all-runs paid-spend ledger and the configured ceilings")

    md = sub.add_parser("models", help="list the exact model names (provider/model-id) you can use in HVP_WORKER_MODELS / HVP_THINKER_MODEL")
    md.add_argument("--registry", default=None)
    md.add_argument("--gateway", default=None)
    md.add_argument("--admin-token-env", default="HVP_ADMIN_TOKEN")
    md.add_argument("--admin-token-file", default=str(HOME / "gateway" / "admin_token"))
    a = ap.parse_args(argv)

    if a.cmd == "key":
        kr = KeyResolver(key_dir=a.key_dir)
        try:
            if a.action == "list":
                print("\n".join(kr.names()))
            elif not a.name:
                print("key name required", file=sys.stderr)
                return 2
            elif a.action == "add":
                kr.set(a.name, getpass.getpass(f"value for {a.name} (hidden): "), overwrite=a.overwrite)
                print(f"stored {a.name}")
            else:
                print("removed" if kr.remove(a.name) else "not found")
        except KeyUnavailable as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        return 0

    if a.cmd == "registry":
        cat = json.loads(Path(a.catalog).read_text(encoding="utf-8")) if a.catalog else None
        reg, notes = build_registry(cat, a.only.split(",") if a.only else None, a.assume_active, a.cloudflare_account)
        Path(a.out).write_text(json.dumps(reg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        for n in notes:
            print(f"[{n['provider']}] {n['note']}")
        print(f"wrote {a.out}: {len(reg['providers'])} providers, {sum(len(p['models']) for p in reg['providers'])} models")
        return 0

    if a.cmd == "probe":
        reg0 = json.loads(Path(a.registry).read_text(encoding="utf-8"))
        try:
            reg1, rows = probe_registry(reg0, only=a.only.split(",") if a.only else None, max_per_provider=a.max_per_provider,
                                        progress=lambda r: print(f"{r.endpoint}: {r.passed}/{r.n}  {'; '.join(r.failures)[:100]}", flush=True))
        except SpendCapReached as e:
            print(f"stopped: {e}", file=sys.stderr)
            return 3
        Path(a.out).write_text(json.dumps(reg1, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(render_rows(rows))
        return 0

    if a.cmd == "pilot":
        if a.action == "prices":
            Path(a.out).write_text(json.dumps(prices_template(json.loads(Path(a.registry).read_text(encoding="utf-8"))), indent=1) + "\n", encoding="utf-8")
            print(f"wrote {a.out}: fill in USD per million tokens for paid models (null = unpriced)")
            return 0
        if a.action == "arms":
            cfg = suggest_arms(json.loads(Path(a.registry).read_text(encoding="utf-8")), a.registry, a.repeats, a.tasks.split(",") if a.tasks else None)
            Path(a.out).write_text(json.dumps(cfg, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            for arm in cfg["arms"]:
                print(f"{arm['name']:16s} {arm['mode']:6s} {arm.get('profile', '-'):5s} workers={arm.get('workers', arm.get('family'))} thinker={arm.get('thinker', '-')}")
            return 0
        cfgp = Path(a.config)
        tracker = spend_tracker_from_env(os.environ)
        if tracker.cap_usd is not None or tracker.total_cap_usd is not None:
            try:
                already = tracker.total_usd()
            except SpendCapReached as e:  # CR-029: an unreadable ledger blocks the run before anything is sent
                print(f"error: {e}", file=sys.stderr)
                return 3
            print(f"paid-spend ceilings: this run {tracker.cap_usd if tracker.cap_usd is not None else 'none'}, all runs {tracker.total_cap_usd if tracker.total_cap_usd is not None else 'none'} "
                  f"(already spent in all runs: ${already:.4f}); free endpoints are never limited", flush=True)
        res = run_pilot(json.loads(cfgp.read_text(encoding="utf-8")), Path(a.out), base_dir=Path("."),  # paths inside the config are relative to the current directory
                        require_net_isolation=not a.allow_no_netns, workers=a.workers, spend=tracker,
                        gateway=GatewayChat(a.gateway, admin_token(a.admin_token_env, Path(a.admin_token_file), False)) if a.gateway else None,
                        progress=lambda r: print(f"{r['arm']:18s} {r['task']:18s} #{r['repeat']} {r['state']:9s} correct={r['correct']} calls={r['calls']} ${r['cost_usd']:.4f}", flush=True))
        print(f"done: {len(res)} runs; report: {Path(a.out) / 'report.md'}" + (f"; spent ${tracker.spent_usd:.4f} on paid endpoints this run (all runs: ${tracker.total_usd():.4f})" if tracker.spent_usd or tracker.cap_usd or tracker.total_cap_usd else ""))
        return 0

    if a.cmd == "spend":
        tr = spend_tracker_from_env(os.environ)
        try:
            so_far = tr.total_usd()
        except SpendCapReached as e:  # CR-029
            print(f"error: {e}", file=sys.stderr)
            return 3
        print(f"ledger: {tr.ledger_path or '(none: set HVP_TOTAL_SPEND_USD to keep one)'}\nall runs so far: ${so_far:.4f}\n"
              f"ceiling per run (HVP_MAX_SPEND_USD): {tr.cap_usd if tr.cap_usd is not None else 'none'}\nceiling for all runs (HVP_TOTAL_SPEND_USD): {tr.total_cap_usd if tr.total_cap_usd is not None else 'none'}")
        return 0

    if a.cmd == "gateway":
        registry = json.loads(Path(a.registry).read_text(encoding="utf-8"))
        priced = [f"{p['id']}/{m['id']}" for p in registry["providers"] for m in p["models"] if m.get("price")]
        if priced:  # the gateway has no spend ceiling: a paid endpoint must never be served through it
            print(f"error: priced (paid) endpoints are not supported by the gateway: {priced}; use the in-process client (pilot/solve with --registry)", file=sys.stderr)
            return 2
        try:  # models named in .env are the only ones this gateway will serve
            narrowed = restrict_registry(registry, os.environ.get("HVP_WORKER_MODELS"), os.environ.get("HVP_THINKER_MODEL"))
            warn = shared_family_warning(os.environ.get("HVP_WORKER_MODELS"), os.environ.get("HVP_THINKER_MODEL"), registry_endpoints(narrowed))
        except ModelNameError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        if narrowed is not registry:
            print(f"model selection from .env: serving only {len(registry_endpoints(narrowed))} of {len(registry_endpoints(registry))} endpoints", flush=True)
        if warn:
            print(f"warning: {warn}", file=sys.stderr)
        try:  # fail closed: a provider that names an undefined egress profile must never go out directly
            egress_defs = json.loads(Path(a.egress).read_text(encoding="utf-8")) if a.egress else {}
        except (OSError, ValueError) as e:
            print(f"error: cannot read --egress file: {e}", file=sys.stderr)
            return 2
        if (undefined := unknown_egress_profiles(narrowed, egress_defs)):
            for name, ids in undefined.items():
                print(f"error: egress profile {name!r} (used by: {', '.join(ids)}) is not defined in the --egress file"
                      f"{'' if a.egress else ' (no --egress given)'}; define it there or set \"egress_profile\": \"direct\" in the registry", file=sys.stderr)
            return 2
        start_gateway(narrowed, a)
        return 0

    if a.cmd == "diagnose":
        registry = json.loads(Path(a.registry).read_text(encoding="utf-8"))
        reports = diagnose.run(registry, os.environ, diagnose.make_http(a.proxy), [x for x in (a.only or "").split(",") if x] or None, a.timeout, not a.no_chat)
        print(diagnose.render(reports, registry))
        if a.write:
            fresh, refresh_notes = diagnose.refresh_registry(registry, reports, a.max_models, a.drop_failed)
            Path(a.write).write_text(json.dumps(fresh, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            print("\n" + "\n".join(refresh_notes) + f"\nwrote {a.write}: now run  python -m hvp.cli probe --registry {a.write} --out <probed.json>")
        return 0

    if a.cmd == "models":
        try:
            eps = _endpoints(a)
            want_w, want_t = os.environ.get("HVP_WORKER_MODELS"), os.environ.get("HVP_THINKER_MODEL")
            as_worker = select_endpoints(split_names(want_w), eps) if resolve_ok(want_w, eps) else set()
            as_thinker = select_endpoints(split_names(want_t)[:1], eps) if resolve_ok(want_t, eps) else set()
            warn = shared_family_warning(want_w, want_t, eps)
        except (ModelNameError, ProviderUnavailable) as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        print(f"{'NAME (provider/model-id)':58s} {'FAMILY':12s} {'STATE':20s} ROLE")
        for r in eps:
            role = ("worker " if r["endpoint"] in as_worker else "") + ("thinker" if r["endpoint"] in as_thinker else "")
            print(f"{r['endpoint']:58s} {r['family']:12s} {r['provider_state'] + '/' + r['model_status']:20s} {role}")
        if warn:
            print(f"\nwarning: {warn}")
        print("\nPut names from the first column in .env:  HVP_WORKER_MODELS=name1,name2   HVP_THINKER_MODEL=name  (a family name also works)")
        return 0

    task = json.loads(Path(a.task).read_text(encoding="utf-8"))
    gw_chat = None
    registry = None
    if a.gateway:
        gw_chat = GatewayChat(a.gateway, admin_token(a.admin_token_env, Path(a.admin_token_file), False))
    elif a.registry:
        registry = json.loads(Path(a.registry).read_text(encoding="utf-8"))
    else:
        print("error: give --registry (in-process) or --gateway", file=sys.stderr)
        return 2
    want_w = a.worker_models if a.worker_models is not None else os.environ.get("HVP_WORKER_MODELS")
    want_t = a.thinker_model if a.thinker_model is not None else os.environ.get("HVP_THINKER_MODEL")
    solve_tiers = None
    if split_names(want_w) or split_names(want_t):
        try:
            if registry is not None:  # in-process: the named models are the only ones this run may call
                registry = restrict_registry(registry, want_w, want_t)
            eps = registry_endpoints(registry) if registry is not None else _endpoints(a)
            solve_tiers = build_tiers(want_w, want_t, eps)
            if (warn := shared_family_warning(want_w, want_t, eps)):
                print(f"warning: {warn}", file=sys.stderr)
        except ModelNameError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        except ProviderUnavailable as e:
            print(f"error: {e}", file=sys.stderr)
            return 40
    paid_family = a.paid_family or os.environ.get("HVP_PAID_FAMILY") or None
    if paid_family:
        solve_tiers = {**(solve_tiers or {}), "paid": paid_family}
    paid_gates = tuple(g for g in a.paid_gates.split(",") if g)
    code, rep = solve(task, registry, load_params(), Path(a.out), require_net_isolation=not a.allow_no_netns, gateway=gw_chat, tiers=solve_tiers,
                      paid_gates=paid_gates, paid_workers=tuple(w for w in a.paid_workers.split(",") if w))
    print(json.dumps({k: rep.get(k) for k in ("state", "verdict", "flagged", "llm_calls", "error", "claude_packet")}, ensure_ascii=False))
    return code


def run() -> int:
    """Entry point of a real run: like main(), plus the machine-protection defaults of GUARD_DEFAULTS."""
    for k, v in GUARD_DEFAULTS.items():
        os.environ.setdefault(k, v)
    return main()


if __name__ == "__main__":
    sys.exit(run())
