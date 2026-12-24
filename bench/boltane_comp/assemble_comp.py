"""Assemble the code DELIVERED by the sub-function units and by the glue unit of a composite into one module, and score it on the composite's hidden suite.

The decomposed arm of the pilot solves each sub-function unit and the glue unit on its own (prepare_comp.py --mode decomp). This script measures what the pieces are worth
TOGETHER: the given-helpers block of the glue is replaced by the delivered sub-function modules (each wrapped in a function of its own, so private names cannot clash).

    python bench/boltane_comp/assemble_comp.py quote_v3 --from-run out_decomp/A5_trio --rep 0 --score
    python bench/boltane_comp/assemble_comp.py quote_v3 --glue glue.py --sub parse_item_line=parse.py --sub price_cart=reference --out assembled.py
A sub-function unit that delivered nothing is an ERROR unless --fill-with-reference is given (then the reference code stands in for it and the report says so).
`--sub NAME=reference` and `--glue reference` take the reference code (what a perfect delivery looks like): all six composites assemble to 100% that way.
Exit code: 0 = scored 100% (or nothing to score), 1 = scored below 100%, 2 = an error (a piece is missing, the glue lost its markers).
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
import comp_tools as T  # noqa: E402
import comp_units as U  # noqa: E402


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def reference_glue(fn):
    return T.BEGIN + "\n" + T.helper_block(fn) + "\n" + T.END + "\n\n" + T.glue_reference_code(fn)


def score(fn, code, hidden_path=None):
    """(matching, total) of `code` on the composite's hidden suite, with the same comparison the pilot uses."""
    from hvp.core.canon import same_out
    from hvp.runner.executor import Executor
    h = json.loads(read(hidden_path or os.path.join(HERE, "hidden", f"{fn}.hidden.json")))
    res = Executor(require_net_isolation=False).eval("python", code, fn, h["inputs"], use_cache=False)
    if res.load_error or res.job_failed is not None:
        return 0, len(h["inputs"])
    return sum(1 for a, b in zip(res.outs, h["expected"], strict=True) if same_out(a, b)), len(h["inputs"])


def collect(fn, a):
    """glue code and the sub-function codes from the options (None = not delivered)."""
    glue, subs, notes = None, {}, []
    if a.from_run:
        def candidate(unit_id):
            p = os.path.join(a.from_run, f"{unit_id}-{a.rep}", "candidate.py")
            return read(p) if os.path.exists(p) else None
        glue = candidate(f"{fn}__glue")
        subs = {name: candidate(name) for name in T.helper_names(fn)}
    for spec in a.sub:
        name, _, value = spec.partition("=")
        if name not in T.helper_names(fn):
            raise ValueError(f"{name} is not a sub-function of {fn}: {T.helper_names(fn)}")
        subs[name] = T.sub_reference_code(name) if value == "reference" else read(value)
    if a.glue:
        glue = reference_glue(fn) if a.glue == "reference" else read(a.glue)
    for name in T.helper_names(fn):
        if subs.get(name) is None:
            if a.fill_with_reference:
                subs[name] = T.sub_reference_code(name)
                notes.append(f"{name}: not delivered, the reference code stands in for it")
            else:
                raise ValueError(f"sub-function {name} has no delivered code (use --fill-with-reference to let the reference stand in)")
    if glue is None:
        raise ValueError("the glue has no code (give --glue FILE or --from-run DIR)")
    return glue, subs, notes


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("function", choices=U.ORDER)
    ap.add_argument("--from-run", help="a pilot output directory of ONE arm (holds <unit>-<rep>/candidate.py)")
    ap.add_argument("--rep", type=int, default=0)
    ap.add_argument("--glue", help="a file with the delivered glue code, or 'reference'")
    ap.add_argument("--sub", action="append", default=[], help="NAME=FILE or NAME=reference")
    ap.add_argument("--fill-with-reference", action="store_true")
    ap.add_argument("--out", help="write the assembled module here")
    ap.add_argument("--score", action="store_true", help="score it on hidden/<function>.hidden.json")
    ap.add_argument("--hidden", help="another hidden file")
    a = ap.parse_args(argv)
    try:
        glue, subs, notes = collect(a.function, a)
        code = T.assemble(a.function, glue, subs)
    except (ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    for n in notes:
        print(f"note: {n}")
    if not T.given_block_intact(a.function, glue):
        print("note: the glue changed its given-helpers block: what was measured on the glue unit was not the glue alone")
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(code)
        print(f"wrote {a.out} ({len(code)} chars)")
    elif not a.score:
        sys.stdout.write(code)
    if a.score:
        ok, total = score(a.function, code, a.hidden)
        print(f"{a.function}: {ok}/{total} hidden inputs match; composite {'CORRECT' if ok == total else 'WRONG'}")
        return 0 if ok == total else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
