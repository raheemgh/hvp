"""wip11.21 / CR-056. The specification is the contract: it is never cut from the middle (it was, above 6000 characters: head 3600 + tail 2400 with an
'omitted' marker). A model that never saw a rule implements another contract, and the pipeline still called the result verified. The composites
`quote_v3` (8135 characters) and `intake_batch` (6758) were cut in every prompt, unlike the other packs, whose tests guard this."""
import glob
import json
from pathlib import Path

import pytest

from hvp.core.redact import redact_text
from hvp.phase2.models import Case
from hvp.prompts import templates as T
from hvp.solve import load_task, solve

ROOT = Path(__file__).resolve().parents[1]
TASKS = sorted(glob.glob(str(ROOT / "bench" / "boltane_*" / "tasks" / "*.task.json")))
BASE = json.loads((ROOT / "spec" / "examples" / "unit_task.example.json").read_text(encoding="utf-8"))
SPEC = "RULE-HEAD " + "a" * 4000 + " RULE-MIDDLE " + "b" * 4000 + " RULE-TAIL"


@pytest.mark.parametrize("path", TASKS, ids=[Path(p).name.split(".")[0] for p in TASKS])
def test_the_prompt_of_every_bench_unit_carries_its_whole_specification(path):
    unit, spec = load_task(json.loads(Path(path).read_text(encoding="utf-8")))
    prompt = T.candidate_prompt(unit, spec)
    assert "characters omitted" not in prompt and redact_text(spec) in prompt


def test_every_kind_of_prompt_carries_the_middle_of_a_long_spec():
    unit, _ = load_task(BASE)
    case = Case("c1", {"args": [], "kwargs": {}}, {"ok": 1})
    prompts = [T.candidate_prompt(unit, SPEC), T.repair_prompt(unit, SPEC, "x = 1", [(case, 0)]), T.test_inputs_prompt(unit, SPEC),
               T.test_answers_prompt(unit, SPEC, [case.input]), T.arbiter_prompt(unit, SPEC, case, [0, 1]), T.claude_packet(unit, SPEC, "x = 1", [], [(case, 0)])]
    for p in prompts:
        assert "RULE-MIDDLE" in p and "characters omitted" not in p


def test_a_spec_above_the_ceiling_is_refused_loudly_not_cut(tmp_path):
    big = "x" * (T.MAX_SPEC_CHARS + 1)
    unit, _ = load_task(BASE)
    with pytest.raises(T.SpecTooLong):
        T.candidate_prompt(unit, big)
    code, rep = solve({**BASE, "spec": big}, None, {}, tmp_path, require_net_isolation=False)
    assert rep["state"] == "ERROR"  # the unit_task schema (maxLength 20000) already refuses it, with the cause in the message


def test_the_other_evidence_blocks_are_still_capped():
    assert "characters omitted" in T.data_block("EXAMPLES", "y" * 7000, T.MAX_EVIDENCE_CHARS)
