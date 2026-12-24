"""Parallel pilot runs and gateway mode: same answers as sequential, per-run cost attribution under concurrency, no keys in the pilot process."""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from test_catalog_probe_pilot import ENV, EX, labs, reg_of  # noqa: F401  (labs is a fixture)
from test_gateway import ADMIN

from hvp.ame.client import ChatClient
from hvp.ame.gateway import Gateway
from hvp.ame.gateway_client import GatewayChat
from hvp.ame.keys import KeyResolver
from hvp.ame.router import AME
from hvp.core.config import load_params
from hvp.pilot import run_pilot
from hvp.sim.build_data import DATA

ROOT = Path(__file__).resolve().parents[1]
PILOT = ROOT / "pilot"
PARAMS = load_params()
pytestmark = pytest.mark.skipif(not (PILOT / "tasks").exists() or not DATA.exists(), reason="pilot pack not built")
KEYED = {"KEY_GOOD": "sk-good-aaaaaaaaaaaaaaaaaaaa", "KEY_BAD": "sk-bad-bbbbbbbbbbbbbbbbbbbbbb"}


def cfg(only=("split_bill", "paginate", "slots_overlap"), repeats=2):
    return {"tasks_dir": str(PILOT / "tasks"), "hidden_dir": str(PILOT / "hidden"), "repeats": repeats, "only_tasks": list(only), "prices": "prices.json",
            "arms": [{"name": "S_good", "mode": "single", "registry": "reg.json", "family": "famA"},
                     {"name": "S_bad", "mode": "single", "registry": "reg.json", "family": "famC"},
                     {"name": "V_vote", "mode": "hvp", "profile": "vote", "registry": "reg.json", "workers": ["famA", "famB", "famC"], "thinker": "famA"}]}


def setup(labs, tmp_path):  # noqa: F811
    ups = [labs("good"), labs("good"), labs("bad")]
    reg = reg_of([("p1", ups[0], "famA", "good-1", "KEY_GOOD"), ("p2", ups[1], "famB", "good-2", "KEY_GOOD"), ("p3", ups[2], "famC", "bad-1", "KEY_BAD")])
    (tmp_path / "reg.json").write_text(json.dumps(reg))
    (tmp_path / "prices.json").write_text(json.dumps({"p1/good-1": {"in": 1.0, "out": 2.0}, "p2/good-2": {"in": 0.5, "out": 0.5}, "p3/bad-1": {"in": 0.1, "out": 0.1}}))
    return ups, reg


def key(r):
    return (r["arm"], r["task"], r["repeat"], r["state"], r["correct"], r["flagged"], r["calls"], r["tokens_in"], r["tokens_out"], round(r["cost_usd"], 9))


def test_parallel_equals_sequential_and_cost_is_attributed_per_run(labs, tmp_path):  # noqa: F811
    setup(labs, tmp_path)
    seq = run_pilot(cfg(), tmp_path / "seq", base_dir=tmp_path, env=KEYED, executor=EX, require_net_isolation=False, sleep=lambda s: None, workers=1)
    par = run_pilot(cfg(), tmp_path / "par", base_dir=tmp_path, env=KEYED, executor=EX, require_net_isolation=False, sleep=lambda s: None, workers=6)
    assert [key(r) for r in seq] == [key(r) for r in par] and len(par) == 3 * 3 * 2
    single = [r for r in par if r["arm"] == "S_good"]
    assert all(r["calls"] == 1 and r["tokens_in"] == 1000 and r["cost_usd"] == pytest.approx((1000 * 1.0 + 500 * 2.0) / 1e6) for r in single)  # no cross-run leakage
    assert all(r["correct"] for r in single) and not any(r["correct"] for r in par if r["arm"] == "S_bad")
    lines = (tmp_path / "par" / "results.jsonl").read_text().splitlines()
    assert len(lines) == 18 and len({(json.loads(x)["arm"], json.loads(x)["task"], json.loads(x)["repeat"]) for x in lines}) == 18


