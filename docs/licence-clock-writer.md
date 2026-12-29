# The licence clock-writer credential

For two readers in one document: the person installing PharmaOS at a pharmacy, and the person taking the support call when activation fails.

**Language.** Written in English, because every operator document in the repository is in English and support reads the tree. The sentences the pharmacist actually sees are Arabic by default, so each one is quoted in the Arabic that appears on screen, with its English mirror beside it. Quotes are verbatim from `apps/web/src/lib/i18n.ts`.

Every claim about the product carries a `file:line` from the branch `feat/enterprise-transformation` at commit `b6430198`. No command in this document was executed; each one is read out of the repository. See the last section for what that leaves open.

---

## The one sentence to repeat to a pharmacist

PharmaOS keeps a tamper-proof log of licence events, and the clock writer is a small database login that may only add a new line to the end of that log. It cannot read the log back, change a line, or delete one.

The migration says the same thing in its own words: a serving process that can rewrite its own clock chain is not anti-tamper (`supabase/migrations/20261212002100_license_clock_writer_role.sql:3-11`).

## Who provisions it

Nobody at the pharmacy, and nobody at support. The application provisions it for itself, in three automatic steps:

1. **The role**, created with no login, by the migration: `CREATE ROLE chain_writer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS` (`supabase/migrations/20261212002100_license_clock_writer_role.sql:15-22`).
2. **The login and its password**, in the shared role-provisioning step: `ALTER ROLE "chain_writer" LOGIN ...` followed by `PASSWORD '<from the keystore>'` (`apps/api/src/pharmaos_api/services/db_roles.py:128-137`).
3. **The password itself**, generated as `secrets.token_urlsafe(32)` and written to the device keystore the first time it is needed (`apps/api/src/pharmaos_api/migrations_runner.py:415-420`). On an installed device it is minted even earlier, with the other device secrets, by `device-init` (`apps/api/src/pharmaos_api/cli.py:1400-1403`).

When it runs on a real device: the Electron launcher's first run does `device-init` (initdb plus keystore) (`apps/desktop/src/runtime/orchestrator.ts:342-354`), and the API applies migrations and the role-provisioning step at startup (`apps/api/src/pharmaos_api/main.py:224-235`, `migrations_runner.py:387-427`). The installer's administrator step deliberately does none of this; it happens in the daily user's session (`installer/install-steps.ps1:1-3`). On a developer machine the equivalent is `python -m pharmaos_api.cli migrate` (`README.md:44-51`).

**One trap worth knowing at install time.** The SQL-only runner `packages/db/scripts/apply-migrations.sh` creates the role and the grants and records the migration as applied, but it cannot create the login or set the password (`README.md:44-48`). A database built that way has a `chain_writer` that exists and cannot log in. The README already warns about it; this document says what the pharmacy sees when it happens.

## What the credential may do

Exactly two things (`supabase/migrations/20261212002100_license_clock_writer_role.sql:24-29`):

- `INSERT` on `license_clock_events`
- `SELECT` on three columns of the same table: `seq`, `entry_hash`, `high_water_utc`

It cannot read the event itself (`event_type`, `origin`, `observed_at`, `ref`, `anomaly_count`), cannot update or delete, and has no access to any other table. The same migration file also grants `UPDATE` on `license_state` to `app_user` (`:40`), which is a different role and a different purpose.

## What breaks when it is missing

1. **Licence activation fails.** Every activation appends one clock event, and that append is the only write that uses this login (`apps/api/src/pharmaos_api/licensing/activation.py:225-241`). A fresh install cannot be activated.
2. **Nothing else says so.** The device boots, sells and looks healthy. Routine licence events that cannot be appended are logged and swallowed (`apps/api/src/pharmaos_api/licensing/state.py:932-938`).
3. **It fails late and quietly.** The API runs migrations at boot and treats a migration failure as non-fatal (`apps/api/src/pharmaos_api/main.py:244-255`). So a role-provisioning failure at boot leaves a serving device whose activation will fail later, with nothing on screen about it. The CLI is the loud path: `migrate` prints `migrate failed: ...` to stderr and exits 1 (`apps/api/src/pharmaos_api/cli.py:450-459`), and that message names the credential and says the database is not a usable device (`migrations_runner.py:435-441`).

