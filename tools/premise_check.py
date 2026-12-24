#!/usr/bin/env python
"""premise_check (CR-050, EXPERIMENTAL): ask a model which parts of a task's specification its golden examples leave OPEN, and validate the answer.
This is the "premise check" (wip14) of PHASE2_UPGRADE_PLAN_AR: the pyramid's shared blind spot is a specification that every candidate reads the same wrong way,
and the owner is the only one who knows what he meant. So the tool only SURFACES ambiguity as concrete questions (an input and two possible outputs); it never
says which output is right. It is standalone (imports nothing from hvp), needs no network and no key, is not wired into the pipeline, and never reads a hidden
suite: it refuses every path that has "hidden" in it, and from a task file it takes only id, function, params, lang, spec and golden (never `extra_inputs`).

    python tools/premise_check.py build bench/boltane_hard2/tasks/expr_eval.task.json --out-dir pc
        -> pc/expr_eval.premise_prompt.md: paste it into any chat model, or send it with tools/ask_external.py (its own --cap applies), and keep the reply
    python tools/premise_check.py parse bench/boltane_hard2/tasks/expr_eval.task.json --answer pc/expr_eval.answer.txt [--out pc/expr_eval.premise.json]
        -> JSON: the points that passed the checks (a quoted span that really is in the specification, an input that is not a golden example and has the right
           number of arguments, two different outputs) and the rejected ones with their reasons.
`build` takes several task files with --out-dir (one request file per task file). A point is a question for the owner ("for this input, is the output A or B?"),
not a finding: the readings and outputs are a model's guess at what two programmers might write. Whether the tool is worth anything (it should be measured on the
units a model lost, not on a task whose answer is already known) is the owner's step and is not done here."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from typing import Any

PROMPT_VERSION = "pc-1"
MAX_POINTS = 8
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")
NOTE = ("These points are questions for the owner, not a ruling: nothing here says which reading is right, and the readings and outputs are a model's guess at "
        "what two programmers might write.")


class Refused(Exception):
    """Anything the tool will not do or cannot read; printed as one `error:` line, exit code 2."""


def forbidden_part(path: str) -> str | None:
    """The first component of `path` (as given, and after links are resolved) that contains 'hidden', else None."""
    for p in (path, os.path.realpath(path)):
        for part in re.split(r"[\\/]+", p):
            if "hidden" in part.lower():
                return part
    return None


def read_text(path: str) -> str:
    bad = forbidden_part(path)
    if bad is not None:
        raise Refused(f"refused: {path!r} has the path part {bad!r}. This tool never reads hidden-test files or anything inside a path with 'hidden' in it "
                      "(copy the task file somewhere else if that is only where your project lives)")
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError as e:
        raise Refused(f"cannot read {path!r}: {e.strerror or e}") from None


def read_task(path: str) -> dict[str, Any]:
    """The only fields of a task file this tool uses. `extra_inputs`, difficulty and everything else are dropped here, before anything is built."""
    try:
        raw = json.loads(read_text(path))
        task = {"id": str(raw["id"]), "function": str(raw["function"]), "params": [str(x) for x in raw["params"]], "lang": str(raw.get("lang", "python")),
                "spec": str(raw["spec"]), "golden": [{"args": list(g["args"]), "expected": g["expected"]} for g in raw["golden"]]}
    except (KeyError, TypeError, ValueError) as e:
        raise Refused(f"{path!r} is not a task file (missing or malformed: {type(e).__name__} {e})") from None
    if not task["spec"].strip() or not task["golden"]:
        raise Refused(f"{path!r} has an empty specification or no golden example: there is nothing to compare the text against")
    return task


def _call(task: dict[str, Any], args: list[Any]) -> str:
    return f"{task['function']}({', '.join(json.dumps(a, ensure_ascii=False) for a in args)})"


def build_prompt(task: dict[str, Any]) -> str:
    examples = "\n".join(f"{i}. {_call(task, g['args'])} -> {json.dumps(g['expected'], ensure_ascii=False)}" for i, g in enumerate(task["golden"], 1))
    return f"""You are reviewing a specification BEFORE anyone implements it. Several independent programmers will each write the function below from this text and these examples alone. Your job is NOT to solve the task and NOT to guess what the author meant: find what the text and the examples leave OPEN, where two reasonable programmers could write different behaviour.

