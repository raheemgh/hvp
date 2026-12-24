"""Canonical JSON and SHA-256 helpers (spec 00 "Conventions", 02 section 2.1)."""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any


def canonical_json(obj: Any, exclude: str | None = None) -> str:
    """Sorted keys, no whitespace, UTF-8, NaN/Infinity rejected.

    ``exclude`` removes one top-level field before serialising (used when an
    object stores its own hash, e.g. ``contract_sha256``).
    """
    if exclude is not None and isinstance(obj, dict):
        obj = {k: v for k, v in obj.items() if k != exclude}
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def canon_out(x: Any) -> Any:
    """Comparison form of a runner output. bool stays distinct from numbers; an integral float becomes the int
    (2.0 -> 2); a non-finite float becomes a tagged dict (never raises); everything else is unchanged."""
    if isinstance(x, bool) or x is None or isinstance(x, str | int):
        return x
    if isinstance(x, float):
        if not math.isfinite(x):
            return {"__float__": repr(x)}
        return int(x) if x == int(x) and abs(x) <= 2**53 else x
    if isinstance(x, list | tuple):
        return [canon_out(v) for v in x]
    if isinstance(x, dict):
        return {k: canon_out(v) for k, v in x.items()}
    return x


def same_out(a: Any, b: Any) -> bool:
    """THE definition of "same output" (acceptance gate, differential vote, test-writer protocol, pilot scoring).
    Python's == treats True == 1 == 1.0 while canonical-JSON hashes treat them as three different values; using one in
    the acceptance gate and the other in the vote made the two disagree about what "identical" means. Here bool is not a
    number (True != 1) and an integral float equals the int (2.0 == 2); nothing else is loosened."""
    return canonical_json(canon_out(a)) == canonical_json(canon_out(b))


def sha256_hex(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def object_hash(obj: Any, exclude: str | None = None) -> str:
    return sha256_hex(canonical_json(obj, exclude=exclude))
