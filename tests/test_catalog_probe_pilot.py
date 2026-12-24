"""Catalog -> registry, live probe, and the multi-arm pilot, against fake providers over real HTTP."""
import json
import re
import time
from pathlib import Path

import jsonschema
import pytest
from referencing import Registry, Resource
from test_gateway import Upstream

from hvp.ame.catalog import build_registry, family_of, parse_limits
from hvp.ame.probe import MINI, probe_registry, render_rows
from hvp.cli import main as cli_main
from hvp.pilot import paired, prices_template, run_pilot, summarize_arm
from hvp.runner.executor import Executor
from hvp.sim.build_data import DATA
from hvp.sim.faultinject import ref_code
from hvp.sim.tasks import BY_ID

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "spec"
PILOT = ROOT / "pilot"
ENV = {"KEY_GOOD": "sk-good-aaaaaaaaaaaaaaaaaaaa", "KEY_BAD": "sk-bad-bbbbbbbbbbbbbbbbbbbbbb", "KEY_TOP": "sk-top-cccccccccccccccccccc"}


def _schema_validate(reg):
    store = Registry()
    for f in (SPEC / "schemas").glob("*.json"):
        store = store.with_resource(f.name, Resource.from_contents(json.loads(f.read_text())))
    schema = json.loads((SPEC / "schemas" / "provider_registry.schema.json").read_text())
    jsonschema.Draft202012Validator(schema, registry=store).validate(reg)


# ---- catalog ------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,expect", [
    ("15 RPM, 1,500 RPD", {"rpm": 15, "rpd": 1500}), ("~1 RPS, 500K TPM", {"rpm": 60, "tpm": 500000}), ("200 req/hr", {"rpm": 3.33, "rpd": 4800}),
    ("2 RPM", {"rpm": 2}), ("1 concurrent request", {"rpm": 10}), ("—", {}), ("unpublished", {}), ("40 RPM, 10,000 RPD", {"rpm": 40, "rpd": 10000})])
def test_parse_limits(text, expect):
    got = parse_limits(text)
    for k, v in expect.items():
        assert got[k] == pytest.approx(v)
    assert all(got[k] is None for k in ("rpm", "rpd", "tpm", "tpd") if k not in expect)


@pytest.mark.parametrize("mid,fam", [("openai/gpt-oss-120b", "gptoss"), ("gpt-oss:20b", "gptoss"), ("nvidia/nemotron-3-super-120b-a12b", "nemotron"),
                                     ("Meta-Llama-3_3-70B-Instruct", "llama"), ("qwen/qwen3.8-27b:free", "qwen"), ("gemini-2.5-flash", "gemini"),
                                     ("codestral-2508", "mistral"), ("poolside/laguna-s-2.1:free", "poolside"), ("@cf/zai-org/glm-4.7-flash", "glm"), ("acme/foo-1", "acme")])
def test_family_mapping_groups_the_same_model_family_across_providers(mid, fam):
    assert family_of(mid) == fam


def test_registry_build_is_schema_valid_with_honest_defaults():
    reg, notes = build_registry()
    _schema_validate(reg)
    ids = {p["id"] for p in reg["providers"]}
    assert "cloudflare" not in ids and any("needs --cloudflare-account" in n["note"] for n in notes)  # cannot work without an account id
    assert all(p["state"] == "probation" and all(m["status"] == "probation" and m["canary"]["pass_rate"] is None for m in p["models"]) for p in reg["providers"])
    by = {p["id"]: p for p in reg["providers"]}
    assert by["kilo"]["key_ref"] == "none:" and by["ovh"]["key_ref"] == "none:" and by["groq"]["key_ref"] == "env:GROQ_API_KEY"
    assert by["gemini"]["data_policy"]["trains_on_data"] == "yes" and by["gemini"]["base_url"].endswith("/v1beta/openai")  # adjusted base, flagged below
    assert any("ADJUSTED" in n["note"] for n in notes if n["provider"] == "gemini")
    excluded = [n for n in notes if n["note"].startswith("EXCLUDED")]
    assert {"cohere", "modelscope", "siliconflow"} <= {n["provider"] for n in excluded}
    assert len({m["family"] for p in reg["providers"] for m in p["models"]}) >= 8  # diversity for the vote
    reg2, _ = build_registry(only=["groq", "nvidia"], assume_active=True, cloudflare_account_id="abc")
    assert {p["id"] for p in reg2["providers"]} == {"groq", "nvidia"} and all(m["status"] == "active" for p in reg2["providers"] for m in p["models"])
    reg3, _ = build_registry(only=["cloudflare"], cloudflare_account_id="acct123")
    assert "acct123" in reg3["providers"][0]["base_url"] and "{account_id}" not in reg3["providers"][0]["base_url"]


