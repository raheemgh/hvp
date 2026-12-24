# BOLTANE-HARD2: ثلاث وحدات أصعب

الغرض: مهام برمجية وتفكير والتزام بمواصفة واضحة، **كل بند فيها منصوص عليه في النص** (لا بنود خفية)، لكن البنود كثيرة ومتفاعلة. الوحدات:
- `wa_chunk`: تقسيم رسالة طويلة إلى أجزاء مرقّمة `(i/n)` بحدّ طول، مع بحثين متداخلين (موضع القطع وعدد الأجزاء).
- `refund_alloc`: توزيع خصم على بنود الفاتورة بالباقي الأكبر، وضريبة بتقريب نصف لأعلى، ثم رد جزئي بالوحدة بقواعد دقيقة.
- `expr_eval`: مفسّر لغة تعبيرات صغيرة (أولويات، قسمة تقطع نحو الصفر، تقييم كسول، أخطاء صريحة).

الضمانات (يتحقق منها `tests/test_bench_hard2.py`): المرجع و`second_impl.py` (كتبته بطريقة مختلفة) يتفقان على آلاف المدخلات، و58 طفرة محقونة في المرجع تُقتل كلها بالحالات المخفية، والملفات المولَّدة مطابقة لبصماتها.

## الاستعمال (كل الأوامر من جذر المشروع)
```bash
python bench/boltane_hard2/build_bench.py                 # يعيد التوليد؛ لا يجب أن يتغير شيء
# أ) نموذج منفرد عبر API بنداء واحد (يُحفَظ الرد الخام):
python tools/ask_external.py --model meta/muse-ember --prompt bench/boltane_hard2/PROMPT_EXTERNAL.md \
   --out bench/boltane_hard2/answers/ember_1.txt --cap 0.08 --max-tokens 32000 --price-in 0.15 --price-out 0.60
# ب) نموذج كبير في تطبيق دردشة: انسخ PROMPT_EXTERNAL.md كاملاً في محادثة جديدة بلا أدوات، والصق الرد في ملف answers/<name>.txt
# ج) التقييم (بلا شبكة):
python bench/boltane_hard2/score_external.py bench/boltane_hard2/answers/ember_1.txt --name "Ember" --json bench/boltane_hard2/answers/ember_1.json
```
المعيار المجمَّد لتجربة الهرم: `docs/CRITERIA_HARD2_FROZEN.md`.
