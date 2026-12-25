# تدقيق البوابات: هل تصير البوابة حمراء عندما يُكسر موضوعها؟

**أقوى ما وجدته الليلة وجدته في العدة نفسها، لا في بوابة:** `check:manifest` — البوابة التي وُجدت لتعرف أي بوابة لا يشغّلها أي جهاز — كانت تعرف بوابات خطوة CI بمطابقة أول كتلة `declared=(` في `ci.yml` ولا شيء غيرها. ومصفوفة بوابات التصميم تقع بعدها باثني عشر سطرًا، وتشغّل `check:money` و`check:contrast` و`check:format` و`check:tables` كل ليلة. فعدّت ثلاثًا وعشرين بوابة تعمل فعلًا ضمن «لا يشغّلها أحد»، وطبعت 66 كأنها حقيقة. **العدة التي وُجدت لكشف العدّ على مجموعة أضيق من اسمها كانت هي نفسها تعدّ على مجموعة أضيق من اسمها.** والرقم الصحيح 54. السؤال الذي يجب أن يُسأل لكل بوابة في هذه الوثيقة الآن: **ما مجموعتك، وكيف تعرف أنك قرأتها كلها؟**

**المستودع:** `zizoahmed50615-afk/pharmaos` · **الفرع:** `feat/enterprise-transformation`
**الـsha المدقَّق:** `61b0a99737945b39e26b8f3766d191bbb3936162` (آخر ما قرأته واجهة GitHub للفرع الساعة 20:33 بتوقيت القاهرة، 24 ديسمبر 2026؛ الفرع يتحرك، وهذا هو ما دقّقته)
**الطريقة:** نسخة كاملة من الشجرة على القرص، ثم لكل بوابة: تُشغَّل على الشجرة النظيفة ويُسجَّل رمز خروجها، ثم تُزرع مخالفة صغرى **داخل موضوعها**، ثم تُشغَّل مرة أخرى. لا شيء كُتب إلى المستودع الحقيقي، ولا شيء أُصلح.


**الدرس الذي وقعت فيه هذه الوثيقة نفسها، وهو أول ما يجب أن يقرأه من يثق بها:** البوابة `check:contrast` حُكم عليها هنا بأنها «لا تتحرك» بعد أن زُرعت مخالفة على `--ink-muted` فلم يتحرك أي زوج مُعلن. `--ink-muted` ليس توكنًا تسمّيه الأزواج؛ الأزواج تسمّي `--text-faint` وجاراتها. أي أن الزرعة كانت خارج موضوع البوابة، والحكم كان على الزرعة لا على البوابة. أُعيدت الزرعة على `--text-faint` فأصابت أربعة مواضع في السمتين وخرجت البوابة بـ1، وسُجّل ذلك في `tools/design-rules/gates-can-fail.json`. القاعدة التي حكمت التدقيق كلّه هي التي خالفتها الوثيقة في هذا السطر: **زرعة خارج موضوع البوابة لا تُثبت شيئًا، ولا تنفي شيئًا أيضًا.**

**الرقم الثاني، وهو الذي يقرّر قيمة الأول:** من 113 بوابة، **54** لا يشغّلها أي جهاز (صُحّح في 24 ديسمبر من 66، انظر القسم 8)، و**59** تعمل على جهاز ما. من هذه الـ59 أُثبت أن **45** تصير حمراء عندما يُكسر موضوعها، و**14** لم يُثبت فيها ذلك بعد. السقف مسجَّل في `tools/design-rules/gates-can-fail.json` ولا يجوز أن يرتفع، والأرضية (35) لا يجوز أن تنزل؛ والبوابة `check:manifest` تطبعهما في كل تشغيل إلى جانب الـ66. البوابة التي تعمل ولا تستطيع أن تفشل هي عيب الهيدر نفسه على نطاق السجل: تُعدّ حاضرة، ولا تستطيع أن تتكلّم أبدًا.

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
| **لم تُقس أصلًا** | **1** (`test` — أوقفت الحلقة قبل الوصول إليه) |

**حدّ في مجموعتي أنا:** من 113 بوابة، قِستُ 112. البوابة `test` لم تُشغَّل في الأساس لأن حلقة التشغيل توقفت قبلها، وأسجّلها هنا بدلًا من أن أعدّها ضمن الـ113. نفس العيب الذي أدقّقه، وقعت فيه مجموعتي.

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
| 38 | `check:error-chrome` | فرع خطأ يُرجع الصفحة كلها يجب أن يحمل عنوانها | صفحة `return <NoBranchState />` | `returns <NoBranchState> as the page's whole render, with no heading` | أحمر ✔ |
| 39 | `check:three-states` | من يجلب ويعرض فراغًا يجب أن يعرض فشلًا أيضًا | صفحة `useQuery` بفراغ بلا `isError` | `✖ … zz-plant/page.tsx: q` | أحمر ✔ |
| 40 | `check:cause-arms` | كل سبب رفض على الخادم له ذراع في الشاشة | تغيير سبب في `raise _cause_refusal(...)` | خروج 1 | أحمر ✔ |
| 41 | `check:body-attr` | كل سمة تُقرأ من جسم الطلب موجودة في نموذجه | `body.zz_planted_attribute` في `create_branch` | `routers/config.py:412 create_branch(): body:CreateBranchIn.zz_planted_attribute` | أحمر ✔ |
| 42 | `check:label-parentheticals` | القوس في خانة `label` لا يُكسر على سطرين | مفتاح جديد بقوس عادي داخل `<Stat label={t(...)}>` | `✖ breakable zz.stat_label … joined by breakable spaces` | أحمر ✔ |

| 43 | `check:state-copy-literals` | لا حالة تُثبّت نصًا يملكه المنتج | جملة من القاموس (`تسجيل الدخول`) داخل ملف حالة | `132 whole sentence(s) … (131 recorded)` و`FAIL 1 new pin(s)` | أحمر ✔ |
| 44 | `check:manifest` | كل بوابة في السجل لها سكربت، وكل سكربت له سطر | إضافة `'check:zz-missing-gate'` إلى المصفوفة | `plant audit: 114 gates, 113 with a plant …, 1 UNPROVEN` | أحمر ✔ |
| 45 | `check:statehierarchy` | ترتيب الحبر لا ينقلب | `--warning-ink` إلى `#fef3c7` | خروج 1 | أحمر ✔ |
| 46 | `check:permission-strings` | كل رمز صلاحية له نص في القاموسين وفي البذرة | إضافة `'zz.planted': ALL_ROLES` | `1 permission code(s) have no ar string: zz.planted` | أحمر ✔ |
| 47 | `check:states-queue` | طابور الحالات يبقى طابورًا: شكل، واستيراد، ونشر، وعدّ | كتابة حالة داخل `states.mjs` بدل ملفها | `FAIL spread: 25 import(s) but 26 spread(s)` | أحمر ✔ |

| 48 | `check:gate-subjects` | كل بوابة تفحص شجرة تفشل على مجموعة موضوعات فارغة، ولا تخرج بلا NOT RUN | سكربت فحص جديد يقرأ مجلدًا ويطبع PASS بلا حارس | خروج 1 (`newWalker`) | أحمر ✔ |

