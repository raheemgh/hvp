"""wip10.2 / CR-033. Found by reading wip10.1 after the first real BOLTANE-ORDERS runs:
(1) an ERROR run kept only its message: which endpoints failed and how was lost (the audit trail lived in memory only);
(2) one failed call while the LLM test-writers worked (a phase outside the CR-025 protection) killed the whole unit although
    the candidate pool could still solve it;
(3) pilot rows did not say which endpoints served a run, so a single-model arm silently served by a fallback family looked pure."""
import json

from test_catalog_probe_pilot import EX, labs  # noqa: F401  (labs is a fixture)
from test_pilot_parallel import KEYED, cfg, setup
from test_solve_http import GOOD, TASK, fence, run, server  # noqa: F401  (server is a pytest fixture)

from hvp.pilot import run_pilot

HARD = {**TASK, "difficulty": 0.7}


def test_an_error_run_keeps_the_attempt_trail(server, tmp_path):  # noqa: F811
    for m in ("m1", "m2", "m3"):
        server.behaviours[m] = lambda role, prompt, n: (503, {}, "")
    code, rep = run(server, tmp_path)
    assert code == 40 and rep["state"] == "ERROR"
    trail = rep["providers_used"]
    assert trail and {c["outcome"] for c in trail} == {"http_503"}
    assert {c["provider"] for c in trail} == {"p1", "p2", "p3"}
    on_disk = json.loads((tmp_path / "report.json").read_text())
    assert on_disk["providers_used"] == trail
    assert "prompt" not in json.dumps(on_disk).lower().replace("promptversion", "")  # an audit trail, never prompts


def _writers_down(role, prompt, n):
    if role in ("inputs", "answers"):
        return 503, {}, ""
    return 200, {}, fence(GOOD)


def test_a_writer_outage_degrades_the_unit_instead_of_erroring(server, tmp_path):  # noqa: F811
    for m in ("m1", "m2", "m3"):
        server.behaviours[m] = _writers_down
    code, rep = run(server, tmp_path, task=HARD)
    assert rep["state"] == "VERIFIED", rep.get("error")  # the candidate pool was healthy: the unit must not be lost
    assert code == 10  # VERIFIED_WARN: weaker evidence is never a plain success
    assert rep["tests_degraded"] and "tests_unavailable" in rep["flagged"]
    assert any("UNAVAILABLE" in n for n in rep["notes"])
    assert not any("LLM-written tests:" in n for n in rep["notes"])
    assert "tests_unavailable" in json.loads((tmp_path / "report.json").read_text())["flagged"]


def test_healthy_writers_are_unchanged(server, tmp_path):  # noqa: F811  # regression guard
    code, rep = run(server, tmp_path, task=HARD)
    assert code in (0, 10) and rep["state"] == "VERIFIED"
    assert rep.get("tests_degraded") is None and "tests_unavailable" not in rep["flagged"]
    assert any("LLM-written tests:" in n for n in rep["notes"])


def test_a_total_outage_is_still_an_error(server, tmp_path):  # noqa: F811  # regression guard: degrading never hides a dead pool
    for m in ("m1", "m2", "m3"):
        server.behaviours[m] = lambda role, prompt, n: (503, {}, "")
    code, rep = run(server, tmp_path, task=HARD)
    assert code == 40 and rep["state"] == "ERROR"


def test_pilot_rows_name_the_endpoints_that_served_them(labs, tmp_path):  # noqa: F811
    setup(labs, tmp_path)
    c = cfg(only=("split_bill",), repeats=1)
    c["arms"] = [c["arms"][0]]
    rows = run_pilot(c, tmp_path / "o", base_dir=tmp_path, env=KEYED, executor=EX, require_net_isolation=False, sleep=lambda s: None)
    assert len(rows) == 1
    row = rows[0]
    assert set(row["served"]) == {"p1/good-1"} and sum(row["served"].values()) >= 1
    assert row["failed"] == {}
    assert sum(row["served"].values()) == row["calls"]  # the per-endpoint tally and the call count agree
