"""The experiment must be reproducible bit-for-bit across processes (found by the regression check: hash() randomisation)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from hvp.sim.build_data import DATA

SCRIPT = """
import json, sys
from hvp.core.config import load_params
from hvp.sim.faultinject import ARMS, Data, SimParams, run_arm
data = Data(); ex = data.seeded_executor(); P = load_params(); sp = SimParams()
out = {}
for name in ("C3_plus_differential", "H11_full_v1.1", "H14_v1.2_final"):
    rows = run_arm(ARMS[name], data, sp, ex, P, trials=6, seed="det")
    out[name] = [(r.task, r.delivered, r.correct, r.flagged, r.state, r.calls, r.signals) for r in rows]
print(json.dumps(out, sort_keys=True))
"""


@pytest.mark.skipif(not DATA.exists(), reason="run build_data first")
def test_same_results_in_two_processes_with_different_hash_seeds():
    root = Path(__file__).resolve().parents[1]
    outs = []
    for seed in ("1", "98765"):
        env = {**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": str(root / "src")}
        r = subprocess.run([sys.executable, "-c", SCRIPT], capture_output=True, text=True, env=env, cwd=root, timeout=300)
        assert r.returncode == 0, r.stderr[-500:]
        outs.append(json.loads(r.stdout))
    assert outs[0] == outs[1]
