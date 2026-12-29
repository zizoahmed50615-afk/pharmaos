# Every way a legitimate pharmacy can be stopped from selling

Written 25 Dec 2026 because the owner asked for the clock and licensing problems fixed _completely_, and
"completely" means the list exists before the fixes do. A path is in one of two states and there is no
third: it cannot happen, with the code that prevents it named and the test that proves it; or it can
happen, and it says so here with what the route back still needs.

The whole licensing suite ran green at this tip: 219 collected, 219 executed, 219 passed. So every
"proved by" line below is a test that ran, not a test that exists.

Two guards were checked by weakening them and re-running the suite, because a guard whose tests pass
with the guard removed is not a guard: making an unknown kid fall back to any known key failed 12 tests
(`test_unknown_kid_message.py`, `test_license_rotation.py`), and disabling the clock tolerance
(`ROLLBACK_TOLERANCE` set to a century) failed 3 (`test_clock_rollback_is_tamper` and two activation
tests). Both guards are load-bearing and both are proven by tests that fail without them.

| #   | How a pharmacy gets here                          | What the product does today                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Proved by                                                                                                                                                    | State                                                                                                  |
| --- | ------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------ |
| 1   | First run, no licence at all                      | `unlicensed`, `needs_activation: true`, and `/license/device` answers the machine code without touching the database - so the code an owner must send is readable before anything works                                                                                                                                                                                                                                                                                                        | `test_license_device_endpoint.py` (7), `test_license_first_run_activation_order.py`, `test_license_first_run_foreign_store.py`                               | closed                                                                                                 |
| 2   | Licence signed by a key this build does not carry | refused as `unknown_kid`, not as a corrupt file: the file is fine and the build is behind, and the release that can read it is named when the build knows it                                                                                                                                                                                                                                                                                                                                   | `test_unknown_kid_message.py` (7), `test_license_rotation.py::test_unknown_kid_is_refused_as_unknown_kid_not_as_a_corrupt_file`                              | closed                                                                                                 |
| 3   | Vendor rotates a key                              | a joint licence+update rotation in one release is refused, naming both releases and the way out; the bridge release is packaged with the OLD key so a field device has a route forward                                                                                                                                                                                                                                                                                                         | `test_key_rotation.py` (8), `test_license_rotation.py` (8)                                                                                                   | closed for the tooling; the only step left when the vendor key exists is the signing itself            |
| 4   | A licence revoked by the vendor                   | a signed notice is verified, a forged or edited one is refused, a notice for another device is not applied, the same notice twice is a no-op                                                                                                                                                                                                                                                                                                                                                   | `test_license_revocation.py` (8)                                                                                                                             | closed                                                                                                 |
| 5   | Clock set forward once, then corrected            | the ACTIVATION heals - a new file at the correct clock returns `active` - and the boot AFTER it does not, measured at this tip (3067eae5): activate; boot with the clock 300 days forward (answers `active`, so the poison is silent); boot at the correct clock (`tamper`, `rollback_detected:clock`); activate a new file at the correct clock (`active`); the next boot answers `tamper` again with `rollback_detected:clock`, because the chain high-water still records the poisoned mark | `test_license_activation.py::test_tamper_then_new_file_heals_reseal` proves the activation heals and that an OLD file does not; nothing proves the next boot | **open** - the urgent one                                                                              |
| 6   | Clock set back inside the tolerance               | no verdict: two hours behind is not tamper, and one hour past the six-hour tolerance is                                                                                                                                                                                                                                                                                                                                                                                                        | `test_clock_inside_tolerance_is_not_a_verdict.py` (2), one test either side of the boundary                                                                  | closed                                                                                                 |
| 7   | Restored backup                                   | a mirror ahead of the database is a restore, not a tamper; accepting one records both marks and re-signs the mirror; a forged mirror is refused; **and the till sells again** - the acceptance and the clear are driven end to end against a real activated licence and the next two boots answer `active`, not merely "not tamper" (2026-12-29). The acceptance compares a store's head per ENTRY, not against the current head, because the flagged boot writes its own entries at the same numbers and used to erase the evidence it was asked to accept | `test_restore_under_a_surviving_state_dir.py` (8), `test_license_state.py::test_a_restore_cannot_lower_the_licence_high_water`                               | `test_restore_under_a_surviving_state_dir.py` (8), `test_license_state.py::test_a_restore_cannot_lower_the_licence_high_water`, `test_clear_looks_at_the_cause.py` (7), `test_a_restore_gets_back_to_selling.py::test_a_restored_backup_returns_the_till_to_selling` |
| 8   | Licence issued for another machine                | seven-day window, then not sellable; the device code is shown throughout so the owner can get the right file; **the window cannot be restarted by restoring an older backup** - the anchor is mirrored in the MAC'd external store under the licence it belongs to, and the boot takes the earliest of row, chain and store (2026-12-29) | `test_device_binding.py` (8), `test_license_device_binding_boot.py`                                                                                          | `test_device_binding.py` (8), `test_license_device_binding_boot.py` (6), `test_a_restore_gets_back_to_selling.py::test_a_restored_database_does_not_restart_the_mismatch_window` | closed; the one residual is a FULL machine restore (stores restored too), which no local rule can see - written down in `licence-device-binding.md` 
| 9   | Keyring slow or unavailable at boot               | `clock_key_unavailable` and `device_keystore_unavailable` are distinct statuses and the gate fails closed rather than generating an ephemeral key                                                                                                                                                                                                                                                                                                                                              | `test_license_state.py::test_a_missing_clock_key_is_key_lost_and_not_decided_by_check_order`                                                                 | **open** - a slow keyring costing a trading day (`todo-01MA7FNFC1CV87KFEF298EH5EE`)                    |
| 10  | Key lost while a tamper flag is up                | `tamper` is reported, not hidden behind `key_lost`, so the recovery screen still appears                                                                                                                                                                                                                                                                                                                                                                                                       | `test_key_lost_does_not_hide_a_tamper.py` (2)                                                                                                                | closed                                                                                                 |
| 11  | Poisoned chain head                               | same failure as 5: detected, persisted, no route back                                                                                                                                                                                                                                                                                                                                                                                                                                          | `test_license_state.py` tamper cases, `test_flag_is_persisted_with_its_reason.py`                                                                            | **open** (`todo-01MAMHK9PAKJAPJZQQC6B5ATCF`)                                                           |
| 12  | Durable mirror out of step with the chain         | the one-hour `boot_seen` throttle writes the row and the mirror with no chain row (`state.py:505-525`). This path is reasoned, never run: the sandbox that measured 5 had no durable mirror                                                                                                                                                                                                                                                                                                    | nothing                                                                                                                                                      | **open** - must be exercised against a real PostgreSQL                                                 |