def test_parallel_is_actually_faster_with_slow_providers(labs, tmp_path):  # noqa: F811
    up = labs("good")
    base = up.behaviour

    def slow(path, headers, body):
        time.sleep(0.25)
        return base(path, headers, body)

    up.behaviour = slow
    reg = reg_of([("p1", up, "famA", "good-1", "KEY_GOOD")])
    (tmp_path / "reg.json").write_text(json.dumps(reg))
    c = {"tasks_dir": str(PILOT / "tasks"), "hidden_dir": str(PILOT / "hidden"), "repeats": 4, "only_tasks": ["split_bill", "paginate", "slots_overlap"],
         "arms": [{"name": "S", "mode": "single", "registry": "reg.json", "family": "famA"}]}
    t0 = time.time()
    run_pilot(c, tmp_path / "a", base_dir=tmp_path, env=KEYED, executor=EX, require_net_isolation=False, workers=1)
    seq = time.time() - t0
    t0 = time.time()
    run_pilot(c, tmp_path / "b", base_dir=tmp_path, env=KEYED, executor=EX, require_net_isolation=False, workers=6)
    par = time.time() - t0
    assert par < seq * 0.6, (seq, par)


def test_shared_chat_client_is_thread_safe(labs, tmp_path):  # noqa: F811
    up = labs("good")
    reg = reg_of([("p1", up, "famA", "good-1", "KEY_GOOD")])
    ame = AME(reg, PARAMS["ame"], time.time)
    chat = ChatClient(ame, KEYED)

    def one(i):
        return chat.complete("hello", None, f"run{i}", priority="P0")

    with ThreadPoolExecutor(16) as pool:
        outs = list(pool.map(one, range(60)))
    assert len(outs) == 60 and len(chat.calls) == 60 and {c["run_id"] for c in chat.calls} == {f"run{i}" for i in range(60)}
    st = ame.status()["endpoints"][0]
    assert st["day_count"] == 60 and ame.total_leases == 60 and len(up.requests) == 60


def test_pilot_through_the_gateway_holds_no_keys_and_counts_cost(labs, tmp_path):  # noqa: F811
    ups, reg = setup(labs, tmp_path)
    gw = Gateway(AME(reg, PARAMS["ame"], time.time), KeyResolver(env=KEYED, key_dir=tmp_path / "keys"), ADMIN)
    host, port = gw.start()
    try:
        chat = GatewayChat(f"http://{host}:{port}", ADMIN)
        c = cfg(repeats=1)
        for a in c["arms"]:
            a.pop("registry")  # in gateway mode the gateway's registry decides
        rows = run_pilot(c, tmp_path / "gw_out", base_dir=tmp_path, env={}, executor=EX, require_net_isolation=False, sleep=lambda s: None, gateway=chat, workers=4)
        assert len(rows) == 9 and all(r["state"] != "ERROR" for r in rows)
        assert all(r["correct"] for r in rows if r["arm"] == "S_good") and not any(r["correct"] for r in rows if r["arm"] == "S_bad")
        v = [r for r in rows if r["arm"] == "V_vote"]
        assert all(r["correct"] for r in v) and all(r["cost_usd"] > 0 and r["tokens_in"] > 0 for r in v)  # usage came back through the gateway
        s = [r for r in rows if r["arm"] == "S_good"][0]
        assert s["calls"] == 1 and s["cost_usd"] == pytest.approx((1000 * 1.0 + 500 * 2.0) / 1e6)
        blob = "\n".join(p.read_text(errors="replace") for p in (tmp_path / "gw_out").rglob("*") if p.is_file())
        assert not any(v_ in blob for v_ in KEYED.values())
        assert all(r["auth"] and r["auth"].startswith("Bearer sk-") for u in ups for r in u.requests)  # only the gateway held the keys
        assert threading.active_count() >= 1
    finally:
        gw.stop()
