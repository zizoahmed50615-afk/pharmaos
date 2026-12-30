# PharmaOS Offline Installer (Windows)

مثبّت واحد `PharmaOS-Setup-x.x.exe` (~522MB) يعمل على جهاز ويندوز **نظيف تماماً** —
بدون Docker ولا Python ولا Node.js ولا PostgreSQL ولا Redis — وبدون إنترنت.
التشغيل اليومي بحساب Windows **عادي** (غير مرتفع الصلاحيات).

## بنية الجهاز بعد التثبيت

```
C:\Program Files\PharmaOS\            PharmaOS.exe (Electron orchestrator) + resources:
  api\pharmaos-api.exe                  FastAPI مجمّد بـ PyInstaller (onedir)
  pg\                                   PostgreSQL 17.11 (EDB binaries كاملة: initdb, pg_ctl, psql, pg_dump, pg_restore)
  web\node.exe + apps\web\server.js     Next.js standalone + Node 22.23.3 المجمع
  watchdog.ps1, setup.html, install-steps.ps1, uninstall-steps.ps1

C:\ProgramData\PharmaOS\              البيانات (مالكها المستخدم اليومي):
  pgdata\                               بيانات PostgreSQL (initdb أول تشغيل: SCRAM + ICU ar-EG)
  backups\  logs\                       النسخ المشفرة + السجلات
  caddy\Caddyfile.tills                 إعداد بوابة التِلات (اختياري، فيه سر البوابة)
  till-gateway\                         مساعد إعادة تحميل البوابة (اختياري، للقراءة والتنفيذ فقط)
  .env                                  غير الأسرار فقط — كلمة مرور DB في Windows Credential Manager (DPAPI)
```

## دورة التشغيل (Electron orchestrator)

منفذ free-check برسائل عربية → PostgreSQL (initdb أول مرة) → `pg_isready` →
`pharmaos-api.exe` (انتظار `/api/v1/health`) → `migrate` (idempotent) →
`node.exe server.js` → نافذة على `127.0.0.1:3000`. الإغلاق يوقف بالعكس، و
**watchdog** منفصل يقتل الشجرة كاملة لو مات Electron (لا عمليات يتيمة تحتجز المنافذ).
كل العمليات تعمل بنفس حساب المستخدم اليومي — مولّد مفاتيح DPAPI وقارئها واحد.

## أول تشغيل (wizard عربي)

`device-init` (كلمة مرور DB في الذاكرة → initdb → keystore → حذف آمن) →
`migrate` (كل ملفات `supabase/migrations/*.sql` بالترتيب الزمني + RBAC seeds من SQL المجمّد؛ لا عدد مكتوب بخط اليد هنا لأنه يتقادم في أول ترحيل جديد — عدد ترحيلات هذا الالتزام يطبعه `node installer/check-migration-count.mjs`) → wizard: مالك النظام + الفرع +
**كلمة مرور ويندوز مرة واحدة** (لتسجيل المهام "تعمل حتى بدون تسجيل دخول" — لا تُخزَّن) →
عرض **مفتاح استعادة النسخ الاحتياطي مرة واحدة** → `setup-complete`.

## المهام المجدولة (تسجلها أول تشغيل بصوت المستخدم اليومي)

| المهمة                    | الجدول                                                                                 |
| ------------------------- | -------------------------------------------------------------------------------------- |
| PharmaOS-Backup           | يومياً 02:00 (`backup create`)                                                         |
| PharmaOS-Compliance-Drain | كل 15 دقيقة (`compliance-drain` — fail-closed في production بلا بيانات ETA/EDA حقيقية) |
| PharmaOS-Expiry-Sweep     | يومياً 03:30                                                                           |
| PharmaOS-Alerts-Evaluate  | يومياً 03:45                                                                           |

