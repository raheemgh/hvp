"""wip11.15 / CR-050. tools/premise_check.py: an EXPERIMENTAL, standalone tool for the "premise check" of the phase-2 plan (wip14).
It builds one request per task that asks a model which parts of a specification the golden examples leave open (and which concrete input would settle each),
and it validates the model's reply. It never decides which reading is right (the owner does), it never reads a hidden suite, it is not wired into the pipeline, and
it needs no network and no key: the request is sent by whoever runs it (a chat window, or tools/ask_external.py with its own cap).
Everything here is offline."""
import ast
import builtins
import importlib.util
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_solve_http import TASK

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "premise_check.py"
CANARY_INPUT = 424242
CANARY_KEY = "CANARY-UNKNOWN-KEY"


def load_tool():
    spec = importlib.util.spec_from_file_location("premise_check", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def write_task(d, name="split_bill", **extra):
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{name}.task.json"
    p.write_text(json.dumps({**TASK, "extra_inputs": [*TASK["extra_inputs"], {"args": [CANARY_INPUT, 7]}], "hint_for_graders": CANARY_KEY, **extra}))
    return p


def cli(*args, cwd=None):
    return subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True, cwd=cwd, timeout=60)


SPAN = TASK["spec"][:25]


def point(**kw):
    p = {"span": SPAN, "why": "the text does not say what happens when n is larger than total", "reading_a": "zeros for the last people", "reading_b": "raise ValueError",
         "input": {"args": [1, 3]}, "output_a": {"ok": [1, 0, 0]}, "output_b": {"exc": "ValueError"}}
    p.update(kw)
    return p


def reply(*points, pinned="the split of an exact multiple"):
    return json.dumps({"points": list(points), "pinned": pinned})


# ---- the request ---------------------------------------------------------------------------------------------------------------------------
def test_the_request_holds_the_spec_the_signature_and_every_golden_example_and_nothing_else(tmp_path):
    t = write_task(tmp_path / "tasks")
    r = cli("build", str(t))
    assert r.returncode == 0, r.stderr
    prompt = r.stdout
    assert TASK["spec"] in prompt and "split_bill(total, n)" in prompt
    for g in TASK["golden"]:
        line = f"{TASK['function']}({', '.join(json.dumps(a) for a in g['args'])}) -> {json.dumps(g['expected'])}"
        assert line in prompt
    assert str(CANARY_INPUT) not in prompt and CANARY_KEY not in prompt  # `extra_inputs` and unknown keys never reach the request
    assert cli("build", str(t)).stdout == prompt                         # deterministic


def test_the_request_asks_for_open_points_with_a_quoted_span_and_never_for_a_ruling(tmp_path):
    prompt = cli("build", str(write_task(tmp_path / "tasks"))).stdout
    for needle in ('"points"', '"span"', '"input"', '"output_a"', '"output_b"', '"reading_a"', '"reading_b"', '"pinned"'):
        assert needle in prompt
    assert "verbatim" in prompt and "Do not say which reading is right" in prompt and "Do not propose an input that already appears in the examples" in prompt
    assert "Do not invent points" in prompt


def test_building_several_tasks_needs_an_out_dir_and_writes_one_file_per_task_file(tmp_path):
    a, b = write_task(tmp_path / "tasks", "a"), write_task(tmp_path / "tasks", "b")
    bad = cli("build", str(a), str(b))
    assert bad.returncode == 2 and bad.stdout == "" and "--out-dir" in bad.stderr
    ok = cli("build", str(a), str(b), "--out-dir", str(tmp_path / "pc"))
    assert ok.returncode == 0, ok.stderr
    assert sorted(p.name for p in (tmp_path / "pc").iterdir()) == ["a.premise_prompt.md", "b.premise_prompt.md"]
    assert (tmp_path / "pc" / "a.premise_prompt.md").read_text() == cli("build", str(a)).stdout


def test_two_task_files_with_the_same_name_are_refused_before_anything_is_written(tmp_path):
    one, two = write_task(tmp_path / "p1", "x"), write_task(tmp_path / "p2", "x")
    r = cli("build", str(one), str(two), "--out-dir", str(tmp_path / "pc"))
    assert r.returncode == 2 and "same output name" in r.stderr and not (tmp_path / "pc").exists()


