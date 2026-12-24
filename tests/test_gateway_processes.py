"""Real process separation: the gateway is one OS process (holds the keys); `hvp solve` is another process with NO keys."""
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

from test_gateway import ADMIN, GOOD, KEYS, TASK, Upstream, completion, registry

ROOT = Path(__file__).resolve().parents[1]


def test_gateway_and_solver_as_separate_processes(tmp_path):
    ups = [Upstream("u1"), Upstream("u2"), Upstream("u3")]
    for u in ups:
        u.behaviour = lambda p, h, b: (200, {}, completion(f"```python\n{GOOD}# HVP:END\n```"))
    reg, task = tmp_path / "reg.json", tmp_path / "task.json"
    reg.write_text(json.dumps(registry(ups)))
    task.write_text(json.dumps(TASK))
    base = {"PYTHONPATH": str(ROOT / "src"), "PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    gw = subprocess.Popen([sys.executable, "-m", "hvp.cli", "gateway", "--registry", str(reg), "--port", "0", "--out", str(tmp_path / "gw")],
                          env={**base, **KEYS, "HVP_ADMIN_TOKEN": ADMIN}, stdout=subprocess.PIPE, text=True, cwd=ROOT)
    try:
        line = gw.stdout.readline()
        url = line.split()[3]
        assert url.startswith("http://127.0.0.1:") and ADMIN not in line and not any(v in line for v in KEYS.values())
        solver_env = {**base, "HVP_ADMIN_TOKEN": ADMIN}  # NO provider keys here
        assert not any(k in solver_env for k in KEYS)
        r = subprocess.run([sys.executable, "-m", "hvp.cli", "solve", str(task), "--gateway", url, "--out", str(tmp_path / "out"), "--allow-no-netns"],
                           env=solver_env, capture_output=True, text=True, cwd=ROOT, timeout=120)
        assert r.returncode == 0, r.stdout + r.stderr
        assert '"state": "VERIFIED"' in r.stdout
        blob = r.stdout + r.stderr + "\n".join(p.read_text(errors="replace") for p in (tmp_path / "out").rglob("*") if p.is_file())
        assert not any(v in blob for v in KEYS.values())
        assert (tmp_path / "gw" / "admin_token").exists() is False  # the token came from the environment; no file was created
    finally:
        gw.send_signal(signal.SIGINT)
        gw.wait(timeout=10)
        for u in ups:
            u.stop()
    from hvp.core.ledger import Ledger
    Ledger(tmp_path / "gw" / "gateway-ledger.jsonl").verify()
    text = (tmp_path / "gw" / "gateway-ledger.jsonl").read_text()
    assert '"type": "call"' in text and not any(v in text for v in KEYS.values())