## What the operator sees, and what it means

The screen never says "clock writer". A failed activation comes back as HTTP 500 with code `E-SYS-001`, message `Unexpected error.`, and `details` carrying an `incident_id` and a `failure_class` (`apps/api/src/pharmaos_api/main.py:993-1020`). The class is decided from the exception type and SQLSTATE, never from message text (`apps/api/src/pharmaos_api/failure_class.py:48-71`), and the licence screen turns it into a sentence plus the incident id (`apps/web/src/components/license-upload.tsx:28-60`).

| Screen sentence (Arabic / English) | `failure_class` | What actually happened |
| --- | --- | --- |
| "قاعدة البيانات رفضت تسجيل الدخول..." / "The database refused the login. The credentials are wrong or have changed; contact support to fix them." (`i18n.ts:3133-3134`, `7916-7917`) | `credential` | The login does not exist, is not permitted to log in, or its password differs from the keystore. On an installed device this is almost always "the database was never migrated by the application" |
| "تعذر التحقق من ترخيص البرنامج. تواصل مع الدعم الفني" / "Could not verify the software licence - contact support" (`i18n.ts:3139-3140`, `7922-7923`) | `unclassified` | The keystore holds no chain-writer entry at all, so the append cannot even build a URL (`apps/api/src/pharmaos_api/db.py:206-214`) |
| "الحساب ينقصه إذن يحتاجه لهذه العملية..." / "The account is missing a permission this operation needs..." (`i18n.ts:3135-3136`, `7918-7919`) | `permission` | The login works but the `GRANT` is gone, for example a restore that dropped ACLs |
| "قاعدة البيانات تحتاج تحديثًا قبل الاستخدام..." / "The database needs updating before it can be used..." (`i18n.ts:3137-3138`, `7920-7921`) | `migration` | `license_clock_events` is not there |
| "قاعدة البيانات غير قابلة للوصول..." / "The database cannot be reached..." (`i18n.ts:3131-3132`, `7914-7915`) | `connection` | The append is dialling a host, port or database that is not listening |

Under the sentence, the screen keeps `رقم الحادث: {id}` / `Incident: {id}` (`i18n.ts:3145`, `7928`).

**What the incident id is for.** The API log line is `Unhandled error incident_id=<id> failure_class=<class>` (`main.py:1006-1012`), written immediately above the exception. For the missing-credential case the exception's own message names the credential and the endpoint it would have dialled (`db.py:209-214`, with the endpoint formatted by `config.py:457-470`). The log file is `api.log` in the launcher's log directory (`apps/desktop/src/runtime/orchestrator.ts:427`), the same directory the launcher prints in its own failure messages (`:157-171`).

**A distinction support will otherwise miss.** If the keystore itself cannot be read on a production device, the route answers `E-LIC-009` with its own sentence ("مفاتيح أمان الجهاز غير متاحة..." / device security keys unavailable, `i18n.ts:708`, `5543`) instead of `E-SYS-001` (`apps/api/src/pharmaos_api/routers/license.py:181-187`, `errors.py:207`, `apps/api/src/pharmaos_api/security/keystore.py:131-146`). So `E-SYS-001` with class `unclassified` means the keystore answered "no such entry", not "I could not read it".

## The override: `PHARMAOS_CHAIN_WRITER_URL`

When set, it is used verbatim: no password from the keystore, no host, port or database derived from anything (`apps/api/src/pharmaos_api/config.py:422-426`).

**When to use it.** Only when the clock ledger genuinely lives somewhere else: a split-database deployment, or a test rig with its own cluster. The repository's own examples are a rig DSN (`docs/dev/stores-rig.md:42-48`) and a rehearsal DSN (`docs/dev-real-stack-rehearsal.md:78-80`). The licensing test fixtures set it per cloned database for the same reason (`apps/api/tests/licensing/conftest.py:146-155`).

**Format.** It must be an asyncpg URL, `postgresql+asyncpg://user:password@host:port/database`, because the string goes straight into `create_async_engine` (`db.py:215-222`) and the device does not ship `psycopg2` (`config.py:450-451`). A `postgresql://` URL without `+asyncpg` is not equivalent.

