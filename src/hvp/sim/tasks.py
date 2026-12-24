"""12 small bot/script-style tasks used by the fault-injection experiment (reports/FAULT_INJECTION.md).

Each task: reference implementation (ground truth), curated `typical` and `edge` inputs (the "hidden" suite also
adds a seeded random sample), and a type-driven random generator used for differential/fuzz inputs. The generators
are intentionally independent of the curated lists (different seeds) so that no gate sees the hidden suite.
"""
from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

Gen = Callable[[random.Random], list[Any]]


@dataclass
class TaskDef:
    id: str
    fn: str
    params: list[str]
    difficulty: float
    ref: str
    typical: list[list[Any]]
    edge: list[list[Any]]
    gen: Gen
    allowed_exc: tuple[str, ...] = ("ValueError",)
    notes: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


def _word(r: random.Random, n: int = 6) -> str:
    return "".join(r.choice("abcdefghij") for _ in range(r.randint(1, n)))


# 1 -----------------------------------------------------------------------------------------------------------------
PARSE_COMMAND = '''def parse_command(text):
    t = text.strip()
    if not t:
        raise ValueError("empty")
    if t[0] == "/":
        t = t[1:]
    parts = t.split()
    if not parts:
        raise ValueError("empty")
    cmd = parts[0]
    if "@" in cmd:
        cmd = cmd.split("@")[0]
    if not cmd:
        raise ValueError("empty")
    return {"cmd": cmd.lower(), "args": parts[1:]}
'''


def g_parse_command(r: random.Random) -> list[Any]:
    pre = r.choice(["/", "", " /", "/", "  "])
    cmd = _word(r) + r.choice(["", "", "@bot", "@x_bot", "X"])
    args = " ".join(_word(r) for _ in range(r.randint(0, 3)))
    return [pre + cmd + (" " * r.randint(1, 2) + args if args else "") + r.choice(["", " "])]


# 2 -----------------------------------------------------------------------------------------------------------------
NORMALIZE_PHONE = '''def normalize_phone(raw, default_cc):
    digits = "".join(ch for ch in raw if ch.isdigit())
    s = raw.strip()
    if s.startswith("+"):
        num = digits
    elif digits.startswith("00"):
        num = digits[2:]
    else:
        num = default_cc + digits.lstrip("0")
    if len(num) < 8 or len(num) > 15:
        raise ValueError("length")
    return "+" + num
'''


def g_phone(r: random.Random) -> list[Any]:
    body = "".join(r.choice("0123456789") for _ in range(r.randint(0, 13)))
    return [r.choice(["+", "00", "0", "", "+ ", "(", "0"]) + body, r.choice(["966", "971", "32", "1", "44"])]


# 3 -----------------------------------------------------------------------------------------------------------------
PAGINATE = '''def paginate(items, page, size):
    if size < 1 or page < 1:
        raise ValueError("bad")
    total = len(items)
    pages = max(1, (total + size - 1) // size)
    if page > pages:
        raise ValueError("page out of range")
    start = (page - 1) * size
    return {"items": items[start:start + size], "page": page, "pages": pages, "has_next": page < pages}
'''


def g_paginate(r: random.Random) -> list[Any]:
    return [list(range(r.randint(0, 12))), r.randint(-1, 5), r.randint(-1, 5)]


# 4 -----------------------------------------------------------------------------------------------------------------
PARSE_DURATION = '''def parse_duration(s):
    s = s.strip().lower()
    if not s:
        raise ValueError("empty")
    units = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    total, num, seen = 0, "", set()
    for ch in s:
        if ch.isdigit():
            num += ch
        elif ch in units:
            if not num or ch in seen:
                raise ValueError("bad")
            total += int(num) * units[ch]
            seen.add(ch)
            num = ""
        elif ch == " ":
            continue
        else:
            raise ValueError("bad char")
    if num:
        raise ValueError("trailing number")
    return total
'''


def g_duration(r: random.Random) -> list[Any]:
    parts = [str(r.randint(0, 99)) + r.choice("dhmsDHMSx ") for _ in range(r.randint(0, 4))]
    return [r.choice(["", " "]) + "".join(parts) + r.choice(["", "", "5"])]


