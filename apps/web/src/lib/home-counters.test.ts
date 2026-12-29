import { describe, expect, it } from 'vitest';

import {
  COUNTER_CAP,
  COUNTERS,
  counterDisplay,
  counterPath,
  visibleCounters,
} from './home-counters';

describe('dashboard counters', () => {
  it('home.counters-on-by-default: a successful read shows its number', () => {
    expect(counterDisplay({ enabled: true, status: 'success', value: 3 })).toEqual({
      kind: 'value',
      text: '3',
    });
  });

  it('home.counter-zero-shown: zero is a real answer and is shown', () => {
    expect(counterDisplay({ enabled: true, status: 'success', value: 0 })).toEqual({
      kind: 'value',
      text: '0',
    });
  });

  // THE FOUR STATES ARE FOUR DRAWINGS (scorer, 19 Dec). A dash while pending and
  // nothing at all on failure made the pending state look like a zero in the
  // danger colour and the failed state look like a pharmacy with nothing to
  // count. Both are superseded: the badge draws a neutral bar and an unknown mark.
  it('home.counter-pending-is-neutral: a read that has not answered is not a zero and not a dash', () => {
    expect(counterDisplay({ enabled: true, status: 'loading' })).toEqual({ kind: 'pending' });
  });

  it('home.counter-failure-is-unknown: a failed read says so instead of showing nothing', () => {
    expect(counterDisplay({ enabled: true, status: 'error', value: 7 })).toEqual({
      kind: 'unknown',
    });
  });

  it('home.counter-untrusted-hidden: a missing or negative value is not shown', () => {
    expect(counterDisplay({ enabled: true, status: 'success', value: null })).toEqual({
      kind: 'hidden',
    });
    expect(counterDisplay({ enabled: true, status: 'success', value: -1 })).toEqual({
      kind: 'hidden',
    });
  });

  it('home.counter-overflow-99: above the cap the badge reads 99+', () => {
    expect(counterDisplay({ enabled: true, status: 'success', value: COUNTER_CAP })).toEqual({
      kind: 'value',
      text: '99',
    });
    expect(counterDisplay({ enabled: true, status: 'success', value: COUNTER_CAP + 21 })).toEqual({
      kind: 'value',
      text: '99+',
    });
  });

  it('home.counter-toggle: the hide switch removes every badge', () => {
    expect(counterDisplay({ enabled: false, status: 'success', value: 4 })).toEqual({
      kind: 'hidden',
    });
  });

  it('home.counters-filtered-by-permission: a badge never appears without its screen permission', () => {
    const cashier = (permission: string) => permission === 'sales.view';
    expect(visibleCounters(cashier, '/pos').map((c) => c.key)).toEqual([
      'pendingSales',
      'outForDelivery',
    ]);
    expect(visibleCounters(cashier, '/inventory')).toEqual([]);
  });

  it('home.counters-read-under-the-api-prefix: every badge asks the versioned API, once', () => {
    COUNTERS.forEach((counter) => {
      expect(counterPath(counter, 'b-1')).toBe(`/api/v1${counter.apiPath}?branch_id=b-1`);
      expect(counterPath(counter, 'b-1').startsWith('/api/v1/')).toBe(true);
    });
  });

  it('home.counters-are-branch-scoped: the branch travels in the request, encoded', () => {
    // A counter is branch data. Without the branch the API cannot answer, and a
    // count that spanned branches would show another branch's expiries under
    // this branch's tile.
    expect(counterPath(COUNTERS[0]!, 'a b&c')).toBe(
      '/api/v1/sales/counters/pending?branch_id=a%20b%26c',
    );
  });

  it('home.counters-served-flag: exactly the counters the API answers for are requested', () => {
    // The API serves four of the five paths (routers/counters.py). The fifth,
    // out for delivery, has no route because the schema has no delivery model;
    // it is marked unserved so the badge does not fire a request that cannot
    // succeed. Adding the route means updating this list, and this test says so.
    const unserved = COUNTERS.filter((counter) => !counter.served).map((counter) => counter.key);
    expect(unserved).toEqual(['outForDelivery']);
  });

  it('home.counters-one-path-each: every counter names one API path and one tone', () => {
    const paths = COUNTERS.map((counter) => counter.apiPath);
    expect(new Set(paths).size).toBe(paths.length);
    COUNTERS.forEach((counter) => {
      expect(['amber', 'blue', 'red']).toContain(counter.tone);
    });
  });
});
