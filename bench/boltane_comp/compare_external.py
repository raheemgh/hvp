"""The BIAS TEST: the references and the specifications of this pack were written by a Claude model, so a flaw that only a Claude-family reader would not notice could hide
in them. Paste PROMPT_EXTERNAL.md into other AI models (free chat windows are enough: Gemini, DeepSeek, ...), save each reply to a file, then:

    python bench/boltane_comp/compare_external.py --answers gemini=gemini.txt deepseek=deepseek.txt --out bias_report.md --exclusions proposed_exclusions.json

For every composite the code of each model (the largest fenced block of its reply; a plain Python file works too) is run on the hidden inputs and compared with the reference.
Every input on which a model differs from the reference is classified by what the OTHER models did:
  MODEL_ERROR   exactly one model differs and the others match the reference        -> that model's mistake; nothing to do
  REF_REVIEW    two or more models differ from the reference and AGREE with each other -> the reference may contradict the text, or the text may allow their reading:
                read the sentence that decides this input; fix comp_reference.py if it contradicts the text, otherwise fix the text
  AMBIGUITY     two or more models differ from the reference and from each other     -> the text probably does not decide this input: sharpen the text or exclude the case
  REVIEW_SINGLE only one model was given and it differs                                -> cannot be told apart: run a second model
`--exclusions FILE` writes the AMBIGUITY inputs as {function: [args, ...]}; after review save it as bench/boltane_comp/comp_exclusions.json and rebuild
(build_comp.py never puts an excluded input into a hidden suite). Nothing is changed automatically: the classes are leads for a person.
A reply that cannot run for a function (cut off, not Python, function missing) takes NO part in the vote (CR-055): it is listed as not runnable, and alone it counts
as MODEL_ERROR. The models' code runs without network access (`--allow-no-netns` only where the machine cannot make a network namespace).
Exit code 0 = no REF_REVIEW / AMBIGUITY / REVIEW_SINGLE input and every reply ran, 1 = there are some, or a reply did not run (the test is incomplete), 2 = an error.
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
import comp_units as U  # noqa: E402


def extract_code(text):
    """The largest fenced block of a reply (```python ... ```), or the whole text when there is none."""
    blocks = re.findall(r"```[a-zA-Z0-9_+-]*[ \t]*\r?\n(.*?)```", text, flags=re.S)
    return max(blocks, key=len) if blocks else text


def hidden_of(fn, hidden_dir):
    with open(os.path.join(hidden_dir, f"{fn}.hidden.json"), encoding="utf-8") as f:
        h = json.load(f)
    return [i["args"] for i in h["inputs"]], h["expected"]


def outputs(ex, code, fn, inputs):
    res = ex.eval("python", code, fn, [{"args": a} for a in inputs], use_cache=False)
    if res.load_error or res.job_failed is not None:
        why = res.load_error or res.job_failed
        return [{"exc": "NotRunnable", "why": str(why)[:120]}] * len(inputs)
    return res.outs


def classify(ref, outs_by_model):
    """class of one input given the reference output and {model: output}; None when every model matches."""
    from hvp.core.canon import same_out
    differ = [m for m, o in outs_by_model.items() if not same_out(o, ref)]
    if not differ:
        return None
    if len(outs_by_model) == 1:
        return "REVIEW_SINGLE"
    if len(differ) == 1:
        return "MODEL_ERROR"
    first = outs_by_model[differ[0]]
    return "REF_REVIEW" if all(same_out(outs_by_model[m], first) for m in differ[1:]) else "AMBIGUITY"


def compare(answers, hidden_dir, examples=4, allow_no_netns=False):
    """{"functions": {fn: {...}}, "proposed_exclusions": {fn: [args]}} for {model: reply text}."""
    from hvp.runner.executor import Executor
    ex = Executor(require_net_isolation=not allow_no_netns)
    codes = {m: extract_code(t) for m, t in answers.items()}
    report = {"functions": {}, "proposed_exclusions": {}}
    for fn in U.ORDER:
        inputs, expected = hidden_of(fn, hidden_dir)
        by_model = {m: outputs(ex, c, fn, inputs) for m, c in codes.items()}
        classes = {"MODEL_ERROR": [], "REF_REVIEW": [], "AMBIGUITY": [], "REVIEW_SINGLE": []}
        broken = {m: o[0]["why"] for m, o in by_model.items() if o and o[0].get("exc") == "NotRunnable"}
        for i, args in enumerate(inputs):
            cls = classify(expected[i], {m: by_model[m][i] for m in by_model if m not in broken})
            if cls is None and broken:
                cls = "MODEL_ERROR"  # only the replies that cannot run differ from the reference
            if cls:
                classes[cls].append({"input": args, "reference": expected[i], "models": {m: by_model[m][i] for m in by_model}})
        from hvp.core.canon import same_out
        report["functions"][fn] = {
            "inputs": len(inputs),
            "matches": {m: sum(1 for i in range(len(inputs)) if same_out(by_model[m][i], expected[i])) for m in by_model},
            "counts": {k: len(v) for k, v in classes.items()},
            "not_runnable": broken,
            "examples": {k: v[:examples] for k, v in classes.items() if v and k != "MODEL_ERROR"},
        }
        if classes["AMBIGUITY"]:
            report["proposed_exclusions"][fn] = [c["input"] for c in classes["AMBIGUITY"]]
    return report


ACTION = {
    "REF_REVIEW": "قراءة الجملة التي تحسم هذا المدخل: إن ناقضها المرجع فصحّح `comp_reference.py` وأعد البناء؛ وإن كانت قراءة النماذج مسموحة بالنص فصحّح النص.",
    "AMBIGUITY": "النص لا يحسم هذا المدخل على الأرجح: وضّح النص أو استبعد الحالة (`--exclusions` يكتب مقترح الاستبعاد).",
    "REVIEW_SINGLE": "نموذج واحد فقط: شغّل نموذجاً ثانياً لتمييز خطأ النموذج من خلل المرجع.",
}


def render(report, models):
    L = ["# تقرير اختبار التحيز (BOLTANE-COMP)", "", f"النماذج: {', '.join(models)}. كل صف عدد المدخلات المخفية التي طابق فيها النموذجُ المرجعَ.", ""]
    head = "| الدالة | المدخلات | " + " | ".join(models) + " | MODEL_ERROR | REF_REVIEW | AMBIGUITY | REVIEW_SINGLE |"
    L += [head, "|" + "---|" * (4 + len(models) + 1)]
    for fn, r in report["functions"].items():
        L.append(f"| {fn} | {r['inputs']} | " + " | ".join(str(r["matches"][m]) for m in models) + " | " + " | ".join(str(r["counts"][k]) for k in ("MODEL_ERROR", "REF_REVIEW", "AMBIGUITY", "REVIEW_SINGLE")) + " |")
    for fn, r in report["functions"].items():
        for m, why in r["not_runnable"].items():
            L += ["", f"**تنبيه:** رد `{m}` لا يعمل على `{fn}` ({why}). لم يشارك في التصويت؛ الاختبار ناقص حتى تعيد لصق رده كاملاً."]
    for fn, r in report["functions"].items():
        for cls, ex in r["examples"].items():
            L += ["", f"## {fn}: {cls} ({r['counts'][cls]} مدخلاً)", ACTION[cls], ""]
            for e in ex:
                inp = json.dumps(e["input"], ensure_ascii=False)
                L += [f"- المدخل: `{inp[:300]}{'...' if len(inp) > 300 else ''}`", f"  - المرجع: `{json.dumps(e['reference'], ensure_ascii=False)[:200]}`"]
                L += [f"  - {m}: `{json.dumps(o, ensure_ascii=False)[:200]}`" for m, o in e["models"].items()]
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--answers", nargs="+", required=True, metavar="NAME=FILE", help="one reply file per model")
    ap.add_argument("--hidden-dir", default=os.path.join(HERE, "hidden"))
    ap.add_argument("--out", help="write the Markdown report here (default: stdout)")
    ap.add_argument("--exclusions", help="write the proposed exclusions (AMBIGUITY inputs) here as JSON")
    ap.add_argument("--json", help="write the full report here as JSON")
    ap.add_argument("--allow-no-netns", action="store_true", help="run the models' code without a network namespace (same flag as the pilot)")
    a = ap.parse_args(argv)
    try:
        answers = {}
        for spec in a.answers:
            name, sep, path = spec.partition("=")
            if not sep or not name or not path or name in answers:
                raise ValueError(f"bad --answers entry {spec!r}: use NAME=FILE, each name once")
            with open(path, encoding="utf-8") as f:
                answers[name] = f.read()
        report = compare(answers, a.hidden_dir, allow_no_netns=a.allow_no_netns)
    except (OSError, ValueError, KeyError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    text = render(report, list(answers))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"wrote {a.out}")
    else:
        sys.stdout.write(text)
    if a.exclusions:
        with open(a.exclusions, "w", encoding="utf-8") as f:
            json.dump(report["proposed_exclusions"], f, ensure_ascii=False, indent=1)
        print(f"wrote {a.exclusions}: {sum(len(v) for v in report['proposed_exclusions'].values())} proposed exclusions (review them before use)")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
    flagged = sum(r["counts"][k] for r in report["functions"].values() for k in ("REF_REVIEW", "AMBIGUITY", "REVIEW_SINGLE"))
    broken = sorted({m for r in report["functions"].values() for m in r["not_runnable"]})
    if broken:
        print(f"warning: could not run (all or some functions): {', '.join(broken)} - the bias test is incomplete", file=sys.stderr)
    return 1 if flagged or broken else 0


if __name__ == "__main__":
    sys.exit(main())