| 49 | `check:state-pages` | كل حالة مُعلنة تسمّي صفحة يعرفها الـharness | حالة بـ`page: 'zz-no-such-page'` في `states/home.mjs` | `251 declared state(s) … 1 naming a page the harness does not have` | أحمر ✔ |
| 50 | `check:states-import` | كل ملف حالات يُستورد في Node | `window.say(...)` على مستوى الوحدة | `FAIL 1 of 27 state module(s) cannot be imported in Node` | أحمر ✔ |
| 51 | `check:fixtures-queue` | `fixtures.ts` قائمة استيراد فقط | كائن مسارات مكتوب داخل `fixtures.ts` | `FAIL shape: line 39 is not an import, a spread, a brace or a comment` | أحمر ✔ |
| 52 | `check:permissions-source` | العميل لا يحسب الصلاحيات؛ `hasPermission` تختبر مجموعة الخادم | إعادة `hasPermission` إلى جدول الأدوار الساكن | `FAIL hasPermission() does not test the server-supplied set` | أحمر ✔ |
| 53 | `check:sweep-verdict` | بوابة لم تعمل لا يمكن أن تبدو نجاحًا | لم أبنِ مخالفة مستقلة: شغّلت زرعتها الداخلية `--plant` | `sweep verdict: 1 of 5 wrong` وخروج 1 | أحمر ✔ (بزرعتها) |

**النتيجة: 53 بوابة: 52 بمخالفة بنيتها أنا، وواحدة (`check:sweep-verdict`) بزرعتها الداخلية؛ كلها كانت خضراء على الشجرة النظيفة قبل الكسر.**

---

## 4. البوابات الثماني التي بقيت خضراء: موضوعها المُعلن وشرط نجاحها، ولماذا لم أستطع كسرها

هذه ليست «غير مُثبتة» فقط. كل سطر يقول ما تدّعيه البوابة بكلماتها، وشرط نجاحها كما تطبعه، وسبب عجزي عن بناء مخالفة لها.

| البوابة | موضوعها المُعلن (من مصدرها) | شرط نجاحها كما تطبعه | لماذا لم أستطع كسرها |
|---|---|---|---|
| `check:contrast` | «كل زوج نص/سطح مُعلن، في السمتين» — جدول إعلان داخل السكربت | يطبع زوجًا لكل ملف ويفشل إذا غاب توكن أو نزل الزوج تحت النسبة | غيّرت `--ink-muted` في `globals.css` فلم يتحرك أي زوج مُعلن؛ الأزواج تسمّي توكنات لم أصبها، والسكربت يطبع «(clean)» لكل ملف دون أن يسمّي الأزواج التي قاسها |
| `check:fixtures-shadowed` | «تركيبة ساكنة لمسار يحسبه الـharness بنفسه تكون محجوبة، والحجب صامت» | `PASS no new static fixture is shadowed by a path the harness computes (3 pinned, none added)` | أضفت `'/api/v1/reports/sales'` في ملف عائلة فلم يُعدّ؛ يقرأ السجل المنسوح لا التصدير المفرد |
| `check:font-legibility` | «فصل الواو عن الجيم في وجه مرسوم ≥ 0.45» | `PASS waw-vs-g 0.586 (floor 0.45)` | يحتاج صفحة مرسومة؛ حذف `Noto Naskh Arabic` من المكدّس أبقه ناجحًا على البديل، وطبع مدخلًا فارغًا `''` في قائمة الخطوط ولم يعدّه عيبًا |
| `check:frames-provenance` | «كل إطار يحمل مصدره» على إطارات يكتبها ويقرأها بنفسه | `7 assertions hold over 3 frame file(s) written and read back` | موضوعها هو كاتب الإطار نفسه؛ كسرها يعني تعديل وحدة الـharness التي تكتب، وهي تكتب في مجلد مؤقت |
| `check:pack-text` | «نص الحزمة هو الجسم كاملًا، لا قطع عند 1,200 حرف» | `pack text contract: complete body and explicit previews pass; old cut … all refused` | تحتاج حزمة على القرص؛ أذرع الاختبار الذاتي موجودة لكن لا حزمة على هذا الجهاز |
| `check:state-params` | «مُحدِّد تحدّده حالة يجب أن يصل إلى الرابط» | يطبع قائمة المحدِّدات وقالب الرابط ويفشل على محدِّد بلا ذراع | أضفت `selectors: ['zzMissingSelector']` إلى حالة في `misc.mjs` فلم تُقرأ؛ المحدِّدات تُعلن في `states/<page>.mjs` لصفحات يعرفها الرابط |
| `check:statecolour` | «الحالة تنجو من التدرّج الرمادي، مقيسة على الأزواج التي ترسمها الشاشة فعلًا» | `48 pairs painted, 2 adjacency site(s), 0 below 3:1` | تحتاج أزواجًا مرسومة؛ على المصدر تمشي على `.tsx` فقط |
| `check:stateshape` | «لا حالة يحملها اللون وحده» | `0 colour-only state(s), all recorded (0 in tools/design-rules/state-shape.ratchet.json)` | شكل الحالة الذي زرعته (`tone: '#ff0000'`) ليس الشكل الذي تقرأه |

**درس متكرر:** في أكثر من عشر بوابات، الزرعة الأولى بقيت خضراء لأنها لم تكن في الموضوع. البوابة كانت محقّة وأنا كنت مخطئًا في قراءة ما تقيسه. هذا هو السبب الذي يجعل «بوابة لم تصر حمراء» سؤالًا عن شكلها الداخلي قبل أن يكون حكمًا عليها.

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

## 7. الخلاصة وما بقي

**الحصيلة:** 113 بوابة في مصفوفة المشغّل. 53 منها أُثبت أنها تصير حمراء عندما يُكسر موضوعها (52 بمخالفة بنيتها أنا، وواحدة بزرعتها الداخلية). 17 كانت حمراء قبل أن ألمس شيئًا، و13 من هذه الـ17 حمراء فقط لأن هذا الجهاز بلا `node_modules` وبلا Python 3.12 وبلا حزمة مبنية. 20 تمتنع، و7 ترفض القياس، و4 غير منطبقة، و2 تنتهي مهلتها، و8 بقيت خضراء ولم أستطع كسرها وموضوعها مكتوب في القسم 4، وواحدة (`test`) لم تُقس أصلًا.

**الجملة التي يجب أن تُقال بلا تلطيف:** عشرون بوابة تخرج بـ78 «لم أقس» — والامتناع الدائم حيث تعمل ليس بوابة، بل سطر في قائمة يعدّه السجل حاضرًا، وهو أكبر ثقب في المجموعة ولم يكن أحد ينظر إليه.

**ما بقي، بالترتيب الذي أفعله لو كان لي وقت أطول:**
1. البوابات الثماني في القسم 4: كل واحدة تحتاج قراءة شكلها الداخلي لا شكل المصدر، ثم زرعة على ذلك الشكل.
2. `test` — تشغيل واحد يعطيها سطرًا في الأساس.
3. `check:text` و`check:nested-interactive` — مهلتهما أطول من 40 ثانية التي منحتها.
4. البوابات التي تحتاج بيئة (`typecheck`, `lint`, `test`, `api-types`, `api-tests`, `licence-activation`) — لا تُقاس إلا حيث `pnpm install` وPython 3.12 موجودان.

**لم أُصلح شيئًا.** كل ما هنا قابل لإعادة التنفيذ: زرعة لكل بوابة في `/tmp/audit/specs/`، والشجرة تُستعاد بـ`git checkout -- .` بعد كل زرعة. عيوب السجل الثلاثة (الهيدر 100 مقابل 113، و`register-header --check` الذي يفشل بينما `check:manifest` يمر، و66 من 113 لا يشغّلها جهاز) متروكة للطابور كما طلبت.

---

---

## 7.4 برهان المجموعة: ماذا قرأ العدّاد، وماذا لم يقرأ

الرقم لم يعد يُعرض كحقيقة. `check:manifest` يطبع الآن، في كل تشغيل، مصادره الأربعة: كل مصفوفة `declared=(...)` في `ci.yml`، وكل استدعاء `pnpm/npm run check:*` في سطر غير تعليق، وكل سكربت `check:*` في `package.json` مع تتبّع السكربتات التي تستدعي غيرها (`check:all` وحدها ستون بوابة)، ثم يقول صراحةً: **هذا الرقم حدّ أدنى** — «لا يشغّلها أحد» تعني «لا يراها هذا العدّاد»، لا «لا يشغّلها أحد».

