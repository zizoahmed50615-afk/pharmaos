# Proof: the five text guards fire

Two proofs, because one is never enough: the self-test plants a violation for
every gate in its own fixture tree, and each gate was also planted **on this
tree** and watched to fail naming the right file, line and value, then watched
to pass again once the plant was removed. `git status` after the five plants
showed only the gate set's own files, so no product file was left modified.

Tree: commit d134d7b, the bundle pharmaos-integration-d134d7b8.

## 1. The self-test

```
$ node scripts/guards/selftest.mjs
ok   G1 clean fixture passes with a population
ok   G2 clean fixture passes with a population
ok   G3 clean fixture passes with a population
ok   G4 clean fixture passes with a population
ok   G5 clean fixture passes with a population
ok   G2 hex run (the branch-name bug)
ok   G2 mojibake
ok   G1 Arabic key holding Latin
ok   G1 English key holding Arabic
ok   G1 seed column *_ar holding Latin
ok   G3 Arabic entry identical to English
ok   G3 Arabic entry with no Arabic
ok   G4 one word holding both scripts
ok   G4 Cyrillic lookalike inside a Latin word
ok   G5 one seeded value mixing both numeral systems
ok   G1 empty tree fails as "scanned nothing"
ok   G2 empty tree fails as "scanned nothing"
ok   G3 empty tree fails as "scanned nothing"
ok   G4 empty tree fails as "scanned nothing"
ok   G5 empty tree fails as "scanned nothing"
ok   allowlist entry with no reason is refused
ok   a reasoned allowlist entry skips one finding and says so
ok   a ratchet pin holds a known defect green and prints it
ok   a ratchet pin whose defect is gone is red
ok   G1: Arabic copy carrying a Latin brand stays advisory
ok   G5: a value in the other numeral system is counted, not fatal
ok   G2: legitimate unicode escapes in TypeScript are not flagged
ok   G3: a format-only value identical in both languages is not copy
ok   G4: an Arabic prefix on a Latin term is not a mixed word

text guards self-test: 29/29 checks passed
```

## 2. Each gate planted on this tree, then removed

