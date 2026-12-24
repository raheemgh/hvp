"""`.env` loading, choosing models by (provider-specific) name, and the resource guard."""
from __future__ import annotations

import copy
import json
import os
import threading
import time
from pathlib import Path

import pytest

from hvp import cli
from hvp.core.envfile import load_env_file, parse_env_text
from hvp.runner.guard import ResourceGuard, get_guard
from hvp.runner.sandbox import LocalSandbox
from hvp.tiers import ModelNameError, build_tiers, resolve_models, split_names

# --- .env ---------------------------------------------------------------------------------------------------------------


def test_parse_env_text_accepts_the_usual_forms_and_ignores_junk():
    text = '\n'.join([
        "# a comment", "", "A=1", "export B=two", 'C="quoted # not a comment"', "D='single'", "E=value # trailing comment",
        "EMPTY=", "bad name=3", "=novalue", "no_equals_sign", "F = spaced ",
    ])
    assert parse_env_text(text) == {"A": "1", "B": "two", "C": "quoted # not a comment", "D": "single", "E": "value", "F": "spaced"}


def test_real_environment_wins_empty_values_are_skipped_and_values_never_reported(tmp_path):
    f = tmp_path / ".env"
    f.write_text("GROQ_API_KEY=sk-secret-value-123456\nHVP_MAX_JOBS=3\nEMPTY=\n")
    f.chmod(0o600)
    env = {"HVP_MAX_JOBS": "9"}
    res = load_env_file(f, env)
    assert env == {"HVP_MAX_JOBS": "9", "GROQ_API_KEY": "sk-secret-value-123456"}  # the shell's value is kept
    assert res.loaded == ["GROQ_API_KEY"] and res.kept_from_environment == ["HVP_MAX_JOBS"] and res.warnings == []
    assert "sk-secret-value" not in repr(res)
    assert load_env_file(f, env, override=True).loaded == ["GROQ_API_KEY", "HVP_MAX_JOBS"] and env["HVP_MAX_JOBS"] == "3"


def test_a_world_readable_env_file_is_loaded_but_warned_about(tmp_path):
    f = tmp_path / ".env"
    f.write_text("X=1\n")
    f.chmod(0o644)
    res = load_env_file(f, {})
    assert res.loaded == ["X"] and len(res.warnings) == 1 and "chmod 600" in res.warnings[0]


# --- model names ----------------------------------------------------------------------------------------------------------

def ep(provider: str, model: str, family: str) -> dict:
    return {"endpoint": f"{provider}/{model}", "provider": provider, "model": model, "family": family,
            "provider_state": "active", "model_status": "active", "ewma": 0.9}


ENDPOINTS = [
    ep("groq", "llama-3.3-70b-versatile", "llama"),
    ep("openrouter", "meta-llama/llama-3.3-70b-instruct:free", "llama"),  # same model, spelled differently by another provider
    ep("openrouter", "qwen/qwen3-coder:free", "qwen"),
    ep("nvidia", "deepseek-ai/deepseek-v3.1", "deepseek"),
    ep("groq", "gpt-oss-20b", "gptoss"),
    ep("openrouter", "gpt-oss-20b", "other"),  # a model id that two providers use for different families
]


def test_the_same_model_under_two_provider_spellings_resolves_to_the_same_family():
    assert resolve_models(["groq/llama-3.3-70b-versatile"], ENDPOINTS) == ["llama"]
    assert resolve_models(["openrouter/meta-llama/llama-3.3-70b-instruct:free"], ENDPOINTS) == ["llama"]  # slashes and ':free' kept
    assert resolve_models(["meta-llama/llama-3.3-70b-instruct:free"], ENDPOINTS) == ["llama"]  # model id alone
    assert resolve_models(["LLAMA", "Qwen"], ENDPOINTS) == ["llama", "qwen"]  # family names, any case


