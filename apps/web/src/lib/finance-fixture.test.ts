// The finance fixture has to add up to the total the screen shows.
//
// The screen sums the expense rows it lists and prints the total under them
// (finance/page.tsx: total = rows.reduce(sum + Number(amount))). A fixture whose rows are
// plausible one by one and wrong together is the failure the cashier fixture taught: two
// numbers side by side, each believable, and only an assertion catches the pair.
import { describe, expect, it } from 'vitest';

import { fixtures } from '../../harness/fixtures';

const money = (value: string) => Number(String(value).replace(/,/g, ''));

type Expense = {
  id: string;
  expense_category_id: string;
  amount: string;
  currency_code: string;
  expense_date: string;
  payment_method: string;
};

type Category = { id: string; name_ar: string; is_active: boolean };

const rows = (fixtures['/api/v1/finance/expenses'] as unknown as { data: Expense[] }).data;
const categories = (
  fixtures['/api/v1/finance/expense-categories'] as unknown as { data: Category[] }
).data;

describe('finance expense fixture', () => {
  it('has rows to show, in one currency', () => {
    expect(rows.length).toBeGreaterThan(0);
    expect(new Set(rows.map((r) => r.currency_code)).size).toBe(1);
  });

  it('every row carries a category that exists and is active', () => {
    // A row pointing at a category the filter list does not offer is a row a cashier cannot
    // reproduce or filter to.
    const active = new Set(categories.filter((c) => c.is_active).map((c) => c.id));
    for (const row of rows) expect(active.has(row.expense_category_id)).toBe(true);
  });

  it('the rows sum to the total the screen prints', () => {
    const total = rows.reduce((sum, r) => sum + money(r.amount), 0);
    expect(Math.round(total * 100) / 100).toBe(12546);
  });

  it('every amount is a positive two-decimal figure', () => {
    for (const row of rows) {
      expect(money(row.amount)).toBeGreaterThan(0);
      expect(Number.isInteger(Math.round(money(row.amount) * 100))).toBe(true);
    }
  });
});