المهام الأربع تُسجَّل بخاصية **Start when available** (‏`Set-ScheduledTask` بعد `schtasks /Create`،
لأن `schtasks` لا يملك مفتاحاً لها): جهاز الصيدلية مطفأ الساعة 02:00، وبدون هذه الخاصية تُلغى نسخة
اليوم بصمت ولا يظهر إلا تنبيه «النسخة قديمة». تسجيل المهام يجري في أول تشغيل و**يُعاد في كل إقلاع**،
فتصل الخاصية إلى جهاز ثُبِّت ببناء أقدم. القياس على ويندوز: `installer\verify\Verify-ScheduledTasks.ps1`.

## البناء (من جذر المستودع، جهاز التطوير)

```powershell
powershell -ExecutionPolicy Bypass -File installer\build-installer.ps1
```

قبل البناء يجب توفير artifact إصدار DDI المعتمد. لا يعتمد البناء طويل الأجل
على وجود `outputs` محليًا؛ استخدم متغير البيئة `DDI_DATASET_DIR` للإشارة إلى
مجلد artifact المفكوك، وستتحقق مرحلة التحضير من الإصدار والاعتماد و`SHA-256`
وتنسخ الملفات التشغيلية فقط إلى `installer\dist\ddi`:

```powershell
$env:DDI_DATASET_DIR = "D:\artifacts\ddi\0.5.0-machine-extracted-unreviewed"
powershell -ExecutionPolicy Bypass -File installer\build-installer.ps1
```

يجب أن يكون المجلد مطابقًا لـ`installer/ddi-runtime-release.json`، ولا يجوز
وضع الأدلة الخام أو طابور المراجعة داخل المثبّت.

الخطوات: تنزيل الثنائيات المثبتة (+SHA256 → `runtime-manifest.json`) → فحص VC++
empirically (**النتيجة الحالية: لا حاجة لأي VC++ Redistributable — CRT ثابت في
ثنائيات EDB**) → PyInstaller onedir → Next standalone + node.exe → NSIS
per-machine. انظر `runtime-manifest.json` للمطابقة بين المُختبر والموزَّع.

## قائمة تحقق النشر (قبل أول صيدلية حقيقية)

- [ ] **(أ)** تثبيت نظيف على VM ويندوز (Defender الافتراضي نشط بلا استثناءات) — والتثبيت يعمل من أول فتح
- [ ] **(ب)** ترقية فوق نسخة قائمة: `pgdata` يبقى، لا إعادة initdb
- [ ] **(ج)** تثبيت بحساب admin → أول تشغيل بمستخدم عادي مختلف: المهام تحت حسابه، وعميل بـ`national_id` يُقرأ بعد إعادة تشغيل (roundtrip DPAPI)
- [ ] **(د)** انقطاع قسري منتصف wizard/استيراد كتالوج → الاستئناف يكمل من أول خطوة ناقصة بلا تكرار
- [ ] **(هـ)** تعافٍ عبر الأجهزة: نسخة احتياطية → VM جديدة → `backup import-key` (stdin) + `backup restore` → `national_id` يُقرأ
- [ ] **(ز)** logout → تشغيل مهمة النسخ يدوياً → تنجح ويُقرأ DPAPI
- [ ] **(و)** قتل قسري لـElectron (Task Manager) → 5433/8000/3000 حرة → إعادة فتح نظيفة

## بوابة التِلات على الشبكة (اختياري)

البوابة مطفية افتراضيًا (`TILL_GATEWAY_ENABLED=false`). لما تتشغّل، القائمة المسموحة
بقت من سجل التِلات نفسه، وأي تغيير فيها لازم يوصل للبوابة قبل ما يتسجل. التغيير
بيوصل بإعادة تشغيل بوابة Caddy (الـ admin API مقفول، فـ`caddy reload` مش متاح)،
وده بيحصل بمساعد مثبَّت، مش بأمر بيكتبه المشغّل.

```powershell
# مرة واحدة، من PowerShell مرتفع، بعد ما مجلد بيانات PharmaOS يكون موجود
powershell -ExecutionPolicy Bypass -File installer\till-gateway\Install-TillGatewayHelper.ps1

# ثم شغّل البوابة، وبعدها سكربت القبول (نصه في installer\verify\README.md)
powershell -ExecutionPolicy Bypass -File installer\verify\Verify-TillGateway.ps1
```

