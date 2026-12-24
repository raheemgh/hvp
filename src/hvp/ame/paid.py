"""Add a PAID model to a registry on a DEDICATED OpenRouter key: an `openrouter-think` endpoint (family glm-think, reasoning on) and,
only if --fast-options is given, an `openrouter-fast` endpoint (family glm-fast) of the same model with other request options.
The pipeline uses the paid family in exactly one place: the last automated repair rung (`paid_mid`), after every free rung.

Why two providers and not two models: an endpoint is keyed by provider id + model id, and both endpoints call the same model.
Every added endpoint pins its route (provider.max_price, data_collection=deny, require_parameters) and carries a `price` (so it is treated as paid: never an 'any family' fallback, counted against
HVP_MAX_SPEND_USD) and starts as `probation` until a capability check or `probe` has shown that its request options work.

    python -m hvp.ame.paid --registry registry.free.probed.json --out registry.paid.json --think-options '{"reasoning": {"effort": "high"}}'

CR-048 (several paid models in one registry): with `--family NAME --provider-id ID` the model is ADDED as its own provider of its own family and everything
already in the registry stays. Run it once per model to build the registry of an arm with several `paid_workers` (candidates spread over families):

    python -m hvp.ame.paid --registry registry.free.probed.json --out registry.trio.json --family haiku --provider-id or-haiku --model anthropic/claude-haiku-5.5 --think-options '{"reasoning": {"effort": "high"}}' --price-in 0.10 --price-out 0.50 --status active
    python -m hvp.ame.paid --registry registry.trio.json --out registry.trio.json --family luna --provider-id or-luna --model openai/gpt-6-luna --think-options '{}' --price-in 0.12 --price-out 0.55 --status active

In this mode the model, both names and both prices are REQUIRED (no defaults: a wrong default would pin a wrong `max_price` and build a wrong spend ceiling),
a family or provider id that already exists is refused, and the paid key may be shared by priced providers only, never by a free one.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import re
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

DEFAULT_MODEL = "z-ai/glm-5.3-flash:floor"  # ":floor" = OpenRouter's cheapest-provider routing
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")  # CR-048: a family or provider id is used in endpoint keys (`provider/model`) and in comma-separated arm lists
RESERVED_FAMILIES = ("arbiter",)  # `solve` sends the arbitration calls under this label: a family of that name would be shadowed
PAID_WORKERS_PROFILES = ("full", "vote")  # `loop` uses one worker only


def _is_priced_provider(p: dict[str, Any]) -> bool:
    models = p.get("models") or []
    return bool(models) and all(m.get("price") for m in models)


def _price(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{what} must be a finite number greater than 0 (USD per million tokens), got {value!r}: a paid model needs an explicit price, "
                         "because the spend ceiling and the route's max_price are built from it")
    return float(value)


def _check_name(kind: str, value: Any, reserved: tuple[str, ...] = ()) -> str:
    if not isinstance(value, str) or not NAME_RE.fullmatch(value) or value in reserved:
        raise ValueError(f"invalid {kind} name {value!r}: use 1-64 characters from A-Z a-z 0-9 . _ - starting with a letter or digit (no '/', ',' or spaces: they break "
                         "endpoint keys and comma-separated arm lists)" + (f"; {list(reserved)} are reserved words" if reserved else ""))
    return value


def paid_provider(pid: str, family: str, model: str, options: dict[str, Any], price_in: float, price_out: float, *, key_env: str,
                  base_url: str, context_tokens: int, status: str) -> dict[str, Any]:
    return {
        "id": pid, "display_name": f"{pid} (paid)", "base_url": base_url, "api_style": "openai_compatible",
        "account_group": "openrouter-paid", "key_ref": f"env:{key_env}", "egress_profile": "direct", "state": "active" if status == "active" else "probation",  # CR-042: `--status active` must reach the provider too
        "multi_account_allowed": "unknown", "tos_notes": "paid endpoint; set a credit limit on the provider key",
        "data_policy": {"trains_on_data": "unknown", "retention_days": None, "region": "unknown"},
        "models": [{
            "id": model, "family": family, "context_tokens": context_tokens, "capabilities": ["codegen_api", "repair"],
            "limits": {"rpm": 60, "rpd": None, "tpm": None, "tpd": None}, "reset": "utc_midnight", "status": status,
            "canary": {"pass_rate": None, "last_run_at": None},
            # CR-030: the route is pinned. `:floor` only SORTS by price and OpenRouter may fall through to a dearer provider; max_price is the cap
            # (set to the same prices the local spend ceiling assumes), data_collection=deny keeps prompts away from providers that keep them,
            # require_parameters stops an option (e.g. reasoning) from being silently dropped. Owner options win key by key.
            "request_options": {"usage": {"include": True}, **{k: v for k, v in options.items() if k != "provider"},
                                "provider": {"max_price": {"prompt": price_in, "completion": price_out}, "data_collection": "deny",
                                             "require_parameters": True, **(options.get("provider") or {})}},
            "price": {"in_per_mtok": price_in, "out_per_mtok": price_out},
        }],
    }


def add_paid_glm(registry: dict[str, Any], *, model: str = DEFAULT_MODEL, think_options: dict[str, Any], fast_options: dict[str, Any] | None = None,
                 price_in: float = 0.15, price_out: float = 0.60, key_env: str = "OPENROUTER_PAID_KEY",
                 base_url: str = "https://openrouter.ai/api/v1", context_tokens: int = 131072, status: str = "probation") -> dict[str, Any]:
    """Return a copy of `registry` with `openrouter-think` (family glm-think) and, if `fast_options` is given, `openrouter-fast` (family glm-fast)
    added or replaced.
    The default prices are deliberately above the listed floor so that the spend ceiling errs on the safe side."""
    out = copy.deepcopy(registry)
    names = {"openrouter-fast", "openrouter-think"}
    shared = [p["id"] for p in out["providers"] if p["id"] not in names and p.get("key_ref") == f"env:{key_env}" and not _is_priced_provider(p)]
    if shared:  # the paid key must be its own variable, never one that FREE endpoints also use (other priced providers may share it: CR-048)
        raise ValueError(f"{key_env} is already the key of {shared}: give the paid endpoints a DEDICATED key variable (--key-env)")
    new = [paid_provider("openrouter-think", "glm-think", model, think_options, price_in, price_out, key_env=key_env, base_url=base_url,
                         context_tokens=context_tokens, status=status)]
    if fast_options is not None:
        new.append(paid_provider("openrouter-fast", "glm-fast", model, fast_options, price_in, price_out, key_env=key_env, base_url=base_url,
                                 context_tokens=context_tokens, status=status))
    out["providers"] = [p for p in out["providers"] if p["id"] not in names and p["id"] not in {n["id"] for n in new}] + new
    return out


def add_paid_model(registry: dict[str, Any], *, family: str, provider_id: str, model: str, think_options: dict[str, Any], price_in: Any, price_out: Any,
                   key_env: str = "OPENROUTER_PAID_KEY", base_url: str = "https://openrouter.ai/api/v1", context_tokens: int = 131072,
                   status: str = "probation") -> dict[str, Any]:
    """CR-048: return a copy of `registry` with ONE more priced model, as its own provider `provider_id` of its own family `family`. Nothing already in the
    registry is touched or replaced. Refused (ValueError, nothing built): a family or provider id that already exists, a name that would break an endpoint
    key or an arm list, a price that is missing, not finite or not above 0, and a paid key that a FREE provider also uses."""
    family = _check_name("family", family, RESERVED_FAMILIES)
    provider_id = _check_name("provider id", provider_id)
    p_in, p_out = _price(price_in, "price_in"), _price(price_out, "price_out")
    if not isinstance(model, str) or not model.strip():
        raise ValueError("a model id is required")
    if not isinstance(think_options, dict):
        raise ValueError("think_options must be a JSON object")
    if status not in ("probation", "active"):
        raise ValueError(f"status must be 'probation' or 'active', got {status!r}")
    if any(p["id"] == provider_id for p in registry["providers"]):
        raise ValueError(f"provider id {provider_id!r} already exists in the registry: choose another --provider-id")
    if family in {m["family"] for p in registry["providers"] for m in p["models"]}:
        raise ValueError(f"family {family!r} already exists in the registry: routing and the diversity rules work per family, so every model needs its own")
    shared = [p["id"] for p in registry["providers"] if p.get("key_ref") == f"env:{key_env}" and not _is_priced_provider(p)]
    if shared:
        raise ValueError(f"{key_env} is already the key of the free provider(s) {shared}: give the paid endpoints a DEDICATED key variable (--key-env)")
    out = copy.deepcopy(registry)
    out["providers"].append(paid_provider(provider_id, family, model, think_options, p_in, p_out, key_env=key_env, base_url=base_url,
                                          context_tokens=context_tokens, status=status))
    return out


def paid_workers_unusable(registry: dict[str, Any], families: Iterable[str]) -> list[str]:
    """CR-048: why these families cannot be the `paid_workers` of an arm that runs on `registry` (an empty list means they can). Each family must exist,
    be listed once, and have ONLY priced endpoints: a priced family is never answered by a free model, so a free endpoint hiding under the same family
    name would break that rule."""
    by_family: dict[str, list[dict[str, Any]]] = {}
    for p in registry.get("providers", []):
        for m in p.get("models", []):
            by_family.setdefault(m["family"], []).append(m)
    out: list[str] = []
    seen: set[str] = set()
    for f in families:
        if f in seen:
            out.append(f"{f!r} is listed twice")
            continue
        seen.add(f)
        ms = by_family.get(f)
        if not ms:
            out.append(f"unknown family {f!r} (families of this registry: {sorted(by_family)})")
        elif not any(m.get("price") for m in ms):
            out.append(f"{f!r} is not a priced family of the registry (it has no `price`; build it with `python -m hvp.ame.paid --family ...`)")
        elif not all(m.get("price") for m in ms):
            out.append(f"{f!r} also has an unpriced endpoint: a free model could answer for it")
    return out


def paid_workers_arm(name: str, registry: dict[str, Any], registry_path: str, families: Iterable[str], *, cap: Any, profile: str = "full",
                     thinker: str | None = None) -> dict[str, Any]:
    """CR-048: ONE pyramid arm (`mode: hvp`) whose workers are PRICED families: the candidates go round robin over `families` and, with profile `full`, the
    last three of them also write the tests. The arm carries its own spend cap (`max_spend_usd`), which is REQUIRED: no paid arm without a ceiling. Raises
    ValueError for anything unsafe, so a config is never written half-checked."""
    fams = [f for f in families if f]
    if not fams:
        raise ValueError("give at least one paid family")
    if isinstance(cap, bool) or not isinstance(cap, (int, float)) or not math.isfinite(cap) or cap <= 0:
        raise ValueError(f"the arm needs its own spend cap (max_spend_usd) above 0, got {cap!r}: no paid arm without a ceiling")
    if profile not in PAID_WORKERS_PROFILES:
        raise ValueError(f"profile must be one of {list(PAID_WORKERS_PROFILES)}, got {profile!r}")
    if (problems := paid_workers_unusable(registry, fams)):
        raise ValueError("; ".join(problems))
    thinker = thinker or fams[0]
    if thinker not in fams:
        raise ValueError(f"the thinker {thinker!r} must be one of the paid workers {fams}")
    return {"name": name, "mode": "hvp", "profile": profile, "registry": registry_path, "workers": list(fams), "thinker": thinker, "paid_workers": list(fams),
            "max_spend_usd": float(cap)}



def _add_one(a: argparse.Namespace, reg: dict[str, Any]) -> int:
    """`--family` mode of the command line: any problem is one `error:` line on stderr and exit code 2, and nothing is written."""
    given = (("--family", a.family), ("--provider-id", a.provider_id), ("--model", a.model), ("--price-in", a.price_in), ("--price-out", a.price_out))
    missing = [flag for flag, v in given if v is None]
    if missing:
        print(f"error: adding a paid model needs {', '.join(missing)} (no defaults in this mode: a wrong default would pin a wrong max_price and build a wrong "
              "spend ceiling)", file=sys.stderr)
        return 2
    if a.fast_options is not None:
        print("error: --fast-options is not supported with --family (add one model per call)", file=sys.stderr)
        return 2
    try:
        out = add_paid_model(reg, family=a.family, provider_id=a.provider_id, model=a.model, think_options=json.loads(a.think_options), price_in=a.price_in,
                             price_out=a.price_out, key_env=a.key_env, status=a.status)
    except ValueError as e:  # a refused model, or a malformed --think-options (JSONDecodeError is a ValueError)
        print(f"error: {e}", file=sys.stderr)
        return 2
    Path(a.out).write_text(json.dumps(out, indent=1), encoding="utf-8")
    priced = sorted({m["family"] for p in out["providers"] for m in p["models"] if m.get("price")})
    print(f"wrote {a.out}: added family {a.family} (provider {a.provider_id}, model {a.model}, status {a.status}); priced families now: {priced}")
    print("for the pilot prices file (the fallback when the provider reports no cost):")
    print(json.dumps({f"{a.provider_id}/{a.model}": {"in": a.price_in, "out": a.price_out}}))
    return 0

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--registry", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default=None, help=f"model id (default {DEFAULT_MODEL}; REQUIRED with --family)")
    ap.add_argument("--think-options", required=True, help="JSON merged into the request of the -think endpoint (verify it with tools/paid_check.py first)")
    ap.add_argument("--fast-options", default=None, help="optional: also add a -fast endpoint with these request options (the plan does not use it)")
    ap.add_argument("--price-in", type=float, default=None, help="USD per million input tokens used for the spend ceiling (default 0.15; REQUIRED with --family)")
    ap.add_argument("--price-out", type=float, default=None, help="USD per million output tokens used for the spend ceiling (default 0.60; REQUIRED with --family)")
    ap.add_argument("--key-env", default="OPENROUTER_PAID_KEY")
    ap.add_argument("--status", default="probation", choices=["probation", "active"])
    ap.add_argument("--family", default=None, help="ADD the model as its own family NAME and keep everything in the registry (CR-048; needs --provider-id, --model, --price-in, --price-out)")
    ap.add_argument("--provider-id", default=None, help="provider id of the model added with --family (it must not exist yet)")
    a = ap.parse_args(argv)
    reg = json.loads(Path(a.registry).read_text(encoding="utf-8"))
    if a.family is not None or a.provider_id is not None:
        return _add_one(a, reg)
    out = add_paid_glm(reg, model=a.model or DEFAULT_MODEL, think_options=json.loads(a.think_options),
                       fast_options=json.loads(a.fast_options) if a.fast_options is not None else None,
                       price_in=0.15 if a.price_in is None else a.price_in, price_out=0.60 if a.price_out is None else a.price_out, key_env=a.key_env, status=a.status)
    Path(a.out).write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"wrote {a.out}: openrouter-think (family glm-think){' and openrouter-fast (family glm-fast)' if a.fast_options is not None else ''}, "
          f"model {a.model or DEFAULT_MODEL}, status {a.status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
