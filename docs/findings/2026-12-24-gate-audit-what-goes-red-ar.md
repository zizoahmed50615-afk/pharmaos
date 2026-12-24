# تدقيق البوابات: هل تصير البوابة حمراء عندما يُكسر موضوعها؟

**المستودع:** `zizoahmed50615-afk/pharmaos` · **الفرع:** `feat/enterprise-transformation`
**الـsha المدقَّق:** `61b0a99737945b39e26b8f3766d191bbb3936162` (آخر ما قرأته واجهة GitHub للفرع الساعة 20:33 بتوقيت القاهرة، 24 ديسمبر 2026؛ الفرع يتحرك، وهذا هو ما دقّقته)
**الطريقة:** نسخة كاملة من الشجرة على القرص، ثم لكل بوابة: تُشغَّل على الشجرة النظيفة ويُسجَّل رمز خروجها، ثم تُزرع مخالفة صغرى **داخل موضوعها**، ثم تُشغَّل مرة أخرى. لا شيء كُتب إلى المستودع الحقيقي، ولا شيء أُصلح.

**قاعدة واحدة حكمت العمل:** زرعة خارج موضوع البوابة لا تُثبت شيئًا. كثير من البوابات صارت خضراء في المحاولة الأولى لأن الزرعة لم تكن في موضوعها، وقد أُعيدت بصيغة صحيحة. هذا التمييز هو الفرق بين «البوابة لا تعمل» و«أنا زرعت الشيء الخطأ».

---

## 1. من أين جاءت القائمة

| المصدر | العدد |
|---|---|
| مصفوفة `GATES` في `apps/web/scripts/gate.mjs` (المشغّل) | **113** |
| سكربتات `check:*` في `apps/web/package.json` | 121 (منها 110 داخل المصفوفة، و11 خارجها) |
| بوابات يشغّلها الوركفلو ولا تعرفها المصفوفة | 5 (`check:all`, `check:announced-errors`, `check:hidden-overlay`, `check:populations`, `check:upgrade-path`) |
| سكربتات `check-*.mjs` في `tools/design-rules` | 75 تقريبًا |
| سكربتات `scripts/check-*.mjs` في الجذر | 7 |
| ملفات الوركفلو | 7 |

**المجموعة المدقَّقة هي 113 بوابة المشغّل**، لأنها المجموعة التي يعتبرها المشروع «سجلّه». وما خرج عنها مذكور في القسم 6.

---

## 2. الحالة الأساسية على الشجرة النظيفة (قبل أي زرعة)

تشغيل كل بوابة بأمرها الخاص، من داخل `apps/web`:

| النتيجة | العدد |
|---|---|
| خضراء (0) | **62** |
| حمراء أصلًا (1) | **17** |
| ممتنعة (78): لا حزمة، لا Python 3.12، لا mypy | **20** |
| رافضة/لم تُقس (2) | 7 |
| غير منطبقة (69) | 4 |
| انتهت مهلتها (124) | 2 |

**هذا أول ما يجب أن يُقال:** سبع عشرة بوابة حمراء على الشجرة النظيفة لا تستطيع أن تميّز أحمر جديدًا من أحمر قديم. وكل «السويت خضراء» يُقال في ظلها هو كلام عن 96 بوابة لا 113.

---

## 3. جدول البوابات التي أُثبت أنها تصير حمراء

كل سطر: البوابة · ما تدّعيه · المخالفة المزروعة · مخرجات البوابة نفسها · الحكم.

