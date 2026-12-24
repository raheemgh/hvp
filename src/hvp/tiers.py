"""Choose worker / thinker models BY NAME instead of by family.

The same model has different names on different providers (Groq `llama-3.3-70b-versatile`, OpenRouter
`meta-llama/llama-3.3-70b-instruct:free`), so a name is matched against the endpoints the router really has, in this order:
  1. `provider/model-id` exactly as `hvp models` prints it (the safest form),
  2. the model id alone, as that provider spells it,
  3. a family name (`llama`, `qwen`, ...).
Every form resolves to a FAMILY, because the pipeline's diversity rules work on families (spec 03 section 3). A name ALSO pins
the model: `restrict_registry` keeps only the endpoints the names point at, so naming `groq/openai/gpt-oss-120b` means the
20b model of the same family is never used. (Routing itself is per family: see `shared_family_warning`.)"""
from __future__ import annotations

import copy
import difflib
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

Endpoint = Mapping[str, Any]  # a row of AME.status()["endpoints"]: endpoint, provider, model, family


class ModelNameError(ValueError):
    pass


def split_names(text: str | None) -> list[str]:
    return [n.strip() for n in re.split(r"[,\n;]", text or "") if n.strip()]


def _match(name: str, endpoints: Sequence[Endpoint]) -> str | None:
    low = name.lower()
    for field in ("endpoint", "model", "family"):
        families = {str(e["family"]) for e in endpoints if str(e[field]).lower() == low}
        if len(families) == 1:
            return families.pop()
        if len(families) > 1:
            raise ModelNameError(f"'{name}' matches several families {sorted(families)}: write it as provider/model-id")
    return None


def resolve_models(names: Iterable[str], endpoints: Sequence[Endpoint]) -> list[str]:
    """Families for ``names`` in the order given (duplicates dropped). Unknown names fail loudly with suggestions."""
    fams: list[str] = []
    known = sorted({str(e["endpoint"]) for e in endpoints} | {str(e["family"]) for e in endpoints})
    for name in names:
        fam = _match(name, endpoints)
        if fam is None:
            hint = difflib.get_close_matches(name, known, n=3, cutoff=0.5) or known[:5]
            raise ModelNameError(f"unknown model '{name}'. Did you mean: {', '.join(hint)}?  (run `hvp models` to list every name)")
        if fam not in fams:
            fams.append(fam)
    return fams


def build_tiers(workers: str | None, thinker: str | None, endpoints: Sequence[Endpoint]) -> dict[str, Any] | None:
    """``tiers`` for `solve()` from the two settings (comma/newline separated names); None when neither is set."""
    w, t = split_names(workers), split_names(thinker)
    if not w and not t:
        return None
    tiers: dict[str, Any] = {}
    if w:
        tiers["workers"] = resolve_models(w, endpoints)
    if t:
        tiers["thinker"] = resolve_models(t[:1], endpoints)[0]
    return tiers


def select_endpoints(names: Iterable[str], endpoints: Sequence[Endpoint]) -> set[str]:
    """Endpoint keys the names pin: the exact `provider/model-id`, else every endpoint with that model id, else the whole family."""
    keys: set[str] = set()
    for name in names:
        low = name.lower()
        for field in ("endpoint", "model", "family"):
            hit = {str(e["endpoint"]) for e in endpoints if str(e[field]).lower() == low}
            if hit:
                keys |= hit
                break
    return keys


def registry_endpoints(registry: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [{"endpoint": f"{p['id']}/{m['id']}", "provider": p["id"], "model": m["id"], "family": m["family"]}
            for p in registry["providers"] for m in p["models"]]


def restrict_registry(registry: dict[str, Any], workers: str | None, thinker: str | None) -> dict[str, Any]:
    """The registry reduced to the models named in the two settings (unchanged when none is set). Unknown/ambiguous names raise
    ModelNameError; the input is never modified."""
    names = split_names(workers) + split_names(thinker)
    if not names:
        return registry
    eps = registry_endpoints(registry)
    resolve_models(names, eps)  # validates every name first
    keep = select_endpoints(names, eps)
    out = copy.deepcopy(registry)
    for p in out["providers"]:
        p["models"] = [m for m in p["models"] if f"{p['id']}/{m['id']}" in keep]
    out["providers"] = [p for p in out["providers"] if p["models"]]
    return out


def shared_family_warning(workers: str | None, thinker: str | None, endpoints: Sequence[Endpoint]) -> str | None:
    """Routing is per family, so when a worker and the thinker are different models of the SAME family a call meant for one can be
    served by the other. Returns a one-line warning in that case, else None."""
    w, t = split_names(workers), split_names(thinker)
    if not w or not t:
        return None
    wf, tf = resolve_models(w, endpoints), resolve_models(t[:1], endpoints)[0]
    if tf in wf and select_endpoints(w, endpoints) != select_endpoints(t[:1], endpoints):
        return (f"worker and thinker share the family '{tf}': HVP routes by family, so the thinker may be served by a worker's model "
                "and the reverse. Use models of different families if the thinker must be the stronger one.")
    return None
