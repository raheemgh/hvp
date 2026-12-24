"""wip11.7 / CR-042. Found by the first multi-candidate paid run (S_luna, S_dsv41, S_qwen37, S_ling30 against the GLM reference).
(1) The registries built with `hvp.ame.paid --status active` still had the PROVIDER on `probation`: an arm with such an endpoint is never leased, the
pilot read the shortfall ('no eligible endpoint with quota') as a free-quota problem and slept 60 s five times per row: over an hour of nothing.
(2) A route the provider refuses (HTTP 404) opened the circuit breaker after three rows; the next rows then waited two minutes each.
(3) One arm that kept thinking until the token limit spent the whole per-run ceiling (0.0938 of 0.10) and the arms after it were refused unrun.
(4) The 404 trail said only `http_404`: the provider's reason was never shown.
None of this changes a verification or decision rule: it is the pilot harness, the registry builder and the call trail."""
import importlib
import json
from pathlib import Path

import pytest

from hvp.ame.client import ChatClient, ProviderUnavailable, SpendTracker
from hvp.ame.paid import add_paid_glm
from hvp.ame.router import AME
from hvp.core.config import load_params
from hvp.pilot import run_pilot
from hvp.runner.executor import Executor

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "bench" / "boltane_hard"
pytestmark = pytest.mark.skipif(not (PACK / "tasks").exists(), reason="hard pack not present")
BASE = json.loads((ROOT / "spec" / "examples" / "provider_registry.example.json").read_text(encoding="utf-8"))
ENV = {"OPENROUTER_PAID_KEY": "sk-or-v1-test-key-aaaaaaaaaaaaaaaaaaaa", "HVP_MAX_SPEND_USD": "0.50", "HVP_TOTAL_SPEND_USD": "5", "HVP_CALL_TIMEOUT_S": "30"}
TASKS = ["a1_range", "cron_next", "inventory_alloc", "kitchen_plan", "loyalty_ledger", "quote_v2"]
PARAMS = load_params()


def built(model: str, status: str):
    return add_paid_glm(BASE, model=model, think_options={"reasoning": {"effort": "high"}}, status=status)


def paid_reg(model: str, status: str = "active"):
    """An endpoint as the router needs it. The provider state is set here by hand so that the pilot tests do not depend on the builder fix."""
    reg = built(model, status)
    for p in reg["providers"]:
        if p["id"] == "openrouter-think":
            p["state"] = status
    return reg


def write_regs(tmp_path, **models):
    for tag, (model, status) in models.items():
        (tmp_path / f"reg_{tag}.json").write_text(json.dumps(paid_reg(model, status)))


def cfg_for(arms, tasks=TASKS):
    return {"tasks_dir": str(PACK / "tasks"), "hidden_dir": str(PACK / "hidden"), "repeats": 1, "only_tasks": list(tasks), "arms": arms}


def single(name, tag, **kw):
    return {"name": name, "mode": "single", "registry": f"reg_{tag}.json", "family": "glm-think", **kw}