**When not to use it.** Not to make a pharmacy's activation work. It makes activation succeed by writing the ledger somewhere else or as a different role, which is the one thing the credential exists to prevent, and it hides a device whose migrations never ran. The right move on a pharmacy device is `migrate`.

**What it does not do.** It creates nothing. If the override names a role that cannot log in, the failure is the same 500 with the same sentence.

## Checking it is healthy without reading code

1. `python -m pharmaos_api.cli device-health` prints presence-only booleans for every device secret, `CHAIN_WRITER_PASSWORD` included (`apps/api/src/pharmaos_api/cli.py:1955-1958`, `:2141-2142`, `:1549-1571`; `keystore.py:66-75`, `:539-550`). `true` means the keystore holds a password. It says nothing about the database side.
2. `GET /api/v1/health` prints `database` and `chain_database` (`main.py:1041-1074`). Equal names mean the append is aimed at the same database the application uses. Honest limit: with no credential at all, `chain_database` falls back to `database` (`main.py:1069`), so a matching pair is not proof the credential exists.
3. `python -m pharmaos_api.cli migrate --preflight-only` prints the plan and changes nothing (`cli.py:425-427`). It does not check the credential.
4. The only end-to-end proof is an activation that returns `active`. The gate that proves it on a database built by the migrations alone is `apps/api/tests/test_license_activation_fresh.py:1-13`, which asserts the migration ledger, the credential file and the activation result (`:90-119`).

So a support call has three steps: `device-health` for the keystore half, `/api/v1/health` for the target half, then an activation attempt for the whole path. If step 1 says `true` and the activation still answers the credential sentence, the database half is missing and the repair is `migrate`.

## Repair

`python -m pharmaos_api.cli migrate`, which connects as the owner by default (`cli.py:404-408`). Role provisioning runs on every migrate, pending migrations or not (`migrations_runner.py:387-427`), so it converts an existing `NOLOGIN` `chain_writer` into a login carrying the keystore password. That is the documented repair for a database built by the SQL-only runner.

**One hole the source shows, worth knowing before a support call depends on it.** `ensure_roles` creates only the roles named in a dump's ACL statements, plus the application role (`db_roles.py:104-111`); `chain_writer` is not in that list. If the role does not exist at all while the migration is recorded as applied, `migrate` will not create it, and it still exits 0. In that state the role has to be created from the migration's own SQL, which is idempotent (`supabase/migrations/20261212002100_license_clock_writer_role.sql:15-29`), run the way `apply-migrations.sh` runs a migration file:

```
psql "$DATABASE_URL" -1 -f supabase/migrations/20261212002100_license_clock_writer_role.sql
```

After that, `migrate` sets the password. This command was not executed in this review; it mirrors `packages/db/scripts/apply-migrations.sh:41`. The restore path does create the role, because it provisions the roles the dump names (`apps/api/src/pharmaos_api/services/backup_service.py:1147-1160`), which is why a restored device and a hand-built one fail differently.

## Where the source disagrees with the briefing this document was written from

- **The grant is narrower than "SELECT on the high-water columns".** It is `SELECT` on three named columns, `seq`, `entry_hash` and `high_water_utc` (`migration:29`). The same file also grants `UPDATE` on `license_state` to `app_user` (`:40`), which belongs to the activation path but not to this credential.
- **`migrations_runner.py` is not the first minter on an installed device.** `device-init` mints the password before `initdb` (`cli.py:1400-1403`); the migrations step mints it only if it is still absent (`migrations_runner.py:415-420`).
- **"`db_roles.py` turns it into a login" is conditional.** It does so only for a role that already exists, created by the migration or by a restore's dump ACLs. It never creates `chain_writer` itself (`db_roles.py:104-111`, `:128-137`).
- **The activation handler item in the briefing is already closed in this tree.** A form content type no longer destroys the body: the guard keeps it (`apps/api/src/pharmaos_api/branch_access.py:285-310`) and the test expects a licence answer, `E-LIC-003`, for a form post of a junk file (`apps/api/tests/test_form_body_is_not_consumed.py:19-30`).

## What this document does not establish

