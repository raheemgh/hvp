"""Validate the spec package: schemas, examples, patterns, parameters (+status coverage), doc file references, MANIFEST.
Usage: python tools/validate_spec.py [--write-manifest]"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import jsonschema
from referencing import Registry, Resource

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "spec"
errors: list[str] = []


def err(msg: str) -> None:
    errors.append(msg)


def leaves(d: dict, pre: str = "") -> set[str]:
    out: set[str] = set()
    for k, v in d.items():
        out |= leaves(v, pre + k + ".") if isinstance(v, dict) else {pre + k}
    return out


def main() -> int:
    schemas = {p.name: json.loads(p.read_text()) for p in sorted((SPEC / "schemas").glob("*.json"))}
    reg = Registry()
    for name, s in schemas.items():
        reg = reg.with_resource(name, Resource.from_contents(s))
    for name, s in schemas.items():
        try:
            jsonschema.Draft202012Validator.check_schema(s)
        except jsonschema.SchemaError as e:
            err(f"schema {name}: {e.message}")
    n_ex = 0
    for ex in sorted((SPEC / "examples").glob("*.example.json")):
        sname = ex.name.replace(".example.json", ".schema.json")
        if sname not in schemas:
            err(f"example {ex.name}: no schema {sname}")
            continue
        try:
            jsonschema.Draft202012Validator(schemas[sname], registry=reg).validate(json.loads(ex.read_text()))
            n_ex += 1
        except jsonschema.ValidationError as e:
            err(f"example {ex.name}: {'/'.join(map(str, e.absolute_path))}: {e.message}")
    n_pat = 0
    if "pattern.schema.json" in schemas:
        for p in sorted((SPEC / "patterns").glob("*.json")):
            try:
                jsonschema.Draft202012Validator(schemas["pattern.schema.json"], registry=reg).validate(json.loads(p.read_text()))
                n_pat += 1
            except jsonschema.ValidationError as e:
                err(f"pattern {p.name}: {'/'.join(map(str, e.absolute_path))}: {e.message}")
    params = json.loads((SPEC / "config" / "parameters.default.json").read_text())
    try:
        jsonschema.Draft202012Validator(schemas["parameters.schema.json"], registry=reg).validate(params)
    except jsonschema.ValidationError as e:
        err(f"parameters: {'/'.join(map(str, e.absolute_path))}: {e.message}")
    status = json.loads((SPEC / "config" / "parameters.status.json").read_text())
    L, S = leaves(params), set(status)
    for k in sorted(L - S):
        err(f"parameter without status: {k}")
    for k in sorted(S - L):
        err(f"status without parameter: {k}")
    for k, v in status.items():
        if v.get("status") not in {"assumed", "decision", "documented", "measured"}:
            err(f"bad status for {k}")
    # every src/ or tests/ path mentioned in the spec docs must exist
    n_refs = 0
    for md in sorted(SPEC.glob("*.md")):
        for m in re.finditer(r"`((?:src|tests|tools|reports)/[A-Za-z0-9_./-]+)`", md.read_text()):
            n_refs += 1
            path = m.group(1).rstrip("/")
            if not (ROOT / path).exists() and not path.endswith("*") and "reports/" not in path:
                err(f"{md.name}: referenced path missing: {path}")
    # manifest
    files = sorted(p for p in SPEC.rglob("*") if p.is_file() and p.name != "MANIFEST.sha256")
    lines = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(SPEC).as_posix()}" for p in files]
    mf = SPEC / "MANIFEST.sha256"
    if "--write-manifest" in sys.argv:
        mf.write_text("\n".join(lines) + "\n")
    elif mf.read_text().splitlines() != lines:
        err("MANIFEST.sha256 does not match the files (run with --write-manifest)")
    print(f"schemas={len(schemas)} examples={n_ex} patterns={n_pat} parameters={len(L)} status={len(S)} doc_refs={n_refs} manifest_files={len(files)}")
    for e in errors:
        print("ERROR:", e)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
