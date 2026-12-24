"""Strict parsers for model replies (spec 09). A reply that violates its contract is rejected, never "repaired" by guessing."""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Any

from .templates import SENTINEL

_FENCE = re.compile(r"```[ \t]*([A-Za-z0-9_+-]*)[ \t]*\n(.*?)```", re.S)
_OPEN_FENCE = re.compile(r"```[ \t]*([A-Za-z0-9_+-]*)[ \t]*\n", re.S)
_LANG_OK = {"python": {"python", "py", "python3", ""}, "javascript": {"javascript", "js", "node", ""}}


@dataclass
class CodeReply:
    status: str  # ok | truncated | no_block | multiple_blocks | wrong_language | disputed | empty
    code: str | None = None
    dispute: tuple[str, str] | None = None  # (case id, reason)
    notes: str = ""


_DISPUTE = re.compile(r"^\s*HVP:TEST_WRONG\s+([A-Za-z0-9_.-]+)\s*:\s*(.{3,300})\s*$")


def extract_code(reply: str, lang: str = "python") -> CodeReply:
    if not reply or not reply.strip():
        return CodeReply("empty")
    stripped = reply.strip()
    m = _DISPUTE.match(stripped.splitlines()[0]) if stripped.startswith("HVP:TEST_WRONG") else None
    if m and len(stripped.splitlines()) <= 2:
        return CodeReply("disputed", None, (m.group(1), m.group(2)))
    blocks = _FENCE.findall(reply)
    if not blocks:
        # an opened fence with no closing fence = cut off mid-answer
        if _OPEN_FENCE.search(reply):
            return CodeReply("truncated", None, notes="fence opened but never closed")
        return CodeReply("no_block")
    if len(blocks) > 1:
        return CodeReply("multiple_blocks", notes=f"{len(blocks)} fenced blocks")
    tag, body = blocks[0]
    if tag.lower() not in _LANG_OK[lang]:
        return CodeReply("wrong_language", notes=f"fence tag {tag!r}")
    lines = body.rstrip().splitlines()
    sentinel = SENTINEL[lang]
    if not lines or lines[-1].strip() != sentinel:
        return CodeReply("truncated", None, notes="end sentinel missing")
    code = "\n".join(lines[:-1]).rstrip() + "\n"
    return CodeReply("ok", code if code.strip() else None) if code.strip() else CodeReply("empty")


def _strict_loads(text: str) -> Any:
    """json.loads that refuses NaN, Infinity and overflowing floats such as 1e999 (CR-032). Python's json accepts them, the pipeline's
    canonical JSON cannot carry them, and one such number in a model's reply used to kill the whole unit. They are treated as a malformed reply."""
    def bad_constant(tok: str) -> Any:
        raise json.JSONDecodeError(f"non-finite number {tok}", text, 0)

    def checked_float(tok: str) -> float:
        v = float(tok)
        if not math.isfinite(v):
            raise json.JSONDecodeError(f"non-finite number {tok}", text, 0)
        return v

    return json.loads(text, parse_constant=bad_constant, parse_float=checked_float)


def parse_inputs(reply: str, max_n: int = 60) -> list[dict[str, Any]] | None:
    """Test-input proposals: JSON lines + final `HVP:END`. None = contract violated."""
    lines = [x for x in reply.strip().splitlines() if x.strip()]
    if not lines or lines[-1].strip() != "HVP:END":
        return None
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for ln in lines[:-1]:
        try:
            o = _strict_loads(ln)
        except json.JSONDecodeError:
            return None
        if not isinstance(o, dict) or not isinstance(o.get("args"), list) or set(o) - {"args", "kwargs"}:
            return None
        key = json.dumps(o, sort_keys=True)
        if key not in seen:
            seen.add(key)
            out.append({"args": o["args"], "kwargs": o.get("kwargs", {})} if "kwargs" in o else {"args": o["args"]})
    return out[:max_n]


_ANS = re.compile(r"^(\d+):\s*(UNSURE|\{.*\})\s*$")


def parse_answers(reply: str, n: int) -> dict[int, dict[str, Any] | None] | None:
    """index -> expected Out, or None for UNSURE. None overall = contract violated (e.g. truncated)."""
    lines = [x for x in reply.strip().splitlines() if x.strip()]
    if not lines or lines[-1].strip() != "HVP:END":
        return None
    out: dict[int, dict[str, Any] | None] = {}
    for ln in lines[:-1]:
        m = _ANS.match(ln.strip())
        if not m:
            return None
        i = int(m.group(1))
        if i in out or not (0 <= i < n):
            return None
        if m.group(2) == "UNSURE":
            out[i] = None
            continue
        try:
            o = _strict_loads(m.group(2))
        except json.JSONDecodeError:
            return None
        if not (isinstance(o, dict) and (set(o) == {"ok"} or (set(o) == {"exc"} and isinstance(o["exc"], str)))):
            return None
        out[i] = o
    return out


_VERDICT = re.compile(r"^VERDICT:\s*(KEEP|UNKNOWN|FIX\s+(\{.*\}))\s*$")


def parse_verdict(reply: str) -> tuple[str, dict[str, Any] | None]:
    """-> ("keep"|"fix"|"unknown", corrected expected). Anything malformed is "unknown" (conservative), never a guess."""
    lines = [x for x in reply.strip().splitlines() if x.strip()]
    if len(lines) != 2 or lines[-1].strip() != "HVP:END":
        return "unknown", None
    m = _VERDICT.match(lines[0].strip())
    if not m:
        return "unknown", None
    if m.group(1) == "KEEP":
        return "keep", None
    if m.group(1) == "UNKNOWN":
        return "unknown", None
    try:
        o = _strict_loads(m.group(2))
    except json.JSONDecodeError:
        return "unknown", None
    ok = isinstance(o, dict) and (set(o) == {"ok"} or (set(o) == {"exc"} and isinstance(o["exc"], str)))
    return ("fix", o) if ok else ("unknown", None)