ثم يطبع القائمتين، كل واحدة باسمائها لا بعددها:
- بوابات السجل التي لا يصل إليها أي مصدر (49 اليوم) — قائمة عمل.
- سكربتات `check:*` الخارجة عن السجل (0 اليوم).

**تاريخ هذا الرقم، لأن القارئ سيثق به أكثر مما ينبغي:** 66 ← 54 ← 53 ← 49 ← 48 في ليلة واحدة. أربع حركات من خمس كانت **العدّاد يكتشف المزيد من مجموعته**، وواحدة فقط (54 ← 53) كانت عملًا: بوابة وُصلت. التفصيل: أول مصفوفة `declared=(` وحدها (66)، ثم كل المصفوفات (54)، ثم بوابة وُصلت (53)، ثم الاستدعاءات المباشرة `pnpm run check:x` (49)، ثم مسارات `node scripts/check-*.mjs` (48).

**ومن سبع حركات في ليلة واحدة، اثنتان كانتا عملًا.** الرقم مشى 66 ← 54 ← 53 ← 49 ← 48 ← 47 ← 31. الاثنتان اللتان كانتا عملًا: بوابة `check:fixture-money` وُصلت، وثماني بوابات تصميم وُصلت. الباقي كله كان **العدّاد يقرأ مجموعته**: مصفوفة واحدة ثم كل المصفوفات، ثم استدعاءات مباشرة، ثم مسارات سكربت، ثم مسار نسبي، ثم قوس `)` داخل تعليق قطع القراءة. أي أن السجل كان **يبلّغ بأكثر من الضعف**، لا أن نصفه وُصل الليلة. القارئ الذي يرى 66 ← 31 ويظن أن المشروع تقدّم تقدّمًا هائلًا يقرأ عكس الحقيقة: الوثيقة كانت مخطئة، وهي الآن أقل خطأً.

**والعلاج البنيوي، لا تعبير نمطي أذكى:** صار العدّاد يقارن **مجموعتين** في الاتجاهين، ولا شيء غير المقارنة يقرّر المجموعة: كل اسم بوابة في السجل، وكل كلمة بشكل بوابة في `ci.yml` و`package.json` — تعليقات وأوصافًا ومصفوفات كما هي. اسم في السجل لا يذكره أي ملف، واسم يذكره ملف ولا يعرفه السجل، كلاهما يُطبع بكل أسمائه ويُفشل البوابة. المسح بالكلمات لا يقطع عند قوس، ولا يفوّت مصفوفة ثانية، ولا يهمّه كيف كُتب المسار.

**ولهذا فإن أي رقم من هذا السجل قبل 24 ديسمبر كان حدًّا أعلى متنكّرًا في هيئة حقيقة.** والعدّاد الآن يفحص نفسه: يطبع مصادره، ويطبع كل ذكر لبوابة في سطر يستدعي شيئًا ولم يصله، وإن كان ذلك فارغًا قال صراحةً إن الرقم **عدد** لا حدّ أدنى. اليوم يقول ذلك: كل شكل يستخدمه `ci.yml` مقروء. والقاعدة التي خرجت من هذه الليلة: عدّاد لا يستطيع أن يقول كم كان يتوقع أن يجد، لا يستطيع أن يقول إنه وجدها كلها.

## 7.5 أشكال تسمية البوابة في `ci.yml`، وهل يقرأها العدّاد

سؤال «ما مجموعتك، وكيف تعرف أنك قرأتها كلها؟» طُبّق على أشكال التسمية التي يستخدمها الملف فعلًا. القياس على `ci.yml` في هذه الشجرة:

| الشكل | العدد | يقرأه العدّاد؟ | كيف أُثبت |
|---|---|---|---|
| مصفوفة `declared=( ... )` متعددة الأسطر | 1 | **نعم** بعد 6fc3a1d5 | 78 اسمًا قُرئت من كتلة بوابات التصميم بعد أن كانت غير مرئية |
| مصفوفة `declared=(check:design ...)` على سطر واحد | 1 | **نعم**، بنفس التعبير | النمط لا يشترط سطرًا جديدًا بعد القوس |
| `pnpm run check:x` أو `npm run check:x` داخل خطوة | 7 | **لا** قبل 24 ديسمبر، **نعم** بعده | خمس بوابات تعمل بهذا الشكل وحدها: `check:i18n`, `check:labels`, `check:populations`, `check:receipt-print`, `check:register`. صارت تُقرأ الآن، والتعليقات مستثناة لأن بوابة مذكورة في تعليق يشرح لماذا لا تعمل ليست بوابة تعمل |
| `node scripts/check-*.mjs` مباشرة | 2 | **لا** | لا اسم بوابة في السطر، فلا شيء يُطابق. مذكور هنا بدلًا من الادعاء بأنه مغطّى |
| `matrix` | 0 | لا ينطبق | لا وجود له في الملف |
| إجراء مركّب `uses: ./...` | 0 | لا ينطبق | لا وجود له في الملف |
| `lint`, `test`, `typecheck` | 3 | **لا** | ليست `check:*`، وهي مسجّلة في هيدر السجل كسبع بوابات يشغّلها الوركفلو ولا تعرفها المصفوفة |

النتيجة على الأرقام: 66 ← 54 عندما صارت المصفوفات كلها تُقرأ، ثم 54 ← 49 عندما صارت الاستدعاءات المباشرة تُقرأ. **لا شيء وُصل، ولا عيب أُصلح في أي من النزولين**: 23 بوابة ثم 5 كانت تعمل كل ليلة وكان العدّاد يقول إنها لا تعمل. والشكلان الأخيران (`node scripts/check-*.mjs` و`lint/test/typecheck`) ما زالا خارج العدّاد، ويجب أن يقال ذلك بدلًا من تركه يُفهم من الصمت.

## 7.6 بوابة واحدة في خمس حالات في ليلة واحدة: `check:receipt-print`

هذه هي أفضل قصة في هذا الملف عن كيفية عمل المشروع، لأنها تُقرأ كسلسلة لا كحكم:

1. **امتنعت** البوابة (78) على كل جهاز يُشغّلها العدّاد، لأن حزمة الـharness لم تكن مبنية هناك. امتناع صادق، لكنه صادق 365 مرة، أي أنه لم يقل شيئًا.
2. **أول قياس حقيقي** — بعد بناء الحزمة (`HARNESS_BUILD_ONLY=1 node harness/render.mjs`، ثانيتان) — وجد فشلًا: «`.till-z-print` ليس في الصفحة».
3. **الفشل كان في العدة لا في المنتج**: صفحة Z report كانت تعرض حدود الخطأ، وكونسول Chrome قال السبب: `Cannot read properties of undefined (reading 'total')`. القراءة في `till-z-report.tsx:448` على `report.supplier_payments.total`، والحقل يرسله الخادم (`cashier_service.py:1453`) ويعلنه النوع مطلوبًا (`api.ts:2670`) — لكن الـstub في `harness/entry.tsx` لم يكن يرسله. أربع خطوات إثبات لواقع واحد: العنصر الغائب، ثم الخطأ في الكونسول، ثم موضع القراءة، ثم أن الخادم يرسل الحقل.
4. **بعد إصلاح الـstub**: 3 ورقات و24 رقمًا ماليًا مقيسة تحت print media، وصفر فشل. الورقة التي كان يتعذّر الوصول إليها هي ورقة إغلاق اليوم التي يطبعها الصيدلي.
5. **ثم أُثبت أنها تصير حمراء**: صفّ رصيد بداية الوردية طُبع بالرقم الخام بدل `formatMoney`، فأخرجت `✖ 500.00 with no currency on the row` وخرجت بـ1؛ وبعد الاسترجاع عادت إلى صفر فشل. فدخلت `proven_red` بدليلها.