| # | البوابة | ما تدّعيه | المخالفة المزروعة | مخرجاتها | الحكم |
|---|---|---|---|---|---|
| 1 | `check:colour` | لا لون حرفي في المصدر فوق الراتشيت | `style={{color:"#ff0000"}}` في مكوّن جديد | `✖ … gained 1 literal colour (now 1, ratchet 0)` | أحمر ✔ |
| 2 | `check:direction` | لا اتجاه فيزيائي (`ml-4`, `text-left`) | `className="ml-4 pl-2 text-left"` | `✖ … gained 3 physical direction hits` | أحمر ✔ |
| 3 | `check:conflict-markers` | لا علامة تعارض دمج في الشجرة | `<<<<<<< HEAD` في `README.md` | `FAIL … README.md contains a merge-conflict marker` | أحمر ✔ |
| 4 | `check:date-inputs` | لا `<input type="date">` بلا `DateField` | `<input type="date" />` | `FAIL: use @pharmaos/ui DateField …` | أحمر ✔ |
| 5 | `check:option-labels` | كل `<option value="">` يأخذ نصه من مفتاح | `<option value="">Alpha</option>` | `FAIL 1 new literal option label(s); 0 allowed` | أحمر ✔ |
| 6 | `check:primitives` | لا جدول خام بدل `DataTable` | `<table><thead><tr><th>…` | `A shared primitive re-implemented per page:` | أحمر ✔ |
| 7 | `check:focus` | لا `focus:outline-none` بلا حلقة | `<input className="focus:outline-none border" />` | خروج 1 | أحمر ✔ |
| 8 | `check:enum-in-dom` | لا enum خام في شاشة | `<span>{sale.status}</span>` | خروج 1 | أحمر ✔ |
| 9 | `check:controls` | حدّ العنصر يستخدم توكن control، والـ`Stat` يأخذ المال كمال | حذف `border-border-control` من `packages/ui/src/button.tsx` | `button.tsx:30: a control's resting border resolves to the decorative token` | أحمر ✔ |
| 10 | `check:money` | لا طباعة مبلغ خام في موضع نص | `<span>{invoice.total}</span>` | `✖ … gained 1 bare money render(s)` | أحمر ✔ |
| 11 | `check:dateformat` | التاريخ يُبنى في مكان واحد | `new Date().toISOString().slice(0,10)` | `a date composed by slicing an ISO string instead of the shared formatter` | أحمر ✔ |
| 12 | `check:numeral-system` | أرقام غربية فقط | «١٢٣» في قيمة عربية | `FAIL 1 finding(s)` | أحمر ✔ |
| 13 | `check:arabic-units` | لا وحدة ملتصقة بعدد | `{count} علبة` | خروج 1 | أحمر ✔ |
| 14 | `check:calc-spacing` | لا `calc()` بلا مسافات حول المعامل | `w-[calc(1rem+2px)]` | `1 calc() value(s) will be dropped by CSS` | أحمر ✔ |
| 15 | `check:i18n` | كل مفتاح موجود في القاموسين | حذف مفتاح من القاموس الإنجليزي | خروج 1 | أحمر ✔ |
| 16 | `check:dynamic-keys` | لا مفتاح مُركّب بلا سجل | ``t(`errors.${code}`)`` | `99 key(s) … in 37 of 192 file(s)` (كان 98 في 36) | أحمر ✔ |
| 17 | `check:text-guards` | خمس بوابات نصية | عربية داخل مدخل إنجليزي | `3/5 gates passed - failing: G1, G3` | أحمر ✔ |
| 18 | `check:harness-parses` | كل وحدة harness تُحلَّل | كسر نحوي في وحدة | `FAIL 1 of 196 harness module(s) do not parse` | أحمر ✔ |
| 19 | `check:tables` | رأس الجدول بعدد خلايا الجسم | رأس بخليتين وجسم بخلية | `FAIL: a table header row must have one cell per body cell` | أحمر ✔ |
| 20 | `check:permission-callsites` | كل رمز صلاحية في موقع نداء موجود في السجل | `hasPermission("zz.unknown.code")` | خروج 1 | أحمر ✔ |
| 21 | `check:migration-versions` | لا هجرتان بنفس رقم النسخة | نسخ ملف هجرة | `REFUSING: 2 migrations share the version …` | أحمر ✔ |
| 22 | `check:route-coverage` | كل مسار له صفحة harness أو مُعلَن | مسار جديد بلا صفحة | `✖ 1 route(s) are in neither column` | أحمر ✔ |
| 23 | `check:leading` | `line-height` للنص العربي ≥ 1.45 | `.zz { line-height: 1.05 }` | `FAIL: Arabic body text needs line-height >= 1.45` | أحمر ✔ |
| 24 | `check:title-facts` | `title` ليس النسخة الوحيدة من الحقيقة | `title={t("zz.only_copy")}` | `title-facts: 3, the ratchet allows 2` | أحمر ✔ |
| 25 | `check:fields` | كل `<Label>` يسمّي عنصره | `<Label>Name</Label><Input />` | `FAIL: a visible label must name its control` | أحمر ✔ |
| 26 | `check:hidden-facts` | خلية تختفي تحت `sm` لها نسخة هاتف في صفها | `<td className="max-sm:hidden">` بلا شقيق | `✖ … has no sm:hidden sibling and no phone component` | أحمر ✔ |
| 27 | `check:bidi-isolation` | رقم داخل نص RTL يحتاج عزلًا | `{typed} / {max}` | `✖ … gained 1 unisolated numeric run(s)` | أحمر ✔ |
| 28 | `check:copy-register` | لا سجلين لغويين في سلسلة واحدة | «تعذر الحفظ، جرّب تاني» | `✖ copy register: 1 finding(s)` | أحمر ✔ |
| 29 | `check:states` | كل شاشة تجلب لها ثلاث حالات، والقائمة المفلترة فراغان | صفحة `useQuery` + حقل بحث + صفوف بمفتاح فراغ واحد | `✖ … gained 3 finding(s) … missing-empty-filtered` | أحمر ✔ |
| 30 | `check:migration-immutability` | لا تعديل على هجرة بعد إنشائها | إضافة `SELECT 1;` ثم commit | `✖ … edited after it was created: 1 edit(s) against 0 recorded` | أحمر ✔ |

