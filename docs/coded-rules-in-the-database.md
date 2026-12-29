# The coded rules that live in the database

A sweep on 28 December 2026: every `RAISE EXCEPTION 'E-…'` in `supabase/migrations/`, compared with
the API's registry (`apps/api/src/pharmaos_api/errors.py` and `packages/shared/src/errors.ts`).

The question behind it is not "is the rule enforced" - the database enforces all of them. It is
**whether a person can reach the rule and be shown a crash instead of a sentence**. A
`CheckViolation` is not an `ApiError`, so `main.py`'s catch-all answers it with `500 E-SYS-001`
"Unexpected error." plus an incident id. That is the right answer for a bug and the wrong one for a
refusal the operator caused and can correct.

    grep -rhoE "'E-[A-Z]{2,4}-[0-9]{3}:" supabase/migrations/*.sql | sort -u     # 15 codes

## The table

| code | rule, from the trigger's own message | in the registry | reachable by a person | what answers first |
| --- | --- | --- | --- | --- |
| E-CAT-005 | catalogue rule | yes | — | — |
| E-CAT-006 | catalogue rule | yes | — | — |
| E-CAT-007 | catalogue rule | yes | — | — |
| E-PACK-001 | a level derived from another medicine / from a pack that does not exist / from a level that is not a registered pack / from a level that is not shallower / marked derived without naming a pack | no | no | the derivation is written only by the release path, never by the editor's payload |
| E-PACK-002 | a level derived from a pack whose content is not known (a pack of one has nothing to split) | no | not traced | the release path is the only writer; whether a malformed plan can reach it is **untraced** |
| E-PACK-003 | a pack's worth costs more than the pack | yes, promoted 28 Dec 2026 (78230a14) | **yes** - PUT /medications/{id}/packaging | `_validate_levels` refuses with 422 E-PACK-003 before the database is asked |
| E-PACK-004 | an allocation and a level from different medicines / an allocation naming a level that does not exist | no | not traced | same: the release path writes allocations |
| E-PACK-005 | an allocation naming a level that does not exist | no | not traced | same |
| E-RET-010 | the invoice a return credits does not exist | no | no | `return_service` 404 "Invoice not found." |
| E-RET-011 | a return booked in a branch that did not sell the invoice | no | no | the service takes the invoice's branch as the return's, so the two cannot differ |
| E-RET-012 | the return a line belongs to does not exist | no | no | the return and its lines are one transaction |
| E-RET-013 | a line from another branch than its return's | no | no | same single write |
| E-RET-014 | the invoice line does not exist | no | no | 404 "Invoice line not found." |
| E-RET-015 | the line credits a line of a different invoice | no | no | 404 "Invoice line not found." - **the same sentence as E-RET-014**, recorded rather than changed, because no screen sends a line id the invoice did not list |
| E-RET-016 | returning more than the line sold | no | **yes** | 422 "This line sold 3, 1 already returned, and this return asks for 3." |

The executable half of this table is
`apps/api/tests/test_returns_audit.py::test_the_returns_triggers_are_backstops_the_service_answers_first`:
it walks the three ledger paths and the over-return and asserts the status codes, so the verdicts are
re-measured on every run instead of resting on a reading.

## Why the returns seven are not promoted

A sentence for a rule nobody can reach widens the registry for a message nobody reads. Four of the
seven are answered by Python before the trigger can fire, two are impossible by construction (one
transaction, one branch), and one is the over-return that a cashier does reach - and that one already
answers 422 with the numbers in it.

## What is still open

E-PACK-001, -002, -004 and -005 are **not in the registry and not traced**. They are left as backstops
on purpose: a sentence for a rule nobody can reach widens the registry for a message nobody reads, and
that is the same mistake as a promotion nobody needs. The trace so far: the packing editor cannot reach
them - its payload carries no derivation, and `catalog_service` never writes
`derived_from_packaging_id` or `price_kind` - so the release path is the only writer of a derived level,
and whether a malformed import plan can reach one of them is a reproduction nobody has run yet. Until
that reproduction exists they are named as untraced backstops, not closed as unreachable.

## The lesson worth keeping

A guard in two layers is not duplication when the lower layer is the one that refuses first in
practice: E-PACK-003's Python pre-check was written from the trigger's message, and the first version
of it asked the wrong level and left the trigger doing the refusing. The database caught the layer
above it, which is the argument for keeping the trigger as the backstop rather than dropping it once
Python pre-checks.