```
=== G2 plant: a seeded branch name as a run of u-hex groups ===
  packages/db/seeds/zz_plant.sql:2  literal uXXXX run: the backslashes were eaten, so this is ASCII and not the text meant - "…me_ar) VALUES ('main', 'u0635u064Au062F');\n" → «صيد»
G2 escaped or mojibake text: FAIL - 1 violation (files 1,990 · lines 490,407; allowlist 1 · pinned debt 0)
exit=1
G2 escaped or mojibake text: PASS - files 1,989 · lines 490,404 · allowlist 1 · pinned debt 0
exit=0

=== G1 plant: the Arabic tagline replaced with its English text ===
  apps/web/src/lib/i18n.ts:354  Arabic-facing key with no Arabic in its value - key="app.tagline" value="Pharmacy Management System"
G1 wrong script for the field: FAIL - 1 violation (dictionaries 4 · ar keys 3,784 · en keys 3,677 · seed rows 28,358 · seed values 55,650; allowlist 10 · pinned debt 6)
exit=1
G1 wrong script for the field: PASS - dictionaries 4 · ar keys 3,784 · en keys 3,677 · seed rows 28,358 · seed values 55,650 · allowlist 10 · pinned debt 6
  note apps/web/src/lib/i18n.ts:327  Arabic copy also carries Latin: ETA - key="audit.meta.eta_uuid"
  note apps/web/src/lib/i18n.ts:418  Arabic copy also carries Latin: QR - key="errors.E-VAL-004"
  note apps/web/src/lib/i18n.ts:462  Arabic copy also carries Latin: Enter - key="stocktake.scan_placeholder"
  note apps/web/src/lib/i18n.ts:479  Arabic copy also carries Latin: CSV - key="stocktake.export_csv"
  note apps/web/src/lib/i18n.ts:536  Arabic copy also carries Latin: CSV - key="shortages.window"
  note apps/web/src/lib/i18n.ts:1118  Arabic copy also carries Latin: PharmaOS - key="nav.about"
  note apps/web/src/lib/i18n.ts:1423  Arabic copy also carries Latin: TOTP - key="account.totp.title"
  note apps/web/src/lib/i18n.ts:1430  Arabic copy also carries Latin: QR - key="account.totp.secret"
  note apps/web/src/lib/i18n.ts:1479  Arabic copy also carries Latin: PharmaOS - key="about.title"
  note apps/web/src/lib/i18n.ts:1567  Arabic copy also carries Latin: ETA, EDA - key="health.services"
  note … 83 more
  pinned apps/web/src/lib/i18n.ts:4601  common.not_selected - DEFECT: the English entry holds the Arabic copy 'غير محدد'. Missing translation; the English UI prints Arabic.
  pinned apps/web/src/lib/i18n.ts:4602  common.loading_short - DEFECT: the English entry holds the Arabic copy 'جارٍ التحميل…'. Missing translation; the English UI prints Arabic.
  pinned catalog/import/egyptian-catalogue-seed.csv:180  commercial_name_en - DEFECT: commercial_name_en holds the Arabic name for this catalogue row. Data gap in the supplier workbook.
  pinned catalog/import/egyptian-catalogue-seed.csv:5779  commercial_name_en - DEFECT: commercial_name_en holds the Arabic name for this catalogue row. Data gap in the supplier workbook.
  pinned catalog/import/egyptian-catalogue-seed.csv:6062  commercial_name_en - DEFECT: commercial_name_en holds the Arabic name for this catalogue row. Data gap in the supplier workbook.
  pinned catalog/import/egyptian-catalogue-seed.csv:15537  commercial_name_en - DEFECT: commercial_name_en holds the Arabic name for this catalogue row. Data gap in the supplier workbook.
exit=0

=== G3 plant: an Arabic entry set to its English text ===
  apps/web/src/lib/i18n.ts:355  Arabic entry contains no Arabic - key="login.title" value="Sign in"
  apps/web/src/lib/i18n.ts:355  Arabic entry is identical to the English entry - key="login.title" value="Sign in"
  format-only values skipped as non-copy: 9
G3 dictionary direction: FAIL - 2 violations (dictionaries 4 · ar keys 3,784 · en keys 3,677 · pairs 3,677; allowlist 19 · pinned debt 4)
exit=1
G3 dictionary direction: PASS - dictionaries 4 · ar keys 3,784 · en keys 3,677 · pairs 3,677 · allowlist 19 · pinned debt 4
  pinned apps/web/src/lib/i18n.ts:352  common.not_selected - DEFECT: same entry, reported by the direction arm - the English side holds Arabic. Fix the copy, then remove this pin.
  pinned apps/web/src/lib/i18n.ts:353  common.loading_short - DEFECT: same entry, reported by the direction arm - the English side holds Arabic. Fix the copy, then remove this pin.
  pinned apps/web/src/lib/i18n.ts:4601  common.not_selected - DEFECT: same entry, reported by the direction arm - the English side holds Arabic. Fix the copy, then remove this pin.
  pinned apps/web/src/lib/i18n.ts:4602  common.loading_short - DEFECT: same entry, reported by the direction arm - the English side holds Arabic. Fix the copy, then remove this pin.
  format-only values skipped as non-copy: 9
exit=0

=== G4 plant: a brand glued to the Arabic word ===
  apps/web/src/lib/i18n.ts:2275  one word holds both Arabic and Latin letters - "الإجماليTotal"
G4 mixed script inside one word: FAIL - 1 violation (files 1,809 · tokens 2,159,795; allowlist 0 · pinned debt 0)
exit=1
G4 mixed script inside one word: PASS - files 1,809 · tokens 2,159,795 · allowlist 0 · pinned debt 0
exit=0

=== G5 plant: one catalogue value mixing both numeral systems ===
  catalog/import/egyptian-catalogue-seed.csv:27619  one value mixes Arabic-Indic and Western digits - column="scientific_name" value="صيدلية ١٢ و 12"
  digits: 86814 Western only · 1 Arabic-Indic only · 1 mixed
G5 numeral consistency in seed and import data: FAIL - 1 violation (files 362 · values checked 163,307; allowlist 0 · pinned debt 0)
exit=1
G5 numeral consistency in seed and import data: PASS - files 362 · values checked 163,302 · allowlist 0 · pinned debt 0
  note supabase/migrations/20261220000400_pdpl_subject_rights.sql:408  value uses Arabic-Indic digits; the product rule is Western - column="body_ar" value="E'إشعار الخصوصية\n\n'
    'ما نحتفظ به: الاسم ورقم الهاتف، وأحيانًا الرقم القومي"
  digits: 86813 Western only · 1 Arabic-Indic only · 0 mixed
exit=0

=== git status after the plants (must show no modification to tracked product files) ===
 M apps/web/package.json
 M apps/web/scripts/gate.mjs
 M tools/design-rules/plant-audit.json
?? scripts/
?? tools/design-rules/check-text-guards.mjs
```