| 31 | `check:printed-equals-compared` | الرقم المطبوع هو الرقم المقارَن | دالة تطبع `ratio.toFixed(2)` وتقارن `ratio < 4.5` | `1 measurement(s) printed rounded but compared raw` | أحمر ✔ |
| 32 | `check:packaged-trust` | الحزمة تحمل مفتاح البائع، ولا مفتاح نملكه داخلها | تفريغ `VENDOR_LICENSE_PUBLIC_KEYS` إلى `{}` | `the trust set is empty, so this build can verify no licence at all` | أحمر ✔ |
| 33 | `check:perm-coverage` | كل رمز صلاحية له كلمة في القاموسين، وكل كلمة لها رمز | إضافة `'zz.planted': ALL_ROLES` | `code with no perm.* word: zz.planted` | أحمر ✔ |
| 34 | `check:models-match-migrations` | الـORM والهجرات يتفقان | عمود `Mapped` جديد في نموذج `medications` | `medications: on the model and created by no migration - zz_planted_column` | أحمر ✔ |
| 35 | `check:design` | ميزانية القيم الخامّة في أسماء الفئات | فئات `w-[237px] p-[13px] mt-[9px]` | `✖ raw-value-budget 42 measured in 18 files (budget 39 in 17)` | أحمر ✔ |
| 36 | `check:lock-matches-manifest` | كل تبعية في البيان موجودة في القفل بالنسخة نفسها | حذف `fastapi` من `requirements.lock` | `fastapi: declared in pyproject.toml, absent from requirements.lock` | أحمر ✔ |
| 37 | `check:theme-tokens` | لا توكن يعرّفه breakpoint ويعيد تعريفه بلوك theme | `--radius-card` في `@media` وفي `[data-theme="dark"]` | `1 token(s) a theme block would win over a breakpoint` | أحمر ✔ |

**النتيجة: 37 بوابة أُثبت أنها تصير حمراء على موضوعها.**

---

## 4. البوابات التي بقيت خضراء: ما الذي تقيسه فعلًا

كل واحدة من هذه أُعيدت بعد زرعة أولى خضراء. الحكم فيها ليس «معطّلة» بل «لم أُثبتها بعد»، ومع كل واحدة السبب وما تحتاجه زرعتها:

