"""wip11.8 / CR-043. A single-model arm (mode "single") kept nothing but the verdict, so two models could not be compared on WHAT they got wrong:
`rescore.py` reads `<out>/<arm>/<task>-<n>/candidate.py` and the pyramid arms write it only when VERIFIED. A partner for GLM is only worth its price
if its mistakes differ from GLM's, and that needs the first failing hidden case of each wrong answer. Now a single-model arm keeps the code it was
given (right or wrong), in the same place and under the same name, and `rescore.py` reads it."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from hvp.ame.paid import add_paid_glm
from hvp.pilot import run_pilot
from hvp.prompts.parse import SENTINEL
from hvp.runner.executor import Executor

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "bench" / "boltane_hard"
pytestmark = pytest.mark.skipif(not (PACK / "tasks").exists(), reason="hard pack not present")
BASE = json.loads((ROOT / "spec" / "examples" / "provider_registry.example.json").read_text(encoding="utf-8"))
WRONG_CODE = f"```python\ndef a1_range(ref, max_rows, max_cols):\n    return None\n{SENTINEL['python']}\n```"  # well-formed, and wrong on the hidden cases
ENV = {"OPENROUTER_PAID_KEY": "sk-or-v1-test-key-aaaaaaaaaaaaaaaaaaaa", "HVP_MAX_SPEND_USD": "0.50", "HVP_TOTAL_SPEND_USD": "5", "HVP_CALL_TIMEOUT_S": "30"}


def run_single(tmp_path, content: str | None):
    reg = add_paid_glm(BASE, model="openai/gpt-6-luna", think_options={"reasoning": {"effort": "high"}}, status="active")
    (tmp_path / "reg.json").write_text(json.dumps(reg))
    cfg = {"tasks_dir": str(PACK / "tasks"), "hidden_dir": str(PACK / "hidden"), "repeats": 1, "only_tasks": ["a1_range"],
           "arms": [{"name": "S_x", "mode": "single", "registry": "reg.json", "family": "glm-think"}]}

    def http(url, headers, body, timeout):
        reply = {"choices": [{"message": {"content": content}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 100, "completion_tokens": 50, "cost": 0.0001}}
        return 200, {}, json.dumps(reply).encode()

    rows = run_pilot(cfg, tmp_path / "out", base_dir=tmp_path, env=ENV, http=http, executor=Executor(require_net_isolation=False),
                     require_net_isolation=False, sleep=lambda s: None, workers=1)
    return rows, tmp_path / "out" / "S_x" / "a1_range-0" / "candidate.py"


def test_a_single_model_arm_keeps_the_code_it_answered_even_when_it_is_wrong(tmp_path):
    rows, kept = run_single(tmp_path, WRONG_CODE)
    assert rows[0]["state"] == "DELIVERED" and rows[0]["correct"] is False  # wip11.6: nothing was written
    assert kept.exists() and "def a1_range" in kept.read_text(encoding="utf-8")


def test_no_file_is_written_when_the_reply_has_no_usable_code(tmp_path):
    rows, kept = run_single(tmp_path, "I cannot do that.")
    assert rows[0]["state"] == "FAILED" and not kept.exists()


def test_rescore_reads_the_kept_code_and_shows_the_first_failing_hidden_case(tmp_path):
    run_single(tmp_path, WRONG_CODE)
    r = subprocess.run([sys.executable, str(PACK / "rescore.py"), str(tmp_path / "out"), "--allow-no-netns", "--details"], capture_output=True, text=True, timeout=120)
    assert "WRONG   S_x/a1_range-0" in r.stdout and "first failing case" in r.stdout, r.stdout + r.stderr
    assert "S_x" in r.stdout.split("arm")[-1]