def ok_reply(prompt: str, cost=0.0004):
    import re
    fn = (re.search(r"def\s+(\w+)\s*\(", prompt) or re.search(r"(\w+)\(", prompt)).group(1)
    body = {"choices": [{"message": {"content": f"```python\ndef {fn}(*a, **k):\n    return None\n```"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 800, "completion_tokens": 300, "cost": cost}}
    return 200, {}, json.dumps(body).encode()


def length_reply(max_tokens: int, cost: float):
    body = {"choices": [{"message": {"content": None}, "finish_reason": "length"}],
            "usage": {"prompt_tokens": 800, "completion_tokens": max_tokens, "completion_tokens_details": {"reasoning_tokens": max_tokens}, "cost": cost}}
    return 200, {}, json.dumps(body).encode()


class Net:
    """Fake OpenRouter: behaviour by model id; counts the calls."""

    def __init__(self, by_model):
        self.by_model, self.calls = by_model, []

    def __call__(self, url, headers, body, timeout):
        b = json.loads(body)
        self.calls.append(b["model"])
        return self.by_model[b["model"]](b)


def run(tmp_path, arms, net, tasks=TASKS):
    sleeps: list[float] = []
    rows = run_pilot(cfg_for(arms, tasks), tmp_path / "out", base_dir=tmp_path, env=ENV, http=net, executor=Executor(require_net_isolation=False),
                     require_net_isolation=False, sleep=sleeps.append, workers=1)
    return rows, sleeps


def refuse_404(b):
    return 404, {}, json.dumps({"error": {"code": 404, "message": "No endpoints found that can handle the requested parameters."}}).encode()


def good(b):
    return ok_reply(b["messages"][-1]["content"])


def test_a_priced_single_arm_never_sleeps_for_a_quota_that_cannot_exist(tmp_path):
    write_regs(tmp_path, l=("openai/gpt-6-luna", "active"))
    rows, sleeps = run(tmp_path, [single("S_luna", "l")], Net({"openai/gpt-6-luna": refuse_404}))
    assert len(rows) == 6 and all(r["state"] == "ERROR" for r in rows)
    assert sleeps == []  # wip11.6 slept 60 s twice per row from the fourth row on (the breaker was open)


def test_an_arm_stops_after_three_errors_in_a_row_and_says_so(tmp_path):
    write_regs(tmp_path, l=("openai/gpt-6-luna", "active"))
    net = Net({"openai/gpt-6-luna": refuse_404})
    rows, _ = run(tmp_path, [single("S_luna", "l")], net)
    assert len(net.calls) == 3  # rows 4-6 never reached the provider
    assert all("arm aborted" in r["error"] and "3 runs in a row" in r["error"] for r in rows[3:])
    assert "404" in rows[0]["error"] and "No endpoints found" in rows[0]["error"]  # the provider's own reason is in the row, not just the status


def test_a_failing_arm_does_not_stop_the_next_arm(tmp_path):
    write_regs(tmp_path, l=("openai/gpt-6-luna", "active"), g=("z-ai/glm-5.3-flash:floor", "active"))
    net = Net({"openai/gpt-6-luna": refuse_404, "z-ai/glm-5.3-flash:floor": good})
    rows, _ = run(tmp_path, [single("S_luna", "l"), single("S_glm", "g")], net)
    assert all(r["state"] != "ERROR" and r["calls"] >= 1 for r in rows if r["arm"] == "S_glm")  # it ran: the fake code is wrong, which is not an ERROR


def test_an_arm_can_have_its_own_spend_cap_so_it_cannot_starve_the_arms_after_it(tmp_path):
    write_regs(tmp_path, d=("deepseek/deepseek-v4.1-flash", "active"), q=("qwen/qwen3.7-flash", "active"))
    net = Net({"deepseek/deepseek-v4.1-flash": lambda b: length_reply(int(b.get("max_tokens") or 4096), 0.01), "qwen/qwen3.7-flash": good})
    rows, _ = run(tmp_path, [single("S_dsv", "d", max_spend_usd=0.015), single("S_qwen", "q")], net)
    dsv = [r for r in rows if r["arm"] == "S_dsv"]
    # CR-051 changed this test: before it, the first row also made the enlarged retry of CR-039 (a second call of 0.01) and spent 0.02 on its own, past the cap of
    # 0.015. Now that retry is refused when its worst case could take the arm past its cap, so each row is ONE call. Ordinary calls are still checked between rows
    # only: the second row started (0.01 < 0.015) and crossed the cap, which is what stops the arm.
    assert [r["state"] for r in dsv[:2]] == ["ERROR", "ERROR"]
    assert all("NOT made" in r["error"] and r["paid_usd"] == pytest.approx(0.01) for r in dsv[:2])
    assert all("arm spend cap" in r["error"] for r in dsv[2:])
    assert net.calls.count("deepseek/deepseek-v4.1-flash") == 2  # one call per row, two rows; nothing after
    assert all(r["state"] != "ERROR" and r["calls"] >= 1 for r in rows if r["arm"] == "S_qwen")


def test_a_paid_arm_on_a_probation_endpoint_stops_the_run_before_anything_is_sent(tmp_path):
    write_regs(tmp_path, l=("openai/gpt-6-luna", "probation"))
    net = Net({"openai/gpt-6-luna": good})
    with pytest.raises(ProviderUnavailable) as e:
        run(tmp_path, [single("S_luna", "l")], net)
    assert "S_luna" in str(e.value) and "not 'active'" in str(e.value) and "nothing was sent" in str(e.value)
    assert net.calls == []


def test_paid_state_problems_names_provider_and_model_state(tmp_path):
    paid_state_problems = importlib.import_module("hvp.pilot").paid_state_problems  # looked up here so that on wip11.6 only this test fails for it
    write_regs(tmp_path, l=("openai/gpt-6-luna", "probation"), g=("z-ai/glm-5.3-flash:floor", "active"))
    probs = paid_state_problems(cfg_for([single("S_luna", "l"), single("S_glm", "g")]), tmp_path)
    assert len(probs) == 1 and probs[0].startswith("arm S_luna") and "'probation'" in probs[0]


def test_the_paid_builder_activates_the_provider_too_when_asked_for_active():
    on = {p["id"]: p for p in built("openai/gpt-6-luna", "active")["providers"]}["openrouter-think"]
    off = {p["id"]: p for p in built("openai/gpt-6-luna", "probation")["providers"]}["openrouter-think"]
    assert (on["state"], on["models"][0]["status"]) == ("active", "active")  # wip11.6: the provider stayed on probation
    assert (off["state"], off["models"][0]["status"]) == ("probation", "probation")


def test_the_call_trail_keeps_the_providers_reason_and_never_a_key():
    reg = paid_reg("openai/gpt-6-luna")

    def http(url, headers, body, timeout):
        msg = "No endpoints found that can handle the requested parameters. key sk-or-v1-abcdef1234567890abcdef was rejected"
        return 404, {}, json.dumps({"error": {"code": 404, "message": msg}}).encode()

    chat = ChatClient(AME(reg, PARAMS["ame"], __import__("time").time), ENV, http, spend=SpendTracker(0.5))
    with pytest.raises(ProviderUnavailable) as e:
        chat.complete("hi", "glm-think", "r1")
    note = chat.calls[-1]
    assert note["outcome"] == "http_404" and "No endpoints found" in note["detail"]
    assert "abcdef1234567890" not in note["detail"] and "abcdef1234567890" not in str(e.value)


def test_paid_check_route_replays_the_registry_route_and_names_the_element_that_breaks_it():
    """A local server refuses (404) every request that carries require_parameters AND temperature, like an endpoint that cannot honour temperature:
    the output must show which variants survive."""
    import subprocess
    import sys
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    seen: list[dict] = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            b = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append(b)
            bad = b.get("provider", {}).get("require_parameters") and "temperature" in b
            code, out = (404, {"error": {"message": "No endpoints found that can handle the requested parameters."}}) if bad else (
                200, {"choices": [{"message": {"content": "x"}}], "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.00001}, "provider": "Test"})
            data = json.dumps(out).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "paid_check.py"), "--route", "--cap", "0.05", "--max-tokens", "50", "--model", "m/x",
                            "--base-url", f"http://127.0.0.1:{srv.server_port}", "--key-env", "TESTKEY"], capture_output=True, text=True,
                           env={"TESTKEY": "k", "PATH": ""}, timeout=60)
    finally:
        srv.shutdown()
    lines = [x for x in r.stdout.splitlines() if x.startswith("- ")]
    assert len(lines) == 6, r.stdout
    assert "HTTP 404" in lines[0] and "No endpoints found" in lines[0]  # the registry route as is
    assert "HTTP 200" in lines[1] and "without require_parameters" in lines[1]  # with this fake rule, either of the two conditions is enough to break it
    assert "HTTP 404" in lines[2] and "HTTP 404" in lines[3]  # leaving out data_collection or max_price does not help
    assert "HTTP 200" in lines[4] and "without temperature" in lines[4]
    assert "HTTP 200" in lines[5]
    first = seen[0]
    assert first["provider"] == {"max_price": {"prompt": 0.15, "completion": 0.6}, "data_collection": "deny", "require_parameters": True}
    assert first["temperature"] == 0.2 and first["usage"] == {"include": True} and first["reasoning"] == {"effort": "high"}
    assert "temperature" not in seen[4]