| البوابة | الزرعة التي بقيت خضراء | لماذا | ما تحتاجه لتُختبر |
|---|---|---|---|
| `check:states` | صفحة بلا `useQuery` | موضوعها «وحدة تجلب»؛ صفحة ثابتة خارج الموضوع (معلن في رأسها) | أُعيدت بصفحة `useQuery` فصارت حمراء ✔ |
| `check:label-parentheticals` | قيمة بين قوسين في `app.tagline` | مجموعتها هي نصوص `label` في `<Stat>/<KpiCard>` لا القاموس كله | زرعة في خانة `label` لـ`Stat` بقوس قابل للكسر |
| `check:error-chrome` | صفحة تُرجع `<div>Something failed</div>` | «عنصر خطأ» عنده شكل معروف؛ `div` عادي ليس منه | إرجاع مكوّن الخطأ نفسه كبديل للصفحة كلها |
| `check:cause-arms` | تعديل نصي في `recovery.py` | لم أجد النمط الذي يقرأه (لم تُطبَّق الزرعة) | إضافة سبب رفض على الخادم بلا مقابل في الشاشة |
| `check:body-attr` | قراءة `body.zz_planted_attribute` | الزرعة لم تُطبَّق على معالج له نموذج جسم | حقل يُقرأ من الجسم وغير موجود في نموذج pydantic |
| `check:state-copy-literals` | جملة عربية في ملف حالة | العدد ارتفع (1612→1613) ولم تُعدّ «جديدة» | يحتاج فهم تصنيف «جملة كاملة» مقابل «جزء» |
| `check:three-states` | صفحة تُرجع خطأً كامل الـrender | شكل الصفحة لا يطابق ما يتعرّف عليه | صفحة بتبويبات تُرجع عنصر الخطأ قبل شريط التبويبات |

**درس متكرر:** في ست من هذه، الزرعة الأولى لم تكن في الموضوع. البوابة كانت محقّة وأنا كنت مخطئًا في تحديد موضوعها. هذا نفسه يوضّح لماذا «بوابة لم تصر حمراء بعد» ليست حكمًا حتى تُقرأ موضوعها.

---

## 5. البوابات التي تعذّر اختبارها

### 5.1 السبع عشرة الحمراء على الشجرة النظيفة — تصنيفها

| البوابة | السبب | التصنيف |
|---|---|---|
| `typecheck`, `lint`, `check:tokens`, `check:escapes`, `check:jsx-comment-text`, `check:token-params`, `check:token-params-proves` | لا `node_modules` هنا (`eslint`, `typescript`, `espree` غير موجودة) | **بيئي**: أحمر لأنها لم تعمل، لا لأن الشجرة معطوبة |
| `check:web-tests`, `check:api-tests`, `check:licence-activation`, `check:api-types` | لا vitest، ولا Python 3.12/mypy | **بيئي** |
| `check:build`, `check:rehearsal-key`, `check:bundle-fresh`, `check:used-font`, `check:tabs`, `check:pos-round1`, `check:failure-states`, `check:shell-under-500` | تحتاج حزمة مبنية أو متصفحًا | **بيئي** |
| `check:rescued` | `NEW migrations 1 finding(s) above the ceiling` | **عيب حقيقي**: قاعدة كُسرت أول مرة |
| `check:nested-reads` | `47 unguarded nested read(s), the ratchet allows 40` | **عيب حقيقي**: سبعة جديدة فوق السقف |
| `check:fixture-money` | `grouped money in a fixture: 2` | **عيب حقيقي** في تركيبات الاختبار |
| `check:below-fold` | `home.counting.expiring: MISSING - the selector matches nothing` | **إمّا عيب حقيقي أو إعلان قديم** — يحتاج حزمة لينفصل الأمر |

الخلاصة: **13 من 17 أحمرها بيئي** (أحمر لأنها لم تعمل)، و**3 عيوب حقيقية**، و**1 غير محسوم**. وهذا يعني أن العدد الحقيقي للبوابات التي «تعمل وتشهد» على هذه الشجرة أقل من 96 بكثير.

### 5.2 العشرون الممتنعة (78)

