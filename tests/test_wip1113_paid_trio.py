"""wip11.13 / CR-048. The paid trio: several PRICED models of distinct families in ONE registry and ONE arm.
Until now `hvp.ame.paid` built a single model per registry (family `glm-think`, provider `openrouter-think`), so a pyramid arm could not spread its
candidates over Haiku / Luna / Ember (the generation side of the pyramid's idea: different families make different mistakes). The solve path
already accepted several `paid_workers`, but nothing built such a registry or such an arm, and nothing had run it.
Everything here is a SIMULATION (fake HTTP, no network, no key): it shows the wiring and the fail-closed ceilings, not what a real provider does.
No verification or decision rule changes."""
import json
import math
import subprocess
import sys
import time
from pathlib import Path

import pytest
from test_solve_http import EX, GOOD, TASK, Fake, P, default_behaviour, registry, truth

from hvp.ame import paid as paid_mod
from hvp.ame.client import ChatClient, ProviderUnavailable, SpendCapReached, SpendTracker
from hvp.ame.router import AME
from hvp.pilot import run_pilot
from hvp.solve import solve

ROOT = Path(__file__).resolve().parents[1]
KEY_ENV = "OPENROUTER_PAID_KEY"
ENV = {KEY_ENV: "sk-or-v1-test-key-aaaaaaaaaaaaaaaaaaaa"}
FAMS = ("haiku", "luna", "ember")
# model id, USD per million input, USD per million output: test values, NOT real prices
MODELS = {"haiku": ("anthropic/claude-haiku-5.5", 0.10, 0.50), "luna": ("openai/gpt-6-luna", 0.12, 0.55), "ember": ("meta/muse-ember", 0.15, 0.60)}
ALT = GOOD.replace("    base, rem", "    if n > 8:\n        return [total // n] * n\n    base, rem")  # passes every golden example, differs on [999, 10]
assert ALT != GOOD


def add(reg, fam, **kw):
    model, pin, pout = MODELS[fam]
    args = dict(family=fam, provider_id=f"or-{fam}", model=model, think_options={"reasoning": {"effort": "high"}}, price_in=pin, price_out=pout,
                key_env=KEY_ENV, status="active")
    args.update(kw)
    return paid_mod.add_paid_model(reg, **args)


def trio(base=None, **kw):
    reg = base if base is not None else registry(1)  # three FREE providers p1..p3
    for fam in FAMS:
        reg = add(reg, fam, **kw)
    return reg


# ---- the builder ---------------------------------------------------------------------------------------------------------------------------
def test_three_paid_models_of_distinct_families_share_one_registry():
    base = registry(1)
    reg = trio(base)
    assert len(base["providers"]) == 3 and [p["id"] for p in reg["providers"]][:3] == ["p1", "p2", "p3"]  # the input is not modified, free providers stay first
    paid = {p["id"]: p for p in reg["providers"] if p["id"].startswith("or-")}
    assert set(paid) == {f"or-{f}" for f in FAMS}
    for fam in FAMS:
        p = paid[f"or-{fam}"]
        m = p["models"][0]
        model, pin, pout = MODELS[fam]
        assert m["family"] == fam and m["id"] == model and m["price"] == {"in_per_mtok": pin, "out_per_mtok": pout}
        assert p["state"] == "active" and m["status"] == "active" and p["key_ref"] == f"env:{KEY_ENV}"
        pr = m["request_options"]["provider"]  # every model pins ITS OWN price, never another model's
        assert pr["max_price"] == {"prompt": pin, "completion": pout} and pr["data_collection"] == "deny" and pr["require_parameters"] is True
        assert m["request_options"]["reasoning"] == {"effort": "high"} and m["request_options"]["usage"] == {"include": True}
    assert reg["providers"][:3] == base["providers"]


