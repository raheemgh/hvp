"""Append-only, hash-chained event ledger (spec 06 rule 18).

Each line: {"seq","ts","actor","type","data","prev","hash"}. ``hash`` covers the line
without itself and includes ``prev``. A separate ``.head`` file stores (seq, hash) of the
last event so truncation of the tail is detected as well.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .canon import object_hash

GENESIS = "0" * 64


def _utcnow() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class LedgerError(Exception):
    pass


class Ledger:
    def __init__(self, path: str | Path, clock: Callable[[], str] = _utcnow) -> None:
        self.path = Path(path)
        self.head_path = self.path.with_suffix(self.path.suffix + ".head")
        self._clock = clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text("", encoding="utf-8")
        self._seq, self._last = self._load_tail()

    def _load_tail(self) -> tuple[int, str]:
        last, seq = GENESIS, 0
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                ev = json.loads(line)
                last, seq = ev["hash"], ev["seq"]
        return seq, last

    def append(self, actor: str, etype: str, data: dict[str, Any]) -> dict[str, Any]:
        ev: dict[str, Any] = {"seq": self._seq + 1, "ts": self._clock(), "actor": actor, "type": etype, "data": data, "prev": self._last}
        ev["hash"] = object_hash(ev)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(ev, sort_keys=True, ensure_ascii=False) + "\n")
        self._seq, self._last = ev["seq"], ev["hash"]
        self.head_path.write_text(json.dumps({"seq": self._seq, "hash": self._last}), encoding="utf-8")
        return ev

    def verify(self) -> None:
        """Raise LedgerError on edit, deletion, reordering or tail truncation."""
        prev, seq = GENESIS, 0
        for i, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                raise LedgerError(f"blank line at {i}")
            ev = json.loads(line)
            body = {k: v for k, v in ev.items() if k != "hash"}
            if ev.get("seq") != seq + 1:
                raise LedgerError(f"sequence break at line {i}")
            if ev.get("prev") != prev:
                raise LedgerError(f"chain break at line {i}")
            if object_hash(body) != ev.get("hash"):
                raise LedgerError(f"hash mismatch at line {i}")
            prev, seq = ev["hash"], ev["seq"]
        if self.head_path.exists():
            head = json.loads(self.head_path.read_text(encoding="utf-8"))
            if head["seq"] != seq or head["hash"] != prev:
                raise LedgerError("truncated or rewritten tail (head mismatch)")
        elif seq:
            raise LedgerError("missing head file")

    def events(self) -> list[dict[str, Any]]:
        return [json.loads(x) for x in self.path.read_text(encoding="utf-8").splitlines() if x.strip()]