def test_restricted_data_finds_no_free_provider_unless_one_declares_no_training():
    from hvp.ame.router import NoQualifyingProvider
    reg, _ = build_registry(assume_active=True)
    from hvp.ame.router import AME
    from hvp.core.config import load_params
    ame = AME(reg, load_params()["ame"], time.time)
    with pytest.raises(NoQualifyingProvider):  # the catalog never claims "trains_on_data: no": client data must not go to free tiers
        ame.request("r", "codegen_api", sensitivity="restricted")
    assert ame.request("r", "codegen_api", sensitivity="public", count=3, require_distinct_families=True).leases


def test_cli_registry_build(tmp_path, capsys):
    out = tmp_path / "r.json"
    assert cli_main(["registry", "build", "--out", str(out), "--only", "groq,kilo"]) == 0
    reg = json.loads(out.read_text())
    _schema_validate(reg)
    assert {p["id"] for p in reg["providers"]} == {"groq", "kilo"} and "wrote" in capsys.readouterr().out


# ---- fake labs ---------------------------------------------------------------------------------------------------------------------------------
PROBE_OK = {"add": "def add(a, b):\n    return a + b\n", "clamp": "def clamp(x, lo, hi):\n    return max(lo, min(x, hi))\n",
            "count_vowels": "def count_vowels(s):\n    return sum(1 for c in s.lower() if c in 'aeiou')\n"}
PROBE_BAD = {"add": "def add(a, b):\n    return a - b\n", "clamp": "def clamp(x, lo, hi):\n    return x\n", "count_vowels": "def count_vowels(s):\n    return len(s)\n"}


def fence(code, sentinel=True):
    return f"```python\n{code}{'# HVP:END' if sentinel else ''}\n```"


def first_wrong_mutant(fn):
    raw = json.loads(DATA.read_text())["tasks"][fn]
    return next(m["code"] for m in raw["mutants"] if m["killed_hidden"])


def lab(model_kind, tokens=(1000, 500), seen=None):
    """model_kind: good | bad | broken (no sentinel) | down (404)."""
    def behave(path, headers, body):
        prompt = body["messages"][0]["content"]
        if seen is not None:
            seen.append({"auth": headers.get("Authorization"), "prompt": prompt, "model": body["model"]})
        if model_kind == "down":
            return 404, {}, b"{}"
        m = re.search(r"Implement exactly `(\w+)\(", prompt)
        fn = m.group(1) if m else None
        if "you write one" in prompt or "you repair" in prompt:
            if model_kind == "broken":
                text = fence(PROBE_OK.get(fn) or ref_code(BY_ID[fn]), sentinel=False)
            elif fn in PROBE_OK:
                text = fence((PROBE_OK if model_kind == "good" else PROBE_BAD)[fn])
            else:
                text = fence(ref_code(BY_ID[fn]) if model_kind == "good" else first_wrong_mutant(fn))
        elif "test INPUTS" in prompt:
            td = BY_ID[re.search(r"for `(\w+)\(", prompt).group(1)]
            text = "\n".join(json.dumps({"args": a}) for a in (td.typical[3:6] + td.edge[:4])) + "\nHVP:END"
        elif "test oracle" in prompt:
            fn = re.search(r"for `?(\w+)\(", prompt)
            lines = []
            ns: dict = {}
            td = next((t for t in BY_ID.values() if t.fn in prompt), None)
            exec(compile(td.ref, "r", "exec"), ns)
            for i, x in re.findall(r"^(\d+): (\{.*\})$", prompt, re.M):
                try:
                    out = {"ok": json.loads(json.dumps(ns[td.fn](*json.loads(x)["args"])))}
                except ValueError:
                    out = {"exc": "ValueError"}
                lines.append(f"{i}: {json.dumps(out)}")
            text = "\n".join(lines) + "\nHVP:END"
        else:
            text = "VERDICT: KEEP\nHVP:END"
        payload = json.dumps({"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": tokens[0], "completion_tokens": tokens[1]}}).encode()
        return 200, {"Content-Type": "application/json"}, payload
    return behave


