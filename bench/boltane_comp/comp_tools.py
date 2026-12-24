"""Shared helpers of the BOLTANE-COMP pack: the reference source, extraction of definitions, the glue task of a composite and the assembly of delivered code.

DECOMPOSITION (without a head): a composite is split into SUB-FUNCTIONS (units of their own, with their own specifications and hidden suites) and a GLUE (the composite
itself, written against helpers that are GIVEN). The pipeline has no way to inject the code of one unit into another, so the glue unit carries the helpers as a block of
code inside its own specification and the candidate must keep that block unchanged between two marker lines; the glue is tested with those given helpers. To measure the
real decomposed pipeline, assemble_comp.py takes the code the sub-function units DELIVERED and replaces the given block with it (each delivered module wrapped in its
own function so that private names cannot clash), then scores the whole on the composite's hidden suite.
"""
import ast
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import comp_units as U  # noqa: E402

BEGIN = "# --- BEGIN GIVEN HELPERS (keep this block exactly as it is) ---"
END = "# --- END GIVEN HELPERS ---"
REF_PATH = os.path.join(HERE, "comp_reference.py")


def reference_source():
    with open(REF_PATH, encoding="utf-8") as f:
        return f.read()


def _names_of(node):
    if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, ast.Assign):
        return [t.id for t in node.targets if isinstance(t, ast.Name)]
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return [(a.asname or a.name).split(".")[0] for a in node.names]
    return []


def extract_defs(source, wanted, exclude=()):
    """The source of the top-level definitions named in `wanted` and of everything they need (module-level helpers and constants, imports), in their original order.
    The closure does not descend into the names in `exclude` (they are provided elsewhere) and never includes them."""
    tree = ast.parse(source)
    top = {name: node for node in tree.body for name in _names_of(node)}
    exclude = set(exclude)
    needed, stack = set(), [w for w in wanted if w not in exclude]
    while stack:
        name = stack.pop()
        if name in needed or name not in top or name in exclude:
            continue
        needed.add(name)
        stack.extend(n.id for n in ast.walk(top[name]) if isinstance(n, ast.Name) and n.id in top and n.id not in needed and n.id not in exclude)
    lines = source.splitlines(keepends=True)
    chunks = [("".join(lines[node.lineno - 1:node.end_lineno])).rstrip() + "\n" for node in tree.body if any(n in needed for n in _names_of(node))]
    return "\n\n".join(chunks)


def helper_names(fn):
    return list(U.SUBS[fn])


def helper_block(fn):
    """The reference code of the sub-functions of `fn` (the GIVEN helpers of its glue)."""
    return extract_defs(reference_source(), helper_names(fn))


def glue_reference_code(fn):
    """The reference composite WITHOUT the helpers (they are provided by the given block or by the assembly)."""
    return extract_defs(reference_source(), [fn], exclude=helper_names(fn))


def sub_reference_code(name):
    """A standalone module for one sub-function (what a perfect delivery of that sub-function unit looks like)."""
    return extract_defs(reference_source(), [name])


def _first_sentence(text):
    m = re.search(r"\.(\s|$)", text)
    first = (text[:m.start() + 1] if m else text).replace("\n", " ").strip()
    return first if len(first) <= 200 else first[:197].rstrip() + "..."


def interface_lines(fn):
    out = []
    for name in helper_names(fn):
        if name in U.MODIFIED_SUBS:
            params, spec = U.SUB_PARAMS[name], U.SPEC_SUB[name]
        else:
            params, spec = U.OU.PARAMS[name], U.OU.SPEC[name]
        out.append(f"- {name}({', '.join(params)}): {_first_sentence(spec)}")
    return out


COMMON_GLUE = ("All money values are ints in minor units. Everywhere an int is expected a bool is NOT accepted. Argument errors raise ValueError (never another exception "
               "type); business problems are returned as described below. The helper functions listed below are GIVEN as code (a block you must keep unchanged); they are "
               "correct and their own rules are not repeated here. The NEW RULES below are in addition to what the helpers do and win wherever they overlap.")


def glue_spec(fn):
    steps = U.SPEC[fn].split("\n\nRules of")[0]
    assert U.COMMON in steps, fn
    steps = steps.replace(U.COMMON, COMMON_GLUE)
    head = (f"You are writing the GLUE of a composite: `{fn}` below, in terms of helper functions that already exist, are verified, and are GIVEN to you as code. Your file must "
            f"contain the given block EXACTLY as it is, between its two marker lines, followed by your `{fn}` (and any private helper of your own) which calls the helpers "
            "by name. Do not rewrite the helpers and do not rename them.")
    lines = "\n".join(interface_lines(fn))
    return "\n\n".join([head, "Interfaces of the given helpers (their code is at the end):\n" + lines, steps, "Given helpers (keep exactly):\n" + BEGIN + "\n" + helper_block(fn) + "\n" + END])


def strip_helper_block(code):
    """The candidate code without the given block (None when the markers are missing or the block was altered is NOT checked here)."""
    i, j = code.find(BEGIN), code.find(END)
    if i < 0 or j < i:
        return None
    return code[:i] + code[j + len(END):]


def given_block_intact(fn, code):
    """True when `code` holds the given block of `fn` exactly (ignoring trailing whitespace on lines)."""
    i, j = code.find(BEGIN), code.find(END)
    if i < 0 or j < i:
        return False
    def norm(t):
        return [ln.rstrip() for ln in t.strip().splitlines()]
    return norm(code[i + len(BEGIN):j]) == norm(helper_block(fn))


def _wrap(name, code):
    body = "\n".join(("    " + ln) if ln.strip() else "" for ln in code.rstrip().splitlines())
    return f"def _make_{name}():\n{body}\n    return {name}\n\n\n{name} = _make_{name}()\n"


def assemble(fn, glue_code, subs):
    """One module for scoring: every delivered sub-function module wrapped in a function of its own (`subs`: name -> code), then the glue without its given block.
    A sub-function that was not delivered is taken from the reference (`subs[name] is None`)."""
    parts = []
    for name in helper_names(fn):
        code = subs.get(name)
        parts.append(_wrap(name, sub_reference_code(name) if code is None else code))
    glue = strip_helper_block(glue_code)
    if glue is None:
        raise ValueError("the glue code has no given-helpers block (the two marker lines are missing)")
    return "\n\n".join(parts) + "\n\n" + glue