def test_order_is_kept_and_duplicate_families_are_dropped():
    names = ["nvidia/deepseek-ai/deepseek-v3.1", "groq/llama-3.3-70b-versatile", "openrouter/meta-llama/llama-3.3-70b-instruct:free"]
    assert resolve_models(names, ENDPOINTS) == ["deepseek", "llama"]


def test_unknown_names_fail_loudly_with_suggestions():
    with pytest.raises(ModelNameError) as e:
        resolve_models(["groq/llama-3.3-70b-versatil"], ENDPOINTS)
    assert "unknown model" in str(e.value) and "groq/llama-3.3-70b-versatile" in str(e.value) and "hvp models" in str(e.value)


def test_a_name_that_means_two_families_must_be_written_with_its_provider():
    with pytest.raises(ModelNameError, match="provider/model-id"):
        resolve_models(["gpt-oss-20b"], ENDPOINTS)
    assert resolve_models(["groq/gpt-oss-20b"], ENDPOINTS) == ["gptoss"]


def test_build_tiers_from_the_two_settings():
    assert build_tiers(None, None, ENDPOINTS) is None and build_tiers(" , ", "", ENDPOINTS) is None
    t = build_tiers("groq/llama-3.3-70b-versatile,\nopenrouter/qwen/qwen3-coder:free", "nvidia/deepseek-ai/deepseek-v3.1", ENDPOINTS)
    assert t == {"workers": ["llama", "qwen"], "thinker": "deepseek"}
    assert build_tiers(None, "qwen", ENDPOINTS) == {"thinker": "qwen"}
    assert split_names("a, b;c\nd") == ["a", "b", "c", "d"]


# --- resource guard ---------------------------------------------------------------------------------------------------------

class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


def test_guard_without_pressure_never_waits():
    c = Clock()
    g = ResourceGuard(0, 1000, 0.9, mem_available_mb=lambda: 4000, load_per_cpu=lambda: 0.1, sleep=c.sleep, clock=c.now)
    with g.slot():
        pass
    assert g.stats() == {"jobs": 1, "pressure_waits": 0, "waited_s": 0.0, "gave_up": 0}


def test_guard_waits_for_ram_and_for_load_then_proceeds():
    c = Clock()
    mem = iter([300, 300, 300, 2000])
    g = ResourceGuard(0, 1000, 0, mem_available_mb=lambda: next(mem), sleep=c.sleep, clock=c.now)
    with g.slot():
        pass
    s = g.stats()
    assert s["pressure_waits"] == 1 and s["waited_s"] == pytest.approx(0.75) and s["gave_up"] == 0
    load = iter([2.0, 0.5])
    g2 = ResourceGuard(0, 0, 0.9, load_per_cpu=lambda: next(load), sleep=c.sleep, clock=c.now)
    with g2.slot():
        pass
    assert g2.stats()["pressure_waits"] == 1


def test_guard_gives_up_after_the_maximum_wait_and_says_so():
    c = Clock()
    g = ResourceGuard(0, 1000, 0, max_wait_s=2.0, mem_available_mb=lambda: 100, sleep=c.sleep, clock=c.now)
    ran = []
    with g.slot():
        ran.append(1)  # the job still runs: a guard must never deadlock a run
    assert ran == [1] and g.stats()["gave_up"] == 1 and g.stats()["waited_s"] >= 2.0


