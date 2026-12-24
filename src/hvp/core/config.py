"""Parameter loader/validator (spec 08 M0)."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

SPEC_DIR = Path(__file__).resolve().parents[3] / "spec"


class ConfigError(ValueError):
    pass


def _walk_keys(d: dict[str, Any], pre: str = "") -> set[str]:
    out: set[str] = set()
    for k, v in d.items():
        out.add(pre + k)
        if isinstance(v, dict):
            out |= _walk_keys(v, pre + k + ".")
    return out


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def cross_field_checks(p: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    p3 = p.get("phase3", {})
    if p3.get("thr_unit", 0) > p3.get("thr_run", 9):
        errs.append("phase3.thr_unit must be <= phase3.thr_run")
    r = p.get("phase1", {}).get("retrieval", {})
    if r.get("sim_lo", 0) >= r.get("sim_hi", 1):
        errs.append("phase1.retrieval.sim_lo must be < sim_hi")
    b = p.get("budgets", {})
    n, lg, pr = (b.get(k, {}).get("max_llm_calls", 0) for k in ("normal", "large", "project"))
    if not (n <= lg <= pr):
        errs.append("budgets must be monotonic: normal <= large <= project")
    return errs


def load_params(default_path: str | Path | None = None, override: dict[str, Any] | None = None,
                schema_path: str | Path | None = None) -> dict[str, Any]:
    default_path = Path(default_path or SPEC_DIR / "config" / "parameters.default.json")
    base = json.loads(default_path.read_text(encoding="utf-8"))
    params = base
    if override:
        unknown = _walk_keys(override) - _walk_keys(base)
        if unknown:
            raise ConfigError(f"unknown parameter keys: {sorted(unknown)}")
        params = _merge(base, override)
    errs = cross_field_checks(params)
    if errs:
        raise ConfigError("; ".join(errs))
    schema_path = Path(schema_path or SPEC_DIR / "schemas" / "parameters.schema.json")
    if schema_path.exists():
        import jsonschema

        try:
            jsonschema.Draft202012Validator(json.loads(schema_path.read_text(encoding="utf-8"))).validate(params)
        except jsonschema.ValidationError as e:
            raise ConfigError(f"schema: {'/'.join(map(str, e.absolute_path))}: {e.message}") from e
    return params
