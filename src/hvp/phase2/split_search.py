"""Directed search for inputs that split candidates which agree on every known input (CR-053).

The selection (`differential.select`) can only tell candidates apart on the inputs it is given: the golden examples and `extra_inputs` (and what the test writers
produced). When two or more passing candidates agree on all of them, the pyramid cannot tell the right one from the wrong one, and a random mutation of those inputs does
not help when a threshold applies to a DERIVED value (a cart total): on `quote_order` it found 0 splitting inputs in 400, where this search finds them. No model is called.

    1. seeds: the known inputs mutated (top-level numeric arguments set to a constant of the specification +-1; integers inside text arguments set to a small number; one or
       two positions at a time);
    2. hunt: ONE passing candidate runs on the seeds; a seed is kept when its OUTPUT holds a number within 1 of a numeric constant (>= 100) of the specification;
    3. sweep: around every kept seed each numeric top-level argument in turn takes the values 0..23 and the specification's constants +-1 (an integer argument only integer
       values, so the inputs stay inside the types the unit takes);
    4. sample: a uniform sample of the sweep (never its first part), then EVERY passing candidate runs on it; an input on which their outputs differ is a splitting input.

Local, deterministic (a fixed seed mixed with the unit id), capped in time, and it never reads a file: it only runs candidates, through the sandbox, on inputs it made.
It never changes anything when the candidates behave alike on everything it tries. What it finds is meant to be added to the differential inputs, and the existing mechanism
(escalation, repair, arbiter) takes over from there.
"""
from __future__ import annotations

import json
import random
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar

from hvp.core.canon import same_out

HOT_MIN_CONSTANT = 100  # only a constant at least this large makes an output "close to a threshold"
SEEDS = 2000  # measured on quote_order over 30 fixed seeds: 400 seeds found a split for 20 of them, 1000 for 29, 2000 for all 30 (at least 3 splitting inputs each)
CHUNK = 250  # inputs per sandbox job: the clock is looked at between jobs
TEXT_DIGITS = (0, 1, 2, 3, 4, 5, 6, 8, 10)
SWEEP_SMALL = tuple(range(0, 24))
DEFAULT_SEED = 20261204
T = TypeVar("T")


class _Evaluator(Protocol):
    def eval(self, lang: str, code: str, fn: str, inputs: list[dict[str, Any]], *args: Any, **kwargs: Any) -> Any: ...


@dataclass
class SearchResult:
    ran: bool = False
    found: list[dict[str, Any]] = field(default_factory=list)  # inputs on which the passing candidates' outputs differ, in the order they were found
    seeds: int = 0  # mutated inputs the hunt ran on
    hot: int = 0  # seeds whose output was close to a constant of the specification
    sampled: int = 0  # swept inputs that every passing candidate has run on
    timed_out: bool = False
    skipped: int = 0  # sandbox jobs that failed (a crash, a timeout, a load error) and were left out of the comparison: never read as a difference


def spec_numbers_of(text: str) -> tuple[float | int, ...]:
    """The numbers written in a specification (ints and decimals below 10**7), sorted and unique."""
    nums: set[float | int] = set()
    for m in re.finditer(r"\d+(?:\.\d+)?", text):
        s = m.group(0)
        v: float | int = float(s) if "." in s else int(s)
        if v < 10**7:
            nums.add(v)
    return tuple(sorted(nums))


def spec_constants(unit: Any) -> list[float | int]:
    return list(getattr(unit, "spec_numbers", ()) or ())


def _key(inp: dict[str, Any]) -> str:
    return json.dumps(inp, sort_keys=True, ensure_ascii=False)


def _sites(args: list[Any]) -> list[tuple[str, int, tuple[int, int] | None]]:
    out: list[tuple[str, int, tuple[int, int] | None]] = []
    for i, a in enumerate(args):
        if isinstance(a, bool):
            continue
        if isinstance(a, (int, float)):
            out.append(("num", i, None))
        elif isinstance(a, str):
            out.extend(("txt", i, (m.start(), m.end())) for m in re.finditer(r"\d+", a))
    return out


def _mutate(args: list[Any], picks: list[tuple[str, int, tuple[int, int] | None]], constants: list[float | int], rng: random.Random) -> list[Any]:
    a = json.loads(json.dumps(args))
    # text positions are replaced from the end of the string, so the spans of the others stay valid
    for kind, i, span in sorted(picks, key=lambda p: (p[1], -(p[2][0] if p[2] else 0))):
        if kind == "num":
            if constants:
                c = rng.choice(constants)
                v: float | int = c + (rng.choice([-1, 0, 1]) if isinstance(c, int) else rng.choice([-0.01, 0, 0.01]))
            else:  # a specification without numbers: small integers
                v = rng.choice(TEXT_DIGITS)
            a[i] = float(v) if isinstance(args[i], float) else (int(v) if float(v).is_integer() else int(round(v)))  # the argument keeps its type
        elif span is not None:
            s = a[i]
            a[i] = s[:span[0]] + str(rng.choice(TEXT_DIGITS)) + s[span[1]:]
    return a


def mutate_seeds(base: list[dict[str, Any]], constants: list[float | int], rng: random.Random, n: int, known: set[str] | None = None) -> list[dict[str, Any]]:
    """Up to `n` distinct mutations of the known inputs (never an input that is already known)."""
    bases = [i["args"] for i in base if isinstance(i.get("args"), list)]
    seen = set(known or ())
    out: list[dict[str, Any]] = []
    if not bases:
        return out
    for _ in range(n * 6):
        b = rng.choice(bases)
        sites = _sites(b)
        if not sites:
            continue
        picks = rng.sample(sites, min(rng.choice([1, 2]), len(sites)))
        inp = {"args": _mutate(b, picks, constants, rng)}
        k = _key(inp)
        if k in seen:
            continue
        seen.add(k)
        out.append(inp)
        if len(out) >= n:
            break
    return out


