import { describe, expect, it } from 'vitest';

import { postCloseLine } from './post-close';

const money = (v: string) => `${v} ج.م`;
const at = (v: string) => `[${v}]`;

const moved = {
  count: 2,
  cash_total: '150.00',
  as_of: '2026-12-19T23:04:00+02:00',
  closed_at: '2026-12-19T09:00:00+02:00',
  closed_by: null,
  closed_by_name: null,
  applies: true,
};
const still = { ...moved, count: 0, cash_total: '0.00' };

describe('postCloseLine', () => {
  it('prints the figure beside its timestamp, never alone', () => {
    const line = postCloseLine(moved, money, at);
    expect(line.kind).toBe('moved');
    if (line.kind !== 'moved') return;
    expect(line.params.amount).toBe('150.00 ج.م');
    expect(line.params.at).toBe('[2026-12-19T23:04:00+02:00]');
    expect(line.params.count).toBe('2');
  });

  it('says nothing moved, and dates that too', () => {
    const line = postCloseLine(still, money, at);
    expect(line.kind).toBe('still');
    if (line.kind !== 'still') return;
    expect(line.params.at).toBe('[2026-12-19T23:04:00+02:00]');
  });

  it('says NOTHING when the API did not report it, because silence is not a zero', () => {
    expect(postCloseLine(null, money, at).kind).toBe('none');
    expect(postCloseLine(undefined, money, at).kind).toBe('none');
  });
});
