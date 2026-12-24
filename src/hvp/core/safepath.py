"""safe_path semantics identical to schemas/common.schema.json (spec 06 rule 13)."""
from __future__ import annotations

import re
from pathlib import Path

# Mirrors common.schema.json $defs.safe_path exactly.
_SAFE = re.compile(r"^(?!/)(?!.*\.\.)[A-Za-z0-9_./-]+$")


def is_safe_path(path: str) -> bool:
    if not isinstance(path, str) or not (1 <= len(path) <= 300):
        return False
    if "\x00" in path or not _SAFE.match(path):
        return False
    parts = path.split("/")
    # hardening beyond the schema: no empty or "." segments, no trailing slash
    return all(p not in ("", ".") for p in parts)


def case_collisions(paths: list[str]) -> list[tuple[str, str]]:
    seen: dict[str, str] = {}
    out: list[tuple[str, str]] = []
    for p in paths:
        k = p.lower()
        if k in seen and seen[k] != p:
            out.append((seen[k], p))
        else:
            seen.setdefault(k, p)
    return out


def join_safe(root: str | Path, rel: str) -> Path:
    """Join ``rel`` under ``root``; refuse anything that escapes it (incl. via symlinks)."""
    if not is_safe_path(rel):
        raise ValueError(f"unsafe path: {rel!r}")
    root_p = Path(root).resolve()
    target = (root_p / rel).resolve()
    if root_p != target and root_p not in target.parents:
        raise ValueError(f"path escapes root: {rel!r}")
    return target