def test_the_same_model_may_appear_twice_under_different_families_and_options():
    reg = trio()
    reg = add(reg, "haiku", family="haiku-medium", provider_id="or-haiku-medium", think_options={"reasoning": {"effort": "medium"}})
    fams = {m["family"] for p in reg["providers"] for m in p["models"]}
    assert {"haiku", "haiku-medium"} <= fams
    eff = {p["id"]: p["models"][0]["request_options"]["reasoning"]["effort"] for p in reg["providers"] if p["id"].startswith("or-haiku")}
    assert eff == {"or-haiku": "high", "or-haiku-medium": "medium"}


@pytest.mark.parametrize("bad", [None, 0, 0.0, -0.1, math.nan, math.inf, True, "0.1"])
@pytest.mark.parametrize("which", ["price_in", "price_out"])
def test_a_paid_model_without_a_usable_price_is_refused(which, bad):
    base = registry(1)
    with pytest.raises(ValueError, match="price"):
        add(base, "haiku", **{which: bad})
    assert [p["id"] for p in base["providers"]] == ["p1", "p2", "p3"]


@pytest.mark.parametrize("kw, what", [
    ({"family": "famA"}, "family"),            # a FREE family of the registry
    ({"provider_id": "p1"}, "provider"),       # a free provider id
    ({"family": "haiku"}, "family"),           # the family just added
    ({"provider_id": "or-haiku"}, "provider"),  # the provider id just added
])
def test_family_and_provider_conflicts_are_refused(kw, what):
    reg = add(registry(1), "haiku")
    other = {"family": "luna", "provider_id": "or-luna", **kw}
    with pytest.raises(ValueError, match=f"{what}.*already|already.*{what}"):
        add(reg, "luna", **other)
    assert [p["id"] for p in reg["providers"]] == ["p1", "p2", "p3", "or-haiku"]


@pytest.mark.parametrize("kw", [{"family": ""}, {"family": "a,b"}, {"family": "a b"}, {"family": "x/y"}, {"family": "arbiter"}, {"family": "é"},
                                {"provider_id": ""}, {"provider_id": "a/b"}, {"provider_id": "a,b"}, {"provider_id": "-x"}])
def test_names_that_would_break_arm_lists_or_endpoint_keys_are_refused(kw):
    with pytest.raises(ValueError, match="name"):
        add(registry(1), "haiku", **kw)


def test_the_paid_key_is_never_shared_with_a_free_endpoint_but_priced_ones_may_share_it():
    reg = registry(1)
    reg["providers"][0]["key_ref"] = f"env:{KEY_ENV}"  # a FREE provider on the paid key
    with pytest.raises(ValueError, match="DEDICATED"):
        add(reg, "haiku")
    ok = trio()  # three priced providers on one key is the point of the trio
    assert {p["key_ref"] for p in ok["providers"] if p["id"].startswith("or-")} == {f"env:{KEY_ENV}"}


def test_the_single_model_builder_still_replaces_its_own_providers_and_now_tolerates_other_paid_ones():
    reg = trio()
    out = paid_mod.add_paid_glm(reg, think_options={"reasoning": {"effort": "high"}}, key_env=KEY_ENV)
    ids = [p["id"] for p in out["providers"]]
    assert "openrouter-think" in ids and {f"or-{f}" for f in FAMS} <= set(ids)
    again = paid_mod.add_paid_glm(out, think_options={}, key_env=KEY_ENV)
    assert [p["id"] for p in again["providers"]].count("openrouter-think") == 1


# ---- the command line ----------------------------------------------------------------------------------------------------------------------
def cli(tmp_path, *extra, registry_in=None):
    src = tmp_path / "in.json"
    src.write_text(json.dumps(registry_in if registry_in is not None else registry(1)))
    out = tmp_path / "out.json"
    argv = ["--registry", str(src), "--out", str(out), *extra]
    return paid_mod.main(argv), out


