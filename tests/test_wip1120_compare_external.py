"""wip11.20 / CR-055. Two faults of the bias-test tool `bench/boltane_comp/compare_external.py`:
1. it ran code written by external models without network isolation (the other scorers isolate it);
2. a reply that cannot run (cut off, not Python) took part in the vote, so every mistake of the OTHER model became AMBIGUITY and was proposed as an exclusion."""
import json
import sys
from pathlib import Path

import pytest

PACK = Path(__file__).resolve().parents[1] / "bench" / "boltane_comp"
sys.path.insert(0, str(PACK))

import comp_tools as T  # noqa: E402
import comp_units as U  # noqa: E402
import compare_external as C  # noqa: E402

SRC = T.reference_source()
BAD = U.apply_mutant(SRC, next(m for m in U.MUTANTS["quote_v3"] if m["name"] == "rule_D_off"))
CUT = "```python\ndef quote_v3(text,\n```"  # a reply that was cut off


def run(tmp_path, answers, *extra):
    files = []
    for name, text in answers.items():
        (tmp_path / f"{name}.txt").write_text(text, encoding="utf-8")
        files.append(f"{name}={tmp_path / (name + '.txt')}")
    rc = C.main(["--answers", *files, "--out", str(tmp_path / "r.md"), "--json", str(tmp_path / "r.json"), *extra])
    return rc, json.loads((tmp_path / "r.json").read_text()), (tmp_path / "r.md").read_text(encoding="utf-8")


def test_a_reply_that_cannot_run_never_creates_an_ambiguity_or_an_exclusion(tmp_path):
    rc, rep, md = run(tmp_path, {"one": f"```python\n{BAD}\n```", "cut": CUT})
    q = rep["functions"]["quote_v3"]
    assert q["counts"]["AMBIGUITY"] == 0 and q["counts"]["REVIEW_SINGLE"] > 0 and rep["proposed_exclusions"] == {}
    assert "cut" in q["not_runnable"] and "one" not in q["not_runnable"] and rc == 1 and "cut" in md


def test_two_replies_that_cannot_run_are_not_a_reference_review_and_the_exit_code_says_incomplete(tmp_path):
    rc, rep, _ = run(tmp_path, {"a": CUT, "b": CUT})
    assert all(f["counts"]["REF_REVIEW"] == 0 and f["counts"]["AMBIGUITY"] == 0 for f in rep["functions"].values()) and rc == 1


class Stop(Exception):
    pass


@pytest.mark.parametrize("flags,isolated", [((), True), (("--allow-no-netns",), False)])
def test_external_code_runs_with_network_isolation_unless_the_owner_turns_it_off(tmp_path, monkeypatch, flags, isolated):
    seen = []

    class Fake:
        def __init__(self, *a, require_net_isolation=False, **k):
            seen.append(require_net_isolation)

        def eval(self, *a, **k):
            raise Stop

    monkeypatch.setattr("hvp.runner.executor.Executor", Fake)
    with pytest.raises(Stop):
        run(tmp_path, {"a": f"```python\n{SRC}\n```"}, *flags)
    assert seen == [isolated]
