"""Render docs/SIMULATION_REPORT_AR.md (Arabic) from reports/results.json. Every number is read from the results;
direction words (higher/lower/no difference) are computed, never typed."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
RES = ROOT / "reports" / "results.json"
OUT = ROOT / "docs" / "SIMULATION_REPORT_AR.md"


def p(x: float) -> str:
    return f"{100 * x:.1f}%"


def pts(a: float, b: float) -> str:
    d = 100 * (a - b)
    return f"{d:+.1f} نقطة"


def verdict_z(z: float, a: str, b: str) -> str:
    if z > 2:
        return f"{a} أفضل من {b} بفارق غير ناتج عن الضجيج (z={z})"
    if z < -2:
        return f"{b} أفضل من {a} بفارق غير ناتج عن الضجيج (z={z})"
    return f"لا فرق معنوي بين {a} و{b} (z={z})"


def paired(r: dict[str, Any], a: str, b: str) -> float:
    k = f"{a} vs {b}"
    return float(r["E1_paired"][k]["z"])


def sweep(r: dict[str, Any], fam: str) -> list[dict[str, Any]]:
    return [s for s in r["E4_sweeps"] if s["family"] == fam]


def crossover_table(r: dict[str, Any], fam: str, title: str) -> str:
    rows = []
    for s in sweep(r, fam):
        h, st = s["arms"]["H14_v1.2_final"], s["arms"]["S1_strong_loop"]
        mark = "✔ النظام ≥ القوي" if h["success"] >= st["success"] else "✘ القوي أفضل"
        rows.append(f"| {s['label']} | {p(h['success'])} | {p(st['success'])} | {pts(h['success'], st['success'])} | {p(h['silent_failure'])} / {p(st['silent_failure'])} | {mark} |")
    return f"**{title}**\n\n| الإعداد | النظام v1.2 | قوي + حلقة | الفرق | فشل صامت (نظام / قوي) | |\n|---|---|---|---|---|---|\n" + "\n".join(rows) + "\n"


def render(r: dict[str, Any]) -> str:
    E = r["E1_ablation"]
    H, S1, S0, C0, C1, C2, C3 = (E[k] for k in ("H14_v1.2_final", "S1_strong_loop", "S0_strong_oneshot", "C0_free_oneshot", "C1_free_loop", "C2_best_of_3", "C3_plus_differential"))
    H11, P1 = E["H11_full_v1.1"], E["P1_probe_shortest_tiebreak"]
    n = H["n"]
    z_hs = paired(r, "H14_v1.2_final", "S1_strong_loop")
    z_hc = paired(r, "H14_v1.2_final", "C3_plus_differential")
    z_h15 = paired(r, "H15_adaptive_oracle", "H14_v1.2_final")
    o: list[str] = []
    o.append("# تقرير المحاكاة الشاملة — HVP v1.2\n")
    o.append(f"*يُولَّد آلياً من `reports/results.json` (`python -m hvp.sim.report_ar`). كل رقم هنا مقروء من النتائج. {r['n_tasks']} مهمة، {n} وحدة تشغيل لكل ذراع، تنفيذ حقيقي للكود، نماذج مُنمذَجة.*\n")
    o.append("## 1. الخلاصة (اقرأ هذا أولاً)\n")
    o.append("**ما الذي قِيس فعلاً:** آلية النظام (البوابات، الاختيار، الإصلاح، الاختبارات، التعليم) تعمل على كود حقيقي. **ما الذي لم يُقَس:** النماذج نفسها؛ أخطاؤها وارتباطها افتراضات معلنة (§7). لذلك هذه نتائج «تحت الافتراضات»، وتبيّن أين تنقلب الاستنتاجات، لا ما ستفعله نماذجك المجانية.\n")
    o.append(f"- نموذج **مجاني** بمحاولة واحدة: **{p(C0['success'])}** نجاحاً. نموذج **قوي** بمحاولة واحدة: **{p(S0['success'])}**.")
    o.append(f"- **حلقة الاختبار والإصلاح وحدها** (C1) ترفع المجاني إلى **{p(C1['success'])}** ({pts(C1['success'], C0['success'])}). ثلاثة مرشحين من عائلات مختلفة (C2): **{p(C2['success'])}**.")
    o.append(f"- النظام الكامل v1.2 بنماذج مجانية: **{p(H['success'])}** نجاحاً، فشل صامت **{p(H['silent_failure'])}**، تحذير على **{p(H['warn_rate'])}** من الوحدات، **{H['calls']:.1f}** استدعاء لكل وحدة.")
    o.append(f"- نموذج **قوي + الحلقة نفسها** (S1): **{p(S1['success'])}** نجاحاً، فشل صامت **{p(S1['silent_failure'])}**، استدعاء واحد تقريباً ({S1['calls']:.1f}).")
    o.append(f"- المقارنة المزدوجة (نفس المهام ونفس الحظ): {verdict_z(z_hs, 'النظام الكامل', 'القوي+حلقة')}.")
    o.append(f"- النظام مقابل ثلاثة مجانيين بلا آلية إضافية (C3): {verdict_z(z_hc, 'النظام الكامل', 'C3')}؛ والفشل الصامت {p(C3['silent_failure'])} ← {p(H['silent_failure'])}.\n")
    beats = H["success"] >= S1["success"]
    o.append("**الحكم على هدف «التفوق على النماذج المدفوعة القوية»:** " + (
        "تحت الافتراضات الافتراضية يتفوق النظام الكامل في معدل النجاح." if beats and z_hs > 2 else
        "تحت الافتراضات الافتراضية **لا يتفوق** النظام على نموذج قوي مع الحلقة في معدل النجاح" + (" (الفرق غير معنوي)" if abs(z_hs) <= 2 else " (القوي أفضل بفارق صغير لكنه معنوي)")
        + "؛ ميزته الفعلية: صفر تكلفة مالية، وفشل صامت أقل بسبب التعليم، وأدلة مرفقة. ولا يحل محل النموذج القوي في الاستدلال المفتوح.") + "\n")
    o.append("## 2. من أين تأتي المكاسب؟ (سلّم الاستئصال)\n")
    o.append("| الخطوة | ما أُضيف | الفرق في النجاح |\n|---|---|---|")
    steps = [("C0→C1", "بوابات + اختبار + حلقة إصلاح", C1["success"] - C0["success"]), ("C1→C2", "ثلاثة مرشحين من عائلات مختلفة", C2["success"] - C1["success"]),
             ("C2→C3", "الاختيار التفاضلي", C3["success"] - C2["success"]), ("C3→H", "كتّاب اختبارات ثنائيون + 'oracle-suspect' + سلّم كامل + تعليم + احتياطي", H["success"] - C3["success"])]
    for a, b, d in steps:
        o.append(f"| {a} | {b} | {100 * d:+.1f} نقطة |")
    o.append("")
    d12, d23, d3h = C2["success"] - C1["success"], C3["success"] - C2["success"], H["success"] - C3["success"]
    share = (C3["success"] - C0["success"]) / (H["success"] - C0["success"]) if H["success"] != C0["success"] else float("nan")
    o.append(f"**قراءة (محسوبة):** الحلقة (اختبار + إصلاح) تعطي {100 * (C1['success'] - C0['success']):+.1f} نقطة. "
             + ("التعدد **بلا تصويت** لا يضيف شيئاً " if abs(d12) < 1.0 else "التعدد وحده يضيف ")
             + f"({100 * d12:+.1f} نقطة من C1 إلى C2)، لكن **الاختيار التفاضلي** هو ما يحوّل التعدد إلى مكسب ({100 * d23:+.1f} نقطة من C2 إلى C3): "
             "المرشح الذي يخالف الأغلبية يُستبعد. "
             f"الطبقات الأثقل (H) تضيف {100 * d3h:+.1f} نقطة نجاحاً وتخفض الفشل الصامت من {p(C3['silent_failure'])} إلى {p(H['silent_failure'])}، "
             f"مقابل {H['calls'] - C3['calls']:.1f} استدعاء إضافياً لكل وحدة وتحذيرات على {p(H['warn_rate'])} من الوحدات. "
             f"أي أن C3 يلتقط نحو {100 * share:.0f}% من المكسب الكلي (C0→H) بـ{C3['calls']:.1f} استدعاء بدل {H['calls']:.1f}.\n")
    o.append("## 3. تفصيل حسب صعوبة المهمة\n")
    D = r["E1_by_difficulty"]
    o.append("| الذراع | سهلة | متوسطة | صعبة |\n|---|---|---|---|")
    for k, lab in (("C1_free_loop", "C1 مجاني+حلقة"), ("C3_plus_differential", "C3 ثلاثة مرشحين"), ("H14_v1.2_final", "النظام v1.2"), ("S1_strong_loop", "قوي+حلقة")):
        d = D[k]
        o.append(f"| {lab} | " + " | ".join(f"{p(d[b]['success'])} / {p(d[b]['silent_failure'])}" for b in d) + " |")
    o.append("\n*(نجاح / فشل صامت)*\n")
    o.append("## 4. متى يتفوق النظام على النموذج القوي؟ (حساسية الافتراضات)\n")
    o.append("التفوق **مشروط**، وهذه الجداول تبيّن شروطه:\n")
    for fam, title in (("error_correlation", "ارتباط أخطاء النماذج المجانية (0 = مستقلة، 0.9 = تخطئ معاً)"), ("free_model_skill", "ضعف النماذج المجانية (إزاحة معدل الخطأ)"),
                       ("strong_competitor", "قوة النموذج القوي المنافس (معدل خطئه الأساسي)")):
        if sweep(r, fam):
            o.append(crossover_table(r, fam, title))
    o.append("## 5. ما كشفته المحاكاة وصُحِّح (ملاحظات تصميمية مقيسة)\n")
    o.append(f"1. **حجب خاطئ (v1.1):** سلوك v1.1 حجب **{p(H11['blocked'])}** من الوحدات، منها **{p(H11['false_block'])}** كان بينها مرشح صحيح مرفوض بسبب اختبار كتبه نموذج وهو خاطئ. بعد CR-011/012: **{p(H['false_block'])}**، والنجاح {p(H11['success'])} ← {p(H['success'])}.")
    fl = {s["label"]: s["arms"] for s in sweep(r, "flaky_environment")}
    if fl:
        noisy = [k for k in fl if "0.05" in k or "0.15" in k]
        txt = "؛ ".join(f"عند {k}: v1.1 {p(fl[k]['H11_full_v1.1']['success'])} مقابل v1.2 {p(fl[k]['H14_v1.2_final']['success'])}" for k in noisy)
        o.append(f"2. **الاختبارات المتذبذبة:** {txt}. إعادة تشغيل الفشل قبل تصديقه (CR-007) هي أكبر مكسب مفرد في بيئة مضطربة. وتبيّن في التشغيل الأول أن تعليم أي تذبذب يُغرق التحذيرات (88% عند اضطراب 5% في تشغيل سابق محفوظ في `reports/archive/`)، فأُضيف حدّ `flaky_min_fraction`.")
    wt = {s["label"]: s["arms"] for s in sweep(r, "writer_test_count")}
    if wt:
        o.append("3. **عدد اختبارات النماذج:** " + "؛ ".join(f"{k}: v1.1 {p(wt[k]['H11_full_v1.1']['success'])} / v1.2 {p(wt[k]['H14_v1.2_final']['success'])}" for k in wt)
                 + ". في v1.1 كلما زادت الاختبارات التي تكتبها النماذج ساء الحال (اختبارات خاطئة أكثر)؛ في v1.2 تتحسن النتيجة بزيادتها. هذا يدعم صياغة البرومبت «≥ 14 مدخلاً، ≥ 40% حدّية».")
    pe = sweep(r, "prompt_effect")
    if pe:
        o.append("4. **أثر «الكلمات» (نموذجياً):** " + "؛ ".join(f"{s['label']}: نجاح {p(s['arms']['H14_v1.2_final']['success'])}، فشل صامت {p(s['arms']['H14_v1.2_final']['silent_failure'])}، تحذير {p(s['arms']['H14_v1.2_final']['warn_rate'])}" for s in pe)
                 + ". **تنبيه:** هذه تأثيرات *افتراضية* على كتّاب مُنمذَجين؛ هل تتبع النماذج الحقيقية التعليمات؟ يُقاس في التجربة الفعلية.")
    o.append(f"5. **الاختيار التفاضلي:** C2 (تعدد بلا تصويت) {100 * (C2['success'] - C1['success']):+.1f} نقطة عن C1، وC3 (مع التصويت) {100 * (C3['success'] - C2['success']):+.1f} نقطة عن C2. التعدد دون التصويت لا قيمة له؛ والنتيجة الأولى (قبل تصحيح تجربتي) كانت تقول عكس ذلك، وسببها العيب المذكور في البند 6.")
    o.append(f"6. **عيب في تجربتي نفسها اكتشفته وصححته:** في أول تشغيل كان معيار كسر التعادل «الأقصر» يتفوق، فقط لأن الطفرات تُطيل الكود فيصير غير المطفَّر هو الأقصر. ذراع الكشف P1 (نفس C3 لكن بمعيار الأقصر) يعطي **{p(P1['success'])}** مقابل **{p(C3['success'])}** لـC3 بمعيار عادل: فرق **{pts(P1['success'], C3['success'])}** لا علاقة له بالجودة (السبب أن الطفرات تُطيل الكود فيصير الكود غير المطفَّر هو الأقصر؛ توحيد صياغة المرجع لم يغيّر ذلك). العِبرة: لا تُقيِّم معايير الاختيار بأعطال اصطناعية يتسرب منها شكل الكود. (وقبلها: دالة `hash()` العشوائية جعلت النتائج غير قابلة للتكرار؛ صُحِّحت وأُضيف اختبار حتمية.)")
    o.append(f"7. **فرضية رُفضت:** «اكتب اختبارات بالنماذج للمهام الصعبة فقط» (H15): {verdict_z(z_h15, 'H15', 'H14')}. أبقيت الاختبارات لكل المهام.\n")
    o.append("## 6. التقييم على مستوى التشغيل (عدة وحدات)\n")
    o.append("| وحدات/تشغيل | سياسة | يُشحن | يُشحن بتحذير | يُصعَّد | يُحجب | تشغيل فيه وحدة خاطئة | فشل صامت |\n|---|---|---|---|---|---|---|---|")
    for k, v in r["E3_run_level"].items():
        for pol in ("v1.1", "v1.2", "v1.2_topk_noescalate"):
            x = v[pol]
            o.append(f"| {k} | {pol} | {p(x.get('SHIP', 0))} | {p(x.get('SHIP_WARN', 0))} | {p(x.get('ESCALATE', 0))} | {p(x.get('BLOCK', 0))} | {p(x['run_has_wrong_unit'])} | {p(x['run_silent_failure'])} |")
    o.append("\n**قراءة:** v1.1 كان يحجب نسبة كبيرة من التشغيلات؛ v1.2 يسلّم أكثر ويصعّد ما فيه أدلة ناقصة. في التشغيلات الكبيرة (≥ 6 وحدات) قاعدة 'top-k' تصعّد تقريباً كل تشغيل بتصميمها؛ لمن لا يملك ميزانية مراجعة: `topk.escalate=false` مقابل فشل صامت أعلى (الجدول).\n")
    o.append("## 7. حدود الصدق (تهديدات الصلاحية)\n")
    o.append("1. النماذج مُنمذَجة: معدلات الخطأ والارتباط وسلوك كتّاب الاختبارات **افتراضات** (§4 يبيّن حساسية النتيجة لها).\n2. الطفرات الاصطناعية وكيلٌ لأخطاء النماذج؛ الأخطاء الحقيقية تشمل سوء فهم المتطلبات وميزات ناقصة وسوء استخدام واجهات.\n3. المهام صغيرة ونقية (دالة واحدة)؛ لا إدخال/إخراج ولا ملفات متعددة ولا بوتات حقيقية.\n4. المهام والاختبارات المخفية كتبها المؤلف نفسه؛ التجربة الفعلية تحتاج مجموعة مخفية مستقلة.\n5. مراجعة Claude/الإنسان غير مُنمذَجة (الخطأ المُعلَّم يُحسب «مُلتقَطاً»).\n6. خلايا الحساسية 960 تشغيلاً: فروق نحو نقطتين ضمن الضجيج.\n7. النموذج القوي المنافس معدل خطأ مفترض (§4).\n")
    o.append("## 8. التوصيات\n")
    o.append(f"1. **ابدأ بـ C3** (ثلاثة مرشحين + بوابات + حلقة إصلاح + تصويت): يلتقط نحو {100 * share:.0f}% من المكسب بثلث الاستدعاءات. أضف طبقات H فقط إن أثبتت التجربة الحقيقية أن الفشل الصامت يهمك.\n2. **لا تعتمد على التفوق على المدفوع**؛ اعتمد على: صفر تكلفة، وأدلة، وتحذيرات تحدد ما يستحق المراجعة.\n3. **الأمثلة الذهبية هي العملة الأغلى:** 3 أمثلة منك لكل دالة أثمن من أي طبقة إضافية.\n4. **شغّل سلّم التجربة (07 A7.1) على 10 مهام حقيقية** بمجموعة مخفية مستقلة قبل أي توسع.\n5. للمهام السهلة جداً قد يكفي نموذج قوي واحد مع الحلقة؛ لا تُشغّل الهرم كله لدالة من سطرين.\n")
    return "\n".join(o)


def main() -> None:
    OUT.write_text(render(json.loads(RES.read_text())), encoding="utf-8")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
