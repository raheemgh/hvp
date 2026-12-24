"""Anti-hard-coding gate (CR-014). Repairing against failing tests invites `if x == <test input>: return <expected>`.
The gate flags literals in the candidate that reproduce a whole test input argument (long string, container, or large int)
AND the matching expected value - a conservative signature of special-casing, with a measured false-positive rate on the
reference solutions (tests/test_hardcode.py)."""
from __future__ import annotations

import ast
from typing import Any

from .models import Case


def _literals(tree: ast.AST) -> list[Any]:
    out: list[Any] = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant):
            out.append(n.value)
        elif isinstance(n, ast.List | ast.Tuple | ast.Dict | ast.Set):
            try:
                out.append(ast.literal_eval(n))
            except (ValueError, SyntaxError, TypeError):
                pass
    return out


def _norm(x: Any) -> Any:
    if isinstance(x, tuple):
        return [_norm(i) for i in x]
    if isinstance(x, list):
        return [_norm(i) for i in x]
    if isinstance(x, dict):
        return {str(k): _norm(v) for k, v in x.items()}
    if isinstance(x, set | frozenset):
        return sorted(_norm(i) for i in x)
    return x


def _distinctive(v: Any) -> bool:
    if isinstance(v, str):
        return len(v) >= 5
    if isinstance(v, bool):
        return False
    if isinstance(v, int):
        return abs(v) >= 1000
    if isinstance(v, list | dict):
        return len(v) >= 2
    return False


def hardcoded_cases(code: str, cases: list[Case]) -> list[str]:
    """Ids of cases whose distinctive input AND expected output both appear as literals in the code."""
    try:
        lits = [_norm(x) for x in _literals(ast.parse(code))]
    except SyntaxError:
        return []
    hits = []
    for c in cases:
        ins = [_norm(a) for a in c.input.get("args", []) if _distinctive(_norm(a))]
        exp = c.expected.get("ok", None) if "ok" in c.expected else None
        if not ins or exp is None or not _distinctive(_norm(exp)):
            continue
        if any(i in lits for i in ins) and _norm(exp) in lits:
            hits.append(c.id)
    return hits