الدرس الذي يُقرأ من السلسلة: **«البوابة خضراء» و«البوابة امتنعت» و«البوابة حمراء لأن العدة معطوبة» ثلاث حالات مختلفة، ولا واحدة منها تعني أن المنتج سليم أو معطوب.** والبوابة لم تصبح ذات قيمة إلا في الحالة الخامسة: حين أُثبت أنها تستطيع أن تفشل.

## 7.7 بوابات حمراء لم يكن ينظر إليها أحد

هذه بوابات تعمل الآن (أو تعمل حين تُشغَّل) وتخرج حمراء، ولم يكن أي خطوة تشغّلها. كل سطر: ما كانت ستمنعه، ولماذا هي حمراء اليوم.

| البوابة | ما كانت ستمنعه | لماذا هي حمراء الآن | التصنيف |
|---|---|---|---|
| `check:nested-reads` | قراءة متداخلة غير محميّة في مسار API: كل واحدة استعلام داخل حلقة، أي N+1 على قاعدة بيانات الجهاز. | **52 قراءة غير محميّة، والسقف 40** — اثنتا عشرة دخلت منذ القياس عند `7bd1b205`. | **عيب حقيقي** |
| `check:below-fold` | حقيقة وعدت بها الشاشة ولا تظهر في أول شاشة على عرض معيّن. | ستة محدِّدات «MISSING» على الصفحة الرئيسية: `home.counting.expiring` و`expired` على 320 و390 و1440. | **إما عيب حقيقي أو إعلان قديم** — يحتاج قرارًا: أُزيلت الحقيقة من الشاشة، أم تغيّر المحدِّد |
| `check:build-id` | حزمة تنسب نفسها إلى بناء لا تستطيع الشجرة إنتاجه. | الأثر يسمّي `5fcd72ba` والشجرة على `372c7217` — أي أن الحزمة أقدم من الشجرة. | **تقادم أثر** لا عيب منتج: يُعاد البناء |
| `check:bundle-fresh` | حزمة مبنيّة من مصدر غير المصدر الذي تقيسه. | بصمة متوقّعة لا تطابق الحزمة الموجودة على القرص. | **تقادم أثر**، نفس السبب أعلاه |
| `check:weights` | شاشة تستخدم أكثر من ثلاثة أوزان خط من الأربعة المشحونة. | `no chrome target`: تحتاج متصفحًا ولا تجده في هذه الجلسة. | **بيئي** — تحتاج Chrome، لا تحتاج إصلاحًا |
| `check:api-contract` | عقد الـAPI بين الخادم والشاشة. | ترفض القياس (2) لأن الـAPI غير قابل للاستيراد هنا؛ وهي تعمل في وظيفة الـAPI. | **بيئي** بالتصميم |

**الخلاصة التي يجب أن تُقرأ:** واحدة من هذه الخمس عيب حقيقي (nested-reads)، وواحدة تحتاج قرارًا (below-fold)، واثنتان تقادم أثر، وواحدة بيئية. ولا واحدة منها كانت تُشغَّل على أي جهاز قبل الليلة، أي أن `nested-reads` كانت ستستمر في الزيادة بلا أن يراها أحد.

## 8. البوابات التي لا يشغّلها أي جهاز: قائمة لا عدد

**صُحّح الرقم في 24 ديسمبر: 54 لا 66.** البوابة `check:manifest` كانت تقرأ أول مصفوفة `declared=(...)` في `ci.yml` ولا تقرأ الثانية — مصفوفة بوابات التصميم التي تشغّل `check:money` و`check:contrast` و`check:format` و`check:tables` — فعدّت 23 بوابة تعمل على جهاز فعليًا ضمن «لا يشغّلها أحد». الرقم نزل لأن القياس صار صحيحًا، لا لأن أحدًا وصل شيئًا. وهذا هو العيب نفسه الذي يطارده هذا الملف: عدد عن مجموعته هو مصفوفة واحدة من عدة.

القائمة أدناه هي الـ54 كما تقيسها الشجرة الآن، مرتّبة بموضوع البوابة لا باسمها، وترتيب العمل هو ترتيبها: ما موضوعه المال أولًا.

