# EDA dispense reporting: merge state, 26 Dec 2026 19:15 EET

Patch: /downloads/eda-dispense-reporting-0ae2b09-3c5cb315.patch (lane commit 0ae2b09, base public main dca011f).
Applied onto a3441b67 in this tree (/tmp/eda-work) with `git apply --reject`. The branch is NOT on the
public repo ("not our ref", "couldn't find remote ref feat/eda-dispense-reporting"), so the patch is the
only artifact and a 3-way merge is impossible: the base blobs are not fetchable.

## Applied cleanly (9 files + 2 new)
gs1.py, models/__init__.py, models/compliance.py (import + hunks), routers/compliance.py (partially),
services/compliance/tt_service.py (partially), services/operational_health.py (partially),
services/pack_serial_service.py, services/sales_service.py, tests/test_compliance_fail_closed.py,
tests/test_tt_events_m11.py, tests/test_eda_dispense_reporting.py (new), docs/eda-dispense-reporting.md
(new), supabase/migrations/20261226000100_eda_dispense_log.sql (new).

## Rejects resolved by hand (4 of 9)
- config.py: EDA settings block (eda_tt_reporting_enabled=False, eda_tt_api_base=None) inserted after
  api_port. DONE.
- models/compliance.py: Boolean added to the sqlalchemy import. DONE.
- timeutil.py: pharmacy_day_bounds() appended. DONE.
- models/settings.py, services/config_service.py, routers/config.py: THESE ARE THE DUPLICATE
  LOCATION-CODE HUNKS. Per main's instruction, DROP THE PATCH'S VERSION and keep eeaf6364's (which reads
  the constraint name out of the driver error). So: delete these three .rej files, do not apply them, and
  confirm the tree already has eda_location_code in Settings, _settings()/SettingsIn and _build_payload.

## Rejects resolved by hand (continued)
- services/operational_health.py: the dispense_row query, d_pending, and the returned dispense_log block
  are in; the empty-dict fallback still needs the three keys added (check the `empty = {...}` literal
  around line 150 - the patch's hunk for it did not apply because my file's block differs).
- DROPPED, confirmed: models/settings.py, services/config_service.py, routers/config.py. My tree already
  carries eda_location_code (config_service.py:282, :340 EDA_LOCATION_CODE_INDEX, :343 the refusal
  reader, :434 the caller; routers/config.py:72 the payload field), so the patch's versions are
  redundant and are not applied.

## Rejects still to apply (2 files)
- routers/compliance.py (2 hunks): imports (datetime, Response, pharmacy_today) plus endpoints.
- services/compliance/tt_service.py (6 hunks, 181 lines): the core - record_dispense_lines and the
  queue/pending logic. Read it whole before applying; it is the reason the commit exists.

## Then
1. Delete every *.rej, confirm no `<<<<<<<` anywhere.
2. `git checkout` the three duplicate files back to HEAD so nothing of theirs lands.
3. Run its four test files + preflight on this tree; the environmental failures it named (pg_trgm,
   pg_dump 14 vs 16, pgcrypto) must be judged on THIS environment, not inherited.
4. Register tests/test_eda_dispense_reporting.py in apps/api/tests/suite-manifest.json.
5. Rebase onto the pushed tip after the batch lands, re-run, push as my certificate.
