import { describe, expect, it } from 'vitest';

import type { PosStockEntry } from '@/lib/api';

import { computeStockIssues, mergeStockMap, stockKey, unusableKeys } from './stock-issues';

// The guard that decides whether a sale may be completed. Nothing tested it before,
// which is why two separate probes could report "no block" while the guard was
// working: one incremented a medication the stock map had no entry for, the other
// clicked a button reference that React had already replaced.
const BRANCH = 'b1';

const line = (
  over: Partial<{ medicationId: string; qty: string; factor: string; price: string }> = {},
) =>
  ({
    medicationId: over.medicationId ?? 'm1',
    packagingId: 'p1',
    qty: over.qty ?? '1',
    unitPrice: over.price ?? '12.00',
    name: 'line',
    shelfLocation: null,
    unitName: 'علبة',
    levels: [
      {
        id: 'p1',
        level: 1,
        name_ar: 'علبة',
        selling_price: over.price ?? '12.00',
        is_default_sale: true,
        smallest_unit_factor: over.factor ?? '1',
      },
    ],
    requiresPrescription: false,
    controlled: false,
    prescriptionItemId: null,
    prescriptionRemainingHint: null,
    expiryWarning: null,
  }) as never;

const counted = (qty: string, countedAt: string | null = null): PosStockEntry => ({
  state: 'counted',
  quantity: qty,
  countedAt,
});

const COUNTED_AT = '2026-12-01T09:30:00+00:00';

/** A stock map built from plain figures, which is what most of these cases are about. */
const stock = (entries: Record<string, string>) =>
  mergeStockMap(
    {},
    BRANCH,
    Object.fromEntries(Object.entries(entries).map(([id, qty]) => [id, counted(qty)])),
  );