المساعد مش مثبَّت = تغيير القائمة بيترفض بـ`E-TIL-001` (503) بدل ما يكتب ملف محدش
بيقراه. و«إيقاف الوصول للشبكة» إجراء إداري منفصل (`POST /api/v1/tills/lan-access`)
بيخلي البوابة تخدم صفر تِلات بينما الجهاز الرئيسي شغال عادي، وقابل للرجوع ومُدقَّق.

## قاعدة عند تشغيل أمر أصلي من سكربت (اقرأها قبل ما تكتب سطر `& $exe`)

**ممنوع تاخد إخراج أمر أصلي في pipe، وممنوع تشغّله جوه function.** لو كتبت `$out = & $exe ... 2>&1` أو
`& $exe | Out-Null` — أو حتى `& $exe` لوحده **جوه function** — على `pg_ctl start` أو `pg_ctl stop` أو
`pharmaos-api backup restore` أو `device-init` أو أي أمر بيبدأ خدمة أو عملية ويتسيب شغالة، العملية الابن
بتورث طرف الكتابة في الـpipe، والـpipe ما بيقفلش أبداً، والسكربت يستنى للأبد. العلامة المميزة: الخطوة تقعد
من غير أي إخراج لحد ما الـtimeout يقتلها، وآخر سطر في اللوج هو الأمر اللي قبلها.

**والجزء اللي مش بديهي، وهو اللي ضيّع تشغيل رابع:** `& $exe` على مستوى السكربت بيدّي الابن الـconsole،
لكن **جوه function** PowerShell بيدّي الابن pipe — حتى لو مفيش `|` مكتوب ولا متغير بياخد الناتج — لأن ناتج
الـfunction لازم يكون قابل للتجميع. `pg_ctl` بيخرج، والـpostmaster اللي بدأه بيفضل ماسك طرف الكتابة،
فالاستدعاء ما بيرجعش غير لما الداتابيز تقف، أي أبداً. الدليل: التشغيل 52720413766 كان مفيهوش pipe ولا
`2>&1` ولا capture في الملف كله، وبرضه علّق خمسة عشر دقيقة على `& $pgCtl start` جوه helper — ونفس السطر
على مستوى السكربت في 52701657885 خلّص في ثواني.

الطريقة الآمنة الوحيدة اللي بتشتغل في أي مكان (جوه function أو برّاها):

```powershell
$proc = Start-Process -FilePath $exe -ArgumentList @('device-init') -NoNewWindow -PassThru `
    -RedirectStandardOutput $outFile -RedirectStandardError $errFile