- **Nothing here was executed.** Every statement is read from the tree at `b6430198`. No device, cluster or API was run, so the exact sentence a given build renders, and the exact log line, are as the source reads, not as observed on a machine.
- **The Windows keystore path per version.** The credential lives in the OS keystore in production and in a `0600` file under `.pharmaos-devkeys` outside it (`keystore.py:110-146`, `:149-168`). This document does not say what a specific Windows build does when Credential Manager refuses a write.
- **Whether the chain that does exist verifies.** This is about the ability to append, not about integrity. A broken or rolled-back chain is a different subject with its own runbook: `docs/runbooks/licence-recovery.md`.

## The lockout after a clock jump: measured 2026-12-27, and the decision it needs

**What happens.** The licence ladder reads `effective = max(now, mark)`, and every boot folds its own
clock into the mark (`high_water := max(old, now)`). One wrong clock - a dead CMOS battery, an owner
typing the year, a machine that boots in 2027 - therefore puts the mark past the licence term, and
every later boot is answered from that mark. `state.py` says so where it happens: "folding now in is
what makes a forward-poisoned clock STICK (and a new-file activation is its only cure)".

**Measured.** Activate a 365-day licence at `now`, boot at `now + 400 days`, then boot again at
`now + 1 day` with the clock corrected and nothing else changed: the status is `clock_ahead`, not
sellable, and the diagnostic is `clock_ahead:clock:<seconds behind>`. The only cure is a licence file
issued at or after the last activation. That is pinned deliberately by
`apps/api/tests/licensing/test_the_clock_that_comes_back_is_its_own_state.py`
`::test_the_corrected_clock_is_clock_ahead_and_not_sellable`, so it is the rule, not an accident:
the same comparison that catches a rewritten history catches an honest correction, and the code
says it "used to answer tamper, set the durable flag, and have no route back to selling" - the
route it gained is the file.

**Why there is no local cure today, stated as the attack it would open.** Any rule that lets a
corrected clock sell again also lets a pharmacy keep selling after the term: set the clock forward
(a boot that gains nothing), set it back, sell on the old date, repeat. The fold is what makes the
second step detectable, so a cure has to be paid for somewhere other than the fold. The two ways to
pay:

1. **Keep it as it is** - a new file is the cure. Cost: a till is dark from the moment the clock
   jumps until the vendor issues a file, which can be a day.
2. **A bounded correction window, like the 7-day device-mismatch window** - after a corrected clock
   is observed, allow selling for a fixed window, recorded on the licence row and in the chain.
   Cost: the window is farmable unless the budget is spent from the chain and is rolling (for
   example, one window per 365 days counted from the chain's own `clock_ahead` observations). With
   a per-jump allowance and no rolling budget, the attack above recovers a full window each time.

This is a product decision, not a defect to fix quietly: option 2 buys uptime by spending some of
the anti-rollback guarantee, and the guarantee is the thing the licence exists to provide.
### The window that answers it, and the discriminator that decides who gets one

Decided 2026-12-28: a device whose clock comes back sells for **72 hours, once per rolling 365 days**,
granted only on the boot that observes the correction, recorded as its own `clock_correction` event in
the chain, with the budget counted from those events rather than from a state row (a row is what a
restore rewrites). The status is `clock_correction`, so the screen can show the deadline instead of
pretending to be `active` or hiding inside `clock_ahead`.

**The discriminator, which is the part that is easy to get wrong.** The obvious test - "is the
licence's `issued_at` at or after the last activation?" - is WRONG, because a file is signed before it
is activated, so every healthy device would read as uncured and wear a three-day warning strip in
perfect order. What actually distinguishes the two cases is **which mark is ahead of the clock**:

- when the floor that disagrees with the clock is the ACTIVATION itself, the device already holds a
  file activated at or after the disagreement (`licensing/activation.py:366-376` clears the
  observation on exactly that comparison, and a forward-clock activation is ignored until the clock
  returns) - that device is cured and gets no window;
- when the floor is a BOOT mark, nobody has been sent a new file, and the window is the cure.

Measured in `apps/api/tests/licensing/test_the_clock_that_comes_back_is_its_own_state.py`: a corrected
clock answers `clock_correction` with a deadline; a device cured by a newer file answers `active` with
no deadline and **no `clock_correction` event**; a second correction two months later is refused and
the chain still holds exactly one event; the deadline the screen shows equals the event's `ref`.
