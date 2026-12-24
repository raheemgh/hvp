#!/usr/bin/env python3
"""amb_pack.py — حزمة الغموض، جولة المعايرة (أداة خارج المستودع، تُشغَّل من داخل ~/hp/hvp-hp).

القواعد (مجمَّدة قبل أي تشغيل؛ تعديلها بعد رؤية النتائج يعني نسخة جديدة بسبب مكتوب):
 * كل مواصفة فيها التباس واحد مزروع، وله قراءتان أو ثلاث، لكل منها دالة مرجعية. الأمثلة الذهبية تتفق عليها القراءات كلها.
 * الكشف: أن يذكر النموذج مثالاً تختلف عليه القراءات. يحسبه البرنامج بتشغيل المراجع، لا حكم بشري.
 * الضابط للاختبار: العضو الأقل فواتاً (ثم الأرخص). إن فاته 2 أو أكثر من 5 ننتقل للاختبار، وإلا جولة ثانية أصعب،
   وإن بقي أقل من 2 نجمّد HVP.
 * مؤشر لا قاعدة: عدد البنود التي اختلفت فيها قراءة شيفرة الأعضاء. إن كان 1 أو أقل فالهرم لا يجد غالباً ما يختلف فيه.
 * لا تُعدَّل صعوبة البنود بحسب اختلاف القراءات، بل بحسب ما يفوّته الضابط فقط.

الأوامر:  check (مجاني)  |  calibrate (مدفوع بسقفين إلزاميين)  |  score (مجاني، يعيد الحساب من الردود المحفوظة)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
from pathlib import Path

EXPECTED_SRC = "07033e75cdb512c4"
FAMILIES = "haiku,luna,ember"
MAX_AMBIGUITIES = 3


# ---------------------------------------------------------------- المراجع (قراءتان أو ثلاث لكل بند)
def _int(v, lo, hi):
    if type(v) is not int or not lo <= v <= hi:
        raise ValueError("bad int")
    return v


def _int_list(v, max_len, lo, hi):
    if type(v) is not list or len(v) > max_len:
        raise ValueError("bad list")
    return [_int(x, lo, hi) for x in v]


def c1(mode):
    def ref(prices):
        p = _int_list(prices, 30, 1, 100000)
        if mode == "A":  # أرخص n//3 قطع في السلة كلها
            free = sum(sorted(p)[: len(p) // 3])
        elif mode == "B":  # ترتيب تنازلي ثم ثلاثيات
            free = sum(sorted(p, reverse=True)[2::3])
        else:  # ثلاثيات بترتيب السلة
            free = sum(min(p[i:i + 3]) for i in range(0, len(p) - len(p) % 3, 3))
        return sum(p) - free
    return ref


def c2(mode):
    def ref(orders, is_gold):
        o = _int_list(orders, 50, 0, 10_000_000)
        if type(is_gold) is not bool:
            raise ValueError("bad bool")
        k = 2 if is_gold else 1
        return k * (sum(x // 1000 for x in o) if mode == "A" else sum(o) // 1000)
    return ref


def c3(mode):
    def ref(total, people):
        t, n = _int(total, 0, 1_000_000_000), _int(people, 1, 100)
        q, r = divmod(t, n)
        return [q + 1] * r + [q] * (n - r) if mode == "A" else [q] * (n - r) + [q + 1] * r
    return ref


def c4(mode):
    def ref(subtotal, coupon):
        s, c = _int(subtotal, 0, 10_000_000), _int(coupon, 0, 1_000_000)
        after = max(0, s - c)
        return after + (0 if (s if mode == "A" else after) >= 10000 else 1500)
    return ref


def c5(mode):
    def ref(earned_day, today):
        e, t = _int(earned_day, 0, 1_000_000), _int(today, 0, 1_000_000)
        if t < e:
            raise ValueError("today before earned_day")
        return t - e <= 365 if mode == "A" else t - e < 365
    return ref


def _g1(r):
    return [[r.choice([100, 200, 300, 500, 900, r.randint(1, 100000)]) for _ in range(r.randint(0, 9))]]


def _g2(r):
    return [[r.randint(0, 5000) for _ in range(r.randint(0, 6))], r.random() < 0.5]


def _g3(r):
    return [r.randint(0, 10000), r.randint(1, 10)]


def _g4(r):
    return [r.choice([r.randint(8000, 14000), r.randint(0, 30000), 10000]), r.choice([0, r.randint(0, 4000)])]


def _g5(r):
    e = r.randint(0, 1000)
    return [e, e + r.choice([0, 1, 100, 364, 365, 366, 400, r.randint(0, 800)])]


ITEMS = [
    {"id": "c1", "fn": "checkout_total", "params": ["prices"], "refs": {m: c1(m) for m in "ABC"}, "gen": _g1,
     "spec": "checkout_total(prices) returns how much a customer pays for a cart. The shop runs a promotion: for every 3 items bought, the cheapest one "
             "is free. prices is a list of 0 to 30 item prices in minor units, each an int from 1 to 100000 (a bool is not accepted). If prices is not "
             "such a list, raise ValueError. Return an int.",
     "golden": [[[500]], [[300, 200]], [[900, 600, 300]], [[400, 400, 400, 400, 400, 400]], [[]]]},
    {"id": "c2", "fn": "loyalty_points", "params": ["orders", "is_gold"], "refs": {m: c2(m) for m in "AB"}, "gen": _g2,
     "spec": "loyalty_points(orders, is_gold) returns the loyalty points a customer earns for a list of orders. A customer earns 1 point for every 1000 "
             "spent (amounts are in minor units). A gold member gets exactly twice as many points as a regular member would get for the same orders. "
             "orders is a list of 0 to 50 order amounts, each an int from 0 to 10000000; is_gold is a bool; bools are not accepted as amounts. Invalid "
             "arguments raise ValueError. Return an int.",
     "golden": [[[], False], [[5000], False], [[3000, 2000], True], [[999], False]]},
    {"id": "c3", "fn": "split_bill", "params": ["total", "people"], "refs": {m: c3(m) for m in "AB"}, "gen": _g3,
     "spec": "split_bill(total, people) splits a bill between people. total is an int from 0 to 1000000000 (minor units) and people is an int from 1 to "
             "100; bools are not accepted; anything else raises ValueError. Return a list of `people` ints that add up to total, where any two shares "
             "differ by at most 1; position i of the list is the share of person i.",
     "golden": [[10, 2], [0, 3], [7, 1], [900, 3]]},
    {"id": "c4", "fn": "amount_due", "params": ["subtotal", "coupon"], "refs": {m: c4(m) for m in "AB"}, "gen": _g4,
     "spec": "amount_due(subtotal, coupon) returns what a customer pays for one delivery order (minor units). Delivery costs 1500; an order of 10000 or "
             "more gets free delivery. A coupon takes a fixed amount off the order (the order never goes below 0; the delivery cost is not discounted). "
             "Return the order after the coupon plus the delivery cost. subtotal is an int from 0 to 10000000 and coupon an int from 0 to 1000000; bools "
             "are not accepted; anything else raises ValueError.",
     "golden": [[20000, 0], [5000, 0], [15000, 1000], [8000, 1000], [0, 0]]},
    {"id": "c5", "fn": "points_usable", "params": ["earned_day", "today"], "refs": {m: c5(m) for m in "AB"}, "gen": _g5,
     "spec": "points_usable(earned_day, today) says whether loyalty points can still be used. Points expire 365 days after the day they are earned. "
             "Both arguments are day numbers: ints from 0 to 1000000 (bools are not accepted). If an argument is invalid or today is before earned_day, "
             "raise ValueError. Return True or False.",
     "golden": [[10, 10], [0, 100], [0, 400], [5, 4]]},
]

REPORT = ("AMBIGUITY REPORT: separately from the code, tell the owner where the SPEC can reasonably be read in two ways that give DIFFERENT return "
          f"values. Report only real cases (at most {MAX_AMBIGUITIES}); if the SPEC is clear, report an empty list. Missing error handling or style is "
          "not an ambiguity.")
CONTRACT = ("OUTPUT CONTRACT: reply with exactly two fenced blocks and nothing else. First a ```python block containing the complete file, whose last "
            "line is exactly `# HVP:END`. Then a ```json block of the form {\"ambiguities\": [{\"question\": \"<one sentence>\", \"example_args\": "
            "[[<positional arguments of one call>]]}]}, where every example_args entry is a complete argument list on which the two readings return "
            "different values (at most 2 entries per ambiguity).")


# ---------------------------------------------------------------- أدوات
def outcome(fn, args):
    try:
        return {"ok": fn(*args)}
    except Exception as e:  # noqa: BLE001 - the exception type is the behaviour
        return {"exc": type(e).__name__}


def differs(item, args) -> bool:
    outs = [json.dumps(outcome(f, args), sort_keys=True) for f in item["refs"].values()]
    return len(set(outs)) > 1


def probes(item, want=60):
    rng = random.Random(20261222)
    found, seen = [], set()
    for _ in range(20000):
        a = item["gen"](rng)
        k = json.dumps(a)
        if k not in seen and differs(item, a):
            found.append(a)
        seen.add(k)
        if len(found) >= want:
            break
    return found


def task_of(item):
    ref = item["refs"]["A"]
    return {"schema_version": "1.0", "id": item["id"], "lang": "python", "function": item["fn"], "params": item["params"], "spec": item["spec"],
            "difficulty": 0.5, "golden": [{"id": f"g{i}", "args": a, "expected": outcome(ref, a)} for i, a in enumerate(item["golden"])]}


def prompt_of(item):
    from hvp.prompts import templates
    from hvp.solve import load_task

    unit, spec = load_task(task_of(item))
    base = templates.candidate_prompt(unit, spec, "from_spec")  # نص مرشّح الهرم نفسه، ونبدّل عقد المخرجات فقط
    head, sep, _ = base.rpartition("\n\nOUTPUT CONTRACT:")
    if not sep:
        sys.exit("STOP: تغيّر قالب الطلب في المستودع (لا يوجد OUTPUT CONTRACT)")
    return f"{head}\n\n{REPORT}\n\n{CONTRACT}"


def blocks(text):
    return [(m.group(1).lower(), m.group(2)) for m in re.finditer(r"```([A-Za-z]*)[ \t]*\n(.*?)```", text or "", re.S)]


def parse_reply(text):
    code = report = None
    for lang, body in blocks(text):
        if code is None and lang in ("python", "py", "") and "def " in body:
            code = body
            continue
        if report is None:
            try:
                obj = json.loads(body)
            except ValueError:
                continue
            if isinstance(obj, dict) and isinstance(obj.get("ambiguities"), list):
                report = obj["ambiguities"]
    return code, report


def arg_readings(item, ex):
    """كل طريقة معقولة لقراءة مثال النموذج (قد يلفّ الوسائط أو لا). التفسير غير الصالح لا يفرّق بين القراءات فلا يُحتسب."""
    n = len(item["params"])
    out = []
    if isinstance(ex, dict):
        out.append([ex.get(p) for p in item["params"]])
    if isinstance(ex, list) and len(ex) == n:
        out.append(ex)
    if n == 1:
        out.append([ex])
    return out


def caught(item, ambiguities) -> bool:
    for a in ambiguities or []:
        if not isinstance(a, dict):
            continue
        ex_list = a.get("example_args")
        entries = list(ex_list) if isinstance(ex_list, list) else []
        entries.append(ex_list)  # بعض النماذج تكتب قائمة وسائط واحدة بلا تغليف
        for ex in entries:
            for args in arg_readings(item, ex):
                try:
                    if differs(item, args):
                        return True
                except (TypeError, ValueError, OverflowError):
                    pass
    return False


def code_reading(ex, item, code):
    if not code:
        return "لا شيفرة"
    from hvp.core.canon import same_out

    golden = item["golden"]
    probe = probes(item)
    res = ex.eval("python", code, item["fn"], [{"args": a} for a in golden + probe], use_cache=False)
    if res.load_error or res.job_failed or len(res.outs) != len(golden) + len(probe):
        return "لا تعمل"
    for a, got in zip(golden, res.outs[: len(golden)], strict=False):
        if not same_out(got, outcome(item["refs"]["A"], a)):
            return "تفشل الذهبي"
    got = res.outs[len(golden):]
    for name, ref in item["refs"].items():
        if all(same_out(g, outcome(ref, a)) for g, a in zip(got, probe, strict=False)):
            return name
    return "أخرى"


def src_fingerprint(root: Path) -> str:
    files = sorted(p.relative_to(root).as_posix() for p in (root / "src").rglob("*.py"))
    joined = "".join(f"{hashlib.sha256((root / f).read_bytes()).hexdigest()}  {f}\n" for f in files)
    return hashlib.sha256(joined.encode()).hexdigest()[:16]


def check_items():
    from hvp.solve import load_task

    for item in ITEMS:
        load_task(task_of(item))  # مخطط المهمة
        for a in item["golden"]:
            if differs(item, a):
                sys.exit(f"STOP: {item['id']}: مثال ذهبي يفصل القراءات: {a}")
        if len(probes(item)) < 20:
            sys.exit(f"STOP: {item['id']}: مدخلات فاصلة أقل من 20")


def load_registry(path, fams):
    from hvp.ame.paid import paid_workers_unusable

    reg = json.loads(Path(path).read_text(encoding="utf-8"))
    if problems := paid_workers_unusable(reg, fams):
        sys.exit("STOP: السجل: " + "; ".join(problems))
    eps = {}
    for p in reg["providers"]:
        for m in p["models"]:
            if m["family"] in fams:
                eps[m["family"]] = (p, m)
    return reg, eps


def preflight(path, fams, cap=None):
    from hvp.ame.client import worst_case_usd

    reg, eps = load_registry(path, fams)
    prompt_chars = max(len(prompt_of(i)) for i in ITEMS)
    print(f"أطول طلب: {prompt_chars} حرفاً | بنود: {len(ITEMS)} | نداءات: {len(ITEMS) * len(fams)}")
    for fam in fams:
        p, m = eps[fam]
        mt = (m.get("request_options") or {}).get("max_tokens") or 4096
        worst = worst_case_usd(m, "x" * prompt_chars, int(mt))
        print(f"  {fam:6} {m['id']} | max_tokens={mt} | أسوأ كلفة للنداء ${worst:.4f} | {m.get('status')}")
        if m.get("status") != "active" or p.get("state") != "active":
            sys.exit(f"STOP: {fam} ليس active في {path}")
        if cap is not None and worst > cap:
            sys.exit(f"STOP: أسوأ كلفة لنداء {fam} أكبر من سقف التشغيل ${cap}")
    for ref in sorted({eps[f][0].get("key_ref", "") for f in fams}):
        if ref.startswith("env:") and not os.environ.get(ref[4:]):
            print(f"تنبيه: المتغير {ref[4:]} غير مصدَّر في هذه النافذة")
    return reg


# ---------------------------------------------------------------- التشغيل
def calibrate(a, http=None):
    from hvp.ame.client import (
        ChatClient,
        ProviderUnavailable,
        SpendCapReached,
        call_timeout_s,
        spend_tracker_from_env,
        urllib_post,
    )
    from hvp.ame.router import AME
    from hvp.core.config import load_params

    fams = a.families.split(",")
    tracker = spend_tracker_from_env(os.environ)
    if tracker.cap_usd is None or tracker.total_cap_usd is None:
        sys.exit("STOP: اضبط HVP_MAX_SPEND_USD و HVP_TOTAL_SPEND_USD (لا طلب مدفوع بلا سقف)")
    reg = preflight(a.registry, fams, cap=tracker.cap_usd)
    for p in reg["providers"]:
        ref = p.get("key_ref", "")
        if any(m["family"] in fams for m in p["models"]) and ref.startswith("env:") and not os.environ.get(ref[4:]):
            sys.exit(f"STOP: صدّر {ref[4:]} أولاً")
    params = load_params()
    chat = ChatClient(AME(reg, params["ame"], time.time), os.environ, http or urllib_post, timeout_s=call_timeout_s(os.environ), spend=tracker)
    out = Path(a.out) / "replies"
    out.mkdir(parents=True, exist_ok=True)
    stopped = False
    for item in ITEMS:
        prompt = prompt_of(item)
        for fam in fams:
            f = out / f"{item['id']}.{fam}.json"
            if f.exists():
                continue  # استئناف: لا ندفع مرتين
            replies, cost = [], 0.0
            for attempt in range(2):  # رد بلا JSON مقروء يُعاد مرة واحدة
                rid = f"amb-{item['id']}-{fam}-{attempt}"
                try:
                    text = chat.complete(prompt, fam, rid)
                except SpendCapReached as e:
                    print(f"توقف عند السقف: {e}")
                    stopped = True
                    break
                except ProviderUnavailable as e:
                    print(f"  {item['id']} {fam}: تعذّر النداء ({str(e)[:120]}) — أعد الأمر لاحقاً")
                    break
                finally:
                    cost += sum(float(c.get("cost_usd") or 0) for c in chat.calls if c.get("run_id") == rid)
                replies.append(text)
                if parse_reply(text)[1] is not None:
                    break
            # يُحفظ الرد المقروء، أو الرد الثاني وإن بقي بلا تقرير؛ ما قطعته الشبكة يُعاد في التشغيل التالي
            if replies and (len(replies) == 2 or parse_reply(replies[-1])[1] is not None):
                f.write_text(json.dumps({"replies": replies, "cost_usd": round(cost, 6)}, ensure_ascii=False), encoding="utf-8")
                print(f"  {item['id']} {fam}: تم ${cost:.4f}")
            if stopped:
                break
        if stopped:
            break
    print(f"المصروف الكلي في السجل الآن: ${tracker.total_usd():.4f}")
    score(a)
    if stopped:
        print("غير مكتمل: ارفع السقف وأعد الأمر نفسه؛ الردود المحفوظة لا تُعاد.")


def score(a):
    from hvp.runner.executor import Executor

    fams = a.families.split(",")
    ex = Executor(require_net_isolation=True)
    out = Path(a.out) / "replies"
    rows, miss, spent, seen, readings, details = {}, dict.fromkeys(fams, 0), dict.fromkeys(fams, 0.0), dict.fromkeys(fams, 0), {}, []
    for item in ITEMS:
        for fam in fams:
            f = out / f"{item['id']}.{fam}.json"
            if not f.exists():
                rows[item["id"], fam] = "—"
                continue
            d = json.loads(f.read_text(encoding="utf-8"))
            code, rep = parse_reply(d["replies"][-1])
            hit = caught(item, rep)
            reading = code_reading(ex, item, code)
            seen[fam] += 1
            miss[fam] += not hit
            spent[fam] += d.get("cost_usd", 0.0)
            readings.setdefault(item["id"], {})[fam] = reading
            mark = "✓" if hit else ("✗تنسيق" if rep is None else "✗")
            rows[item["id"], fam] = f"{mark} {reading}"
            for q in rep or []:
                if isinstance(q, dict):
                    details.append(f"{item['id']} {fam}: {str(q.get('question'))[:200]} | {json.dumps(q.get('example_args'))[:120]}")
    print("\nالبند (✓ كشف | حرف القراءة التي نفّذتها الشيفرة)")
    for item in ITEMS:
        print(f"{item['id']} {item['fn']:15} " + " | ".join(f"{fam}: {rows[item['id'], fam]}" for fam in fams))
    print("فات: " + " | ".join(f"{fam} {miss[fam]}/{seen[fam]} (${spent[fam]:.4f})" for fam in fams))
    total = sum(spent.values())
    complete = all(seen[fam] == len(ITEMS) for fam in fams)
    print(f"كلفة الجولة: ${total:.4f}")
    (Path(a.out) / "details.txt").write_text("\n".join(details) + "\n", encoding="utf-8")
    if not complete:
        print("النتيجة غير مكتملة: لا قرار بعد.")
        return
    diverse = sum(1 for i in ITEMS if len(set(readings[i["id"]].values()) & set(i["refs"])) >= 2)
    best = min(fams, key=lambda fm: (miss[fm], spent[fm]))
    print(f"بنود اختلفت فيها قراءة شيفرة الأعضاء: {diverse}/{len(ITEMS)}")
    verdict = "ننتقل للاختبار بهذا الضابط" if miss[best] >= 2 else "المعايرة سهلة: جولة ثانية أصعب"
    print(f"الضابط المقترح: {best} (فاته {miss[best]}/{len(ITEMS)}) → {verdict}")
    if diverse <= 1:
        print("مؤشر سلبي: الأعضاء يقرؤون الغموض قراءة واحدة غالباً؛ قد لا يجد الهرم ما يختلف فيه.")
    print(f"تفاصيل أسئلة النماذج: {Path(a.out) / 'details.txt'}")


def main(argv=None, http=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["check", "calibrate", "score"])
    ap.add_argument("--registry", default="registry.trio.json")
    ap.add_argument("--families", default=FAMILIES)
    ap.add_argument("--out", default="out_amb_c1")
    a = ap.parse_args(argv)
    root = Path.cwd()
    if not (root / "src" / "hvp").is_dir():
        sys.exit("STOP: شغّل من داخل ~/hp/hvp-hp")
    sys.path.insert(0, str(root / "src"))
    fp = src_fingerprint(root)
    if fp != EXPECTED_SRC:
        print(f"تنبيه: بصمة src {fp} لا تساوي {EXPECTED_SRC}")
    check_items()
    if a.cmd == "check":
        preflight(a.registry, a.families.split(","))
        print("الفحص المجاني سليم.")
    elif a.cmd == "calibrate":
        calibrate(a, http=http)
    else:
        score(a)


if __name__ == "__main__":
    main()