describe('the stock guard', () => {
  it('lets a quantity equal to what is available through', () => {
    const issues = computeStockIssues([line({ qty: '12' })], BRANCH, stock({ m1: '12' }));
    expect(issues[0]?.insufficient).toBe(false);
    expect(issues[0]?.availableFormatted).toBe('12');
  });

  it('blocks a quantity one past what is available', () => {
    const issues = computeStockIssues([line({ qty: '13' })], BRANCH, stock({ m1: '12' }));
    expect(issues[0]?.insufficient).toBe(true);
  });

  // The sentence the cashier reads depends on this flag, and the two cases are different
  // facts about the pharmacy: "none of it is valid" (twelve packs on the shelf, all expired)
  // and "not enough" (two valid packs, five wanted). A single flag for both is how the screen
  // came to tell a pharmacist with stock on the shelf that they had none.
  it('separates no valid stock from not enough stock', () => {
    const none = computeStockIssues([line({ qty: '1' })], BRANCH, stock({ m1: '0' }));
    expect(none[0]?.insufficient).toBe(true);
    expect(none[0]?.noValidStock).toBe(true);

    const short = computeStockIssues([line({ qty: '5' })], BRANCH, stock({ m1: '2' }));
    expect(short[0]?.insufficient).toBe(true);
    expect(short[0]?.noValidStock).toBe(false);

    const plenty = computeStockIssues([line({ qty: '1' })], BRANCH, stock({ m1: '12' }));
    expect(plenty[0]?.noValidStock).toBe(false);
  });

  it('does not call an unverified line empty', () => {
    const unknown = computeStockIssues([line({ qty: '1' })], BRANCH, {});
    expect(unknown[0]?.unknown).toBe(true);
    expect(unknown[0]?.noValidStock).toBe(false);
  });

  it('names the available quantity in the line unit the cashier is selling', () => {
    const issues = computeStockIssues([line({ qty: '3' })], BRANCH, stock({ m1: '12' }));
    expect(issues[0]?.availableFormatted).toBe('12');
    const blocked = computeStockIssues([line({ qty: '3' })], BRANCH, stock({ m1: '2' }));
    expect(blocked[0]?.insufficient).toBe(true);
    expect(blocked[0]?.availableFormatted).toBe('2');
  });

  it('reports the count in a unit that can be dispensed, not only the converted figure', () => {
    // A line sold in strips of ten, twenty-nine tablets on the shelf. The line-unit
    // figure is 2.9 strips, which no pharmacist can act on; the message leads with
    // the smallest unit and keeps 2.9 beside it.
    const twoLevel = [
      {
        ...(line({ qty: '3' }) as Record<string, unknown>),
        unitName: 'شريط',
        packagingId: 'p2',
        levels: [
          {
            id: 'p1',
            level: 1,
            name_ar: 'قرص',
            selling_price: '1.20',
            is_default_sale: false,
            smallest_unit_factor: '1',
          },
          {
            id: 'p2',
            level: 2,
            name_ar: 'شريط',
            selling_price: '12.00',
            is_default_sale: true,
            smallest_unit_factor: '10',
          },
        ],
      },
    ] as never;
    const blocked = computeStockIssues(twoLevel, BRANCH, stock({ m1: '29' }))[0];
    expect(blocked?.insufficient).toBe(true);
    expect(blocked?.availableSmallest).toBe('29');
    expect(blocked?.smallestUnit).toBe('قرص');
    expect(blocked?.availableFormatted).toBe('2.9');
  });

  it('converts both sides to smallest units for a line whose factor is not 1', () => {
    // A strip is ten tablets: three strips need thirty, so an availability of 29
    // tablets blocks and 30 does not. At factor 1 this test would pass either way.
    const three = [line({ qty: '3', factor: '10' })];
    expect(computeStockIssues(three, BRANCH, stock({ m1: '30' }))[0]?.insufficient).toBe(false);
    expect(computeStockIssues(three, BRANCH, stock({ m1: '29' }))[0]?.insufficient).toBe(true);
    expect(computeStockIssues(three, BRANCH, stock({ m1: '29' }))[0]?.availableFormatted).toBe(
      '2.9',
    );
  });

  it('sums two lines of the same medication before comparing', () => {
    const two = [line({ qty: '2' }), line({ qty: '2' })];
    expect(computeStockIssues(two, BRANCH, stock({ m1: '4' })).every((i) => !i.insufficient)).toBe(
      true,
    );
    expect(computeStockIssues(two, BRANCH, stock({ m1: '3' })).every((i) => i.insufficient)).toBe(
      true,
    );
  });

  it('marks a line whose medication has no stock entry as unknown, not as clear and not as blocked', () => {
    const issues = computeStockIssues(
      [line({ medicationId: 'm4', qty: '99' })],
      BRANCH,
      stock({ m1: '12' }),
    );
    expect(issues[0]?.insufficient).toBe(false);
    expect(issues[0]?.unknown).toBe(true);
    const known = computeStockIssues(
      [line({ medicationId: 'm1', qty: '1' })],
      BRANCH,
      stock({ m1: '12' }),
    );
    expect(known[0]?.unknown).toBe(false);
  });

  // THE NUMBER AND ITS PROVENANCE, which is what the endpoint has always sent and the client
  // used to drop at the merge. A figure derived from receipts and sales is not a figure a
  // pharmacist counted, and the row has to be able to say which it is holding.
  it('keeps a counted figure and an assumed one apart on the issue', () => {
    const issues = computeStockIssues(
      [line({ medicationId: 'm1', qty: '1' }), line({ medicationId: 'm2', qty: '1' })],
      BRANCH,
      mergeStockMap({}, BRANCH, { m1: counted('12', COUNTED_AT), m2: counted('6') }),
    );
    expect(issues[0]?.entry).toEqual(counted('12', COUNTED_AT));
    expect(issues[1]?.entry).toEqual(counted('6'));
    expect(issues[1]?.entry?.state === 'counted' && issues[1].entry.countedAt).toBeNull();
  });

  it('does not turn a never-counted drug into a zero', () => {
    const issue = computeStockIssues(
      [line({ medicationId: 'm1', qty: '1' })],
      BRANCH,
      mergeStockMap({}, BRANCH, { m1: { state: 'never_counted' } }),
    )[0];

    expect(issue?.entry?.state).toBe('never_counted');
    // An answer arrived. "Not yet" is a different fact and a different cue.
    expect(issue?.unknown).toBe(false);
    expect(issue?.insufficient).toBe(false);
    expect(issue?.availableSmallest).toBe('');
    expect(issue?.availableFormatted).toBe('');
  });

  it('surfaces a figure that is not a number instead of reading it as zero', () => {
    const issue = computeStockIssues(
      [line({ medicationId: 'm1', qty: '1' })],
      BRANCH,
      mergeStockMap({}, BRANCH, { m1: counted('not-a-number') }),
    )[0];

    // A broken answer is unchecked, not empty: the guard must not silently say 0.
    expect(issue?.unknown).toBe(true);
    expect(issue?.insufficient).toBe(false);
    expect(issue?.availableSmallest).toBe('');
  });

  it('carries the unusable batch onto the issue that blocks the line', () => {
    const issue = computeStockIssues(
      [line({ medicationId: 'm2', qty: '1' })],
      BRANCH,
      mergeStockMap({}, BRANCH, {
        m2: {
          state: 'unsellable',
          quantity: '0',
          countedAt: null,
          unusable: { reason: 'expired', batchNumber: 'EXP-2291', expiryDate: '2026-11-09' },
        },
      }),
    )[0];

    expect(issue?.noValidStock).toBe(true);
    expect(issue?.entry?.state).toBe('unsellable');
    expect(issue?.entry?.state === 'unsellable' && issue.entry.unusable.batchNumber).toBe(
      'EXP-2291',
    );
    expect(issue?.entry?.state === 'unsellable' && issue.entry.unusable.reason).toBe('expired');
  });

  it('has no entry for a line the endpoint has not answered for', () => {
    const issue = computeStockIssues(
      [line({ medicationId: 'm4' })],
      BRANCH,
      stock({ m1: '12' }),
    )[0];
    expect(issue?.entry).toBeUndefined();
    expect(issue?.unknown).toBe(true);
  });

  it('keys stock per branch, so one branch never guards another', () => {
    const other = mergeStockMap({}, 'b2', { m1: counted('1') });
    expect(computeStockIssues([line({ qty: '5' })], BRANCH, other)[0]?.unknown).toBe(true);
    // This assertion used to read `.toBe(1)`: the merged map stored a bare number, which is
    // exactly the behaviour this change removes. Written as a guard, it had become the
    // defect's defence - so it is restated against the record, and the next person to touch
    // mergeStockMap can see that the number was the bug rather than the contract.
    expect(other[stockKey('b2', 'm1')]).toEqual(counted('1'));
  });

  it('keeps the state of every line through the merge', () => {
    const merged = mergeStockMap({}, BRANCH, {
      m1: { state: 'never_counted' },
      m2: counted('4', COUNTED_AT),
      m3: {
        state: 'unsellable',
        quantity: '0',
        countedAt: null,
        unusable: { reason: 'expired', batchNumber: 'EXP-2291', expiryDate: '2026-11-09' },
      },
    });

    expect(merged[stockKey(BRANCH, 'm1')]).toEqual({ state: 'never_counted' });
    expect(merged[stockKey(BRANCH, 'm2')]).toEqual(counted('4', COUNTED_AT));
    expect(merged[stockKey(BRANCH, 'm3')]?.state).toBe('unsellable');
  });
});

