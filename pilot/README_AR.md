# التشغيل خطوة بخطوة — التشكيلة A (كله مجاني)

> التشكيلتان B وC (مفكّر مدفوع) قوالب فارغة فقط (`pilot/registry.paid.example.json` و`pilot/arms.example.json`). لا تلمسهما الآن.
> **الأوامر كلها داخل Ubuntu على WSL2** (ليس PowerShell).

## 0) جهّز الملفات
- نزّل `hvp-v1.2.zip` من المحادثة إلى ويندوز (يُفضَّل من نافذة المحادثة على الحاسوب).
- من Ubuntu انسخه إلى بيتك (غيّر اسم المستخدم): `cp /mnt/c/Users/اسمك/Downloads/hvp-v1.2.zip ~/`

## 1) التثبيت (مرة واحدة)
```bash
sudo apt update && sudo apt install -y python3-venv python3-pip nodejs unzip util-linux
cd ~ && unzip -q hvp-v1.2.zip && cd hvp
python3 -m venv .venv && . .venv/bin/activate
pip install -e . pytest
```

## 2) فحص سريع أن كل شيء سليم (دقيقة واحدة)
```bash
python -m pytest -q -o addopts="" tests/test_core.py tests/test_pilot_pack.py tests/test_catalog_probe_pilot.py
unshare -rn -- sh -c 'cat /proc/net/dev | wc -l'      # يجب أن يطبع 3
```
- إن طبع غير 3 أو أعطى خطأ فعزل الشبكة غير متاح: أضف `--allow-no-netns` لأوامر `pilot` أدناه، **وشغّل التجربة في مستخدم/توزيعة بلا ملفات حساسة** (الكود المولَّد بالنماذج يُنفَّذ بصلاحياتك).

## 3) مفاتيح مجانية (3 إلى 5 منصات تكفي)
ابدأ بهذه لأنها أوسع حصصاً وأكثرها تنوعاً في عائلات النماذج:
| المنصة | لماذا | متغير البيئة |
|---|---|---|
| NVIDIA NIM | 10,000 طلب/يوم و40/دقيقة، عائلات كثيرة (nemotron, llama, gemma, mistral, gpt-oss) | `NVIDIA_API_KEY` |
| Groq | 1,000 طلب/يوم، سريع (gpt-oss, qwen) | `GROQ_API_KEY` |
| Google Gemini | 1,500 طلب/يوم لـflash | `GEMINI_API_KEY` |
| Mistral | ~60 طلب/دقيقة (عائلة mistral) | `MISTRAL_API_KEY` |
| Kilo, OVH | **بلا مفتاح** (200 طلب/ساعة، و2 طلب/دقيقة) | — |

(OpenRouter المجاني 50 طلباً يومياً لكل نموذج: اتركه للنهاية.) الشروط تتغير: راجع قائمة المستودع قبل التسجيل.
```bash
export NVIDIA_API_KEY=...  GROQ_API_KEY=...  GEMINI_API_KEY=...  MISTRAL_API_KEY=...
```
المفاتيح تبقى في هذه النافذة فقط (لا تُكتب في ملف). الصندوق يشغّل الكود المولَّد ببيئة نظيفة لا ترى المفاتيح.

## 4) السجل ثم الفحص الحي
```bash
python -m hvp.cli registry build --out registry.free.json --only nvidia,groq,gemini,mistral,kilo,ovh
python -m hvp.cli probe --registry registry.free.json --out registry.free.probed.json --max-per-provider 3
```
- `build` يطبع ملاحظات كل منصة (أي رابط عدّلتُه، أي شرط يخص الخصوصية).
- `probe` يطبع جدولاً: ما نجح (`active`) وما فشل (`disabled`) **وسبب الفشل** (404 = اسم نموذج خاطئ، 401 = مفتاح خاطئ، `output contract` = النموذج لا يلتزم بصيغة الرد).
- هذا أهم حاجز: أرسل لي الجدول إن ظهرت أخطاء غريبة.

## 5) الأسعار (المجاني = صفر)
```bash
python -m hvp.cli pilot prices --registry registry.free.probed.json --out pilot/prices.json
```

## 6) إعداد الأذرع تلقائياً من نتيجة الفحص + تجربة دخان على 3 مهام
```bash
python -m hvp.cli pilot arms --registry registry.free.probed.json --out pilot/arms.smoke.json --repeats 1 --tasks split_bill,paginate,slots_overlap
python -m hvp.cli pilot run --config pilot/arms.smoke.json --out pilot_smoke/
cat pilot_smoke/report.md
```
تطبع الأذرع الأربعة: `A0` (محاولة واحدة) · `A1` (حلقة اختبار وإصلاح) · `A2` (3 عائلات + تصويت) · `A3` (الهرم الكامل). دخان = نحو 3 مهام × 4 أذرع ≈ 60–100 نداء.

## 7) التجربة الكاملة (بعد نجاح الدخان)
```bash
python -m hvp.cli pilot arms --registry registry.free.probed.json --out pilot/arms.json --repeats 3
python -m hvp.cli pilot run --config pilot/arms.json --out pilot_out/ && cat pilot_out/report.md
```
≈ 900 نداء؛ المشغّل ينتظر ويعيد المحاولة عند نفاد الحصة، فقد تستغرق ساعات (اتركها تعمل).

## 8) قراءة النتيجة
1. **النجاح** على الاختبارات المخفية، و**الفشل الصامت** (خاطئ ولم يُعلَّم).
2. **تكلفة الحل الصحيح** (صفر في المجاني؛ لذا انظر الوقت والنداءات).
3. **المقارنة المزدوجة** (z): لا تستنتج من |z| < 2. كرّر في أيام مختلفة.
4. «أخطاء تشغيل» = حصص/شبكة لا أخطاء نموذج.

## تنبيهات
- المنصات المجانية قد تسجّل المدخلات أو تدرّب عليها: **المهام الاثنتا عشرة عامة؛ لا ترفع بيانات عميل**. بعضها يمنع الاستخدام التجاري: هذه تجربة تقييم.
- 12 مهمة صغيرة نقية: الأرقام تقيس الآلية على هذا النوع من المهام فقط.
- منصة وجدتَها ولم أضعها؟ أرسل اسمها ورابط وثائقها ليضاف إلى الفهرس بصورة صحيحة (انظر `docs/KNOWN_LIMITS.md`).
