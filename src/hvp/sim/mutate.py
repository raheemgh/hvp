"""Single-site AST mutation operators (classic mutation analysis). Used as a *fault model* for LLM mistakes:
off-by-one, wrong comparison, swapped operator, inverted condition, dropped negation."""
from __future__ import annotations

import ast
import copy

_CMP: dict[type, type] = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq, ast.NotEq: ast.Eq}
_BIN: dict[type, list[type]] = {ast.Add: [ast.Sub], ast.Sub: [ast.Add], ast.Mult: [ast.Add], ast.FloorDiv: [ast.Div, ast.Mod], ast.Mod: [ast.FloorDiv]}


def _sites(tree: ast.AST) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for i, n in enumerate(ast.walk(tree)):
        if isinstance(n, ast.Compare):
            out += [(i, f"cmp{j}") for j, op in enumerate(n.ops) if type(op) in _CMP]
        elif isinstance(n, ast.BinOp) and type(n.op) in _BIN:
            out += [(i, f"bin{k}") for k in range(len(_BIN[type(n.op)]))]
        elif isinstance(n, ast.Constant) and type(n.value) is int:
            out += [(i, "const+1"), (i, "const-1")]
        elif isinstance(n, ast.BoolOp):
            out.append((i, "boolop"))
        elif isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
            out.append((i, "drop_not"))
        elif isinstance(n, ast.If):
            out.append((i, "invert_if"))
    return out


def mutants(src: str) -> list[tuple[str, str]]:
    """Return [(description, mutated_source)] - one single-site mutation each, deduplicated by source text."""
    base = ast.parse(src)
    seen = {ast.unparse(base)}
    out: list[tuple[str, str]] = []
    for idx, kind in _sites(base):
        t = copy.deepcopy(base)
        node = list(ast.walk(t))[idx]
        if isinstance(node, ast.Compare) and kind.startswith("cmp"):
            j = int(kind[3:])
            node.ops[j] = _CMP[type(node.ops[j])]()
        elif isinstance(node, ast.BinOp) and kind.startswith("bin"):
            node.op = _BIN[type(node.op)][int(kind[3:])]()
        elif isinstance(node, ast.Constant) and kind.startswith("const"):
            node.value = int(node.value) + (1 if kind == "const+1" else -1)  # type: ignore[arg-type]
        elif isinstance(node, ast.BoolOp):
            node.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
        elif isinstance(node, ast.UnaryOp):
            # replace `not x` by `x`: mutate in place by turning it into a no-op double negation removal
            node.op = ast.UAdd()
        elif isinstance(node, ast.If):
            node.test = ast.UnaryOp(op=ast.Not(), operand=node.test)
        ast.fix_missing_locations(t)
        code = ast.unparse(t) + "\n"
        if code not in seen:
            seen.add(code)
            out.append((f"{type(node).__name__}:{kind}@{idx}", code))
    return out