describe('why a quantity cannot be used', () => {
  // The endpoint declares four reasons and a pharmacist acts differently on each: expiry is a
  // pack to take off the shelf today, a recall is a supplier to call, quarantine and hold are
  // a supervisor to ask. A sentence that says only "unsellable" is a fact about the system,
  // not an instruction about the shelf.
  const REASONS = ['expired', 'recalled', 'quarantined', 'held'] as const;

  it('gives each reason its own sentence and action', () => {
    for (const reason of REASONS) {
      const keys = unusableKeys(reason);
      expect(keys.chip).not.toBe('pos.stock_unusable_batch');
      expect(keys.sentence).not.toBe('pos.no_valid_stock_line');
    }
  });

  it('does not give two reasons the same sentence', () => {
    // A copy-paste that left two reasons sharing a key would read as one fact for two
    // different actions, and nothing else on the screen would show it.
    const chips = new Set(REASONS.map((reason) => unusableKeys(reason).chip));
    const sentences = new Set(REASONS.map((reason) => unusableKeys(reason).sentence));
    expect(chips.size).toBe(REASONS.length);
    expect(sentences.size).toBe(REASONS.length);
  });

  it('falls back to the bare sentence for a reason it has not met', () => {
    // The client does not invent an action for a reason the endpoint has not taught it.
    expect(unusableKeys('melted')).toEqual({
      chip: 'pos.stock_unusable_batch',
      sentence: 'pos.no_valid_stock_line',
    });
  });
});