| # | البوابة | موضوعها كما تقوله هي | التصنيف |
|---|---|---|---|
| 1 | `check:fixture-money` | A GROUPED MONEY STRING IS THE ONE THING THE API NEVER SENDS. It survived a fix that was about | المال والخزينة |
| 2 | `check:receipt-print` | THE MONEY RULE, MEASURED ON THE SHEETS THAT ACTUALLY PRINT. | المال والخزينة |
| 3 | `check:shell-under-500` | The shell under a failed page request: the regression guard for the inventory screen. | المخزون والصلاحية |
| 4 | `check:licence-activation` | THE FIRST THING A PHARMACY DOES IS ACTIVATE ITS LICENCE, AND NOTHING CHECKED IT ON A FRESH DATABASE. | التصريح والعزل |
| 5 | `check:api-contract` | THE COMMITTED CONTRACT MUST BE WHAT THE API DECLARES NOW. | التصميم والعرض |
| 6 | `check:api-tests` | THE BACKEND SUITE HAD NO ROW IN THE RUNNER, AND AN ABSENT ROW IS WORSE THAN A LYING ONE. | التصميم والعرض |
| 7 | `check:api-types` | The API is type-checked, and the debt it carries is a number that only goes down. | التصميم والعرض |
| 8 | `check:below-fold` | BELOW-FOLD GATE: a fact a screen promises to show, that the first viewport does not show. | التصميم والعرض |
| 9 | `check:bidi` | Bidi gate: in a right-to-left line, the run that comes first in the string must be the | التصميم والعرض |
| 10 | `check:body-attr` | (لا تعليق في أول الملف) | التصميم والعرض |
| 11 | `check:build-id` | Build-id gate: the artefact names the source it came from, and a certified artefact is not dirty. | التصميم والعرض |
| 12 | `check:bundle-fresh` | import assert from 'node:assert/strict'; | التصميم والعرض |
| 13 | `check:capture-mode` | Capture-mode check: a frame may not move the page it is capturing. | التصميم والعرض |
| 14 | `check:coarse-frames` | A FRAME THAT CLAIMS A COARSE POINTER MUST CARRY THE EVIDENCE. | التصميم والعرض |
| 15 | `check:contrast-rendered` | Contrast, measured where the text actually renders. | التصميم والعرض |
| 16 | `check:copy-register` | THE COPY'S REGISTER, AS A RULE. | التصميم والعرض |
| 17 | `check:current-marker` | Does the drawer's current item survive a GREYSCALE read? | التصميم والعرض |
| 18 | `check:dialog-reach` | A DIALOG'S ACTIONS MUST BE REACHABLE WHEN IT OPENS. | التصميم والعرض |
| 19 | `check:drawer-theme` | Does the drawer paint in the theme it was opened from? | التصميم والعرض |
| 20 | `check:enum-in-dom` | An enum value must not reach the DOM raw. | التصميم والعرض |
| 21 | `check:failure-states` | Failure states: a healthy shell with one failing request. | التصميم والعرض |
| 22 | `check:fixtures-shadowed` | A STATIC FIXTURE FOR A PATH THE HARNESS ALREADY COMPUTES IS SHADOWED, AND SHADOWING IS SILENT. | التصميم والعرض |
| 23 | `check:focus-ring` | DOES THE CONTROL THAT HAS FOCUS DRAW AN INDICATOR, AND DOES IT STAND OFF THE CONTROL? | التصميم والعرض |
| 24 | `check:font-legibility` | THE LEGIBILITY PROBE, STANDALONE, SO THE PLANT CAN BE RE-RUN BY ANYONE. | التصميم والعرض |
| 25 | `check:frame-pairs` | TWO FRAMES WITH A DECLARED RELATION, CHECKED BY BYTES. | التصميم والعرض |
| 26 | `check:i18n` | i18n gate (wave هـ, extended for backlog B22): | التصميم والعرض |
| 27 | `check:icons` | Icon-side gate: every icon-and-label pair must declare where its icon sits, | التصميم والعرض |
| 28 | `check:label-parentheticals` | A LABEL'S PARENTHETICAL IS A UNIT, AND THERE IS ONLY EVER ONE. | التصميم والعرض |
| 29 | `check:labels` | Home tile label gate. | التصميم والعرض |
| 30 | `check:models-match-migrations` | The ORM and the schema are two hand-maintained lists. Twice in one night they disagreed in the same tree: a merge | التصميم والعرض |
| 31 | `check:nested-interactive` | NO INTERACTIVE ELEMENT INSIDE ANOTHER INTERACTIVE ELEMENT. | التصميم والعرض |
| 32 | `check:nested-reads` | A STATIC SWEEP FOR THE SHAPE THAT BLANKED TWO SCREENS: a nested read on a fetched payload. | التصميم والعرض |
| 33 | `check:overflow` | OVERFLOW GATE: does the page keep every fact inside its box, and can a person reach the last one? | التصميم والعرض |
| 34 | `check:pack-provenance` | The provenance table a pack prints, generated from the frames' own sidecars. | التصميم والعرض |
| 35 | `check:pack-text` | import { validatePackText } from './pack-text-contract.mjs'; | التصميم والعرض |
| 36 | `check:pack-verifier` | A PACK IS EVIDENCE, AND EVIDENCE HAS TO BE CHECKABLE BY SOMEONE WHO WAS NOT THERE. | التصميم والعرض |
| 37 | `check:painted` | PAINTED GATE: a control with a full-size box and no pixels. | التصميم والعرض |
| 38 | `check:pos-round1` | POS round one's DOM assertions and one measurement, against the harness bundle. | التصميم والعرض |
| 39 | `check:rawkeys` | Raw-key gate: no i18n key may be visible on any rendered page. | التصميم والعرض |
| 40 | `check:register` | THE REGISTER, WITH A MEMORY AND A VOICE FOR WHEN IT IS CUT. | التصميم والعرض |
| 41 | `check:states-import` | EVERY STATE MODULE MUST IMPORT IN NODE, because Node is what imports them when the harness renders. | التصميم والعرض |
| 42 | `check:surface-contrast` | Surface contrast: a surface that carries text has to be SEEN against what is behind it. | التصميم والعرض |
| 43 | `check:sweep-verdict` | Proves the three verdicts, and that a gate that did not run cannot look like a pass. | التصميم والعرض |
| 44 | `check:tabs` | Tab-strip gate: the active tab stays inside the tablist through a focus walk. | التصميم والعرض |
| 45 | `check:target-size` | Target-size gate: every control a person can hit is big enough to hit. | التصميم والعرض |
| 46 | `check:text` | Page-text gate: nothing on a product screen that is not product copy. | التصميم والعرض |
| 47 | `check:text-guards` | THE TEXT GUARDS, AS ONE GATE. | التصميم والعرض |
| 48 | `check:used-font` | THE PAGE MUST LAY OUT IN THE FAMILY IT DECLARES - the second half of the font split. | التصميم والعرض |
| 49 | `check:web-tests` | NO ROW RAN THE WHOLE WEB SUITE, SO A FILE COULD BE RED ON THE TREE INDEFINITELY. | التصميم والعرض |
| 50 | `check:weights` | A screen's content uses at most three of the four shipped weights (400, 500, 600, 700). | التصميم والعرض |
| 51 | `check:x-scroll` | X-SCROLL GATE: a scroller that hides something a row needs is a defect; a scroller that is meant to | التصميم والعرض |
| 52 | `lint` | (لا تعليق في أول الملف) | التصميم والعرض |
| 53 | `test` | (لا تعليق في أول الملف) | التصميم والعرض |
| 54 | `typecheck` | (لا تعليق في أول الملف) | التصميم والعرض |

## 9. ما لا يعنيه «أخضر» بعد: ثلاث فجوات في المعيار، مكتوبة هنا حتى لا تصير شعارًا

السجل يستطيع أن يقول اليوم: كل بوابة رُبطت تُشغَّل، و57 من 91 بوابة أُثبت أنها تستطيع أن تحمرّ بزرع خطأ في
موضوعها، ولا بوابة تُمرَّر بحدٍّ أعلى مما قيس. هذا ليس المعيار العالمي الكامل، وهذه فروقه الثلاثة، كل واحدة
باسمها وبما تفعله البوابة التي تحلّها:

1. **اختبار الطفرات (mutation testing) يدوي وعلى البوابات وحدها.** المعيار: تُحرَّف الشيفرة نفسها، ثم تُشغَّل
   المجموعة، وكل طفرة تنجو تُسمّي اختبارًا لا يقيّد السلوك فعلًا. الفجوة: 57 إثباتًا يدويًا للبوابات ليس بديلًا
   عن ذلك؛ يحتاج أداة، وميزانية وقت تشغيل، وسقفًا لا يرتفع.
2. **لا اختبار قائم على الخصائص (property-based) على مسارات المال.** المعيار: مولّد حالات يحاول كسر الثوابت -
   كل قيد في دفتر الأستاذ يتوازن، لا درج يصير سالبًا، كل تسوية تنتمي إلى فرعها، ومجموع الأجزاء يساوي الإجمالي.
   الفجوة: كل عيب مالي في ليلة 24 ديسمبر كان حالة لم يكتبها أحد - مبلغ سالب دخل فحص تغطية، وعكس مقابل درج
   صفر، وتحصيل على الفرع الخطأ، وسطر إعفاء جمع حركتين. ثلاث من الأربع كان مولّد خصائص سيجدها دون أن يفكّر بها
   إنسان.
3. **لا اختبار حِمل كبوابة.** المعيار: مجموعة 73 ألف فاتورة على سنتين تُشغَّل كبوابة، فيصير «الأداء جيد» رقمًا
   عند الحجم الذي تبلغه صيدلية حقيقية في سنة. الفجوة: شُغِّلت مرة واحدة باليد، ولم تُقس أبدًا في كل ليلة.

## 10. حكم من تشغيل أُلغي: يُهمَل ولا يُنقل

في ليلة 25 ديسمبر كان في `ci.yml` سبعة تشغيلات في وقت واحد، كل واحد منها يقيس شجرةً تحرّكت تحته، ولهذا
تغيّر رقم السجل كل ساعة: كل حكم كان صحيحًا عن نسخة لم يكن أحد ينظر إليها. صار للمسار `concurrency` واحد
على فرع العمل وحده: الدفعة الجديدة تُلغي التشغيل السابق، وأي تشغيل على `main` أو `integration` لا يُلغى لأنه
سجلّ لما شُحن لا مسبار.

والقاعدة التي تتبع ذلك: **حكم تشغيل أُلغي أو تجاوزه يُهمَل ولا يُنقل.** لا يُقال «كان أحمر» ولا «كان أخضر»،
لأنه لم يقس الشجرة التي نُقل عنها. الرقم الذي يُنقل من تشغيل مُلغى رقم عن لا شيء، وهو نفس عيب عدّاد يقرأ
مجموعة ليست مجموعته.

## 11. «أخضر» يعني كل مسار عمل، لا مسارًا واحدًا