def test_every_real_task_of_the_repo_builds_a_request(tmp_path):
    tool = load_tool()
    paths = sorted(ROOT.glob("bench/*/tasks/*.task.json")) + sorted(ROOT.glob("pilot/tasks/*.task.json"))
    assert len(paths) >= 30
    for p in paths:
        t = json.loads(p.read_text())
        prompt = tool.build_prompt(tool.read_task(str(p)))
        assert t["spec"] in prompt and prompt.count(" -> ") >= len(t["golden"])


# ---- it never reads a hidden suite ---------------------------------------------------------------------------------------------------------
def test_refuses_any_task_path_with_hidden_in_it(tmp_path):
    ok = write_task(tmp_path / "tasks")
    inside = write_task(tmp_path / "hidden", "x")
    named = tmp_path / "tasks" / "x.hidden.json"
    named.write_text(ok.read_text())
    for p in (inside, named):
        r = cli("build", str(p))
        assert r.returncode == 2 and r.stdout == "" and "hidden" in r.stderr and "never reads" in r.stderr
        r2 = cli("parse", str(p), "--answer", str(ok))
        assert r2.returncode == 2 and r2.stdout == "" and "hidden" in r2.stderr


def test_a_link_that_points_into_a_hidden_directory_is_refused(tmp_path):
    inside = write_task(tmp_path / "hidden", "x")
    link = tmp_path / "tasks" / "clean.task.json"
    link.parent.mkdir()
    os.symlink(inside, link)
    r = cli("build", str(link))
    assert r.returncode == 2 and "hidden" in r.stderr and r.stdout == ""


def test_no_file_whose_path_contains_hidden_is_ever_opened_on_the_real_tasks(monkeypatch, tmp_path):
    tool = load_tool()
    seen = []
    real_open = builtins.open

    def spy(file, *a, **k):
        seen.append(str(file))
        return real_open(file, *a, **k)
    monkeypatch.setattr(builtins, "open", spy)
    monkeypatch.setattr(io, "open", spy)
    answer = tmp_path / "ans.txt"
    answer.write_text(reply(), encoding="utf-8")
    paths = sorted(ROOT.glob("bench/*/tasks/*.task.json")) + sorted(ROOT.glob("pilot/tasks/*.task.json"))
    assert (ROOT / "bench" / "boltane_hard2" / "hidden").is_dir()  # the hidden suites really are next to the tasks
    for p in paths:
        assert tool.main(["build", str(p), "--out-dir", str(tmp_path / "pc")]) == 0
        assert tool.main(["parse", str(p), "--answer", str(answer)]) == 0
    opened = [s for s in seen if str(ROOT) in s]
    assert opened and not [s for s in opened if "hidden" in s.lower()]


# ---- the reply ---------------------------------------------------------------------------------------------------------------------------
def parse(tmp_path, text, name="ans.txt"):
    t = write_task(tmp_path / "tasks")
    ans = tmp_path / name
    ans.write_text(text, encoding="utf-8")
    r = cli("parse", str(t), "--answer", str(ans))
    return r, (json.loads(r.stdout) if r.stdout.strip() else None)


def test_a_well_formed_reply_is_kept_as_a_question_for_the_owner(tmp_path):
    r, out = parse(tmp_path, reply(point()))
    assert r.returncode == 0, r.stderr
    assert out["task"] == TASK["id"] and out["counts"] == {"proposed": 1, "kept": 1, "rejected": 0, "anchored": 1, "unanchored": 0}
    kept = out["points"][0]
    assert kept["input"] == {"args": [1, 3]} and kept["output_a"] == {"ok": [1, 0, 0]} and kept["output_b"] == {"exc": "ValueError"} and kept["anchored"] is True
    assert out["pinned"].startswith("the split") and "not a ruling" in out["note"] and "owner" in out["note"]
    assert "right" not in {k for p in out["points"] for k in p}  # nothing says which reading is right


@pytest.mark.parametrize("wrap", [
    lambda s: f"```json\n{s}\n```",
    lambda s: f"Here is my analysis.\n{s}\nHope this helps.",
    lambda s: f'<think>maybe {{"points": [{{"span": "decoy"}}]}} hmm</think>\n{s}',  # a decoy object inside the thinking: the LAST object with "points" wins
])
def test_the_reply_may_be_fenced_wrapped_in_prose_or_preceded_by_thinking(tmp_path, wrap):
    r, out = parse(tmp_path, wrap(reply(point())))
    assert r.returncode == 0, r.stderr
    assert out["counts"]["kept"] == 1 and out["points"][0]["input"] == {"args": [1, 3]}


