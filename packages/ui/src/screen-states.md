# Screen states: three states, and two different empties

Written 2026-12-18, after the same lie was told twice in one night on two screens.

## The incident

The customers list and the catalogue each rendered one empty message for two different situations. A
search that matched nothing told the pharmacist the pharmacy had no customers, and put an "add
customer" button under it. That is not only false, it asks for the wrong act: the reader is looking at
a record that exists and is being told to create it again.

The second half is the expensive half. "There is nothing here yet" and "nothing matches what you asked
for" are different facts, they call for different actions (create, or clear the filter), and one string
cannot carry both. `absence.md` beside this file decides which of the four kinds of absence a screen is
showing and what each one says. This file is the part a machine can check.

## The rule

**Three states.** A screen that fetches owes its reader a loading state, an error state with a retry,
and an empty state. The retry is what makes the error actionable: an error with no act is a dead end,
and the reader's only move is to reload the window and hope.

**Two empties.** A screen that renders rows and offers a search or a filter owes two distinct empty
messages:

- `<area>.empty` for nothing exists yet,
- `<area>.empty_filtered` for something exists and none of it matches.

Both must be referenced by the screen and both must exist in the dictionary. The naming is the
convention because a name is what makes the pair recognisable; the check itself asks for two different
messages, so a screen that already has `customers.empty_title` and `customers.empty_filtered` passes.

## What does not count, and why each one was decided

- **A dashboard of counters.** The empty requirement applies to a module that renders a collection
  (`.map(`, `<tbody>`, `<QueryState>`, `<EmptyState>`, `<DataTable>`). A screen of totals has nothing to
  be empty; it still owes loading and error, because it still fetches.
- **A static page.** `about` and `design` have no request to be loading, failing or empty.
- **A form field.** `placeholder={t('customers.phone')}` is a field, not a filter. Only a placeholder
  whose key names a search, a `type="search"`, or a key that names a filter counts.
- **A form's own error.** The login form shows `errorCode` and has no retry button, because the act is
  the submit button the reader is already looking at. A form's error code counts as an error state; a
  query's `isError` still has to carry a retry.
- **The point of sale.** Its search adds a line to a cart; there is no filtered list, and its empty
  state is an empty cart. A second empty message there would describe a query that does not exist, so
  it is named in the check's exception list with that reason.

## The guard

```
node tools/design-rules/check-screen-states.mjs                # the rule: fails on any finding
node tools/design-rules/check-screen-states.mjs --inventory    # the survey, grouped by route
node tools/design-rules/check-screen-states.mjs --self-test    # prove the detector, both directions
npm run check:states                                          # what the release gate runs
```

`npm run check:states` is the ratcheted form, `--ratchet tools/design-rules/screen-states.ratchet.json`,
and it is in the runner (`apps/web/scripts/gate.mjs`). It fails on an addition, not on a total. The
ratchet may only fall, and it is regenerated with `--write-ratchet` in the commit that adds a state.

## The inventory, on the day it was written

31 findings in 18 page modules, none of them fixed:

- **9 missing a filtered empty** (`missing-empty-filtered`): catalog, customers, prescriptions (2 areas),
  purchases (2 areas), returns, shortages, and the two above. These are the Dec 18 defect, and every one
  of them currently offers a create act under a search that matched nothing.
- **8 missing an empty state at all** (`missing-empty`): catalog/reconciliation/[jobId], devices, home,
  roles, setup, stocktake, system-health, users.
- **7 missing an error state** (`missing-error`): devices, inventory, reports, roles, users, and
  `settings/branches`. These screens render a failed request as an empty list.
- **7 with an error but no retry** (`missing-retry`): catalog/reconciliation, compliance, home,
  purchases, returns, shortages, stocktake.

The full list, with the exact key or state each page lacks, is `--inventory`.

## Where it stands

Fixed the same night: the error states on roles, users, branches and devices; the empty states on
roles, users and devices; the retry on reconciliation and on the home screen's branch banner. The
ratchet stands at 18, and every one of them is in a file another lane held that night (catalogue,
customers, prescriptions, purchases, returns, shortages, compliance, inventory), so they are listed
rather than fixed.

## What this check cannot see

Whether the message is any good. A screen can reference `customers.empty_filtered` and print "no data"
in it, which passes the check and fails the reader. That is `absence.md`'s job, and the kind of absence
is what a reviewer checks in the diff.