فُصلت البوابات التصميمية إلى مسار عمل خاص بها (`design-gates.yml`) لأن السجل كان أحمر في كل تشغيل داخل
`ci.yml`، فكانت كل حالته تُقرأ فاشلة ولا يرى أحد أيُّ السبعة هو السبب. الفصل ليس تخطيًا: نفس الخطوات، بلا
`continue-on-error`، ولا شيء مخفَّض.

ومع ذلك، فمن الآن فصاعدًا: **«المشروع أخضر» تعني أن كل مسار عمل أخضر**، لا أن `ci.yml` أخضر. القائمة التي
تُقرأ مع أي حكم:

| المسار | ماذا يفعل | متى يُشغَّل |
| ------ | --------- | ----------- |
| `ci.yml` | البناء، lint، الاختبارات، الترحيلات، الحزم | كل دفعة |
| `mobile-android.yml` | بناء أندرويد (prebuild + assembleDebug) | كل دفعة تلمس **إغلاق التبعيات**، **وكذلك ليلةً كل يوم بلا مرشّح** |
| `queue-check.yml` | black، lint، الاختبارات التي لا تحتاج قاعدة بيانات، ومطابقة بيان المجموعة | كل دفعة |
| `design-gates.yml` | السجل كاملًا بالترتيب (64 خطوة) مع بيان لكل بوابة في ملخص التشغيل | كل دفعة |
| `till-gateway-windows.yml` | بوابة قبول بوابة الصندوق على ويندوز | دفعات `integration`/`main` على مساراتها |
| `gate-image.yml` | بناء صورة البوابة وإثبات أنها تستطيع أن تفشل ثم تشغيلها داخلها | يدويًا |
| `suite-windows.yml` | المجموعة كاملة على قاعدة بيانات مؤقتة | يدويًا |
| `installer-windows.yml` | بناء المثبّت وتثبيته وتشغيل يوم أول | يدويًا |
| `rehearsal-local.yml` | بروفة على منتج مثبَّت | يدويًا |

ومنها واحدة تخصّ الليلة: مسار يُلغى لأن دفعة أحدث تجاوزته ليس حكمًا، ويُهمل كما في القسم 10.

**و«لا ينطبق» ليست «أخضر».** مسارٌ له `paths:` لا يُشغَّل على دفعة لا تلمس إغلاق تبعياته، وحينها لا حكم له:
لا أخضر ولا أحمر. فسطر «المشروع أخضر» يُقرأ هكذا: `ci`، `queue-check`، `design-gates`، و`mobile-android`
**عندما ينطبق**. والإغلاق مكتوب في `mobile-android.yml` نفسه لا مُستنتَجًا: قُرئت استيرادات التطبيق، ولا
يستورد شيئًا من `packages/*`، فليست في القائمة - ويوم يستوردها، الاستيراد هو ما يضيفها.

وأمرٌ مشابه كان في الشجرة بالفعل: مرشّح `till-gateway-windows.yml` كان `installer/**` وحده، والسكربت الذي
يشغّله (`build-installer.ps1`) يبني من `apps/desktop` ويقرأ `apps/api/src`. فالتغيير في الـAPI كان يمكن أن
يكسر البوابة دون أن يشغّلها. وُسِّع المرشّح إلى ما يقرأه السكربت فعلًا.

**ثلاث حالات لا حالتان: أخضر، أحمر، ولا ينطبق.** ومرشّح `paths:` فرضية عن رسم التبعيات، لا حقيقة: فإن كانت
الفرضية خاطئة لم يُشغَّل المسار أبدًا وبقي الكسر غير مرئي أسابيع. لذلك `mobile-android.yml` يعمل أيضًا **ليلةً
كل يوم بلا مرشّح** - سطر `cron` واحد - وهو الضابط الذي يختبر الفرضية: إن احمرّ التشغيل الليلي على دفعة كان
تشغيلها «لا ينطبق»، فالإغلاق في الملف خاطئ، وتلك هي الإشارة. تشغيل واحد في اليوم بدل خمسين.

**ولكل فحص مالكٌ واحد.** `ci.yml` كان يشغّل قائمة مكتوبة بيدها من 49 بوابة («الستاتيكية») إلى جانب السلسلة
الكاملة في `design-gates.yml`، فصار الفحص نفسه يمكن أن يحمرّ في مسارين، والقارئ يرى علامتين حمراوين ولا يعرف
أهما مشكلة واحدة أم اثنتان. قيس ذلك في 25 ديسمبر: `check:announced-errors` احمرّ هنا وداخل `check:register`،
وقُرئ «CI أخضر إلا بوابة» على أنه حال المشروع، والبوابات المصوّرة الثلاث - وليست في هذه القائمة - كانت حمراء
في السلسلة. فأُزيلت القائمة من `ci.yml`: السجل يملكه `design-gates.yml` وحده. وما بقي مكرّرًا (اثنتا عشرة بوابة
تصميم وبوابة الطباعة) مذكور في الملف نفسه، لأن «مالك واحد» لا تصحّ إلا على الجزء الذي أُزيل.

## 12. ثلاثة دروس من تشغيل واحد: الحكم الذي لا يُقرأ، والعمل الذي جرى مرتين، والتعليق الذي يناقض حكمه

**حكمٌ موجود على آلة ولا يمكن قراءته ليس قياسًا، بل مشكلة تسليم.** في 25 ديسمبر وصل `check:register` إلى حكمه
الأحمر في 17m02s (تشغيل 51688362856)، وكانت قائمة البوابات الحمراء غير مقروءة إحدى عشرة دقيقة بعدها: مكانها
الوحيد سجلُّ الوظيفة، وGitHub لا يقدّم سجل الوظيفة قبل انتهائها، والملخّص كان يُكتب مرة واحدة في آخر الأمر. فما
قرأه القارئ في تلك الدقائق هو «ما زال يعمل». الملخّص يُكتب الآن بعد كل خطوة، ويُستبدل لا يُضاف، فتُقرأ القائمة
الحمراء في الدقيقة الثامنة عشرة كما تُقرأ في الأربعين.

**وأغلى جزء من المسار كان يعمل مرتين.** `check:populations` كان يعيد تشغيل كل صف يعلن جملة تعداد - 21 صفًا،
منها ثمانية مسح متصفح - بعد أن كان `check:register` قد شغّل 15 من الصفوف نفسها للتوّ. فالمسح نفسه مرتين، والثاني
لا ينتج شيئًا لم ينتجه الأول إلا المقارنة، ويطبع لا شيء أثناء عمله لأن صفوفه تُطبع بعد حلقتها - فيُقرأ كتعليق.
الآن يقرأ السجل الذي كتبه التشغيل الذي جرى، ويشغّل بنفسه فقط الصفوف الستة التي ليست خطوات في `check:all`
(‏`check:icons`, `check:frame-pairs`, `check:pack-provenance`, `check:rawkeys`, `check:contrast-rendered`,
`check:target-size`) ويسمّيها. تلك الستة صفوفٌ تعلن تعدادًا ولا يشغّلها السجل أبدًا، وهي فجوة في السجل لا في
البوابة، ومكتوبة هنا حتى لا تُقرأ «أخضر» لأن السجل لا يعرفها.

**وتعليقٌ يناقض حكمه أسوأ من غياب التعليق.** وظيفة `Python lint ratchet` انتهت بنجاح في التشغيل نفسه، وتعليقها
الوحيد يقول `397 finding(s) against the recorded ratchet on this commit`، والسطر فوقه في السجل يقول
`PASS  no file is above its ratchet (total 397, ratchet 397)`. السبب أن `::error` كان يُطبع بلا شرط، فحُكم
التشغيل كان صحيحًا والتعليق هو الكاذب. صار مستوى التعليق يتبع رمز الخروج: `::error` عند الاحمرار، و`::notice`
بالعدد نفسه عند النجاح - لأن تعليقًا أحمر على تشغيل أخضر يعلّم القارئ أن التعليقات ضجيج، وهو أسوأ ما يمكن أن
يحدث لإشارة واحدة يُبنى عليها قرار.