Function: {task['function']}({', '.join(task['params'])})   [language: {task['lang']}]

Specification (verbatim):
<<<SPEC
{task['spec']}
SPEC>>>

Examples (the only known-correct input -> output pairs; an output is {{"ok": value}} for a returned value or {{"exc": "ErrorName"}} for a raised exception):
{examples}

Rules:
1. Report only points that change the BEHAVIOUR of the function (returned values, which errors are raised and when, edge cases, ordering, rounding, input validation). Not style, not performance.
2. For each point copy, verbatim, the words of the specification that leave it open (`span`, at most 200 characters, exactly as written above). If the specification never mentions the matter and the examples are silent too, use an empty span and say so in `why`.
3. For each point give two different behaviours that a programmer could reasonably implement (`reading_a`, `reading_b`, one short sentence each) and ONE input that tells them apart (`input`, {{"args": [...]}} with the arguments in the signature's order), together with the output each reading gives on it (`output_a`, `output_b`, written like the outputs of the examples).
4. Do not propose an input that already appears in the examples.
5. Do not say which reading is right. The owner of the specification decides.
6. At most {MAX_POINTS} points, the most important first. If nothing is left open, return an empty list. Do not invent points.
7. Write the free-text fields in the language of the specification.

Reply with ONLY a JSON object, no prose and no code fence:
{{"points": [{{"span": "...", "why": "...", "reading_a": "...", "reading_b": "...", "input": {{"args": []}}, "output_a": {{"ok": 0}}, "output_b": {{"exc": "ValueError"}}}}], "pinned": "one sentence: what the examples DO pin down"}}
"""


def extract_reply(text: str) -> dict[str, Any]:
    """The JSON object of the reply that has a `points` list. Fences, prose around it and a reasoning model's thinking before it are tolerated; when several
    objects qualify the LAST wins (the answer comes after the thinking)."""
    dec = json.JSONDecoder()
    found: dict[str, Any] | None = None
    for m in re.finditer(r"\{", text):
        try:
            obj, _ = dec.raw_decode(text, m.start())
        except ValueError:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("points"), list):
            found = obj
    if found is None:
        raise Refused("the reply has no JSON object with a `points` list (an empty list is a valid answer; prose alone is not)")
    return found


def _norm(s: str) -> str:
    return " ".join(s.split())


def _key(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _valid_output(o: Any) -> bool:
    if not isinstance(o, dict) or len(o) != 1:
        return False
    (kind, value), = o.items()
    return kind == "ok" or (kind == "exc" and isinstance(value, str) and bool(NAME_RE.fullmatch(value)))


def check_point(task: dict[str, Any], p: Any, golden_keys: set[str], seen: set[str]) -> tuple[dict[str, Any], list[str]]:
    """The cleaned point and the reasons it must be rejected (an empty list when it is fine)."""
    if not isinstance(p, dict):
        return {}, ["point is not an object"]
    reasons: list[str] = []
    out: dict[str, Any] = {}
    span = p.get("span", "")
    if not isinstance(span, str):
        reasons.append("span must be a string")
    elif span.strip() and _norm(span) not in _norm(task["spec"]):
        reasons.append("span is not in the specification (it must be copied verbatim; a quotation that is not there is a made-up ambiguity)")
    else:
        out["span"] = _norm(span)
    out["anchored"] = bool(out.get("span"))
    for key in ("why", "reading_a", "reading_b"):
        v = p.get(key)
        if isinstance(v, str) and v.strip():
            out[key] = _norm(v)[:600]
        else:
            reasons.append(f"{key} is missing or empty")
    inp = p.get("input")
    args = inp.get("args") if isinstance(inp, dict) else None
    if not isinstance(args, list):
        reasons.append('input must be {"args": [...]}')
    else:
        if len(args) != len(task["params"]):
            reasons.append(f"input arity {len(args)} does not match the {len(task['params'])} parameters {task['params']}")
        if _key(args) in golden_keys:
            reasons.append("input is a golden example already")
        elif _key(args) in seen:
            reasons.append("duplicate input: an earlier point already asks about it")
        out["input"] = {"args": args}
    for name in ("output_a", "output_b"):
        if _valid_output(p.get(name)):
            out[name] = p[name]
        else:
            reasons.append(f'{name} must be {{"ok": value}} or {{"exc": "ErrorName"}}')
    if "output_a" in out and "output_b" in out and _key(out["output_a"]) == _key(out["output_b"]):
        reasons.append("both readings give the same output on that input, so it does not tell them apart")
    return out, reasons


def parse_reply(task: dict[str, Any], text: str) -> dict[str, Any]:
    obj = extract_reply(text)
    pts = obj["points"]
    golden_keys = {_key(g["args"]) for g in task["golden"]}
    kept: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i, p in enumerate(pts[:MAX_POINTS]):
        clean, reasons = check_point(task, p, golden_keys, seen)
        if reasons:
            rejected.append({"index": i, "reasons": reasons, "point": p if isinstance(p, dict) else str(p)[:200]})
        else:
            kept.append(clean)
            seen.add(_key(clean["input"]["args"]))
    anchored = sum(1 for k in kept if k["anchored"])
    pinned = obj.get("pinned")
    return {"task": task["id"], "function": task["function"], "golden_count": len(task["golden"]), "pinned": _norm(pinned)[:400] if isinstance(pinned, str) else "",
            "points": kept, "rejected": rejected, "truncated_points": max(0, len(pts) - MAX_POINTS),
            "counts": {"proposed": len(pts), "kept": len(kept), "rejected": len(rejected), "anchored": anchored, "unanchored": len(kept) - anchored}, "note": NOTE}


def _stem(path: str) -> str:
    return re.sub(r"(\.task)?\.json$", "", os.path.basename(path))


def _build(a: argparse.Namespace) -> int:
    if len(a.tasks) > 1 and not a.out_dir:
        raise Refused("several task files need --out-dir (one request file per task file)")
    tasks = [(p, read_task(p)) for p in a.tasks]
    if not a.out_dir:
        sys.stdout.write(build_prompt(tasks[0][1]))
        return 0
    names = [_stem(p) for p, _ in tasks]
    if len(set(names)) != len(names):
        raise Refused(f"two task files would get the same output name ({sorted({n for n in names if names.count(n) > 1})}); nothing was written")
    os.makedirs(a.out_dir, exist_ok=True)
    for name, (_, task) in zip(names, tasks, strict=True):
        path = os.path.join(a.out_dir, f"{name}.premise_prompt.md")
        prompt = build_prompt(task)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(prompt)
        print(f"wrote {path} ({len(prompt)} chars, {len(task['golden'])} golden examples)")
    return 0


def _parse(a: argparse.Namespace) -> int:
    task = read_task(a.task)
    result = parse_reply(task, read_text(a.answer))
    text = json.dumps(result, indent=1, ensure_ascii=False) + "\n"
    if not a.out:
        sys.stdout.write(text)
        return 0
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        fh.write(text)
    c = result["counts"]
    print(f"wrote {a.out}: {c['kept']} kept, {c['rejected']} rejected, {c['unanchored']} unanchored")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="write the request for one or more task files")
    b.add_argument("tasks", nargs="+", help="task files (*.task.json)")
    b.add_argument("--out-dir", help="write <task file name>.premise_prompt.md here (required for several task files); without it the request goes to stdout")
    p = sub.add_parser("parse", help="validate a model's reply to a request")
    p.add_argument("task", help="the same task file the request was built from")
    p.add_argument("--answer", required=True, help="a file holding the model's reply")
    p.add_argument("--out", help="write the JSON here instead of stdout")
    a = ap.parse_args(argv)
    try:
        return _build(a) if a.cmd == "build" else _parse(a)
    except Refused as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