def reg_of(entries, keyless=()):
    provs = []
    for pid, up, fam, model, key in entries:
        provs.append({"id": pid, "base_url": f"http://127.0.0.1:{up.port}/v1", "api_style": "openai_compatible", "account_group": pid,
                      "key_ref": "none:" if pid in keyless else f"env:{key}", "egress_profile": "direct", "state": "active", "multi_account_allowed": "unknown",
                      "data_policy": {"trains_on_data": "unknown", "retention_days": None, "region": "unknown"},
                      "models": [{"id": model, "family": fam, "context_tokens": 32768, "capabilities": ["codegen_api", "repair"],
                                  "limits": {"rpm": 600, "rpd": None, "tpm": None, "tpd": None}, "reset": "utc_midnight", "status": "active",
                                  "canary": {"pass_rate": 0.9, "last_run_at": None}}]})
    return {"schema_version": "1.0", "providers": provs}


@pytest.fixture()
def labs():
    made = []

    def make(kind, **kw):
        up = Upstream(kind)
        up.behaviour = lab(kind, **kw)
        made.append(up)
        return up

    yield make
    for u in made:
        u.stop()


EX = Executor(require_net_isolation=False)


# ---- probe ----------------------------------------------------------------------------------------------------------------------------------------
def test_probe_activates_good_disables_bad_down_and_broken_and_supports_keyless(labs):
    seen = []
    reg = reg_of([("pg", labs("good", seen=seen), "famA", "good-1", "KEY_GOOD"), ("pb", labs("bad"), "famB", "bad-1", "KEY_BAD"),
                  ("pd", labs("down"), "famC", "gone-1", "KEY_BAD"), ("pk", labs("broken"), "famD", "broken-1", "KEY_BAD"),
                  ("pn", labs("good", seen=seen), "famE", "anon-1", "X")], keyless=("pn",))
    out, rows = probe_registry(reg, env=ENV, executor=EX, pace=lambda s: None)
    by = {r.provider: r for r in rows}
    assert by["pg"].passed == 3 and by["pb"].passed == 0 and by["pd"].passed == 0 and by["pk"].passed == 0 and by["pn"].passed == 3
    st = {p["id"]: p["models"][0] for p in out["providers"]}
    assert st["pg"]["status"] == "active" and st["pg"]["canary"]["pass_rate"] == 1.0 and st["pn"]["status"] == "active"
    assert all(st[x]["status"] == "disabled" for x in ("pb", "pd", "pk"))
    assert {p["id"]: p["state"] for p in out["providers"]}["pd"] == "disabled"
    assert any("HTTP 404" in f for f in by["pd"].failures) and any("output contract" in f for f in by["pk"].failures) and any("failed gate" in f for f in by["pb"].failures)
    assert by["pg"].tokens_in == 3000 and by["pg"].latency_ms >= 0
    anon = [s for s in seen if s["model"] == "anon-1"]
    assert anon and all(s["auth"] is None for s in anon)  # keyless: no Authorization header at all
    assert "bad-1" in render_rows(rows) and "disabled" in render_rows(rows)
    assert reg["providers"][0]["models"][0]["canary"]["last_run_at"] is None  # the input registry is not mutated


def test_probe_respects_only_and_max_per_provider(labs):
    up = labs("good")
    reg = reg_of([("pa", up, "famA", "m1", "KEY_GOOD"), ("pb", up, "famB", "m2", "KEY_GOOD")])
    reg["providers"][0]["models"].append({**reg["providers"][0]["models"][0], "id": "m1b"})
    _, rows = probe_registry(reg, env=ENV, executor=EX, pace=lambda s: None, only=["pa"], max_per_provider=1)
    assert [r.endpoint for r in rows] == ["pa/m1"] and len(MINI) == 3