**وسقفُ الوظيفة ألغى الحكم بدل أن يسلّمه.** التشغيل 51688362856 لم يفشل ولم يُتجاوَز: أُلغي في 00:23:52 بسقفه
هو - الوظيفة بدأت 23:48:51 فحلّ سقفها عند 00:18:51، وGitHub يعلن الإلغاء بعد خمس دقائق مهلة، فيقع عند 00:23:52 -
وكان `check:populations` قد أمضى 12m36s يعيد تشغيل المسحات نفسها. والتشغيل الملغى لا ينشر شيئًا: لا سجل، ولا
ملخّص، ولا سجل قياس. فالدفاع الوحيد هو أن ينتهي العمل داخل السقف، وهذا ما اشتراه إلغاء التكرار: التشغيل التالي
(51693931873) انتهى بحكم كامل في 24m47s من سقف ثلاثين.

**والعدّاد فقد تعداده حين أُصلح المالك.** بعد أن صار `design-gates.yml` وحده يملك السجل، قرأ عدّاد «لا يشغّلها أي
جهاز» ملف `ci.yml` وحده - وهو الملف الذي أُزيلت منه الأسماء - فأعلن 105 من 113 بوابة تعمل على لا شيء، و4 قادرة
على الفشل مقابل أرضية 57. لم تفقد بوابة آلتها؛ الملف الذي يقرأه العدّاد كفّ عن تسميتها. صار يقرأ كل ملف في
`.github/workflows`، وعاد الرقم إلى 14 (وكان 19) بعد أن دخلت البوابات الستّ السجل، و99 تعمل، و57 مثبتة القدرة
على الفشل. والستة التي كانت تُعاد مرتين - `check:icons`, `check:frame-pairs`, `check:pack-provenance`,
`check:rawkeys`, `check:contrast-rendered`, `check:target-size` - صارت خطوات في السلسلة، فصار `check:populations`
قراءة سجلّ لا تشغيلًا.

**وسكربت لم يكن يمكن أن ينجح، وكان موصولًا ببوابة.** `apps/api/scripts/check-arabic-search.sh` لم يكن يُحلَّل
أصلًا: `fi` يتيم بلا `if` فوقه، فيفشل بـ«syntax error» عند أول سطر يُقرأ. وتحت ذلك عيب ثانٍ كان الخطأ النحوي
يخفيه: `psql -c "BEGIN; …; SELECT …; ROLLBACK;"` لا يطبع شيئًا، لأن psql يعيد نتيجة الجملة الأخيرة وحدها، والأخيرة
`ROLLBACK`. فكان العدّادان فارغين دائمًا، والجواب «FAIL: the layer queries did not run» على كل قاعدة بيانات. بعد
الإصلاح، على عنقود الاختبار: «whole-key layer (0.52): 1 row(s) / word layer (0.70): 1 row(s) / PASS»، والعودة
0 إلى 0 تشهد أن الصفّ المؤقت لم يبقَ.

**وحكمُ بوابةٍ ضاع في الطريق.** ثلاث بوابات مصوّرة احمرّت في التشغيل نفسه بمهل 220s و179s و223s، والسجل يسمّيها
ولا يقول لماذا: `process.stdout.write` على أنبوب غير متزامن، فيبقى في الطابور عند انتهاء العملية. صار الكتابة
متزامنة (`writeFileSync(1, …)`)، لأن حكمًا لا يُقرأ ليس حكمًا.

**و`69` ليست حمراء.** `check:pack-verifier` يخرج 69 حين لا حزمة على الآلة ويقولها بجملته، فقرأه السجل «FAIL …
exited 69 WITHOUT A REASON» - حكم أحمر على بوابة لم تقس شيئًا. صار `69` نتيجته الخاصة: NOT APPLICABLE، مسمّاة
ومعدودة في سطر السجل، ولا ترفض التشغيل: `78` تعني «كان يجب أن تعمل ولم تعمل»، و`69` تعني «لا وجود لهذا الشيء على
هذه الآلة»، وسجلٌ يخرج 78 أبدًا لأن راكدًا لا يحمل حزمة سجلٌ لا يقرأه أحد.

**والحالة الإيجابية، لأن هذا القسم كله إخفاقات إلا واحدة.** `check:populations` رفض أن يصدر حكمًا في التشغيل
51698165318: قرأ سجلّ السجل فوجده مكتوبًا من سجل لم يسجّل جمل التعداد، فقالها بجملته وخرج 78 بدل أن يمرّر 15 صفًا
لا يستطيع ضمانها. هذا هو السجل الذي مات قبل أن ينتهي - انظر أدناه - فالرفض كان صحيحًا، وهو البرهان على أن القاعدة
قابلة للتنفيذ: بوابة تفضّل «لا أستطيع أن أجيب» على أن تقرأ سجلًا ناقصًا كأنه تغطية.

**والحكم الذي لم يكن صار حكمًا.** في التشغيل 51704002620 على `edc57afa` قرأ `check:populations` سجلّ السجل ووجد
فيه ما يحتاجه، فطبع جملته وخرج 0:

> populations: 18 of 21 gate(s) emitted their declared sentence (21 read from the register's record at
> /tmp/pharmaos-register/progress-edc57afa.json, 0 measured here because no register step runs them); not emitted:
> 0 crashed, 0 exited non-zero without a sentence, 0 printed nothing and exited zero, 0 hung, 0 not in the record,
> 3 exempt (not applicable or could not run)

واحد وعشرون هو كل صف يعلن جملة تعداد، وثمانية عشر هي التي أخرجتها، والثلاث المعفاة مسمّاة لا مطروحة. والفرق بين
هذا وبين إعادة التشغيل التي كلّفت حكمين في ليلة واحدة هو أن البوابة صارت تقرأ سجلًا كُتب من التشغيل نفسه بدل أن
تعيد تشغيل الصفوف: «0 مقيسًا هنا» تعني أن كل صف تعلنه صار خطوة في السجل، فلا شيء يعمل مرتين. وهذا الرقم - 18 من 21
وخروج 0 - هو ما لم يصل إلى هذا الملف في الدفعة السابقة، وقد وصل الآن بجملته كما طبعها التشغيل لا كما أتذكّرها.

**والسجل مات وهو يكتب، لا عند بوابة.** التشغيل 51698165318: بدأت الوظيفة 01:00:22 وعاش السجل من 01:00:45 إلى
01:06:29 - 5m44s - وآخر ما في السجل stderr لـvitest مقطوعًا في منتصف سطر، ثم ELIFECYCLE، ثم `check:register exit 1`
بلا جملة بوابة ولا سطر FAILED ولا سطر REGISTER. السبب إصلاحي أنا في الدفعة السابقة: استبدلت
`process.stdout.write` بـ`writeFileSync(1, said)` حتى لا يضيع حكم بوابة عند الخروج، وfd 1 في الراكن أنبوب غير
متزامن، فدفعة 300KB من مخرجات الاختبار تملؤه، فيرمي EAGAIN، والاستثناء غير الملتقَط يكتب رسالته إلى الأنبوب نفسه
المسدود - فخرجت العملية 1 ولم تقل شيئًا. إصلاحٌ لـ«حكم موجود ولا يُقرأ» أنتج حكمًا موجودًا ولا يُقرأ. صار
`writeAll` يكتب بـ`writeSync` عند الموضع نفسه ويعامل EAGAIN كـ«ليس الآن»، وبعد 20000 رفض يكتب الباقي إلى
`/tmp/pharmaos-register/spilled-<step>.log` ويطبع سطرًا يقول أين ذهب - فلا تضيع المخرجات ولا يتعلّق السجل على
أنبوب لا يقرأه أحد.

