# حزمة المركّبات (BOLTANE-COMP)

ست دوال مركّبة، كل منها يجمع 3 إلى 5 دوال من حزمة الطلبات (`bench/boltane_orders`) ويضيف قواعد جديدة متداخلة. الغاية: مهام غنية بالتفاصيل تُنفَّذ حرفياً (لا ألغاز). الحزمة الأصلية لم تُعدَّل.

| الدالة | مبنية من | القواعد الجديدة |
|---|---|---|
| `quote_v3` | `normalize_digits` و`parse_item_line` و`price_cart` و`delivery_fee_m` و`loyalty_points` | أرقام الكوبون الهندية، استبدال النقاط (≤ 20%)، عتبات الإعفاء للعضو (8000 / 12000) على الإجمالي بعد الاستبدال، تقريب نقدي لأقرب 50 |
| `intake_batch` | `dedupe_events` و`normalize_digits` و`parse_item_line` و`price_cart` | تطبيع المعرّفات قبل إزالة التكرار، سطر `coupon:`، حالات الأحداث وأولوياتها |
| `accept_order` | `is_open` و`next_open` و`delivery_fee` | الإغلاق القريب (14 دقيقة)، الرسوم بساعة الخدمة لا بساعة الطلب، خصم المؤجَّل |
| `slot_plan` | `dedupe_events` و`schedule_slots` و`merge_slots` | إزالة التكرار، مسار سريع `x-` بسعة 1، نوافذ الانشغال المقصوصة والمدموجة |
| `refund_quote` | `price_cart` و`delivery_fee` و`loyalty_points` | إعادة تقييم الكوبون على المتبقي، الرسوم تُعاد حسابها (قد تكون سالبة)، استرجاع النقاط |
| `hours_report` | `is_open` و`next_open` و`merge_slots` | تطبيع الساعات عبر منتصف الليل، أطول فترة إغلاق دورية |

المرجع `comp_reference.py` (الجزء الأول نسخة حرفية من مرجع الطلبات). المخفية: حالات حدّية + عشوائي بذرة ثابتة + **مدخلات وجدها البحث الموجَّه (P6)** بين المرجع وكل طفرة خطأ واقعي. لا مدخل مخفياً يدخل `extra_inputs`.

## الأوامر (كلها تبدأ بالسطر نفسه)

```bash
cd ~/hp/hvp-hp && . .venv/bin/activate
python bench/boltane_comp/build_comp.py --check          # هل الملفات على القرص تساوي ما يُولَّد؟ (يخرج 1 إن اختلفت)
```

**1) اختبار التحيز (مرة واحدة، مجاني).** المرجع والمواصفات كتبها نموذج من عائلة Claude، فقد يخفى فيها ما لا تلاحظه هذه العائلة. الصق `bench/boltane_comp/PROMPT_EXTERNAL.md` في نموذجين آخرين (Gemini وDeepSeek من الهاتف)، واحفظ كل رد في ملف، ثم:

```bash
cd ~/hp/hvp-hp && . .venv/bin/activate
python bench/boltane_comp/compare_external.py --answers gemini=gemini.txt deepseek=deepseek.txt --out bias_report.md --exclusions proposed_exclusions.json
```

الأصناف: `MODEL_ERROR` (نموذج واحد يخالف: خطؤه)، `REF_REVIEW` (نموذجان فأكثر يتفقان ضد المرجع: اقرأ الجملة التي تحسم، وصحّح المرجع أو النص)، `AMBIGUITY` (يختلفون بينهم: النص لا يحسم، وضّحه أو استبعد الحالة)، `REVIEW_SINGLE` (نموذج واحد فقط). بعد المراجعة احفظ الاستبعادات في `bench/boltane_comp/comp_exclusions.json` ثم أعد البناء (`build_comp.py`) وجمّد `BENCH_MANIFEST.json`. **لا تُجرِ تشغيلاً مدفوعاً قبل هذه الخطوة.**

**2) تشغيل الـ'pilot' على المركّبات كاملة** (أذرعك كما هي؛ يتغيّر المجلدان فقط):

```bash
cd ~/hp/hvp-hp && . .venv/bin/activate
python bench/boltane_comp/prepare_comp.py --work work_comp --arms-from arms.trio1.json --out arms.comp_whole.json --mode whole
python -m hvp.cli pilot run --config arms.comp_whole.json --out out_comp_whole --workers 1
```

**3) الذراع المفكَّك** (الدوال الفرعية ثم الربط): `--mode decomp` يجهّز 17 وحدة (11 دالة فرعية و6 وحدات ربط `<دالة>__glue`). وحدة الربط تحمل الدوال المساعِدة **شيفرةً معطاة** بين سطرين علّمين (لأن الـ'pipeline' لا يحقن شيفرة وحدة في أخرى). بعد التشغيل جمِّع ما سُلِّم وقِس المركّب:

```bash
cd ~/hp/hvp-hp && . .venv/bin/activate
python bench/boltane_comp/assemble_comp.py quote_v3 --from-run out_comp_decomp/A5_trio --rep 0 --score
```

`--sub NAME=reference` و`--glue reference` تأخذ المرجع مكان قطعة (للعزل: أي قطعة تكسر المركّب؟).

## ما لا تفعله الحزمة
لا تتصل بأي نموذج. كلفة التشغيل الحقيقي غير مقيسة بعد (انظر `HANDOFF_PHASE9_AR.md`).