# ---- pilot --------------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.skipif(not (PILOT / "tasks").exists() or not DATA.exists(), reason="pilot pack not built")
def test_pilot_three_tier_arms_score_against_hidden_suites_and_account_cost(labs, tmp_path):
    g1, g2, b3, top = labs("good"), labs("good"), labs("bad"), labs("good", tokens=(2000, 1000))
    reg = reg_of([("p1", g1, "famA", "good-1", "KEY_GOOD"), ("p2", g2, "famB", "good-2", "KEY_GOOD"), ("p3", b3, "famC", "bad-1", "KEY_BAD"), ("p4", top, "famT", "top-1", "KEY_TOP")])
    (tmp_path / "reg.json").write_text(json.dumps(reg))
    prices = {"p1/good-1": {"in": 1.0, "out": 2.0}, "p2/good-2": {"in": 0.0, "out": 0.0}, "p3/bad-1": {"in": 0.5, "out": 0.5}, "p4/top-1": {"in": 10.0, "out": 30.0}}
    (tmp_path / "prices.json").write_text(json.dumps(prices))
    cfg = {"tasks_dir": str(PILOT / "tasks"), "hidden_dir": str(PILOT / "hidden"), "repeats": 2, "prices": "prices.json", "only_tasks": ["split_bill", "paginate", "slots_overlap"],
           "arms": [{"name": "A_vote_free", "mode": "hvp", "profile": "vote", "registry": "reg.json", "workers": ["famA", "famB", "famC"], "thinker": "famA"},
                    {"name": "B_loop_thinker", "mode": "hvp", "profile": "loop", "registry": "reg.json", "workers": ["famT"], "thinker": "famT"},
                    {"name": "S_bad_oneshot", "mode": "single", "registry": "reg.json", "family": "famC"},
                    {"name": "S_top_oneshot", "mode": "single", "registry": "reg.json", "family": "famT"}]}
    rows = run_pilot(cfg, tmp_path / "out", base_dir=tmp_path, env=ENV, executor=EX, require_net_isolation=False, sleep=lambda s: None)
    assert len(rows) == 4 * 3 * 2 and all(r["state"] != "ERROR" for r in rows)
    by = {a: [r for r in rows if r["arm"] == a] for a in ("A_vote_free", "B_loop_thinker", "S_bad_oneshot", "S_top_oneshot")}
    assert all(r["correct"] for r in by["A_vote_free"])  # two good + one bad family: the vote delivers the good one
    assert all(r["correct"] for r in by["B_loop_thinker"]) and all(r["correct"] for r in by["S_top_oneshot"])
    s_bad = summarize_arm(by["S_bad_oneshot"])
    assert s_bad["success"] == 0 and s_bad["silent"] == 1.0  # one-shot has no flags: every wrong delivery is silent
    top_row = by["S_top_oneshot"][0]
    assert top_row["calls"] == 1 and top_row["tokens_in"] == 2000 and top_row["cost_usd"] == pytest.approx((2000 * 10 + 1000 * 30) / 1e6)
    assert all(r["cost_usd"] > 0 for r in by["A_vote_free"])
    x, y, z = paired(by["S_top_oneshot"], by["S_bad_oneshot"])
    assert x == 6 and y == 0 and z > 2
    report = (tmp_path / "out" / "report.md").read_text()
    for s in ("## 1. ملخص الأذرع", "## 2. حسب المهمة", "## 3. المقارنة المزدوجة", "تكلفة/حل صحيح", "A_vote_free", "S_bad_oneshot"):
        assert s in report
    lines = (tmp_path / "out" / "results.jsonl").read_text().splitlines()
    assert len(lines) == 24 and json.loads(lines[0])["arm"] == "A_vote_free"
    # hidden suites never reach a model
    hidden = json.loads((PILOT / "hidden" / "split_bill.hidden.json").read_text())
    secret = [json.dumps(i["args"]) for i in hidden["inputs"] if i["args"] not in [[100, 3], [10, 4], [9, 3], [1000, 7], [5, 2]] and len(json.dumps(i["args"])) > 4]
    prompts = "\n".join(r["prompt"] for up in (g1, g2, b3, top) for r in [{"prompt": q["body"]["messages"][0]["content"]} for q in up.requests])
    assert secret and not any(s in prompts for s in secret[:5])


@pytest.mark.skipif(not (PILOT / "tasks").exists() or not DATA.exists(), reason="pilot pack not built")
def test_pilot_full_profile_with_thinker_arbiter_and_quota_retry(labs, tmp_path):
    flaky_state = {"n": 0}
    base = lab("good")

    def sometimes_429(path, headers, body):
        flaky_state["n"] += 1
        return (429, {"Retry-After": "1"}, b"{}") if flaky_state["n"] <= 4 else base(path, headers, body)

    up1, up2, up3 = labs("good"), labs("good"), labs("good")
    up1.behaviour = sometimes_429
    reg = reg_of([("p1", up1, "famA", "m1", "KEY_GOOD"), ("p2", up2, "famB", "m2", "KEY_GOOD"), ("p3", up3, "famC", "m3", "KEY_GOOD")])
    (tmp_path / "reg.json").write_text(json.dumps(reg))
    cfg = {"tasks_dir": str(PILOT / "tasks"), "hidden_dir": str(PILOT / "hidden"), "repeats": 1, "only_tasks": ["chunk_message"],
           "arms": [{"name": "H_full", "mode": "hvp", "profile": "full", "registry": "reg.json", "workers": ["famA", "famB", "famC"], "thinker": "famC"}]}
    waits = []
    rows = run_pilot(cfg, tmp_path / "o", base_dir=tmp_path, env=ENV, executor=EX, require_net_isolation=False, sleep=waits.append, quota_wait_s=0.0)
    r = rows[0]
    assert r["state"] == "VERIFIED" and r["correct"] and r["calls"] >= 8  # 3 candidates + dual writers (+ possible arbiter)
    rep = json.loads((tmp_path / "o" / "H_full" / "chunk_message-0" / "report.json").read_text())
    assert any("LLM-written tests:" in n for n in rep["notes"]) and "thinker=famC" in rep["notes"][0]