## 13. ما الذي ينتج حكمًا في هذا المستودع، ومن يقرأه؟

الليلة أنتجت خمس طرق لحكم يوجد ولا يُقرأ، وليست خمسة أخطاء بل خطأ واحد بخمسة وجوه: السقف الذي ألغى الحكم،
والعدّاد الذي فقد تعداده، والسكربت الذي لم يكن يمكن أن ينجح، والأنبوب الذي أسقط البايتات، ورمز الخروج الذي لم
يُعرّف معناه لأحد. والوجه الذي سيلبسه غدًا وجه لم نره بعد. فالسؤال الذي يُختم به هذا الملف ليس قائمة بل سؤال،
ومعه ما نعرفه الآن من مرشّحين:
- 103 مدخلات في `plant-audit.json` ليست بعد بصيغة «أمر ورمز خروج مُشاهَد».
- 24 خطوة في السلسلة لا يشغّلها `pre-land.sh`.
- 14 بوابة لا يشغّلها أي جهاز (السقف 14).
- قائمة `prettier-owned` فيها 6 ملفات مقابل 88 غير منسّق.
- كل خطوة في مسار عمل قارئها الوحيد شخص لا يفتح التبويب.

**وسؤال الدرجات، بصراحة.** العلامة التجارية في `brand.tsx` كانت ترسم بخط المتصفح الافتراضي وبحجمه وبتباعده على كل
شاشة، لأن `font-family` و`font-size` و`font-weight` و`letter-spacing` كُتبت كأسماء سمات SVG على عنصر React، وReact
يُسقط أي خاصية لا يعرفها. والشاشات المتأثرة: الشريط العلوي (`topbar.tsx`) وهو على كل شاشة، وصفحة الدخول
(`login/page.tsx`)، وصفحة رمز الدخول (`login/code/page.tsx`). فإذا كانت الشاشات قد صُوّرت وقُيّمت في المرحلة الأخيرة
- مرحلة الطباعة إلى المعايير العالمية - فالطباعة التي قُيّمت لم تكن الطباعة التي تُرسم في الشريط العلوي، وأي درجة
أُعطيت لشاشة تحمل هذا الشريط تحمل هذا التحفّظ معها. لا يُعاد فتح الدرجات الليلة: يُسمّى الأثر، ويُترك لبندٍ خاص به.

**وخطوةُ PowerShell تحلّ الطبقة الأولى فقط، ويجب أن يُقال ذلك قبل أن تُقرأ كأنها إثبات.** الخطوة الجديدة تُحلّل كل
ملف `.ps1` متعقَّب - 41 ملفًا - بـ`[Parser]::ParseFile`، فأول تنفيذ لها وجد ملفًا واحدًا لا يُحلَّل:
`installer/verify/Test-SupportDiagnostics.ps1`، والسبب `$ExpectedMode: ` داخل نص بين علامتَي تنصيص، والنقطتان بعد
اسم متغيّر تعنيان نطاقًا للمُحلِّل. أي أن سكربت تحقّق كاملًا في مسار المُثبِّت لم يُشغَّل قطّ، على أي آلة، منذ كُتب.
وما تثبته الخطوة هو أن الملفات تُحلَّل، لا أنها تعمل: لا تقول إن أثر المُثبِّت ينفّذها بالترتيب ولا بالمعاملات
الصحيحة، ولا أن أيًّا منها نجح مرّة. الطبقة التالية تحت هذه الخطوة هي «هل شُغّل هذا السكربت ورأى أحد نتيجته»،
وهي نفس السؤال الذي فتح هذا القسم.

## 14. أربعة عيوب في المنتج، لا في السجل: وما كان الصيدلي يختبره

البوابات الأربع أدناه قاست وأصدرت حكمًا، والحكم صحيح، فالعيب في المنتج لا في العدّاد. كل رقم هنا من تشغيل
design-gates 51704002620 على `edc57afa`، والاقتباسات من مخرج التشغيل نفسه لا من ملخّص عنه.

**1. `check:x-scroll` - ثلاثة عشر شريطًا يخفي محتواه.** الحكم: «FAIL 13 scroller(s) hiding content, 0 meant to
scroll, 285 fitting, of 298 measured over 68 page/width row(s)». والتوزيع كما طبعه التشغيل: audit 2 عند 390 و2 عند
1440، catalog 2 عند 390، designGrid 2 عند 390، cashier 1 عند 390، design 1 عند 390، designStage 1 عند 390،
reports 1 عند 390، shortages 1 عند 390. العيب كله على عرض الهاتف إلا اثنين. **ما يختبره الصيدلي:** عمود في جدول لا
يصل إليه أي تمرير - الرقم أو الاسم موجود في الشاشة ولا يوجد إصبع يوصله، ولا شيء على الشاشة يقول إن هناك المزيد.

**2. `check:nested-interactive` - اثنا عشر عنصرًا تفاعليًا داخل عنصر تفاعلي آخر**، من 1731 مقيسًا على 68 صف
صفحة/عرض. التوزيع: catalog 4 عند 390، license 2 عند 390 و2 عند 1440، inventory 1 عند كل عرض، shortages 1 عند كل
عرض. والصنف: زر داخل رابط بالعنوان نفسه («أضف دواءً من الكتالوج» في inventory)، وزرّا نسخ داخل `<summary>` في
license. **ما يختبره الصيدلي:** يضغط فيقع أحد أمرين لا يعرفه قبل الضغط، لأن الضغطة تصل إلى الرابط أو إلى الزر حسب
موضع الإصبع داخل الصندوق نفسه؛ وعلى قارئ الشاشة قد لا يُعلَن العنصر الداخلي أصلًا.

**3. `check:painted` - ثمانية عناصر تحكم لها صندوق ولا بكسلات لها**، من 1523 مقيسة على 68 صفًا. سبعة منها على
audit عند 1440 وحده: «audit @1440: 46 control(s) in the viewport - 39 painted, 7 with a box and no pixels».
**ما يختبره الصيدلي:** عنصر يحتل مساحة على الشاشة ويستقبل الضغط ولا يُرى - مساحة فارغة تُضغط بالخطأ، أو عنصر
مفيد موجود ولا يدلّ عليه شيء.

**4. `check:contrast-rendered` - خمسة صفوف تحت 4.5:1** من 3684 عقدة نص مقيسة على 36 صف صفحة-حالة-عرض، وصفر غير
مُتحقَّق. **ما يختبره الصيدلي:** نص لا يُقرأ في ضوء الشمس أو على شاشة رخيصة، وهو النص الذي يقرأه ليقرّر. وفي هذه
البوابة عيب أداة فوق عيب المنتج: خرجت 1 بلا سطر FAIL، والسجل كتب عنها «exited 1 ... WITHOUT A REASON - it printed
no FAIL line» و«Last line it printed: 36 page-state-width rows, 3684 text nodes measured, 0 unverified, 5 failing
rows». فالصفوف الخمسة غير مسمّاة في أي مخرج، ومن يصلحها لا يعرف من أين يبدأ. تُصلَح الأداة أولًا.

**والتحفّظ على الدرجات، لأنه لا تُعاد الليلة.** كل شاشة أثبتت هذه الأربع أنها كانت معطوبة وهي تُحسب تحمل تحفّظًا
في درجتها حتى تُقاس نظيفة: audit, catalog, cashier, design, designGrid, designStage, reports, shortages (من
`check:x-scroll`)، inventory, license (من `check:nested-interactive`)، audit مرة أخرى (من `check:painted`). أما
الصفوف الخمسة في `check:contrast-rendered` فلا تُضاف شاشاتها إلى هذه القائمة، لأن البوابة لم تسمِّها: تحفّظ على
شاشات لم تُسمَّ تحفّظ لا يُتحقَّق منه.