def _numbers_in(o: Any, acc: list[float | int]) -> None:
    if isinstance(o, bool):
        return
    if isinstance(o, (int, float)):
        acc.append(o)
    elif isinstance(o, dict):
        for v in o.values():
            _numbers_in(v, acc)
    elif isinstance(o, (list, tuple)):
        for v in o:
            _numbers_in(v, acc)


def is_hot(out: Any, constants: list[float | int], min_constant: int = HOT_MIN_CONSTANT) -> bool:
    """True when `out` holds a number within 1 of a numeric constant of the specification that is at least `min_constant`."""
    big = [c for c in constants if c >= min_constant]
    if not big:
        return False
    acc: list[float | int] = []
    _numbers_in(out, acc)
    return any(abs(v - c) <= 1 for v in acc for c in big)


def sweep_pool(hot_seeds: list[dict[str, Any]], constants: list[float | int], exclude: set[str]) -> list[dict[str, Any]]:
    """Around every kept seed, each numeric top-level argument in turn takes every swept value. Distinct inputs only, none already known."""
    values = sorted(set(SWEEP_SMALL) | {c + d for c in constants for d in (-1, 0, 1)})
    seen = set(exclude)
    pool: list[dict[str, Any]] = []
    for h in hot_seeds:
        args = h["args"]
        for pos, v in enumerate(args):
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                continue
            for nv in values:
                if isinstance(v, int) and isinstance(nv, float):
                    if not nv.is_integer():
                        continue  # an integer argument stays an integer
                    nv = int(nv)
                b = json.loads(json.dumps(args))
                b[pos] = nv if isinstance(v, int) else float(nv)
                inp = {"args": b}
                k = _key(inp)
                if k not in seen:
                    seen.add(k)
                    pool.append(inp)
    return pool


def sample_uniform(pool: list[T], k: int, rng: random.Random) -> list[T]:
    """A uniform sample of `k` items, kept in pool order. The whole pool when it is not larger than `k`; never just its first `k` items."""
    if k <= 0:
        return []
    if len(pool) <= k:
        return list(pool)
    return [pool[i] for i in sorted(rng.sample(range(len(pool)), k))]


def _chunks(items: list[T], size: int) -> list[list[T]]:
    return [items[i:i + size] for i in range(0, len(items), size)]


def _usable(r: Any, n: int) -> bool:
    return r.job_failed is None and not r.load_error and len(r.outs) == n


def find_splitting_inputs(ex: _Evaluator, unit: Any, passing: list[Any], *, max_inputs: int = 1500, max_found: int = 20, deadline_s: float = 30.0,
                          seed: int = DEFAULT_SEED, clock: Callable[[], float] = time.monotonic, seeds: int = SEEDS, chunk: int = CHUNK) -> SearchResult:
    """Inputs on which the passing candidates' outputs differ, found without a model. Runs only with two or more passing candidates and `max_inputs` > 0.
    `max_inputs` is the size of the swept sample every candidate runs on; the seeds are run on every candidate too. Stops at `max_found` inputs or when `deadline_s`
    has passed (the clock is looked at before every sandbox job), keeping what it has."""
    if max_inputs <= 0 or len(passing) < 2:
        return SearchResult()
    t0 = clock()

    def over() -> bool:
        return clock() - t0 > deadline_s

    res = SearchResult(ran=True)
    constants = spec_constants(unit)
    base = unit.diff_inputs or [c.input for c in unit.all_cases()]
    rng = random.Random(f"{seed}:{unit.id}")
    known = {_key(i) for i in base}
    seed_inputs = mutate_seeds(base, constants, rng, seeds, known)
    res.seeds = len(seed_inputs)
    reports = [r.cand for r in passing]
    first, others = reports[0], reports[1:]
    found: list[dict[str, Any]] = []
    seen = set(known)

    def compare(batch: list[dict[str, Any]], first_outs: list[Any]) -> None:
        for cand in others:
            r = ex.eval(cand.lang, cand.code, unit.fn, batch)
            if not _usable(r, len(batch)):
                res.skipped += 1  # a job that failed cannot be compared: skip it, never invent a difference
                continue
            for inp, a, b in zip(batch, first_outs, r.outs, strict=True):
                k = _key(inp)
                if k not in seen and not same_out(a, b):
                    seen.add(k)
                    found.append(inp)

    hot: list[dict[str, Any]] = []
    for batch in _chunks(seed_inputs, chunk):
        if over():
            res.timed_out = True
            res.found = found[:max_found]
            return res
        r0 = ex.eval(first.lang, first.code, unit.fn, batch)
        if not _usable(r0, len(batch)):
            res.skipped += 1
            continue
        hot += [inp for inp, o in zip(batch, r0.outs, strict=True) if is_hot(o, constants)]
        compare(batch, r0.outs)
        if len(found) >= max_found:
            res.hot, res.found = len(hot), found[:max_found]
            return res
    res.hot = len(hot)
    sample = sample_uniform(sweep_pool(hot, constants, seen), max_inputs, rng)
    for batch in _chunks(sample, chunk):
        if over():
            res.timed_out = True
            break
        r0 = ex.eval(first.lang, first.code, unit.fn, batch)
        if _usable(r0, len(batch)):
            compare(batch, r0.outs)
        else:
            res.skipped += 1
        res.sampled += len(batch)
        if len(found) >= max_found:
            break
    res.found = found[:max_found]
    return res
