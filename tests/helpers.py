from __future__ import annotations

import shutil
from typing import Any

import pytest

from hvp.phase2.models import Case, UnitSpec


class Scripted:
    """Deterministic ModelClient: code by (family, strategy, attempt) or fallback by family; repairs by rung."""

    def __init__(self, gen: dict[Any, str], repairs: dict[str, str] | None = None, arbiter: tuple[str, Case | None] = ("keep", None)) -> None:
        self.gen, self.repairs, self.arbiter = gen, repairs or {}, arbiter
        self.calls: list[tuple[str, ...]] = []

    def generate(self, unit: UnitSpec, family: str, strategy: str, attempt: int) -> str:
        self.calls.append(("gen", family, strategy, str(attempt)))
        for key in ((family, strategy, attempt), (family, attempt), family):
            if key in self.gen:
                return self.gen[key]
        raise KeyError((family, strategy, attempt))

    def repair(self, unit: UnitSpec, code: str, packet: dict[str, Any], rung: str, family: str, attempt: int) -> str:
        self.calls.append(("repair", rung, family, str(attempt)))
        return self.repairs.get(rung, code)

    def arbitrate(self, unit: UnitSpec, case: Case) -> tuple[str, Case | None]:
        self.calls.append(("arbitrate", case.id))
        return self.arbiter


GOOD = "def add(a, b):\n    return a + b\n"
BUGGY = "def add(a, b):\n    return a - b\n"


def add_unit(**kw: Any) -> UnitSpec:
    base: dict[str, Any] = dict(
        id="add", fn="add", params=["a", "b"],
        acceptance=[Case("t1", {"args": [1, 2]}, {"ok": 3}), Case("t2", {"args": [0, 0]}, {"ok": 0})],
        fuzz_inputs=[{"args": [i, j]} for i in (-1, 0, 5) for j in (0, 2)],
        diff_inputs=[{"args": [i, j]} for i in range(-3, 4) for j in range(-3, 4)])
    base.update(kw)
    return UnitSpec(**base)


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed (sudo apt install nodejs)")
