"""wip11.17 / CR-052. The owner's first real Haiku 5.5 pre-flight answered HTTP 404 ("No endpoints found that can handle the requested parameters") on both units and
spent nothing. The pilot's client always sends `temperature` (0.2) and every paid route pins `require_parameters`, so a model that cannot take a temperature while it
thinks (the Claude family) has no endpoint left; `tools/ask_external.py`, which sends no temperature, reached the same model with the same route. A registry could
override a default field but never remove it. Now an option whose value is JSON `null` REMOVES that field from the request (the registry says `"temperature": null`);
nothing else changes: no default, no protected key and no other option is touched. Everything is a SIMULATION (fake provider, no network, no key)."""
import json
import subprocess
import sys

import pytest
from test_solve_http import GOOD, fence
from test_wip1116_thinking_exhausted import Seq, fine

from hvp.ame.client import PROTECTED_BODY_KEYS


def sent(options):
    """Send one request through a paid route whose request_options get `options` on top of what the paid_trio registry already has; return the body."""
    from test_wip1113_paid_trio import trio

    reg = trio()
    for p in reg["providers"]:
        for m in p["models"]:
            if p["id"].startswith("or-"):  # the paid routes; the free providers carry no request_options
                m["request_options"].update(options)
    import time

    from test_solve_http import P
    from test_wip1113_paid_trio import ENV

    from hvp.ame.client import ChatClient, SpendTracker
    from hvp.ame.router import AME

    net = Seq(fine(fence(GOOD)))
    chat = ChatClient(AME(reg, P["ame"], time.time), ENV, net, spend=SpendTracker(1.0))
    assert chat.complete("write it", "haiku", "rid") == fence(GOOD)
    return net.bodies[0]


def test_by_default_the_temperature_is_still_sent():
    assert sent({})["temperature"] == 0.2


def test_a_null_temperature_in_the_registry_removes_the_field_from_the_request():
    body = sent({"temperature": None})
    assert "temperature" not in body
    assert body["max_tokens"] == 4096 and body["reasoning"] == {"effort": "high"}  # everything else is as before


def test_no_null_is_ever_sent():
    body = sent({"temperature": None, "top_p": None, "seed": 7})
    assert all(v is not None for v in body.values()) and "top_p" not in body and body["seed"] == 7


def test_a_number_still_overrides_the_default():
    assert sent({"temperature": 1})["temperature"] == 1


@pytest.mark.parametrize("key", sorted(PROTECTED_BODY_KEYS))
def test_a_null_for_a_protected_key_changes_nothing(key):
    body = sent({key: None})
    assert body["model"] and body["messages"] and "stream" not in body


def test_the_enlarged_retry_still_works_without_a_temperature():
    import time

    from test_solve_http import P
    from test_wip1113_paid_trio import ENV, trio
    from test_wip1116_thinking_exhausted import cut

    from hvp.ame.client import ChatClient, SpendTracker
    from hvp.ame.router import AME

    reg = trio()
    for p in reg["providers"]:
        for m in p["models"]:
            if p["id"].startswith("or-"):
                m["request_options"]["temperature"] = None
    net = Seq(cut(cost=0.003), fine(fence(GOOD)))
    chat = ChatClient(AME(reg, P["ame"], time.time), ENV, net, spend=SpendTracker(1.0))
    chat.arm_cap_usd = 1.0
    assert chat.complete("write it", "haiku", "rid") == fence(GOOD)
    assert [b["max_tokens"] for b in net.bodies] == [4096, 8192] and all("temperature" not in b for b in net.bodies)


def test_the_registry_builder_keeps_a_null_think_option(tmp_path):
    out = tmp_path / "r.json"
    cmd = [sys.executable, "-m", "hvp.ame.paid", "--registry", "docs/registry.lite.example.json", "--out", str(out), "--model", "anthropic/claude-haiku-5.5",
           "--think-options", '{"reasoning": {"effort": "high"}, "temperature": null}', "--price-in", "0.10", "--price-out", "0.50", "--status", "active"]
    r = subprocess.run(cmd, capture_output=True, text=True, env={"PYTHONPATH": "src", "PATH": "/usr/bin:/bin:/usr/local/bin"}, timeout=60)
    assert r.returncode == 0, r.stderr
    reg = json.loads(out.read_text())
    opts = [m["request_options"] for p in reg["providers"] for m in p["models"] if m["id"] == "anthropic/claude-haiku-5.5"][0]
    assert "temperature" in opts and opts["temperature"] is None
