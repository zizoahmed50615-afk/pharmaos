// The receivables fixture has to add up to the total the screen leads with.
//
// The screen prints total_outstanding above a list of debtors, and what it prints is what the
// pharmacy is owed. The total and the rows are two places the same fact lives, so one assertion
// has to hold them together.
import { describe, expect, it } from 'vitest';

import { fixtures } from '../../harness/fixtures';

const money = (value: string) => Number(String(value).replace(/,/g, ''));

type Debtor = { customer_id: string; name: string; balance: string; credit_limit: string | null };
type Debtors = { data: { total: number; total_outstanding: string; debtors: Debtor[] } };

const data = (fixtures['/api/v1/receivables/debtors'] as unknown as Debtors).data;

describe('receivables fixture', () => {
  it('has debtors to list', () => {
    expect(data.debtors.length).toBeGreaterThan(1);
    expect(data.total).toBe(data.debtors.length);
  });

  it('the total outstanding is the sum of the balances', () => {
    const sum = data.debtors.reduce((total, d) => total + money(d.balance), 0);
    expect(Math.round(sum * 100) / 100).toBe(money(data.total_outstanding));
  });

  it('no debtor is over their credit limit', () => {
    // A fixture where somebody has already exceeded their limit would make every capture show
    // the warning state and hide what the ordinary screen looks like.
    for (const debtor of data.debtors) {
      if (debtor.credit_limit === null) continue;
      expect(money(debtor.balance)).toBeLessThanOrEqual(money(debtor.credit_limit));
    }
  });

  it('one debtor has no credit limit, which the screen renders as a dash', () => {
    expect(data.debtors.filter((d) => d.credit_limit === null).length).toBe(1);
  });
});
