# تقرير التحقق المحلي (v1.2)

*تاريخ التشغيل: 2026-10-26 07:45 UTC — Python 3.12.3 — يُولَّد آلياً بـ `python tools/validation_report.py`*

| الفحص | النتيجة | التفاصيل |
|---|---|---|
| ruff (E,F,W,I,B,UP) | نجح | All checks passed! |
| mypy | نجح | Success: no issues found in 49 source files |
| تحقق المواصفات (مخططات/أمثلة/معاملات/مراجع/MANIFEST) | نجح | schemas=17 examples=14 patterns=7 parameters=90 status=90 doc_refs=43 manifest_files=52 |
| pytest (وحدة + تكامل + محاكاة) | نجح | 289 اختباراً في 164 ثانية |
| مجموعة العزل المعادية (الصندوق المحلي) | نجح | 36 اختباراً في 11 ثانية |

**التغطية (الكود الإنتاجي، دون محاكاة ودون `py_runner.py` الذي يعمل داخل الصندوق ولا يمكن قياسه):** 93.5%

## التغطية لكل ملف

| الملف | عبارات | مغطاة | % |
|---|---|---|---|
| `src/hvp/__init__.py` | 1 | 1 | 100% |
| `src/hvp/ame/__init__.py` | 0 | 0 | - |
| `src/hvp/ame/catalog.py` | 70 | 67 | 96% |
| `src/hvp/ame/client.py` | 126 | 111 | 88% |
| `src/hvp/ame/diagnose.py` | 208 | 195 | 94% |
| `src/hvp/ame/gateway.py` | 257 | 239 | 93% |
| `src/hvp/ame/gateway_client.py` | 101 | 84 | 83% |
| `src/hvp/ame/keys.py` | 63 | 60 | 95% |
| `src/hvp/ame/probe.py` | 87 | 86 | 99% |
| `src/hvp/ame/router.py` | 259 | 251 | 97% |
| `src/hvp/cli.py` | 276 | 230 | 83% |
| `src/hvp/core/__init__.py` | 0 | 0 | - |
| `src/hvp/core/canon.py` | 29 | 28 | 97% |
| `src/hvp/core/config.py` | 55 | 53 | 96% |
| `src/hvp/core/envfile.py` | 45 | 45 | 100% |
| `src/hvp/core/ledger.py` | 58 | 55 | 95% |
| `src/hvp/core/redact.py` | 42 | 41 | 98% |
| `src/hvp/core/safepath.py` | 28 | 28 | 100% |
| `src/hvp/phase2/__init__.py` | 0 | 0 | - |
| `src/hvp/phase2/differential.py` | 55 | 55 | 100% |
| `src/hvp/phase2/gates.py` | 197 | 173 | 88% |
| `src/hvp/phase2/hardcode.py` | 49 | 48 | 98% |
| `src/hvp/phase2/llm_client.py` | 58 | 57 | 98% |
| `src/hvp/phase2/models.py` | 67 | 67 | 100% |
| `src/hvp/phase2/oracle.py` | 61 | 59 | 97% |
| `src/hvp/phase2/pipeline.py` | 310 | 306 | 99% |
| `src/hvp/phase3/__init__.py` | 0 | 0 | - |
| `src/hvp/phase3/risk.py` | 65 | 64 | 98% |
| `src/hvp/pilot.py` | 178 | 168 | 94% |
| `src/hvp/prompts/__init__.py` | 0 | 0 | - |
| `src/hvp/prompts/parse.py` | 99 | 97 | 98% |
| `src/hvp/prompts/templates.py` | 69 | 69 | 100% |
| `src/hvp/runner/__init__.py` | 0 | 0 | - |
| `src/hvp/runner/executor.py` | 69 | 63 | 91% |
| `src/hvp/runner/guard.py` | 86 | 74 | 86% |
| `src/hvp/runner/py_runner.py` | 93 | 0 | 0% |
| `src/hvp/runner/sandbox.py` | 142 | 121 | 85% |
| `src/hvp/sim/__init__.py` | 0 | 0 | - |
| `src/hvp/sim/analysis.py` | 92 | 69 | 75% |
| `src/hvp/sim/build_data.py` | 68 | 17 | 25% |
| `src/hvp/sim/faultinject.py` | 254 | 143 | 56% |
| `src/hvp/sim/mutate.py` | 47 | 47 | 100% |
| `src/hvp/sim/report.py` | 73 | 0 | 0% |
| `src/hvp/sim/report_ar.py` | 105 | 0 | 0% |
| `src/hvp/sim/run_experiments.py` | 114 | 0 | 0% |
| `src/hvp/sim/specs.py` | 1 | 0 | 0% |
| `src/hvp/sim/tasks.py` | 67 | 46 | 69% |
| `src/hvp/solve.py` | 146 | 139 | 95% |
| `src/hvp/tiers.py` | 73 | 73 | 100% |

## ما تغطيه الاختبارات

- **النواة:** حتمية التجزئة القانونية، المسارات الآمنة (تطابق مخطط JSON)، سجل متسلسل يكشف التعديل والحذف وإعادة الترتيب وقطع الذيل، حجب الأسرار، رفض المفاتيح المجهولة وقيم الإعدادات المتناقضة، وأكثر من 30 اختبار طفرات سلبية على أمثلة المخططات.
- **الصندوق المحلي (معادٍ):** حلقة لانهائية، قنبلة ذاكرة، ناتج ضخم، ملء القرص، قنبلة تفرّع، محاولة اتصال شبكي، تسريب البيئة، تشغيل بصلاحيات مخفضة، عزل بين المهام، مسارات خبيثة، قراءة خارج مساحة العمل، رابط رمزي، وسلوك JavaScript (بلا require/process).
- **المرحلة الثانية:** كل بوابة، جدول الاختيار التفاضلي، oracle-suspect (بما فيه الخطأ المترابط)، سلّم الإصلاح وتغيير العائلة، قصّ المخرجات، الميزانية، الاختبارات المتذبذبة، الوحدات المجمّدة، JavaScript من البداية للنهاية.
- **المرحلة الثالثة:** قيم المخاطر الدقيقة، عيب v1.1 المقيس، الإعدادات المعايَرة، جدول الأحكام، وفحص عشوائي لثوابت الحكم.
- **البرومبتات:** الحتمية، تحصين الحقن (كتل بيانات معنونة بالمحتوى)، منع التسريب، الحجب، سقوف الحجم، وكل نقطة قطع ممكنة لرد مقطوع، و1500 سلسلة عشوائية للمحلّلات.
- **التجربة نفسها:** سلامة البيانات (لا تسرب بين الاختبارات المخفية وبيانات الاختلاف)، مطابقة النواتج المخزنة لتنفيذ مستقل، ارتباط الأخطاء الفعلي، وحتمية النتائج بين عمليتين ببذور تجزئة مختلفة.

## ما لا تغطيه

- لا نماذج حقيقية ولا شبكة ولا WSL2: انظر `docs/KNOWN_LIMITS.md`.
- الصندوق المحلي لا يمنع قراءة الملفات (يكشفها فقط عبر حارس في Python).