def test_guard_caps_simultaneous_jobs_across_threads():
    g = ResourceGuard(2)
    now = peak = 0
    lock = threading.Lock()

    def job():
        nonlocal now, peak
        with g.slot():
            with lock:
                now += 1
                peak = max(peak, now)
            time.sleep(0.05)
            with lock:
                now -= 1

    threads = [threading.Thread(target=job) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert peak == 2 and g.stats()["jobs"] == 8


def test_guard_settings_come_from_the_environment():
    assert get_guard({}) is None and get_guard({"HVP_MAX_JOBS": "0", "HVP_MIN_FREE_MB": ""}) is None
    g = get_guard({"HVP_MAX_JOBS": "3", "HVP_MIN_FREE_MB": "1500", "HVP_MAX_LOAD": "0.8", "HVP_JOB_NICE": "7", "HVP_GUARD_MAX_WAIT_S": "5"})
    assert (g.max_jobs, g.min_free_mb, g.max_load, g.nice, g.max_wait_s) == (3, 1500, 0.8, 7, 5)
    assert get_guard({"HVP_MAX_JOBS": "3", "HVP_MIN_FREE_MB": "1500", "HVP_MAX_LOAD": "0.8", "HVP_JOB_NICE": "7", "HVP_GUARD_MAX_WAIT_S": "5"}) is g
    with pytest.raises(ValueError, match="HVP_MAX_JOBS"):
        get_guard({"HVP_MAX_JOBS": "two"})
    with pytest.raises(ValueError, match="negative"):
        get_guard({"HVP_MIN_FREE_MB": "-1"})


def test_the_sandbox_honours_the_guard_from_the_environment(monkeypatch):
    monkeypatch.setenv("HVP_MAX_JOBS", "1")
    monkeypatch.setenv("HVP_JOB_NICE", "5")
    base = os.nice(0)
    job = "import os, time\nt0 = time.time(); time.sleep(0.3); print(os.nice(0), t0, time.time())\n"
    sb = LocalSandbox()
    results: list[list[str]] = []

    def go():
        results.append(sb.run({"j.py": job}, ["python3", "-I", "j.py"]).stdout.split())

    threads = [threading.Thread(target=go) for _ in range(3)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(results) == 3 and all(int(r[0]) == base + 5 for r in results)  # lower priority inside the job
    spans = sorted((float(r[1]), float(r[2])) for r in results)
    assert all(spans[i][1] <= spans[i + 1][0] + 0.02 for i in range(2))  # one at a time: the jobs never overlapped


# --- the command line ---------------------------------------------------------------------------------------------------------

def _registry(path: Path) -> Path:
    reg = json.load(open(Path(__file__).resolve().parent.parent / "docs" / "registry.lite.example.json"))
    base = reg["providers"][0]
    base["state"] = "active"
    provs = []
    for pid, model, fam in [("groq", "llama-3.3-70b-versatile", "llama"), ("openrouter", "meta-llama/llama-3.3-70b-instruct:free", "llama"),
                            ("openrouter2", "qwen/qwen3-coder:free", "qwen")]:
        p = copy.deepcopy(base)
        p["id"], p["account_group"], p["key_ref"] = pid, pid, "none:"
        p["models"][0].update({"id": model, "family": fam, "status": "active"})
        provs.append(p)
    reg["providers"] = provs
    path.write_text(json.dumps(reg))
    return path


def test_models_command_lists_the_names_to_copy_and_marks_the_chosen_ones(tmp_path, monkeypatch, capsys):
    reg = _registry(tmp_path / "reg.json")
    monkeypatch.setenv("HVP_WORKER_MODELS", "groq/llama-3.3-70b-versatile")
    monkeypatch.setenv("HVP_THINKER_MODEL", "openrouter2/qwen/qwen3-coder:free")
    assert cli.main(["models", "--registry", str(reg)]) == 0
    out = capsys.readouterr().out
    assert "groq/llama-3.3-70b-versatile" in out and "openrouter/meta-llama/llama-3.3-70b-instruct:free" in out
    assert "worker" in out and "thinker" in out and "HVP_WORKER_MODELS" in out
    monkeypatch.setenv("HVP_WORKER_MODELS", "groq/typo")
    assert cli.main(["models", "--registry", str(reg)]) == 2
    assert "unknown model" in capsys.readouterr().err


def test_env_file_is_loaded_by_the_cli_and_the_shell_still_wins(tmp_path, monkeypatch, capsys):
    reg = _registry(tmp_path / "reg.json")
    envf = tmp_path / "my.env"
    envf.write_text("HVP_THINKER_MODEL=qwen\nHVP_PILOT_WORKERS=3\n")
    envf.chmod(0o600)
    monkeypatch.delenv("HVP_THINKER_MODEL", raising=False)
    monkeypatch.delenv("HVP_WORKER_MODELS", raising=False)
    monkeypatch.setenv("HVP_PILOT_WORKERS", "2")
    try:
        assert cli.main(["--env-file", str(envf), "models", "--registry", str(reg)]) == 0
        assert os.environ["HVP_THINKER_MODEL"] == "qwen" and os.environ["HVP_PILOT_WORKERS"] == "2"
        assert "thinker" in capsys.readouterr().out
    finally:
        os.environ.pop("HVP_THINKER_MODEL", None)
    assert cli.main(["--env-file", str(tmp_path / "missing.env"), "models", "--registry", str(reg)]) == 2


def test_bad_settings_are_rejected_up_front(tmp_path, monkeypatch, capsys):
    reg = _registry(tmp_path / "reg.json")
    monkeypatch.setenv("HVP_MAX_JOBS", "lots")
    assert cli.main(["models", "--registry", str(reg)]) == 2
    assert "HVP_MAX_JOBS" in capsys.readouterr().err
    monkeypatch.setenv("HVP_MAX_JOBS", "2")
    monkeypatch.setenv("HVP_PILOT_WORKERS", "many")
    assert cli.main(["models", "--registry", str(reg)]) == 2


def test_real_runs_get_machine_protection_by_default_but_library_use_does_not(monkeypatch):
    for k in cli.GUARD_DEFAULTS:
        monkeypatch.delenv(k, raising=False)
    assert get_guard() is None  # library / tests: no guard unless asked for
    monkeypatch.setattr(cli, "main", lambda argv=None: 0)
    assert cli.run() == 0
    g = get_guard()
    assert g is not None and (g.max_jobs, g.min_free_mb, g.max_load, g.nice) == (2, 1000.0, 0.9, 5)
    for k in cli.GUARD_DEFAULTS:
        os.environ.pop(k, None)


def test_the_shipped_env_example_parses_and_is_a_valid_configuration():
    text = (Path(__file__).resolve().parent.parent / ".env.example").read_text(encoding="utf-8")
    parsed = parse_env_text(text)
    assert {"HVP_MAX_JOBS", "HVP_MIN_FREE_MB", "HVP_MAX_LOAD", "HVP_JOB_NICE", "HVP_PILOT_WORKERS"} <= set(parsed)
    assert get_guard(parsed) is not None  # every shipped value is accepted by the validators
    assert all(k in text for k in ("HVP_WORKER_MODELS", "HVP_THINKER_MODEL", "GROQ_API_KEY", "OPENROUTER_API_KEY"))
    assert "HVP_WORKER_MODELS" not in parsed  # blank placeholders are skipped, never set to ''


# --- a name pins the model, not just its family -----------------------------------------------------------------------------

def _two_model_registry() -> dict:
    return {"providers": [
        {"id": "groq", "models": [{"id": "openai/gpt-oss-120b", "family": "gptoss"}, {"id": "openai/gpt-oss-20b", "family": "gptoss"},
                                  {"id": "qwen/qwen3-32b", "family": "qwen"}]},
        {"id": "openrouter", "models": [{"id": "openai/gpt-oss-20b:free", "family": "gptoss"}, {"id": "meta-llama/llama-3.3-70b-instruct:free", "family": "llama"}]},
    ]}


def _keys(reg: dict) -> set[str]:
    from hvp.tiers import registry_endpoints
    return {e["endpoint"] for e in registry_endpoints(reg)}


def test_naming_a_model_keeps_only_that_model_of_its_family():
    from hvp.tiers import restrict_registry
    reg = _two_model_registry()
    before = copy.deepcopy(reg)
    out = restrict_registry(reg, "groq/openai/gpt-oss-120b", None)
    assert _keys(out) == {"groq/openai/gpt-oss-120b"}  # the 20b models of the same family are NOT served
    assert reg == before  # the input is untouched
    both = restrict_registry(reg, "groq/openai/gpt-oss-120b,openrouter/meta-llama/llama-3.3-70b-instruct:free", "qwen")
    assert _keys(both) == {"groq/openai/gpt-oss-120b", "openrouter/meta-llama/llama-3.3-70b-instruct:free", "groq/qwen/qwen3-32b"}
    assert {p["id"] for p in both["providers"]} == {"groq", "openrouter"}
    assert {p["id"] for p in restrict_registry(reg, "openrouter/openai/gpt-oss-20b:free", None)["providers"]} == {"openrouter"}  # empty providers dropped


def test_model_id_alone_and_family_names_widen_the_selection_as_documented():
    from hvp.tiers import restrict_registry
    reg = _two_model_registry()
    assert _keys(restrict_registry(reg, "openai/gpt-oss-20b", None)) == {"groq/openai/gpt-oss-20b"}  # exactly that id (other spelling is another id)
    assert _keys(restrict_registry(reg, "gptoss", None)) == {"groq/openai/gpt-oss-120b", "groq/openai/gpt-oss-20b", "openrouter/openai/gpt-oss-20b:free"}
    assert restrict_registry(reg, None, "") is reg  # nothing named: nothing changes
    with pytest.raises(ModelNameError):
        restrict_registry(reg, "groq/not-a-model", None)


def test_same_family_for_worker_and_thinker_is_warned_about_only_when_the_models_differ():
    from hvp.tiers import registry_endpoints, shared_family_warning
    eps = registry_endpoints(_two_model_registry())
    w = shared_family_warning("groq/openai/gpt-oss-20b", "groq/openai/gpt-oss-120b", eps)
    assert w and "gptoss" in w and "routes by family" in w
    assert shared_family_warning("groq/openai/gpt-oss-120b", "groq/openai/gpt-oss-120b", eps) is None  # the very same model
    assert shared_family_warning("groq/qwen/qwen3-32b", "groq/openai/gpt-oss-120b", eps) is None  # different families
    assert shared_family_warning(None, "groq/openai/gpt-oss-120b", eps) is None


def test_models_command_marks_the_pinned_endpoints_not_the_whole_family(tmp_path, monkeypatch, capsys):
    reg = tmp_path / "reg.json"
    full = _two_model_registry()
    for p in full["providers"]:
        p.update({"state": "active", "account_group": p["id"], "key_ref": "none:", "base_url": "http://127.0.0.1:1", "api_style": "openai_compatible",
                  "data_policy": {}, "egress_profile": "direct"})
        for m in p["models"]:
            m.update({"status": "active", "capabilities": ["codegen_api"], "limits": {"rpm": 5, "rpd": 50, "tpm": None, "tpd": None},
                      "canary": {"pass_rate": 0.9, "checked_at": None}})
    reg.write_text(json.dumps(full))
    monkeypatch.setenv("HVP_WORKER_MODELS", "groq/openai/gpt-oss-20b")
    monkeypatch.setenv("HVP_THINKER_MODEL", "groq/openai/gpt-oss-120b")
    assert cli.main(["models", "--registry", str(reg)]) == 0
    out = capsys.readouterr().out
    line = {ln.split()[0]: ln for ln in out.splitlines() if "/" in ln.split(" ")[0]}
    assert line["groq/openai/gpt-oss-20b"].rstrip().endswith("worker") and line["groq/openai/gpt-oss-120b"].rstrip().endswith("thinker")
    assert not line["openrouter/openai/gpt-oss-20b:free"].rstrip().endswith(("worker", "thinker"))  # same family, but not named
    assert "warning" in out and "share the family" in out
