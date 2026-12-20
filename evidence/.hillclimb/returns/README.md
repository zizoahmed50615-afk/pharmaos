# المرتجعات — the lane's notes

**The merge candidate is branch `returns/tip3` at `bc05ccfc`, built on the queue's tip `fd04aab1`:
15 files, +1874/−158 against it.** `returns/rounds` (`88d7ac2d`) and `returns/tip2` (`82117e01`)
are superseded and should be deleted; they were built on bases that had moved.

**A FAILED `git fetch` STOPS THE WORK.** This lane reported a re-land against `e8af5155` as if it
were the tip while its own fetch had failed with a credentials error and been carried past. A
stale ref is a blocker, not noise, and the shape of the work being right does not make the thing it
was applied to current.

Every frame in a pack names its own commit, and a pack is one build. Round 2 was `e43ae308`, the
tender-rule frames `6a5d735a`, round 5 (this one) `bc05ccfc`.

## What this lane changed, and what it did not

- `bc05ccfc` (round 5): the last five returns beside the create form at `lg`, one query and one
  row component shared with the history tab, and «نفس الفاتورة» on the row matching the invoice
  on screen. Re-landed on the split state registry (`harness/states/returns.mjs`).
- `8c42a571` (round 2): the screen's facts — the 390 reflow, the money with its unit, the stock
  disposition and the lot, the count and the load-more, the modal's error state, the permission
  sentence before the work, and 44px row actions.
- `6efd9bec`: **one behaviour and one read.** The refusal of a refund in a tender the sale did
  not take (`E-RET-001`), and the `is_deleted` filter on the batch lookup that was the only one
  in the product without it.
- `d3c59d20` onward: the manager override for that refusal, its audit record, and the screen
  state that turns the refusal into a way forward.
- **Neither commit changes the over-return path or the return-of-a-return path.** The two tests
  that cover them (`test_the_sum_of_returns_never_exceeds_the_sold_quantity`,
  `test_a_credit_note_cannot_be_returned`) pass on both trees. The only test that discriminates
  between `8c42a571` and `6efd9bec` is the deleted-batch one, and it was confirmed red on the
  base and green on the head on a live database, in two independent sandboxes.

## The tests

`apps/api/tests/test_returns_audit.py`, seven tests: the cumulative cap, the credit-note fence,
the deleted batch, the tender refusal, the override recorded, the absence of the override key on
an ordinary refund, and a stock failure that leaves no credit note. **They are not executed in
the authoring sandbox** (PostgreSQL client tools only, no server); the runner is the box that
turns them red or green, and the base/head pair above is its output.

## The instrument rules this lane paid for

- **A disabled control does not receive the hit.** A hit-test column that counts it as a miss
  cannot tell "behind a dialog" from "under a frozen toast" from "refusing on purpose". The probe
  prints `disabled_misses` and `unexplained` separately.
- **A duplicate declaration names the text and its unit**, never a pattern that could match a
  class of texts. A one-letter pattern in this lane would have exempted most Arabic words from
  the duplicate rule for the life of that state.
- **An exemption that no longer matches anything is a claim the code has stopped making.** All
  three of this lane's declarations were retired by the unit rule and deleted.