def test_unpriced_models_are_reported_not_hidden(labs, tmp_path):
    up = labs("good")
    reg = reg_of([("p1", up, "famA", "m1", "KEY_GOOD")])
    t = prices_template(reg)
    assert t == {"p1/m1": {"in": None, "out": None}}  # not a known free provider: you must fill the price
    free = prices_template({"providers": [{"id": "groq", "models": [{"id": "x"}]}]})
    assert free == {"groq/x": {"in": 0.0, "out": 0.0}}
    (tmp_path / "r.json").write_text(json.dumps(reg))
    assert cli_main(["pilot", "prices", "--registry", str(tmp_path / "r.json"), "--out", str(tmp_path / "p.json")]) == 0
    assert json.loads((tmp_path / "p.json").read_text()) == {"p1/m1": {"in": None, "out": None}}


def test_pilot_requires_a_hidden_suite_for_every_task(tmp_path):
    (tmp_path / "tasks").mkdir()
    (tmp_path / "hidden").mkdir()
    task = json.loads((SPEC / "examples" / "unit_task.example.json").read_text())
    (tmp_path / "tasks" / "split_bill.task.json").write_text(json.dumps(task))
    with pytest.raises(ValueError, match="no hidden suite"):
        run_pilot({"tasks_dir": "tasks", "hidden_dir": "hidden", "arms": []}, tmp_path / "o", base_dir=tmp_path, require_net_isolation=False)


def test_suggest_arms_ranks_active_families_and_refuses_unprobed_registries(labs, tmp_path, capsys):
    from hvp.pilot import suggest_arms
    reg = reg_of([("p1", labs("good"), "famA", "m1", "KEY_GOOD"), ("p2", labs("good"), "famB", "m2", "KEY_GOOD"), ("p3", labs("good"), "famC", "m3", "KEY_GOOD"),
                  ("p4", labs("good"), "famD", "m4", "KEY_GOOD")])
    for p, rate in zip(reg["providers"], (0.67, 1.0, 1.0, 0.0), strict=True):
        p["models"][0]["canary"]["pass_rate"] = rate
    reg["providers"][3]["models"][0]["status"] = "disabled"  # failed the probe: never used
    cfg = suggest_arms(reg, "reg.json", repeats=2, tasks=["split_bill"])
    names = [a["name"] for a in cfg["arms"]]
    assert names == ["A0_free_single", "A1_free_loop", "A2_free_vote", "A3_free_full"] and cfg["repeats"] == 2 and cfg["only_tasks"] == ["split_bill"]
    assert cfg["arms"][0]["family"] == "famB"  # best pass rate, ties broken by listing order
    assert cfg["arms"][3]["workers"] == ["famB", "famC", "famA"] and cfg["arms"][3]["thinker"] == "famB" and "famD" not in json.dumps(cfg)
    one = {"schema_version": "1.0", "providers": [reg["providers"][0]]}
    assert [a["name"] for a in suggest_arms(one, "r.json")["arms"]] == ["A0_free_single", "A1_free_loop"]  # no vote/full without a second family
    probation, _ = build_registry(only=["groq"])
    with pytest.raises(ValueError, match="hvp probe"):
        suggest_arms(probation, "r.json")
    (tmp_path / "r.json").write_text(json.dumps(reg))
    assert cli_main(["pilot", "arms", "--registry", str(tmp_path / "r.json"), "--out", str(tmp_path / "arms.json"), "--tasks", "split_bill,paginate"]) == 0
    assert json.loads((tmp_path / "arms.json").read_text())["only_tasks"] == ["split_bill", "paginate"] and "A3_free_full" in capsys.readouterr().out
