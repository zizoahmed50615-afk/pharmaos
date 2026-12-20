// The exchange fixture has to keep adding up.
//
// This screen shows a cashier three figures and then money moves: what comes back, what goes
// out, and the difference between them. The first version of the cashier fixture carried an
// invented expected_cash and did not add up - two plausible numbers side by side survived a
// frame, a review and a reading, and only an assertion caught it. So the exchange fixture is
// held to the same rule: every figure in it is derived from the others, and this file derives
// them again from the numbers the fixture carries.
//
// The arithmetic is the screen's own, in src/lib/exchange-math.ts:
//   credit     = sum(quantity x unit_price) x paid_ratio, over the returned lines
//   difference = new_total - credit
//   change     = tendered - difference, and never negative
// exchange_credit is the credit note - what came back - and is NOT the difference; a screen
// that shows the difference under that label tells the cashier the wrong thing.
import { describe, expect, it } from 'vitest';

import { fixtures } from '../../harness/fixtures';

import {
  changeEstimate,
  creditEstimate,
  exchangeDifference,
  replacementEstimate,
  settlementOf,
} from './exchange-math';

const money = (value: string) => Number(String(value).replace(/,/g, ''));

type LookupLine = {
  unit_price: string;
  sold_qty: string;
  returned_qty: string;
  returnable_qty: string;
};
type Lookup = { data: { paid_ratio?: string; lines: LookupLine[] } };
type Exchange = {
  data: { return_total: string; new_total: string; exchange_credit: string; difference: string };
};
type Detail = {
  data: {
    packaging: Array<{ selling_price: string; is_default_sale: boolean; is_sellable: boolean }>;
  };
};

const invoice = (fixtures['/api/v1/invoices/lookup'] as unknown as Lookup).data;
const result = (fixtures['/api/v1/exchanges'] as unknown as Exchange).data;
const replacement = (fixtures['/api/v1/medications/m2'] as unknown as Detail).data;

// What the capture driver does, in the order the screen does it: return two of the first
// line, then add one أوجمنتين at its default sale price, then tender 100.
const RETURNED_LINE = 0;
const RETURNED_QTY = 2;
const REPLACEMENT_QTY = 1;
const TENDERED = '100';

const defaultPrice = (detail: Detail['data']): number => {
  const sellable = detail.packaging.filter((p) => p.is_sellable);
  const chosen = sellable.find((p) => p.is_default_sale) ?? sellable[0];
  return chosen ? money(chosen.selling_price) : 0;
};

const returnedRow = () => {
  const line = invoice.lines[RETURNED_LINE];
  if (!line) throw new Error('the exchange fixture has no line to return');
  return { qty: RETURNED_QTY, unitPrice: money(line.unit_price) };
};

const replacementRow = () => ({ qty: REPLACEMENT_QTY, unitPrice: defaultPrice(replacement) });

describe('exchange fixture', () => {
  it('exists, with a completed sale and a replacement priced by the catalogue', () => {
    expect(invoice.lines.length).toBeGreaterThan(0);
    expect(invoice.paid_ratio).toBeTruthy();
    expect(defaultPrice(replacement)).toBeGreaterThan(0);
  });

  it('never offers more than was sold minus what already came back', () => {
    // A returnable quantity above the line's own balance is the fixture promising stock and
    // money that do not exist.
    for (const line of invoice.lines) {
      expect(money(line.returnable_qty)).toBeLessThanOrEqual(
        money(line.sold_qty) - money(line.returned_qty),
      );
    }
  });

  it('the credit is the returned lines times their price times the paid ratio', () => {
    expect(creditEstimate([returnedRow()], Number(invoice.paid_ratio ?? 1))).toBe(
      money(result.return_total),
    );
  });

  it('the difference is the replacement minus the credit, counted once', () => {
    const credit = creditEstimate([returnedRow()], Number(invoice.paid_ratio ?? 1));
    const out = replacementEstimate([replacementRow()]);
    expect(exchangeDifference(out, credit)).toBe(money(result.difference));
    // The double-count, made explicit: subtracting the trade-in a second time - or treating
    // it as a payment towards the new sale - lands on a different number, so a screen that
    // did it would not match this fixture.
    expect(exchangeDifference(out, credit * 2)).not.toBe(money(result.difference));
    expect(settlementOf(money(result.difference))).toEqual({ pays: true, getsBack: false });
  });

  it('exchange_credit is the credit note, not the difference', () => {
    expect(money(result.exchange_credit)).toBe(money(result.return_total));
    expect(money(result.exchange_credit)).not.toBe(money(result.difference));
  });

  it('change is tendered minus the difference, and never negative', () => {
    const difference = money(result.difference);
    expect(changeEstimate(TENDERED, difference)).toBe(
      Math.round((money(TENDERED) - difference) * 100) / 100,
    );
    // Short of the difference there is no change to give, and no negative one either.
    expect(changeEstimate('50', difference)).toBeNull();
    // Owed money is a refund, not change.
    expect(changeEstimate(TENDERED, -difference)).toBeNull();
  });

  it('a discounted sale returns the discounted amount, not the list price', () => {
    const row = returnedRow();
    const full = creditEstimate([row], 1);
    const discounted = creditEstimate([row], 0.9);
    expect(discounted).toBe(Math.round(full * 0.9 * 100) / 100);
    expect(discounted).not.toBe(full);
  });
});