@pytest.mark.parametrize("bad, why", [
    (point(span="a sentence that is nowhere in the specification"), "span"),
    (point(input={"args": TASK["golden"][0]["args"]}), "golden"),
    (point(input={"args": [1]}), "arity"),
    (point(input={"args": [1, 3, 4]}), "arity"),
    (point(input=[1, 3]), "input"),
    (point(output_b={"ok": [1, 0, 0]}), "same output"),
    (point(output_a={"ok": 1, "exc": "ValueError"}), "output_a"),
    (point(output_a=[1, 0, 0]), "output_a"),
    (point(output_b={"foo": 1}), "output_b"),
    (point(output_b={"exc": 5}), "output_b"),
    (point(output_b={"exc": ""}), "output_b"),
    (point(why=""), "why"),
    (point(reading_a="   "), "reading_a"),
    ({k: v for k, v in point().items() if k != "reading_b"}, "reading_b"),
    ("not an object", "object"),
])
def test_a_point_that_breaks_a_rule_is_rejected_with_its_reason_and_the_rest_survive(tmp_path, bad, why):
    r, out = parse(tmp_path, reply(bad, point(input={"args": [9, 3]})))
    assert r.returncode == 0, r.stderr
    assert out["counts"]["proposed"] == 2 and out["counts"]["kept"] == 1 and out["counts"]["rejected"] == 1
    assert out["points"][0]["input"] == {"args": [9, 3]}
    rej = out["rejected"][0]
    assert rej["index"] == 0 and any(why in reason for reason in rej["reasons"])


def test_a_point_without_a_span_is_kept_but_marked_unanchored_and_counted_apart(tmp_path):
    r, out = parse(tmp_path, reply(point(span=""), point(input={"args": [9, 3]})))
    assert out["counts"] == {"proposed": 2, "kept": 2, "rejected": 0, "anchored": 1, "unanchored": 1}
    assert [p["anchored"] for p in out["points"]] == [False, True]


def test_the_same_input_twice_keeps_only_the_first_and_extra_points_are_cut(tmp_path):
    tool = load_tool()
    r, out = parse(tmp_path, reply(point(), point(why="another way to say it")))
    assert out["counts"]["kept"] == 1 and any("duplicate" in x for x in out["rejected"][0]["reasons"])
    many = [point(input={"args": [200 + i, 3]}) for i in range(tool.MAX_POINTS + 3)]
    r2, out2 = parse(tmp_path, reply(*many), name="many.txt")
    assert out2["counts"]["kept"] == tool.MAX_POINTS and out2["truncated_points"] == 3


def test_an_empty_list_is_a_valid_answer_and_nothing_is_invented(tmp_path):
    r, out = parse(tmp_path, reply())
    assert r.returncode == 0 and out["counts"]["kept"] == 0 and out["points"] == []


@pytest.mark.parametrize("text", ["", "I could not find any problem.", '{"points": "none"}', "[]", '{"pinned": "x"}', "{broken json"])
def test_an_unreadable_reply_is_an_error_not_an_empty_answer(tmp_path, text):
    r, out = parse(tmp_path, text)
    assert r.returncode == 2 and out is None and "error" in r.stderr


def test_a_missing_answer_file_is_an_error(tmp_path):
    t = write_task(tmp_path / "tasks")
    r = cli("parse", str(t), "--answer", str(tmp_path / "nope.txt"))
    assert r.returncode == 2 and r.stdout == "" and "error" in r.stderr


def test_the_parsed_result_can_be_written_to_a_file(tmp_path):
    t = write_task(tmp_path / "tasks")
    ans = tmp_path / "a.txt"
    ans.write_text(reply(point()))
    r = cli("parse", str(t), "--answer", str(ans), "--out", str(tmp_path / "out" / "r.json"))
    assert r.returncode == 0 and json.loads((tmp_path / "out" / "r.json").read_text())["counts"]["kept"] == 1 and "1 kept" in r.stdout


# ---- it stays outside the pipeline -----------------------------------------------------------------------------------------------------
def test_the_tool_is_standalone_and_nothing_in_src_uses_it():
    tree = ast.parse(TOOL.read_text(encoding="utf-8"))
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert "hvp" not in imported
    assert not [p for p in (ROOT / "src").rglob("*.py") if "premise_check" in p.read_text(encoding="utf-8")]
