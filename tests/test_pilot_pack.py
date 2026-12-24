"""The pilot pack must measure the models, not the pack. Independent implementations written ONLY from the natural-language specs must
pass every hidden suite; the pack's task files must validate; hidden suites must never leak into task files."""
import json
import math
import re
from pathlib import Path

import pytest

from hvp.runner.executor import Executor
from hvp.solve import load_task

PILOT = Path(__file__).resolve().parents[1] / "pilot"
pytestmark = pytest.mark.skipif(not (PILOT / "tasks").exists(), reason="run tools/build_pilot_pack.py")

# ---- implementations written from the spec text alone (NOT copied from sim/tasks.py) ----------------------------------------------


def parse_command(text):
    t = text.strip()
    if not t:
        raise ValueError
    if t.startswith("/"):
        t = t[1:]
    toks = t.split()
    if not toks:
        raise ValueError
    word = toks[0].split("@")[0]
    if not word:
        raise ValueError
    return {"cmd": word.lower(), "args": toks[1:]}


def normalize_phone(raw, default_cc):
    digits = "".join(c for c in raw if c.isdigit())
    if raw.strip().startswith("+"):
        num = digits
    elif digits.startswith("00"):
        num = digits[2:]
    else:
        num = default_cc + digits.lstrip("0")
    if not 8 <= len(num) <= 15:
        raise ValueError
    return "+" + num


def paginate(items, page, size):
    if size < 1 or page < 1:
        raise ValueError
    pages = max(1, math.ceil(len(items) / size))
    if page > pages:
        raise ValueError
    return {"items": items[(page - 1) * size: page * size], "page": page, "pages": pages, "has_next": page < pages}


def parse_duration(s):
    s = s.strip().lower()
    if not s:
        raise ValueError
    mult = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    seen, total, digits = set(), 0, ""
    for ch in s:
        if ch == " ":
            continue
        if ch.isdigit():
            digits += ch
        elif ch in mult:
            if not digits or ch in seen:
                raise ValueError
            seen.add(ch)
            total += int(digits) * mult[ch]
            digits = ""
        else:
            raise ValueError
    if digits:
        raise ValueError
    return total


def apply_discount(total, pct, cap):
    if total < 0 or pct < 0 or pct > 100 or cap < 0:
        raise ValueError
    d = min((total * pct + 50) // 100, cap)
    return {"discount": d, "total": total - d}


def slots_overlap(a_start, a_end, b_start, b_end):
    if a_start >= a_end or b_start >= b_end:
        raise ValueError
    return a_start < b_end and b_start < a_end


def token_bucket(tokens, last_ts, now, rate, capacity, cost):
    if now < last_ts or cost <= 0 or capacity <= 0 or rate < 0:
        raise ValueError
    refilled = min(capacity, tokens + (now - last_ts) * rate)
    return [True, refilled - cost, now] if refilled >= cost else [False, refilled, now]


def extract_order_id(text):
    m = re.search(r"\bORD-(\d{4,10})\b", text.upper())
    if not m:
        return None
    return "ORD-" + m.group(1).lstrip("0").rjust(4, "0")


def chunk_message(text, limit):
    if limit < 1:
        raise ValueError
    out, cur = [], ""
    for w in text.split():
        if len(w) > limit:
            if cur:
                out.append(cur)
                cur = ""
            while len(w) > limit:
                out.append(w[:limit])
                w = w[limit:]
            cur = w
        elif not cur:
            cur = w
        elif len(cur) + 1 + len(w) <= limit:
            cur = cur + " " + w
        else:
            out.append(cur)
            cur = w
    if cur:
        out.append(cur)
    return out


def luhn_valid(s):
    if any(not (c.isdigit() or c in " -") for c in s):
        return False
    ds = [int(c) for c in s if c.isdigit()]
    if not 12 <= len(ds) <= 19:
        return False
    total = 0
    for i, d in enumerate(reversed(ds)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def rank_leaderboard(scores):
    ordered = sorted(scores, key=lambda p: (-p[1], p[0]))
    out = []
    for pos, (name, score) in enumerate(ordered, 1):
        rank = out[-1][0] if out and out[-1][2] == score else pos
        out.append([rank, name, score])
    return out


def split_bill(total, n):
    if n < 1 or total < 0:
        raise ValueError
    base, rem = divmod(total, n)
    return [base + 1] * rem + [base] * (n - rem)


IMPLS = {f.__name__: f for f in (parse_command, normalize_phone, paginate, parse_duration, apply_discount, slots_overlap, token_bucket, extract_order_id,
                                 chunk_message, luhn_valid, rank_leaderboard, split_bill)}


def run(fn, inp):
    try:
        v = fn(*inp["args"])
    except ValueError:
        return {"exc": "ValueError"}
    return {"ok": json.loads(json.dumps(v))}


@pytest.mark.parametrize("tid", sorted(IMPLS))
def test_spec_derived_implementation_passes_golden_and_hidden(tid):
    task = json.loads((PILOT / "tasks" / f"{tid}.task.json").read_text())
    hidden = json.loads((PILOT / "hidden" / f"{tid}.hidden.json").read_text())
    for g in task["golden"]:
        assert run(IMPLS[tid], {"args": g["args"]}) == g["expected"], (tid, g)
    bad = [(i, e) for i, e in zip(hidden["inputs"], hidden["expected"], strict=True) if run(IMPLS[tid], i) != e]
    assert bad == [], (tid, bad[:3])


def test_task_files_validate_and_hidden_never_leaks():
    seen_hidden = set()
    for p in sorted((PILOT / "hidden").glob("*.json")):
        h = json.loads(p.read_text())
        seen_hidden |= {json.dumps(i["args"], sort_keys=True) for i in h["inputs"] if len(json.dumps(i["args"])) > 12}
    n = 0
    for p in sorted((PILOT / "tasks").glob("*.json")):
        task = json.loads(p.read_text())
        load_task(task)  # validates against unit_task.schema.json
        assert len(task["golden"]) >= 3
        golden_in = {json.dumps(g["args"], sort_keys=True) for g in task["golden"]}
        hidden = json.loads((PILOT / "hidden" / f"{task['id']}.hidden.json").read_text())
        hid = {json.dumps(i["args"], sort_keys=True) for i in hidden["inputs"]}
        extra = {json.dumps(e["args"], sort_keys=True) for e in task["extra_inputs"]}
        assert golden_in <= hid  # the user's examples are a subset of the hidden suite
        assert extra.isdisjoint(hid)  # differential inputs never coincide with hidden tests
        assert "hidden" not in json.dumps(task) and len(hidden["inputs"]) == len(hidden["expected"]) >= 30
        n += 1
    assert n == 12


def test_reference_solutions_pass_through_the_real_sandbox():
    from hvp.sim.tasks import TASKS
    ex = Executor(require_net_isolation=False)
    for t in TASKS[:3]:
        hidden = json.loads((PILOT / "hidden" / f"{t.id}.hidden.json").read_text())
        r = ex.eval("python", t.ref, t.fn, hidden["inputs"])
        assert r.outs == hidden["expected"]