# 5 -----------------------------------------------------------------------------------------------------------------
APPLY_DISCOUNT = '''def apply_discount(total, pct, cap):
    if total < 0 or pct < 0 or pct > 100 or cap < 0:
        raise ValueError("bad")
    disc = (total * pct + 50) // 100
    if disc > cap:
        disc = cap
    return {"discount": disc, "total": total - disc}
'''


def g_discount(r: random.Random) -> list[Any]:
    return [r.randint(-2, 20000), r.randint(-2, 103), r.randint(-1, 6000)]


# 6 -----------------------------------------------------------------------------------------------------------------
SLOTS_OVERLAP = '''def slots_overlap(a_start, a_end, b_start, b_end):
    if a_start >= a_end or b_start >= b_end:
        raise ValueError("bad interval")
    return a_start < b_end and b_start < a_end
'''


def g_slots(r: random.Random) -> list[Any]:
    return [r.randint(0, 12), r.randint(0, 14), r.randint(0, 12), r.randint(0, 14)]


# 7 -----------------------------------------------------------------------------------------------------------------
TOKEN_BUCKET = '''def token_bucket(tokens, last_ts, now, rate, capacity, cost):
    if now < last_ts or cost <= 0 or capacity <= 0 or rate < 0:
        raise ValueError("bad")
    refilled = min(capacity, tokens + (now - last_ts) * rate)
    if refilled >= cost:
        return [True, refilled - cost, now]
    return [False, refilled, now]
'''


def g_bucket(r: random.Random) -> list[Any]:
    t0 = r.randint(0, 50)
    return [r.randint(0, 12), t0, t0 + r.randint(-1, 20), r.randint(-1, 3), r.randint(0, 15), r.randint(-1, 6)]


# 8 -----------------------------------------------------------------------------------------------------------------
EXTRACT_ORDER = '''import re


def extract_order_id(text):
    m = re.search(r"\\bORD-(\\d{4,10})\\b", text.upper())
    if not m:
        return None
    return "ORD-" + m.group(1).lstrip("0").rjust(4, "0")
'''


def g_order(r: random.Random) -> list[Any]:
    digits = "".join(r.choice("0123456789") for _ in range(r.randint(1, 12)))
    return [r.choice(["order ", "", "x", "see ", "re:"]) + r.choice(["ORD-", "ord-", "ORD ", "XORD-", "ORD-"]) + digits + r.choice(["", " ok", ".", "a"])]


# 9 -----------------------------------------------------------------------------------------------------------------
CHUNK = '''def chunk_message(text, limit):
    if limit < 1:
        raise ValueError("limit")
    chunks, cur = [], ""
    for word in text.split():
        while len(word) > limit:
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(word[:limit])
            word = word[limit:]
        if not cur:
            cur = word
        elif len(cur) + 1 + len(word) <= limit:
            cur += " " + word
        else:
            chunks.append(cur)
            cur = word
    if cur:
        chunks.append(cur)
    return chunks
'''


def g_chunk(r: random.Random) -> list[Any]:
    return [" ".join(_word(r, 9) for _ in range(r.randint(0, 8))), r.randint(0, 12)]


# 10 ----------------------------------------------------------------------------------------------------------------
LUHN = '''def luhn_valid(s):
    digits = [c for c in s if c.isdigit()]
    if any(not (c.isdigit() or c in " -") for c in s) or len(digits) < 12 or len(digits) > 19:
        return False
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0
'''


def g_luhn(r: random.Random) -> list[Any]:
    base = "".join(r.choice("0123456789") for _ in range(r.randint(10, 20)))
    return [r.choice([base, base[:4] + " " + base[4:], base[:6] + "-" + base[6:], base + "x", "4111111111111111", "4111111111111112"])]


# 11 ----------------------------------------------------------------------------------------------------------------
RANK = '''def rank_leaderboard(scores):
    ordered = sorted(scores, key=lambda x: (-x[1], x[0]))
    out, prev, rank = [], None, 0
    for i, (name, score) in enumerate(ordered, 1):
        if score != prev:
            rank = i
            prev = score
        out.append([rank, name, score])
    return out
'''


