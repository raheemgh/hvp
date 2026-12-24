"""Run every local check and write docs/VALIDATION_REPORT.md (Arabic) + reports/validation.json. Usage: python tools/validation_report.py"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV = {"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/local/bin:/usr/bin:/bin"}


def run(cmd: list[str], timeout: int = 1200) -> tuple[int, str, float]:
    t0 = time.time()
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, env={**ENV}, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr), time.time() - t0


def main() -> int:
    res: dict[str, object] = {"date": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"), "python": sys.version.split()[0]}
    rows: list[tuple[str, str, str]] = []

    rc, out, dt = run(["ruff", "check", "src", "tests", "tools"])
    rows.append(("ruff (E,F,W,I,B,UP)", "نجح" if rc == 0 else "فشل", out.strip().splitlines()[-1]))
    rc2, out2, _ = run(["mypy", "src"])
    rows.append(("mypy", "نجح" if rc2 == 0 else "فشل", out2.strip().splitlines()[-1]))
    rc3, out3, _ = run([sys.executable, "tools/validate_spec.py"])
    rows.append(("تحقق المواصفات (مخططات/أمثلة/معاملات/مراجع/MANIFEST)", "نجح" if rc3 == 0 else "فشل", out3.strip().splitlines()[0]))
    cov = ROOT / "reports" / "coverage.json"
    rc4, out4, dt4 = run([sys.executable, "-m", "pytest", "-q", "--ignore=tests/test_sandbox_security.py", "--cov=hvp", f"--cov-report=json:{cov}", "-p", "no:cacheprovider", "-o", "addopts="])
    m = re.search(r"(\d+) passed", out4)
    rows.append(("pytest (وحدة + تكامل + محاكاة)", "نجح" if rc4 == 0 else "فشل", f"{m.group(1) if m else '?'} اختباراً في {dt4:.0f} ثانية"))
    rc5, out5, dt5 = run([sys.executable, "-m", "pytest", "-q", "tests/test_sandbox_security.py", "-p", "no:cacheprovider", "-o", "addopts="])
    m5 = re.search(r"(\d+) passed", out5)
    rows.append(("مجموعة العزل المعادية (الصندوق المحلي)", "نجح" if rc5 == 0 else "فشل", f"{m5.group(1) if m5 else '?'} اختباراً في {dt5:.0f} ثانية"))

    per_file: dict[str, tuple[int, int]] = {}
    c = json.loads(cov.read_text())
    core_n = core_c = 0
    for f, d in c["files"].items():
        s = d["summary"]
        per_file[f] = (s["num_statements"], s["covered_lines"])
        if "/sim/" not in f and not f.endswith("py_runner.py"):
            core_n += s["num_statements"]
            core_c += s["covered_lines"]
    res["coverage_core_pct"] = round(100 * core_c / core_n, 1)
    res["checks"] = rows
    (ROOT / "reports" / "validation.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))

    md = ["# تقرير التحقق المحلي (v1.2)\n", f"*تاريخ التشغيل: {res['date']} — Python {res['python']} — يُولَّد آلياً بـ `python tools/validation_report.py`*\n",
          "| الفحص | النتيجة | التفاصيل |", "|---|---|---|", *[f"| {a} | {b} | {c_} |" for a, b, c_ in rows], "",
          f"**التغطية (الكود الإنتاجي، دون محاكاة ودون `py_runner.py` الذي يعمل داخل الصندوق ولا يمكن قياسه):** {res['coverage_core_pct']}%\n",
          "## التغطية لكل ملف\n", "| الملف | عبارات | مغطاة | % |", "|---|---|---|---|"]
    for f, (n, cv) in sorted(per_file.items()):
        md.append(f"| `{f}` | {n} | {cv} | {100 * cv / n:.0f}% |" if n else f"| `{f}` | 0 | 0 | - |")
    md += ["", "## ما تغطيه الاختبارات", "",
           "- **النواة:** حتمية التجزئة القانونية، المسارات الآمنة (تطابق مخطط JSON)، سجل متسلسل يكشف التعديل والحذف وإعادة الترتيب وقطع الذيل، حجب الأسرار، رفض المفاتيح المجهولة وقيم الإعدادات المتناقضة، وأكثر من 30 اختبار طفرات سلبية على أمثلة المخططات.",
           "- **الصندوق المحلي (معادٍ):** حلقة لانهائية، قنبلة ذاكرة، ناتج ضخم، ملء القرص، قنبلة تفرّع، محاولة اتصال شبكي، تسريب البيئة، تشغيل بصلاحيات مخفضة، عزل بين المهام، مسارات خبيثة، قراءة خارج مساحة العمل، رابط رمزي، وسلوك JavaScript (بلا require/process).",
           "- **المرحلة الثانية:** كل بوابة، جدول الاختيار التفاضلي، oracle-suspect (بما فيه الخطأ المترابط)، سلّم الإصلاح وتغيير العائلة، قصّ المخرجات، الميزانية، الاختبارات المتذبذبة، الوحدات المجمّدة، JavaScript من البداية للنهاية.",
           "- **المرحلة الثالثة:** قيم المخاطر الدقيقة، عيب v1.1 المقيس، الإعدادات المعايَرة، جدول الأحكام، وفحص عشوائي لثوابت الحكم.",
           "- **البرومبتات:** الحتمية، تحصين الحقن (كتل بيانات معنونة بالمحتوى)، منع التسريب، الحجب، سقوف الحجم، وكل نقطة قطع ممكنة لرد مقطوع، و1500 سلسلة عشوائية للمحلّلات.",
           "- **التجربة نفسها:** سلامة البيانات (لا تسرب بين الاختبارات المخفية وبيانات الاختلاف)، مطابقة النواتج المخزنة لتنفيذ مستقل، ارتباط الأخطاء الفعلي، وحتمية النتائج بين عمليتين ببذور تجزئة مختلفة.", "",
           "## ما لا تغطيه", "",
           "- لا نماذج حقيقية ولا شبكة ولا WSL2: انظر `docs/KNOWN_LIMITS.md`.",
           "- الصندوق المحلي لا يمنع قراءة الملفات (يكشفها فقط عبر حارس في Python)."]
    (ROOT / "docs" / "VALIDATION_REPORT.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(f"{a}: {b} - {c_}" for a, b, c_ in rows), "\ncore coverage", res["coverage_core_pct"])
    return 0 if all(b == "نجح" for _, b, _ in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
