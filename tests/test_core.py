import json
from pathlib import Path

import pytest

from hvp.core.canon import canonical_json, object_hash, sha256_hex
from hvp.core.config import ConfigError, load_params
from hvp.core.ledger import Ledger, LedgerError
from hvp.core.redact import find_secrets, redact_obj, redact_text
from hvp.core.safepath import case_collisions, is_safe_path, join_safe

SPEC = Path(__file__).resolve().parents[1] / "spec"


def test_canonical_hash_is_key_order_independent_and_excludes_field():
    a = {"b": 1, "a": [1, 2, {"y": 1, "x": 2}], "contract_sha256": "zzz"}
    b = {"a": [1, 2, {"x": 2, "y": 1}], "contract_sha256": "other", "b": 1}
    assert canonical_json(a) != canonical_json(b)
    assert object_hash(a, exclude="contract_sha256") == object_hash(b, exclude="contract_sha256")
    assert canonical_json({"k": "é"}) == '{"k":"é"}'
    assert sha256_hex("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    with pytest.raises(ValueError):
        canonical_json({"x": float("nan")})


@pytest.mark.parametrize("bad", ["../x", "/abs", "C:\\x", "a\x00b", "a/../b", "..", "a//b", "a/", "./a", "a b", "é.py", "", "x" * 301])
def test_safe_path_rejects(bad):
    assert not is_safe_path(bad)


@pytest.mark.parametrize("good", ["a.py", "src/hvp/core.py", "a-b_c/d.txt", ".env.example"])
def test_safe_path_accepts(good):
    assert is_safe_path(good)


def test_safe_path_matches_schema_pattern_exactly_on_samples():
    import re
    schema = json.loads((SPEC / "schemas" / "common.schema.json").read_text())["$defs"]["safe_path"]["pattern"]
    rx = re.compile(schema)
    for s in ["a.py", "../x", "/abs", "a/b", "x..y", "a b", "ok_1/2-3.txt"]:
        if not rx.match(s):
            assert not is_safe_path(s)  # we are never more permissive than the schema


def test_case_collisions_and_join_safe(tmp_path):
    assert case_collisions(["A.py", "a.py", "b.py"]) == [("A.py", "a.py")]
    assert join_safe(tmp_path, "x/y.txt").parent.name == "x"
    with pytest.raises(ValueError):
        join_safe(tmp_path, "../evil")
    (tmp_path / "lnk").symlink_to("/etc")
    with pytest.raises(ValueError):
        join_safe(tmp_path, "lnk/passwd")


def test_ledger_detects_edit_delete_reorder_truncate(tmp_path):
    def make(name):
        lg = Ledger(tmp_path / name, clock=lambda: "2026-01-01T00:00:00Z")
        for i in range(5):
            lg.append("t", "ev", {"i": i})
        lg.verify()
        return lg

    lg = make("edit.jsonl")
    lines = lg.path.read_text().splitlines()
    lines[2] = lines[2].replace('"i":2', '"i":9').replace('"i": 2', '"i": 9')
    lg.path.write_text("\n".join(lines) + "\n")
    with pytest.raises(LedgerError):
        lg.verify()

    lg = make("del.jsonl")
    lines = lg.path.read_text().splitlines()
    del lines[1]
    lg.path.write_text("\n".join(lines) + "\n")
    with pytest.raises(LedgerError):
        lg.verify()

    lg = make("reorder.jsonl")
    lines = lg.path.read_text().splitlines()
    lines[1], lines[2] = lines[2], lines[1]
    lg.path.write_text("\n".join(lines) + "\n")
    with pytest.raises(LedgerError):
        lg.verify()

    lg = make("trunc.jsonl")
    lines = lg.path.read_text().splitlines()
    lg.path.write_text("\n".join(lines[:-1]) + "\n")
    with pytest.raises(LedgerError):
        lg.verify()


def test_ledger_resumes_chain_after_reopen(tmp_path):
    p = tmp_path / "l.jsonl"
    Ledger(p).append("a", "x", {})
    lg2 = Ledger(p)
    lg2.append("a", "y", {})
    lg2.verify()
    assert [e["seq"] for e in lg2.events()] == [1, 2]


def test_redaction_patterns_and_nested_fields():
    secrets = ["sk-abcdefghijklmnop1234", "Bearer eyJhbGciOiJIUzI1NiJ9.abc.def", "ghp_" + "a1B2c3D4e5" * 3, "AIza" + "x" * 30]
    for s in secrets:
        assert "[REDACTED]" in redact_text(f"log: {s} end")
    o = redact_obj({"headers": {"Authorization": "Bearer abcdefgh12345"}, "msg": ["key=sk-zzzzzzzzzzzzzzzz1111"], "ok": "hello", "n": 3})
    assert o["headers"]["Authorization"] == "[REDACTED]" and "sk-" not in json.dumps(o) and o["ok"] == "hello" and o["n"] == 3
    assert redact_text("hash " + sha256_hex("x")) .endswith(sha256_hex("x"))  # hashes are not secrets
    assert find_secrets("x = 'sk-abcdefghijklmnop1234'")
    assert not find_secrets("def f(x):\n    return x + 1\n")


def test_same_out_is_one_definition_of_identical_output():
    from hvp.core.canon import same_out
    table = [({"ok": 2}, {"ok": 2.0}, True), ({"ok": 1}, {"ok": True}, False), ({"ok": 0}, {"ok": False}, False),
             ({"ok": [1, 2.0]}, {"ok": [1, 2]}, True), ({"ok": 0.5}, {"ok": 0.5}, True), ({"ok": 0.1 + 0.2}, {"ok": 0.3}, False),
             ({"ok": float("nan")}, {"ok": float("nan")}, True), ({"exc": "ValueError"}, {"exc": "ValueError"}, True),
             ({"exc": "ValueError"}, {"exc": "KeyError"}, False), ({"ok": "1"}, {"ok": 1}, False),
             ({"ok": None}, {"ok": False}, False), ({"ok": -0.0}, {"ok": 0}, True), ({"ok": {"a": 1.0}}, {"ok": {"a": 1}}, True)]
    assert [(a, b) for a, b, want in table if same_out(a, b) != want] == []


def test_code_mode_flags_quoted_literals_only():
    """A parser's variable called `token` is normal code; only a quoted literal value is a key=value secret in source."""
    for ok in ("token = parts[0]", "password = hash_pw(x)", "secret = self.secret", "api_key = lookup(name)",
               "token = tokens.pop()", "if token == other_token:", 'token = ""', 'token = "abc"'):
        assert not find_secrets(ok, code=True), ok
        assert redact_text(ok, code=True) == ok
    for bad in ('password = "hunter2hunter2"', "api_key = 'abcd1234efgh5678'", '{"token": "abcdef123456"}',
                "const secret = `abcd1234efgh`", "K = 'sk-abcdefghijklmnop1234'"):
        assert find_secrets(bad, code=True), bad
        assert "[REDACTED]" in redact_text(bad, code=True), bad
    assert redact_text('password = "hunter2hunter2"', code=True) == 'password = "[REDACTED]"'
    # text mode (logs, free text, reports) is unchanged and stays strict
    assert find_secrets("token = parts[0]") and "[REDACTED]" in redact_text("token = parts[0]")


def test_config_defaults_valid_and_overrides_checked():
    p = load_params()
    assert p["phase3"]["thr_unit"] <= p["phase3"]["thr_run"]
    with pytest.raises(ConfigError):
        load_params(override={"phase3": {"thr_unit": 0.9, "thr_run": 0.5}})
    with pytest.raises(ConfigError):
        load_params(override={"phase3": {"nonexistent": 1}})
    with pytest.raises(ConfigError):
        load_params(override={"budgets": {"normal": {"max_llm_calls": 500}}})
    with pytest.raises(ConfigError):
        load_params(override={"phase1": {"retrieval": {"sim_lo": 0.6, "sim_hi": 0.5}}})


def _schema_store():
    from referencing import Registry, Resource
    reg = Registry()
    for f in (SPEC / "schemas").glob("*.json"):
        s = json.loads(f.read_text())
        reg = reg.with_resource(f.name, Resource.from_contents(s))
    return reg


def test_every_example_validates_and_mutations_fail():
    import copy

    import jsonschema
    reg = _schema_store()
    n_neg = 0
    for ex in sorted((SPEC / "examples").glob("*.example.json")):
        name = ex.name.replace(".example.json", "")
        schema = json.loads((SPEC / "schemas" / f"{name}.schema.json").read_text())
        v = jsonschema.Draft202012Validator(schema, registry=reg)
        data = json.loads(ex.read_text())
        v.validate(data)
        # mutation 1: unknown top-level field (all top-level schemas forbid additionalProperties)
        m1 = copy.deepcopy(data)
        m1["__unexpected__"] = 1
        # mutation 2: drop a required field
        m2 = copy.deepcopy(data)
        req = schema.get("required", [])
        if req:
            del m2[req[0]]
        # mutation 3: wrong type for the first required field
        m3 = copy.deepcopy(data)
        if req:
            m3[req[0]] = [] if not isinstance(m3[req[0]], list) else {"x": 1}
        for m in (m1, m2, m3):
            if m == data:
                continue
            assert not v.is_valid(m), f"mutation unexpectedly valid for {name}"
            n_neg += 1
    assert n_neg >= 30