def test_cli_adds_a_second_and_a_third_model_and_prints_the_price_file_lines(tmp_path, capsys):
    common = ["--family", "haiku", "--provider-id", "or-haiku", "--model", MODELS["haiku"][0], "--think-options", '{"reasoning": {"effort": "high"}}',
              "--price-in", "0.10", "--price-out", "0.50", "--status", "active", "--key-env", KEY_ENV]
    rc, out = cli(tmp_path, *common)
    assert rc == 0
    said = capsys.readouterr().out
    assert f'"or-haiku/{MODELS["haiku"][0]}"' in said and '"in": 0.1' in said and '"out": 0.5' in said  # the line for the pilot prices file
    second = ["--family", "luna", "--provider-id", "or-luna", "--model", MODELS["luna"][0], "--think-options", "{}", "--price-in", "0.12", "--price-out", "0.55",
              "--status", "active", "--key-env", KEY_ENV]
    rc2, out2 = cli(tmp_path, *second, registry_in=json.loads(out.read_text()))
    assert rc2 == 0
    reg = json.loads(out2.read_text())
    assert {m["family"] for p in reg["providers"] for m in p["models"] if m.get("price")} == {"haiku", "luna"}


@pytest.mark.parametrize("drop", ["--price-in", "--price-out", "--model", "--provider-id"])
def test_cli_additive_mode_needs_everything_explicit_and_writes_nothing_otherwise(tmp_path, capsys, drop):
    args = {"--family": "haiku", "--provider-id": "or-haiku", "--model": MODELS["haiku"][0], "--think-options": "{}", "--price-in": "0.10", "--price-out": "0.50"}
    argv = [x for k, v in args.items() if k != drop for x in (k, v)]
    rc, out = cli(tmp_path, *argv)
    assert rc == 2 and not out.exists()
    assert drop in capsys.readouterr().err  # the message names the missing option


def test_cli_additive_mode_refuses_a_conflict_and_a_fast_endpoint(tmp_path, capsys):
    reg = add(registry(1), "haiku")
    args = ["--family", "haiku", "--provider-id", "or-other", "--model", "x/y", "--think-options", "{}", "--price-in", "0.1", "--price-out", "0.5", "--key-env", KEY_ENV]
    rc, out = cli(tmp_path, *args, registry_in=reg)
    assert rc == 2 and not out.exists() and "already" in capsys.readouterr().err
    rc, out = cli(tmp_path, *args, "--fast-options", "{}", registry_in=registry(1))
    assert rc == 2 and not out.exists()


def test_cli_without_family_is_the_old_behaviour_with_its_old_defaults(tmp_path):
    rc, out = cli(tmp_path, "--think-options", "{}")
    assert rc == 0
    m = next(p for p in json.loads(out.read_text())["providers"] if p["id"] == "openrouter-think")["models"][0]
    assert m["family"] == "glm-think" and m["price"] == {"in_per_mtok": 0.15, "out_per_mtok": 0.6}


# ---- which families may be paid workers ------------------------------------------------------------------------------------------------------
def test_paid_workers_must_exist_be_priced_and_listed_once():
    reg = trio()
    assert paid_mod.paid_workers_unusable(reg, list(FAMS)) == []
    probs = paid_mod.paid_workers_unusable(reg, ["haiku", "famA", "nope", "haiku"])
    text = " | ".join(probs)
    assert "famA" in text and "not a priced family" in text
    assert "nope" in text and "unknown" in text
    assert "haiku" in text and "twice" in text
    mixed = trio()
    mixed["providers"][0]["models"][0]["family"] = "haiku"  # a FREE endpoint of the same family name: a free model could answer for it
    assert any("unpriced endpoint" in p for p in paid_mod.paid_workers_unusable(mixed, ["haiku"]))


def tasks_dir(tmp_path, n=3):
    (tmp_path / "tasks").mkdir(exist_ok=True)
    (tmp_path / "hidden").mkdir(exist_ok=True)
    ins = [[100, 3], [10, 4], [0, 2], [5, 0], [999, 10], [7, 7], [1, 3]]
    for i in range(1, n + 1):
        (tmp_path / "tasks" / f"t{i}.task.json").write_text(json.dumps(TASK))
        (tmp_path / "hidden" / f"t{i}.hidden.json").write_text(json.dumps(
            {"id": f"t{i}", "function": "split_bill", "lang": "python", "inputs": [{"args": a} for a in ins], "expected": [truth(a) for a in ins]}))