## What the first attempt at 8/9 found, so the second does not rediscover it

The cure was attempted at 25 Dec 18:15 and reverted, unlanded, because it is one piece of work and it
was started with less room than it needs. What it established:

1. **The authoritative mark is the right seam.** `chain.verify_chain` returns
   `db_high_water_utc = max(high_water_utc) over the whole table`, so a boot at a forward clock poisons
   the trusted mark for ever. The fix is a second field - the highest mark at or after the LAST
   ACTIVATION - because an activation is the one event a licensee cannot mint: marks written before it
   belong to the licence it replaced. Reading that field instead of the table maximum is what makes the
   boot after a healing activation sell.
2. **`clock_ahead` cannot be appended to the chain as an incident without a schema change.**
   `LicenseClockEventV1.event_type` is a closed Literal (`licensing/event.py:24-35`) and a `clock_ahead`
   event raises `literal_error`. Either the type is added to the closed set deliberately, or the state
   is carried only in memory and on the status surface. That is a decision, not a detail.
3. **Four existing tests encode the old policy and will fail on purpose**: `test_clock_rollback_is_tamper`
   and the two `test_tamper_then_*_file_*` activation tests, plus the boundary test added the same
   evening. They assert tamper for a clock behind the record; the new vocabulary calls that
   `clock_ahead`. They are policy tests, not checks being weakened - but the SECURITY assertion in them
   (not sellable, an old file does not heal it) has to survive the rename, and that is the review the
   change needs.
4. The measured acceptance sequence is unchanged and still the target: activate, boot 300 days forward
   (silent), boot at the correct clock, activate a new file at the correct clock, and the NEXT BOOT MUST
   BE SELLING.

## What the open lines need

- **5 and 11 are one piece of work**, and its shape is fixed: a distinct `clock_ahead` status carrying
  direction and magnitude, produced by the clock rule rather than the expiry ladder, not sellable, not
  setting `tamper_flag`, naming its own cure; then the seam, so the expiry comparison does not consume a
  high-water the clock rule has just called a forward jump, with the row's own `high_water_utc` as a
  witness; then the authority route re-tested against states the product actually produces. Nothing in
  the chain is rewritten or deleted, and an unauthorised lowering still trips.
- **12** is a run, not a design: this sandbox has PostgreSQL 17.12 on port 55432 with the product's own
  217 migrations, so the mirror path can be exercised here instead of argued about.
- **9** is a test to write against behaviour that may already be correct. Writing the test is the way to
  find out which.

## Two instruments that were measuring less than they said

Both are recorded here rather than in a commit message because each one made a green mean less than it
claimed, and the habit that catches this is reading the instrument, not the result.

**`qa-cluster.sh` ran `initdb` with no `--encoding` and no `--locale`.** The cluster's own templates
therefore followed the shell's locale, and on a sandbox whose shell is not UTF-8 they came out SQL_ASCII.
The script's one database was still created `encoding UTF8` from `template0`, so it looked right - but
every database a TEST creates inherits template1, and the first Arabic insert into one died with
"conversion between UTF8 and SQL_ASCII is not supported". Measured 25 Dec: the licensing suite could not
start at all on a cluster this repository's own script had built. Any earlier green from a suite that
quietly skipped its database-backed tests on such a cluster covered a smaller population than it said,
and should be re-run rather than quoted. Fixed with `--encoding=UTF8 --locale=C.UTF-8`.

**The capture seeder exported `PHARMAOS_ENV` for its CLI calls but not for its own python steps.** On a
fresh sandbox the user-count step then died with "DATABASE_URL must not be set on a production device" -
a licence-looking failure three steps after the licence had succeeded. It now exports the environment
once, at the top, with the reason in its header.

## The rule this document exists to enforce

A path that is "probably fine" is not a state. If the product can reach a blocked state, the screen has
to say which state it is in and what clears it, in words a pharmacist reads rather than a code - and the
route back has to have been run, not described.