كلها تقول «لم أقس»: لا حزمة في `/tmp/harness/dist`، لا Python 3.12، لا mypy، لا `.next/BUILD_ID`. وهي الأعمق في هذه القائمة: البوابة الممتنعة أعمى دائم بالضبط كالمرض الذي جاء هذا التدقيق من أجله، لكنها تمتنع بهدوء كافٍ ليسمّيها السجل «not measured» ويمضي. ما تحتاجه كل واحدة معروف ومكتوب في مخرجاتها (`Run render.mjs`, `PHARMAOS_API_PYTHON`, `fetch-depth: 0`) — والسؤال الذي يقرّر غدًا: هل هذا الشيء متاح على مشغّل المستخدم أم لا. البوابة التي لا تستطيع أن تعمل حيث تعمل ليست بوابة، بل سطر في قائمة.

### 5.3 الرافضة (2) وغير المنطبقة (69) والمهلة (124)

- `check:overflow`, `check:dialog-reach`, `check:api-contract`, `check:weights` → رفضت القياس (2) لسبب معلن، وهذا سلوك صحيح.
- `check:coarse-frames`, `check:frame-pairs`, `check:pack-provenance`, `check:pack-verifier` → غير منطبقة (69) لعدم وجود حزم تصوير على هذا الجهاز.
- `check:text`, `check:nested-interactive` → انتهت مهلتها (124) بعد 40 ثانية؛ لم أستطع الحكم عليها.

---

## 6. عيوب في السجل نفسه، لا في البوابات

هذه وجدتها وأنا أُعدّ المجموعة، وهي بنفس شكل العيب المتكرر:

1. **الهيدر يقول 100 والمصفوفة تحمل 113.** الهيدر في أعلى `gate.mjs` يعلن «100 gates in this array»، والمصفوفة أدناه فيها 113. ثلاثة عشر بوابة أُضيفت ولم يُحدَّث الهيدر.
2. **البوابة التي تشهد للسجل لا تفحص الهيدر.** `node apps/web/scripts/register-header.mjs --check` يخرج بـ **1** ويقول إن الهيدر لا يطابق السجل — ومع ذلك `check:manifest` (البوابة المسؤولة عن السجل) يخرج بـ **0** ولا يستدعي هذا الفحص أصلًا. التعليق في `gate.mjs` يقول إن `check-gate-manifest` يستدعيه؛ وهو لا يستدعيه. أي أن «السجل يشهد لنفسه» غير صحيح.
3. **66 من 113 لا يشغّلها أي جهاز.** هذا رقم `check:manifest` نفسه: `66 of the runner's 113 run on no machine (ceiling 66)`. أي أن 58% من السجل لا يشغّله مشغّل ولا وركفلو.
4. **11 سكربت `check:*` خارج المصفوفة** (`check:table-columns`, `check:frame-height`, `check:numerals`, `check:cash-movements`, `check:announced-errors`, `check:hidden-overlay`, `check:populations`, `check:upgrade-path`, `check:text:plant`, `check:icons:update`, `check:all`) — لا يدققها أي شيء، وهذا هو نفس العيب على مستوى أعلى.
5. **5 بوابات يشغّلها الوركفلو ولا تعرفها المصفوفة** — تعمل، لكن السجل لا يعرف عنها شيئًا، فلا أحد يعرف إن كانت حمراء.

---

## 7. ما لم يُنجز بعد

- 6 بوابات في القسم 4 تحتاج زرعة صحيحة داخل موضوعها: `check:label-parentheticals` (زرعتُها في مكوّن جديد وفي القاموس فلم تُقرأ)، `check:error-chrome`, `check:three-states`, `check:state-copy-literals`, `check:cause-arms`, `check:body-attr`.
- 3 بوابات تحتاج بيئة كاملة لتُقاس أصلًا (`typecheck`, `lint`, `test`).
- `check:text` و`check:nested-interactive` تحتاجان مدة أطول من 40 ثانية.
- لم أُصلح شيئًا. كل ما هنا قابل لإعادة التنفيذ: الزرعات محفوظة كسكربتات، والشجرة تُستعاد بـ`git checkout -- .`.