if (-not $proc.WaitForExit(300000)) { throw "$exe did not exit within 5 minutes" }
$code = $proc.ExitCode
Get-Content -LiteralPath $outFile | ForEach-Object { Write-Host ('  | ' + $_) }
```

**و`-Wait` ممنوع، وده فخ تاني خالص.** على ويندوز `Start-Process -Wait` بيستنى **شجرة** العمليات كلها،
مش العملية اللي بدأتها بس — فلو `pg_ctl start` خرج والـpostmaster لسه شغال، الاستدعاء ما بيرجعش. ده اللي
حصل في 52727415439: الأمر كان `Start-Process ... -Wait` والإخراج اتكتب في الملف فعلاً، والسكربت قعد
مستني ١٤ دقيقة لحد ما الـtimeout قتله. الصح: `-PassThru` من غير `-Wait`، وبعدها
`$proc.WaitForExit(ms)` بمهلة، و`Kill()` لو المهلة خلصت — نفس اللي `Invoke-RehearsalProcess` في
`launch-rehearsal.ps1` بيعمله من الأول.

الابن بياخد **ملفات** مش pipe، فمفيش حاجة ممكن تتعلّق. وده اللي `installer/verify/Test-BackupRestore.ps1`
بقى بيعمله في كل أمر (دالة `Invoke-Logged`)، وهو نفس اللي `Invoke-RehearsalProcess` في
`launch-rehearsal.ps1` بيعمله.

البديل التاني مسموح بشرط واحد: **على مستوى السكربت، من غير أي إعادة توجيه ولا pipe** —
`& $pgCtl -D $PgData start -l $PgLog` ثم اقرأ `$LASTEXITCODE` (زي `install-steps.ps1`). لو السطر ده
اتنقل جوه function، بيرجع يعلّق.

اللي حصل فعلاً، أربع تشغيلات، كلها في الهارنس ومفيش واحدة فيهم عن النسخ الاحتياطي نفسه:
`52701657885` (stderr دخل الـpipe تحت `Stop`، فضاع سبب الفشل)، `52706507726` (`& $pgCtl start | Out-Null`)،
`52713423190` (`device-init` جوه helper)، `52720413766` (`& $pgCtl start` جوه helper، من غير أي pipe)،
`52727415439` (`Start-Process -Wait` على `pg_ctl start`).

**والقاعدة دي مش تعليق في README.** `installer/verify/Assert-NoNativeCapture.ps1` بيقرأ الـsyntax tree
لكل ملف `.ps1` تحت `installer\` ويفشل على أربع أشكال: `2>&1`، وقيمة متخزنة في متغير، وpipe على أمر أصلي،
وأمر أصلي جوه function، و`Start-Process -Wait` — وبيشتغل في `till-gateway-windows.yml` قبل أي خطوة تانية،
مع self-test بيثبت إنه بيعرف يبقى أحمر (13 حالة). الاستثناءات المسموحة (git، python، node، tar، icacls، `--version`،
`caddy validate`، `pg_isready`، `export-key`، `powershell -File`) مكتوبة في الملف نفسه بقصد، وأي أمر مش
منها بيفشل الجيت حتى لو شكله آمن.

## حدود معروفة

- المثبّت **غير موقّع** → SmartScreen: "More info → Run anyway" (التوقيع بند لاحق).
- النسخ الاحتياطي المجدول مسجّل "run whether user is logged on or not" بكلمة مرور
  الويندوز التي أدخلها المستخدم في الـwizard لحظياً — تغيير كلمة مرور الويندوز
  يتطلب إعادة تسجيل المهام.
- auto-update غير منفّذ: الترقية = تشغيل المثبّت الأحدث فوق القديم (البيانات تبقى).
- مساعد بوابة التِلات وسكربت قبولها **متجربوش على ويندوز في بيئة التطوير** (مفيش
  ويندوز هناك): لوجيك المساعد اتجرب على لينكس بـ`caddy` وهمي، لكن استدعاءات ويندوز
  (`Get-CimInstance`، `icacls`، `-WindowStyle`) لسه محتاجة تشغيل على جهاز حقيقي.
- **حالة باقية في صلاحيات مجلد البوابة:** المجلد `caddy\` يمنح Modify لـSYSTEM وAdministrators
  ولحساب التثبيت **ولمستخدم الجلسة التفاعلية** حين يختلف عنهما، لأن الملف يحمل رمز البوابة ولم يبقَ
  فيه منح لـUsers. الحالة التي لا يغطيها: أن يثبّت مسؤول IT وهو مسجّل دخول بحسابه، فيكون مستخدم
  الجلسة هو حساب التثبيت نفسه، ويبقى حساب الصيدلي بلا صلاحية. **ما يمسكها:** الكتابة تفشل برسالة
  503 تقول أي مجلد وأي صلاحية وأي حساب، والسجل يطبع الحسابات التي منحها المثبّت فعلاً. **وحلّها
  الصحيح لاحقًا، لا الآن:** أن تُكتب الإعدادات عبر الخدمة التي تعمل بـSYSTEM بدل ACL عليه أن يتوقع
  مسبقًا أي حساب سيشغّل المنتج.
