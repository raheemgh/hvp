"""CR-046: BOLTANE-LONG, the twenty units of the three packs as one long request. Nothing is duplicated, so the checks are about the seams: the prompt carries
every spec and every golden example, the files are in sync with the packs they come from, and the scorer is right on a perfect, a bugged and an incomplete answer."""
import ast
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
HERE = os.path.join(ROOT, "bench", "boltane_long")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import build_long as B  # noqa: E402

pytestmark = pytest.mark.skipif(not all(os.path.isdir(os.path.join(ROOT, "bench", p, "tasks")) for p in B.PACKS), reason="a pack is not present")


def test_twenty_distinct_units_in_each_packs_own_order():
    units = B.load_units()
    names = [t["function"] for _, t in units]
    assert len(names) == 20 and len(set(names)) == 20
    assert [p for p, _ in units] == ["boltane_orders"] * 11 + ["boltane_hard"] * 6 + ["boltane_hard2"] * 3


def test_the_prompt_carries_every_spec_and_every_golden_example():
    text = B.prompt_text()
    assert "all 20 functions" in text.lower() or "all 20 functions" in text
    for _, t in B.load_units():
        assert t["spec"] in text and f"def {t['function']}({', '.join(t['params'])}):" in text
        for g in t["golden"]:
            res = "raises ValueError" if "exc" in g["expected"] else json.dumps(g["expected"]["ok"], ensure_ascii=False)
            assert f"- {t['function']}({', '.join(json.dumps(x, ensure_ascii=False) for x in g['args'])})  ->  {res}" in text


def test_the_generated_files_are_in_sync_with_the_three_packs():
    man = json.load(open(os.path.join(HERE, "LONG_MANIFEST.json"), encoding="utf-8"))
    assert open(os.path.join(HERE, "PROMPT_LONG.md"), encoding="utf-8").read() == B.prompt_text(), "run: python bench/boltane_long/build_long.py"
    assert man["sources_sha256"] == B.sources_digest(), "a pack changed: run python bench/boltane_long/build_long.py and re-score saved answers"
    assert [u["function"] for u in man["units"]] == [t["function"] for _, t in B.load_units()]


class _Rename(ast.NodeTransformer):
    def __init__(self, top, prefix):
        self.top, self.prefix = top, prefix

    def _re(self, name):
        return self.prefix + name if name in self.top else name

    def visit_Name(self, node):  # noqa: N802
        node.id = self._re(node.id)
        return node

    def visit_arg(self, node):
        node.arg = self._re(node.arg)
        return node

    def visit_FunctionDef(self, node):  # noqa: N802
        node.name = self._re(node.name)
        self.generic_visit(node)
        return node

    def visit_ClassDef(self, node):  # noqa: N802
        node.name = self._re(node.name)
        self.generic_visit(node)
        return node


def _combined_reference():
    """The three reference.py files as ONE file: every top-level helper is renamed per pack so that equal names cannot clash (the `ALL` tables included)."""
    parts = []
    for i, pack in enumerate(B.PACKS):
        tree = ast.parse(open(os.path.join(ROOT, "bench", pack, "reference.py"), encoding="utf-8").read())
        units = {t["function"] for p, t in B.load_units() if p == pack}
        top = set()
        for n in tree.body:
            if isinstance(n, (ast.FunctionDef, ast.ClassDef)):
                top.add(n.name)
            elif isinstance(n, ast.Assign):
                top.update(t.id for t in n.targets if isinstance(t, ast.Name))
        parts.append(ast.unparse(ast.fix_missing_locations(_Rename(top - units, f"_p{i}_").visit(tree))))
    return "\n\n".join(parts)


def _score(tmp_path, code, *extra):
    p = tmp_path / "answer.txt"
    p.write_text("```python\n" + code + "\n```\n", encoding="utf-8")
    return subprocess.run([sys.executable, os.path.join(HERE, "score_long.py"), str(p), "--allow-no-netns", *extra], capture_output=True, text=True, timeout=900)


def test_a_perfect_answer_scores_twenty_of_twenty(tmp_path):
    r = _score(tmp_path, _combined_reference())
    assert r.returncode == 0 and "functions fully correct 20/20" in r.stdout, r.stdout + r.stderr


def test_a_missing_function_and_a_bugged_one_are_each_reported(tmp_path):
    code = _combined_reference()
    tree = ast.parse(code)
    tree.body = [n for n in tree.body if not (isinstance(n, ast.FunctionDef) and n.name == "wa_chunk")]  # a missing function counts as wrong
    r = _score(tmp_path, ast.unparse(tree).replace("'wa_chunk': wa_chunk, ", ""), "--details")  # its entry in the pack's own ALL table goes too
    assert r.returncode == 1 and "functions fully correct 19/20" in r.stdout, r.stdout + r.stderr
    assert "FAIL hard2/wa_chunk" in r.stdout and "function missing" in r.stdout
    code2 = _combined_reference()
    assert "'order_total': sum(net) + sum(tax)" in code2
    code2 = code2.replace("'order_total': sum(net) + sum(tax)", "'order_total': sum(net)", 1)
    r2 = _score(tmp_path, code2)
    assert "functions fully correct 19/20" in r2.stdout and "FAIL hard2/refund_alloc" in r2.stdout, r2.stdout


def test_imports_outside_the_allowed_list_are_flagged(tmp_path):
    r = _score(tmp_path, "import os\n" + _combined_reference())
    assert "WARNING: imports outside the allowed list: ['os']" in r.stdout
