"""CR-047: compare_long.py (a table of saved score_long results) and prepare_run.py (the 20 units as separate pilot tasks)."""
import ast
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
HERE = os.path.join(ROOT, "bench", "boltane_long")
sys.path.insert(0, HERE)  # before the imports below: the order of imports must not matter
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import build_long as B  # noqa: E402
from test_bench_long import _combined_reference  # noqa: E402

from hvp.ame.paid import add_paid_glm  # noqa: E402
from hvp.pilot import run_pilot  # noqa: E402
from hvp.prompts.parse import SENTINEL  # noqa: E402
from hvp.runner.executor import Executor  # noqa: E402

pytestmark = pytest.mark.skipif(not all(os.path.isdir(os.path.join(ROOT, "bench", p, "tasks")) for p in B.PACKS), reason="a pack is not present")


def _score_to_json(tmp_path, name, code):
    ans = tmp_path / f"{name}.txt"
    ans.write_text("```python\n" + code + "\n```\n", encoding="utf-8")
    out = tmp_path / f"{name}.json"
    subprocess.run([sys.executable, os.path.join(HERE, "score_long.py"), str(ans), "--name", name, "--json", str(out), "--allow-no-netns"], capture_output=True, text=True, timeout=900)
    return str(out)


def test_compare_shows_a_table_and_separates_suspect_from_partial_failures(tmp_path):
    good = _combined_reference()
    tree = ast.parse(good)
    tree.body = [n for n in tree.body if not (isinstance(n, ast.FunctionDef) and n.name == "wa_chunk")]
    missing_one = ast.unparse(tree).replace("'wa_chunk': wa_chunk, ", "")
    j1, j2 = _score_to_json(tmp_path, "perfect", good), _score_to_json(tmp_path, "no_wa", missing_one)
    r = subprocess.run([sys.executable, os.path.join(HERE, "compare_long.py"), j1, j2], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "hard2/wa_chunk" in r.stdout and "MISSING" in r.stdout and "functions correct" in r.stdout
    assert "wrong in EVERY model (suspect: check the spec and the expectation): none" in r.stdout
    assert "wrong in some models only: hard2/wa_chunk" in r.stdout and "never wrong in any model: 19 of 20" in r.stdout
    j3 = _score_to_json(tmp_path, "no_wa_2", missing_one)
    r2 = subprocess.run([sys.executable, os.path.join(HERE, "compare_long.py"), j2, j3], capture_output=True, text=True, timeout=60)
    assert "wrong in EVERY model (suspect: check the spec and the expectation): hard2/wa_chunk" in r2.stdout


def test_prepare_run_links_the_twenty_units_and_writes_the_config(tmp_path):
    base = tmp_path / "base.json"
    base.write_text(json.dumps({"tasks_dir": "old", "hidden_dir": "old", "prices": "p.json", "repeats": 3, "only_tasks": ["a"], "arms": []}))
    out = tmp_path / "arms.json"
    r = subprocess.run([sys.executable, os.path.join(HERE, "prepare_run.py"), "--work", str(tmp_path / "w"), "--base", str(base), "--out", str(out), "--repeats", "2",
                        "--arm", "S_a=reg_a.json:0.05", "--arm", "S_b=reg_b.json"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "20 units linked" in r.stdout and "= 80 runs" in r.stdout, r.stdout + r.stderr
    cfg = json.loads(out.read_text())
    assert cfg["repeats"] == 2 and "only_tasks" not in cfg and cfg["prices"] == "p.json"
    assert cfg["arms"] == [{"name": "S_a", "mode": "single", "registry": "reg_a.json", "family": "glm-think", "max_spend_usd": 0.05},
                           {"name": "S_b", "mode": "single", "registry": "reg_b.json", "family": "glm-think"}]
    assert len(os.listdir(tmp_path / "w" / "tasks")) == 20 and len(os.listdir(tmp_path / "w" / "hidden")) == 20
    for bad in (["--arm", "S_a=reg:0"], ["--arm", "noequals"], []):
        r = subprocess.run([sys.executable, os.path.join(HERE, "prepare_run.py"), "--work", str(tmp_path / "w2"), "--base", str(base), "--out", str(tmp_path / "x.json"), *bad],
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 2


def test_the_pilot_runs_all_twenty_units_from_the_prepared_directory(tmp_path):
    reg = add_paid_glm(json.load(open(os.path.join(ROOT, "spec", "examples", "provider_registry.example.json"), encoding="utf-8")), model="m/x",
                       think_options={"reasoning": {"effort": "high"}}, status="active")
    (tmp_path / "reg.json").write_text(json.dumps(reg))
    base = tmp_path / "base.json"
    base.write_text(json.dumps({"repeats": 1, "arms": []}))
    out = tmp_path / "arms.json"
    subprocess.run([sys.executable, os.path.join(HERE, "prepare_run.py"), "--work", str(tmp_path / "w"), "--base", str(base), "--out", str(out), "--arm", "S_perfect=reg.json:0.05"], check=True,
                   capture_output=True, text=True, timeout=60)
    cfg = json.loads(out.read_text())
    reply = {"choices": [{"message": {"content": "```python\n" + _combined_reference() + "\n" + SENTINEL["python"] + "\n```"}, "finish_reason": "stop"}],
             "usage": {"prompt_tokens": 100, "completion_tokens": 50, "cost": 0.0001}}

    def http(url, headers, body, timeout):
        return 200, {}, json.dumps(reply).encode()

    env = {"OPENROUTER_PAID_KEY": "k", "HVP_MAX_SPEND_USD": "1", "HVP_TOTAL_SPEND_USD": "5", "HVP_SPEND_LEDGER": str(tmp_path / "ledger.json")}
    rows = run_pilot(cfg, tmp_path / "out", base_dir=tmp_path, env=env, http=http, executor=Executor(require_net_isolation=False), require_net_isolation=False,
                     sleep=lambda s: None, workers=1)
    assert len(rows) == 20 and all(r["correct"] for r in rows), [(r["task"], r["state"], r.get("error")) for r in rows if not r["correct"]]
    an = subprocess.run([sys.executable, os.path.join(HERE, "analyze_long.py"), str(tmp_path / "out")], capture_output=True, text=True, timeout=60)
    assert an.returncode == 0 and "S_perfect" in an.stdout and "20/20" in an.stdout and "wa_chunk" in an.stdout and "expr_eval" in an.stdout, an.stdout + an.stderr
    rs = subprocess.run([sys.executable, os.path.join(HERE, "rescore_long.py"), str(tmp_path / "out"), "--allow-no-netns", "--details"], capture_output=True, text=True, timeout=900)
    assert rs.returncode == 0 and "WRONG" not in rs.stdout and "S_perfect" in rs.stdout and " 20 " in rs.stdout, rs.stdout + rs.stderr
    ext = tmp_path / "ext.json"
    ext.write_text(json.dumps({"name": "m", "units_ok": 18, "units": 20, "cases_passed": 2540, "cases_total": 2552, "rows": [{"unit": "wa_chunk", "ok": False}, {"unit": "cron_next", "ok": False}]}))
    an2 = subprocess.run([sys.executable, os.path.join(HERE, "analyze_long.py"), "--external", str(ext)], capture_output=True, text=True, timeout=60)
    assert "18/20" in an2.stdout and "wa_chunk, cron_next" in an2.stdout, an2.stdout + an2.stderr