def arm(**kw):
    return {"name": "A5_paid_workers", "mode": "hvp", "profile": "vote", "registry": "reg.json", "workers": list(FAMS), "thinker": "haiku",
            "paid_workers": list(FAMS), **kw}


class Net:
    """Fake OpenRouter for the trio: answers by role through the same fake fleet as the solve tests; every reply reports its own cost."""

    def __init__(self, cost=0.0004, alt=()):
        self.fake, self.cost, self.calls = Fake(), cost, []
        for fam in alt:  # these models write the subtly wrong version when asked for code
            self.fake.behaviours[MODELS[fam][0]] = default_behaviour(ALT)

    def __call__(self, url, headers, body, timeout):
        b = json.loads(body)
        prompt = b["messages"][0]["content"]
        self.calls.append((b["model"], self.fake.role(prompt)))
        status, hdrs, text = self.fake.reply(b["model"], prompt)
        obj = {"choices": [{"message": {"content": text}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 100, "completion_tokens": 50, "cost": self.cost}}
        return status, hdrs, json.dumps(obj).encode()

    def models(self, role):
        return [m for m, r in self.calls if r == role]


def test_the_pilot_refuses_an_arm_whose_paid_worker_is_not_a_priced_family_before_anything_is_sent(tmp_path):
    tasks_dir(tmp_path)
    (tmp_path / "reg.json").write_text(json.dumps(trio()))
    net = Net()
    cfg = {"tasks_dir": "tasks", "hidden_dir": "hidden", "repeats": 1, "arms": [arm(paid_workers=["haiku", "famA"], workers=["haiku", "famA"])]}
    with pytest.raises(ProviderUnavailable) as e:
        run_pilot(cfg, tmp_path / "out", base_dir=tmp_path, env=ENV, http=net, executor=EX, require_net_isolation=False, sleep=lambda s: None)
    assert "A5_paid_workers" in str(e.value) and "famA" in str(e.value) and "not a priced family" in str(e.value) and "nothing was sent" in str(e.value)
    assert net.calls == []


# ---- simulation: the whole pyramid over three paid families --------------------------------------------------------------------------------
def run_solve(tmp_path, net, spend, reg=None, **kw):
    chat = ChatClient(AME(reg or trio(), P["ame"], time.time), ENV, net, spend=spend)
    return solve(TASK, None, P, tmp_path, chat_client=chat, executor=EX, require_net_isolation=False, tiers={"workers": list(FAMS), "thinker": "haiku"},
                 profile="full", paid_workers=FAMS, writers_min_difficulty=0.0, **kw)


def test_full_profile_spreads_the_candidates_over_the_paid_families_and_two_of_three_decide(tmp_path):
    net = Net(alt=("ember",))  # haiku and luna write the right code, ember a version that differs only on large groups
    tracker = SpendTracker(0.5)
    code, rep = run_solve(tmp_path, net, tracker)
    assert rep["state"] == "VERIFIED", rep.get("error")
    assert net.models("gen") == [MODELS[f][0] for f in FAMS]  # one candidate per family, in order: round robin
    assert rep["selection"] == "majority" and rep["n_pass"] == 3  # the three agree on every golden example and split 2-1 on [999, 10]
    assert "LLM-written tests:" in " ".join(rep["notes"])  # the writers are the paid workers too (the last three)
    writers = {m for m, r in net.calls if r in ("inputs", "answers")}
    assert writers <= {MODELS[f][0] for f in FAMS} and len(writers) >= 2
    assert (tmp_path / "candidate.py").read_text() != "" and "n > 8" not in (tmp_path / "candidate.py").read_text()  # the majority's code, not the odd one out
    assert rep["paid_delivered"] is True and tracker.spent_usd == pytest.approx(0.0004 * len(net.calls))
    assert all(m in {MODELS[f][0] for f in FAMS} for m, _ in net.calls)  # no free endpoint was ever asked


def test_no_paid_call_is_sent_without_a_ceiling_and_a_zero_ceiling_forbids_every_call(tmp_path):
    net = Net()
    code, rep = run_solve(tmp_path / "a", net, SpendTracker(None))
    assert code == 40 and "spend ceiling" in rep["error"] and net.calls == []
    with pytest.raises(SpendCapReached):
        run_solve(tmp_path / "b", net, SpendTracker(0.0))
    assert net.calls == []


def test_the_all_runs_ceiling_and_its_ledger_stop_the_trio_and_the_ledger_counts_every_paid_call(tmp_path):
    net = Net(cost=0.0004)
    ledger = tmp_path / "paid_spend.json"
    tracker = SpendTracker(None, total_cap_usd=0.004, ledger_path=ledger)  # a call reserves its WORST case (about 0.002 here), so the stop comes early
    with pytest.raises(SpendCapReached) as e:
        run_solve(tmp_path / "run", net, tracker)
    assert "TOTAL spend ceiling" in str(e.value)
    sent = len(net.calls)
    assert 0 < sent < 8 and json.loads(ledger.read_text())["total_usd"] == pytest.approx(0.0004 * sent)  # the full pyramid needs 8+ calls: it was stopped
    assert 0.0004 * sent <= 0.004  # never past the ceiling
    # a second process with the same ledger sees what the first one spent
    again = SpendTracker(None, total_cap_usd=0.004, ledger_path=ledger)
    assert again.total_usd() == pytest.approx(0.0004 * sent)


def test_an_arm_cap_stops_the_paid_workers_arm_between_rows_and_the_rest_is_never_sent(tmp_path):
    tasks_dir(tmp_path, 3)
    (tmp_path / "reg.json").write_text(json.dumps(trio()))
    net = Net(cost=0.002)  # three candidates per row = 0.006 per row
    cfg = {"tasks_dir": "tasks", "hidden_dir": "hidden", "repeats": 1, "arms": [arm(max_spend_usd=0.008)]}
    rows = run_pilot(cfg, tmp_path / "out", base_dir=tmp_path, env={**ENV, "HVP_MAX_SPEND_USD": "0.5"}, http=net, executor=EX, require_net_isolation=False,
                     sleep=lambda s: None)
    assert all(r["state"] == "VERIFIED" for r in rows[:2]) and rows[2]["state"] == "ERROR" and "arm spend cap" in rows[2]["error"]
    assert len(net.calls) == 6  # rows 1 and 2 only: three candidates each
    assert sum(r["paid_usd"] for r in rows[:2]) == pytest.approx(0.012) and rows[2]["paid_usd"] == 0
    assert set(net.models("gen")) == {MODELS[f][0] for f in FAMS}


# ---- arm builders --------------------------------------------------------------------------------------------------------------------------
def build_arms(script, tmp_path, *extra):
    cfg = {"tasks_dir": "x", "hidden_dir": "y", "repeats": 1, "arms": [{"name": "A3_free_full", "mode": "hvp", "profile": "full", "registry": "r.json"}]}
    p = tmp_path / "arms.json"
    p.write_text(json.dumps(cfg))
    r = subprocess.run([sys.executable, str(script), str(p), *extra], capture_output=True, text=True)
    return r, p


@pytest.mark.parametrize("pack", ["boltane_orders", "boltane_hard", "boltane_hard2"])
def test_make_arms_builds_one_arm_with_several_paid_workers(tmp_path, pack):
    reg = tmp_path / "reg.json"
    reg.write_text(json.dumps(trio()))
    r, p = build_arms(ROOT / "bench" / pack / "make_arms.py", tmp_path, "--paid-workers", "haiku,luna,ember", "--paid-workers-registry", str(reg),
                      "--paid-workers-cap", "0.12")
    assert r.returncode == 0, r.stderr
    arms = {a["name"]: a for a in json.loads(p.read_text())["arms"]}
    a = arms["A5_paid_workers"]
    assert a["mode"] == "hvp" and a["profile"] == "full" and a["workers"] == ["haiku", "luna", "ember"] == a["paid_workers"] and a["thinker"] == "haiku"
    assert a["registry"] == str(reg) and a["max_spend_usd"] == 0.12 and "paid" not in a
    assert set(arms) == {"A3_free_full", "A5_paid_workers"}  # no A1p / A3p / S_paid_single: those need `--paid-registry` and the `glm-think` family


@pytest.mark.parametrize("extra", [
    ["--paid-workers", "haiku,luna", "--paid-workers-registry", "REG"],                                           # no cap
    ["--paid-workers", "haiku,luna", "--paid-workers-registry", "REG", "--paid-workers-cap", "0"],                # cap that forbids everything
    ["--paid-workers", "haiku,famA", "--paid-workers-registry", "REG", "--paid-workers-cap", "0.1"],              # a free family
    ["--paid-workers", "haiku,haiku", "--paid-workers-registry", "REG", "--paid-workers-cap", "0.1"],             # twice
    ["--paid-workers", "haiku,luna", "--paid-workers-cap", "0.1"],                                                # no registry at all
    ["--paid-workers", "haiku,luna", "--paid-workers-registry", "NOFILE", "--paid-workers-cap", "0.1"],           # registry missing
    ["--paid-workers", "haiku,luna", "--paid-workers-registry", "REG", "--paid-workers-cap", "0.1", "--paid-workers-thinker", "ember"],  # thinker not a worker
])
def test_make_arms_refuses_a_paid_workers_arm_that_is_not_safe_and_leaves_the_config_untouched(tmp_path, extra):
    reg = tmp_path / "reg.json"
    reg.write_text(json.dumps(trio()))
    extra = [str(reg) if x == "REG" else str(tmp_path / "missing.json") if x == "NOFILE" else x for x in extra]
    script = ROOT / "bench" / "boltane_hard2" / "make_arms.py"
    r, p = build_arms(script, tmp_path, *extra)
    assert r.returncode != 0
    assert [a["name"] for a in json.loads(p.read_text())["arms"]] == ["A3_free_full"]


def test_prepare_run_names_the_family_of_a_single_arm_and_adds_the_paid_workers_arm(tmp_path):
    reg = tmp_path / "reg.json"
    reg.write_text(json.dumps(trio()))
    base = tmp_path / "base.json"
    base.write_text(json.dumps({"prices": "prices.json", "tasks_dir": "x", "hidden_dir": "y", "repeats": 9, "only_tasks": ["a"]}))
    script = ROOT / "bench" / "boltane_long" / "prepare_run.py"
    r = subprocess.run([sys.executable, str(script), "--work", str(tmp_path / "work"), "--base", str(base), "--out", str(tmp_path / "arms.json"),
                        "--arm", f"S_haiku={reg}:0.05:haiku", "--arm", f"S_old={reg}:0.04", "--hvp-arm", f"A5={reg}:0.2:haiku,luna,ember:vote"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    cfg = json.loads((tmp_path / "arms.json").read_text())
    arms = {a["name"]: a for a in cfg["arms"]}
    assert arms["S_haiku"]["family"] == "haiku" and arms["S_haiku"]["max_spend_usd"] == 0.05 and arms["S_haiku"]["mode"] == "single"
    assert arms["S_old"]["family"] == "glm-think"  # the old form keeps its old meaning
    a5 = arms["A5"]
    assert a5["mode"] == "hvp" and a5["profile"] == "vote" and a5["workers"] == ["haiku", "luna", "ember"] == a5["paid_workers"] and a5["max_spend_usd"] == 0.2
    assert cfg["repeats"] == 1 and "only_tasks" not in cfg


@pytest.mark.parametrize("bad", ["A5=REG:0.2:haiku,famA", "A5=REG::haiku,luna", "A5=REG:0.2:", "A5=REG:0.2:haiku,luna:loop", "A5=REG:-1:haiku,luna", "A5=REG:0.2:haiku,haiku"])
def test_prepare_run_refuses_an_unsafe_paid_workers_arm(tmp_path, bad):
    reg = tmp_path / "reg.json"
    reg.write_text(json.dumps(trio()))
    base = tmp_path / "base.json"
    base.write_text(json.dumps({"prices": "prices.json"}))
    script = ROOT / "bench" / "boltane_long" / "prepare_run.py"
    r = subprocess.run([sys.executable, str(script), "--work", str(tmp_path / "work"), "--base", str(base), "--out", str(tmp_path / "arms.json"),
                        "--hvp-arm", bad.replace("REG", str(reg))], capture_output=True, text=True)
    assert r.returncode != 0 and not (tmp_path / "arms.json").exists()


def test_a_second_paid_workers_arm_with_the_same_name_is_refused_and_the_first_is_kept(tmp_path):
    reg = tmp_path / "reg.json"
    reg.write_text(json.dumps(trio()))
    script = ROOT / "bench" / "boltane_hard" / "make_arms.py"
    extra = ["--paid-workers", "haiku,luna", "--paid-workers-registry", str(reg), "--paid-workers-cap", "0.1", "--paid-workers-profile", "vote"]
    r, p = build_arms(script, tmp_path, *extra)
    assert r.returncode == 0, r.stderr
    again = subprocess.run([sys.executable, str(script), str(p), *extra], capture_output=True, text=True)
    assert again.returncode != 0 and "already" in again.stderr
    arms = json.loads(p.read_text())["arms"]
    assert [a["name"] for a in arms].count("A5_paid_workers") == 1 and arms[-1]["profile"] == "vote"


def test_prepare_run_refuses_duplicate_arm_names_and_a_named_family_that_is_not_priced(tmp_path):
    reg = tmp_path / "reg.json"
    reg.write_text(json.dumps(trio()))
    base = tmp_path / "base.json"
    base.write_text(json.dumps({"prices": "prices.json"}))
    script = ROOT / "bench" / "boltane_long" / "prepare_run.py"

    def run(*args):
        return subprocess.run([sys.executable, str(script), "--work", str(tmp_path / "work"), "--base", str(base), "--out", str(tmp_path / "arms.json"), *args],
                              capture_output=True, text=True)
    dup = run("--arm", f"A5={reg}:0.05:haiku", "--hvp-arm", f"A5={reg}:0.2:haiku,luna")
    assert dup.returncode != 0 and "unique" in dup.stderr
    free = run("--arm", f"S_x={reg}:0.05:famA")
    assert free.returncode != 0 and "famA" in free.stderr and "not a priced family" in free.stderr
    assert not (tmp_path / "arms.json").exists()


def test_the_calls_per_unit_of_the_two_paid_profiles_in_simulation(tmp_path):
    """Not a price: a COUNT of paid calls on a fake provider, to show what `full` (paid test writers) adds over `vote` for one unit."""
    full_net, vote_net = Net(), Net()
    code, rep = run_solve(tmp_path / "full", full_net, SpendTracker(0.5))
    assert rep["state"] == "VERIFIED"
    chat = ChatClient(AME(trio(), P["ame"], time.time), ENV, vote_net, spend=SpendTracker(0.5))
    code2, rep2 = solve(TASK, None, P, tmp_path / "vote", chat_client=chat, executor=EX, require_net_isolation=False, tiers={"workers": list(FAMS), "thinker": "haiku"},
                        profile="vote", paid_workers=FAMS)
    assert rep2["state"] == "VERIFIED"
    assert len(vote_net.calls) == 3 and len(full_net.calls) > len(vote_net.calls)
    assert {r for _, r in vote_net.calls} == {"gen"} and {"inputs", "answers"} <= {r for _, r in full_net.calls}
