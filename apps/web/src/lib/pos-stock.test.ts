import { describe, expect, it } from 'vitest';

import { parsePosStock } from './api';

/**
 * The wire, as the endpoint answers it. These cases exist because the client has already been
 * the half that broke once: it read a map of strings, the endpoint began answering records,
 * `Number(record)` produced NaN, the merge dropped every line and the stock guard read "no
 * answer" for the whole cart. A guard that fails open on every sale, silently, is worse than
 * a wrong number - nothing on the screen said the check had not run.
 */
describe('parsing the /pos/stock answer', () => {
  it('reads the three states and keeps the date each figure was counted', () => {
    const answer = parsePosStock({
      m1: { state: 'counted', quantity: '12', counted_at: '2026-12-01T09:30:00+00:00' },
      m2: { state: 'counted', quantity: '7', counted_at: null },
      m3: { state: 'never_counted' },
      m4: {
        state: 'unsellable',
        quantity: '0',
        counted_at: null,
        unusable: { reason: 'expired', batch_number: 'EXP-2291', expiry_date: '2026-11-09' },
      },
    });

    expect(answer.m1).toEqual({
      state: 'counted',
      quantity: '12',
      countedAt: '2026-12-01T09:30:00+00:00',
    });
    // Counted and assumed are the same state and different facts: the date is the difference.
    expect(answer.m2).toEqual({ state: 'counted', quantity: '7', countedAt: null });
    expect(answer.m3).toEqual({ state: 'never_counted' });
    expect(answer.m3).not.toHaveProperty('quantity');
    expect(answer.m4).toEqual({
      state: 'unsellable',
      quantity: '0',
      countedAt: null,
      unusable: { reason: 'expired', batchNumber: 'EXP-2291', expiryDate: '2026-11-09' },
    });
  });

  it('refuses the old map of strings instead of reading it as stock', () => {
    // This is the payload the previous client understood, and the one a stale deploy or a
    // half-merged branch would send. Reading it as figures is how the provenance was lost.
    expect(() => parsePosStock({ m1: '12', m2: '0' } as never)).toThrow(/no state this client/);
  });

  it('refuses a line with a state it does not know', () => {
    expect(() => parsePosStock({ m1: { state: 'reserved' } } as never)).toThrow(
      /no state this client/,
    );
  });
});