def g_rank(r: random.Random) -> list[Any]:
    return [[[_word(r, 3), r.randint(0, 5)] for _ in range(r.randint(0, 6))]]


# 12 ----------------------------------------------------------------------------------------------------------------
SPLIT_BILL = '''def split_bill(total, n):
    if n < 1 or total < 0:
        raise ValueError("bad")
    base, rem = divmod(total, n)
    return [base + 1 if i < rem else base for i in range(n)]
'''


def g_split(r: random.Random) -> list[Any]:
    return [r.randint(-1, 500), r.randint(0, 7)]


TASKS: list[TaskDef] = [
    TaskDef("parse_command", "parse_command", ["text"], 0.50, PARSE_COMMAND,
            [["/orders 5"], ["/start"], ["/help me please"], ["hello world"], ["/Orders 12 pending"], ["/stats@mybot"],
             ["/stats@mybot week"], ["  /ping  "], ["/a b c d"], ["/x   y"], ["menu"], ["/Menu Today"]],
            [[""], ["   "], ["/"], ["/@bot"], ["@"], ["/ "], ["/UPPER"], ["/cmd@bot arg@x"], ["/@bot hi"], [" @bot"]],
            g_parse_command),
    TaskDef("normalize_phone", "normalize_phone", ["raw", "default_cc"], 0.55, NORMALIZE_PHONE,
            [["+966 55 123 4567", "966"], ["0551234567", "966"], ["00971501234567", "971"], ["(555) 123-4567", "1"],
             ["+32 470 12 34 56", "32"], ["0470123456", "32"], ["0033612345678", "33"], ["+44 7911 123456", "44"], ["5551234567", "1"]],
            [["", "1"], ["+1", "1"], ["0", "966"], ["+123456789012345", "1"], ["+1234567890123456", "1"], ["00", "1"], ["abc", "1"],
             ["+ 966 5", "966"], ["+1234567", "1"], ["12345678", ""], ["0000000000", "1"]],
            g_phone),
    TaskDef("paginate", "paginate", ["items", "page", "size"], 0.35, PAGINATE,
            [[[1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 1, 3], [[1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 4, 3], [[1, 2, 3], 1, 10],
             [list(range(20)), 2, 5], [list(range(7)), 2, 4], [["a", "b"], 1, 1], [["a", "b"], 2, 1]],
            [[[], 1, 5], [[1], 2, 1], [[1, 2], 1, 0], [[1, 2], 0, 1], [[1, 2, 3, 4], 2, 2], [[1, 2, 3, 4], 3, 2], [[], 2, 5], [[1], 1, -1]],
            g_paginate),
    TaskDef("parse_duration", "parse_duration", ["s"], 0.60, PARSE_DURATION,
            [["1h30m"], ["45s"], ["2d"], ["10m"], ["1d2h3m4s"], ["90m"], [" 5 m "], ["2H"], ["15m30s"], ["1h 1m"]],
            [[""], ["5"], ["h"], ["1h1h"], ["1x"], ["0s"], ["1m1h"], ["007s"], ["  "], ["1d1"], ["12"], ["1 2m"]],
            g_duration),
    TaskDef("apply_discount", "apply_discount", ["total", "pct", "cap"], 0.40, APPLY_DISCOUNT,
            [[10000, 10, 5000], [999, 15, 1000], [5000, 50, 1000], [12345, 20, 100000], [2500, 5, 100], [1, 50, 100], [10000, 25, 2000]],
            [[0, 10, 100], [100, 0, 100], [100, 100, 100], [100, 100, 50], [-1, 10, 10], [100, 101, 10], [199, 50, 1000], [100, -1, 10], [100, 10, -1], [5, 10, 0], [50, 1, 100]],
            g_discount),
    TaskDef("slots_overlap", "slots_overlap", ["a_start", "a_end", "b_start", "b_end"], 0.25, SLOTS_OVERLAP,
            [[9, 10, 10, 11], [9, 11, 10, 12], [9, 12, 10, 11], [10, 11, 9, 12], [1, 2, 3, 4], [3, 4, 1, 2], [1, 5, 4, 9]],
            [[1, 3, 3, 5], [1, 3, 1, 3], [1, 1, 2, 3], [2, 3, 3, 3], [5, 4, 1, 2], [1, 2, 0, 1], [0, 1, 1, 2]],
            g_slots),
    TaskDef("token_bucket", "token_bucket", ["tokens", "last_ts", "now", "rate", "capacity", "cost"], 0.45, TOKEN_BUCKET,
            [[5, 0, 10, 1, 10, 3], [0, 0, 5, 2, 10, 4], [1, 0, 1, 1, 5, 5], [10, 0, 100, 1, 10, 10], [2, 5, 5, 3, 9, 3], [8, 0, 2, 2, 10, 1]],
            [[0, 0, 0, 1, 5, 1], [5, 10, 9, 1, 10, 1], [5, 0, 1, 1, 10, 0], [5, 0, 1, 1, 0, 1], [5, 0, 1, -1, 10, 1], [3, 0, 10, 0, 10, 3], [3, 0, 10, 0, 10, 4], [9, 0, 5, 3, 10, 10]],
            g_bucket),
    TaskDef("extract_order_id", "extract_order_id", ["text"], 0.50, EXTRACT_ORDER,
            [["my order ord-12345 is late"], ["ORD-0001"], ["see ORD-99999 and ORD-11111"], ["no order here"], ["ORD-123"], ["Order#ORD-123456789012"],
             ["ord-000123 please"], ["thanks ORD-4567."], ["(ORD-7788)"]],
            [[""], ["ORD-"], ["XORD-1234"], ["ORD-12345678901"], ["ord-0000"], ["ORD-1234567890"], ["ORD 1234"], ["ORD-12a34"], ["ORD-0000012"]],
            g_order),
    TaskDef("chunk_message", "chunk_message", ["text", "limit"], 0.70, CHUNK,
            [["hello world foo bar", 11], ["a b c d e f", 3], ["one two three", 100], ["abcdefghij", 4], ["the quick brown fox jumps", 10], ["aa bb cc", 5]],
            [["", 5], ["a", 1], ["abc def", 0], ["abcdefgh ij", 3], ["   ", 4], ["a  b", 3], ["abcd efg", 4], ["x yy zzz", 2], ["longword", 8], ["longword", 7]],
            g_chunk),
    TaskDef("luhn_valid", "luhn_valid", ["s"], 0.55, LUHN,
            [["4539 1488 0343 6467"], ["4111111111111111"], ["5500 0000 0000 0004"], ["378282246310005"], ["4111111111111112"], ["4111-1111-1111-1111"],
             ["6011 1111 1111 1117"], ["1234 5678 9012 3456"]],
            [[""], ["abc"], ["4111"], ["4111 1111 1111 111a"], ["0000000000000000"], ["4111111111111111111111"], ["4111 1111 1111 1111 "], ["000000000000"], ["4222222222222"]],
            g_luhn),
    TaskDef("rank_leaderboard", "rank_leaderboard", ["scores"], 0.60, RANK,
            [[[["ann", 10], ["bob", 8], ["cy", 9]]], [[["a", 5], ["b", 5], ["c", 3]]], [[["z", 1]]], [[["a", 3], ["b", 3], ["c", 3]]],
             [[["a", 9], ["b", 7], ["c", 7], ["d", 5]]], [[["m", 2], ["n", 4]]]],
            [[[]], [[["b", 1], ["a", 1]]], [[["a", 0], ["b", 0], ["c", 1]]], [[["x", 2], ["y", 2], ["z", 2], ["w", 1]]], [[["a", -1], ["b", 0]]], [[["B", 1], ["a", 1]]]],
            g_rank),
    TaskDef("split_bill", "split_bill", ["total", "n"], 0.30, SPLIT_BILL,
            [[100, 3], [10, 4], [9, 3], [1000, 7], [5, 2], [50, 1]],
            [[0, 1], [0, 3], [1, 3], [-1, 2], [5, 0], [7, 7], [6, 10], [2, 3]],
            g_split),
]
BY_ID = {t.id: t for t in TASKS}
