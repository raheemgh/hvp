"""Build a provider registry from a free-LLM-API catalog (default: the bundled snapshot of mnfst/awesome-free-llm-apis).

The catalog is a CLAIM source, not a truth source: ids rotate, limits change, base URLs differ between native and OpenAI-compatible
paths. Everything built here starts as `probation`; `hvp probe` (ame/probe.py) is what turns an endpoint into `active`."""
from __future__ import annotations

import json
import re
from importlib import resources
from typing import Any

FAMILY_RULES = [
    (r"gpt-oss", "gptoss"), (r"nemotron", "nemotron"), (r"llama", "llama"), (r"qwen", "qwen"), (r"gemma", "gemma"), (r"gemini", "gemini"),
    (r"mistral|ministral|codestral", "mistral"), (r"glm", "glm"), (r"deepseek", "deepseek"), (r"minimax", "minimax"), (r"kimi", "kimi"),
    (r"command|aya|north-mini", "cohere"), (r"laguna", "poolside"), (r"step-", "stepfun"), (r"phi-", "phi"), (r"\bling", "ling"),
]


def family_of(model_id: str) -> str:
    low = model_id.lower()
    for pat, fam in FAMILY_RULES:
        if re.search(pat, low):
            return fam
    return re.sub(r"[^a-z0-9]", "", low.split("/")[0]) or "unknown"


def parse_limits(text: str) -> dict[str, float | None]:
    """'15 RPM, 1,500 RPD' | '~1 RPS, 500K TPM' | '200 req/hr' | '2 RPM' | '1 concurrent request' -> rpm/rpd/tpm/tpd (None = unknown)."""
    out: dict[str, float | None] = {"rpm": None, "rpd": None, "tpm": None, "tpd": None}

    def num(s: str) -> float:
        s = s.replace(",", "").replace("~", "").upper()
        mult = 1000.0 if s.endswith("K") else 1_000_000.0 if s.endswith("M") else 1.0
        return float(s.rstrip("KM")) * mult

    for m in re.finditer(r"~?([\d,.]+[KM]?)\s*(RPM|RPD|RPS|TPM|TPD|req/hr)", text, re.I):
        v, unit = num(m.group(1)), m.group(2).lower()
        if unit == "rpm":
            out["rpm"] = v
        elif unit == "rpd":
            out["rpd"] = v
        elif unit == "rps":
            out["rpm"] = v * 60
        elif unit == "tpm":
            out["tpm"] = v
        elif unit == "tpd":
            out["tpd"] = v
        elif unit == "req/hr":
            out["rpm"] = round(v / 60.0, 2)
            out["rpd"] = v * 24
    if "concurrent" in text.lower() and out["rpm"] is None:
        out["rpm"] = 10.0  # one in-flight request: conservative pace
    return out


def load_snapshot() -> dict[str, Any]:
    return json.loads(resources.files("hvp.ame").joinpath("catalog_snapshot.json").read_text(encoding="utf-8"))


def build_registry(catalog: dict[str, Any] | None = None, only: list[str] | None = None, assume_active: bool = False,
                   cloudflare_account_id: str | None = None, include_unverified_ids: bool = True) -> tuple[dict[str, Any], list[dict[str, str]]]:
    cat = catalog or load_snapshot()
    notes: list[dict[str, str]] = [{"provider": e["id"], "note": f"EXCLUDED: {e['reason']}"} for e in cat.get("excluded", [])]
    providers: list[dict[str, Any]] = []
    for p in cat["providers"]:
        if only and p["id"] not in only:
            continue
        base = p["baseUrl"]
        if p.get("needs_account_id"):
            if not cloudflare_account_id:
                notes.append({"provider": p["id"], "note": "SKIPPED: needs --cloudflare-account ID"})
                continue
            base = base.replace("{account_id}", cloudflare_account_id)
        key_ref = "none:" if p.get("keyless") else f"env:{p['envKey']}"
        models = []
        for m in p["models"]:
            if m.get("id_unverified") and not include_unverified_ids:
                continue
            raw = parse_limits(m.get("rateLimit", ""))
            # the registry schema wants integers and a mandatory rpm: round DOWN (conservative); unknown rpm -> 5/min (the AME's own default)
            rpm_raw = raw["rpm"]
            lim: dict[str, int | None] = {"rpm": max(1, int(rpm_raw)) if rpm_raw else 5}
            for k in ("rpd", "tpm", "tpd"):
                v = raw[k]
                lim[k] = int(v) if v else None
            models.append({"id": m["id"], "family": family_of(m["id"]), "context_tokens": int(m.get("context", 0)) or 8192,
                           "capabilities": ["codegen_api", "repair"], "limits": lim, "reset": "utc_midnight",
                           "status": "active" if assume_active else "probation", "canary": {"pass_rate": None, "last_run_at": None}})
        if not models:
            continue
        providers.append({"id": p["id"], "base_url": base, "api_style": "openai_compatible", "account_group": p["id"], "key_ref": key_ref,
                          "models": models, "data_policy": {"trains_on_data": p.get("trains_on_data", "unknown"), "retention_days": None, "region": p.get("region", "unknown")},
                          "multi_account_allowed": "unknown", "state": "active" if assume_active else "probation", "egress_profile": "direct"})
        notes.append({"provider": p["id"], "note": p.get("note", "")})
        if p.get("base_adjusted"):
            notes.append({"provider": p["id"], "note": "base_url was ADJUSTED from the catalog's native URL to the OpenAI-compatible path: verify with `hvp probe`"})
    return {"schema_version": "1.0", "providers": providers}, notes
