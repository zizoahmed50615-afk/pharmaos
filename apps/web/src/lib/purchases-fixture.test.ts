// The purchases fixture has to add up.
//
// Every order prints a subtotal, a tax and a total, and a purchase order is money the pharmacy
// commits to a supplier. The three figures live in three places in the fixture, so one assertion
// holds them together, and the list total is held too.
import { describe, expect, it } from 'vitest';

import { fixtures } from '../../harness/fixtures';

const money = (value: string) => Number(String(value).replace(/,/g, ''));

type Order = {
  id: string;
  supplier_id: string;
  subtotal: string;
  tax_amount: string;
  total: string;
  currency_code: string;
  status: string;
};

type Supplier = { id: string; name: string; is_active: boolean };

const orders = (fixtures['/api/v1/purchases/orders'] as unknown as { data: Order[] }).data;
const suppliers = (fixtures['/api/v1/purchases/suppliers'] as unknown as { data: Supplier[] }).data;

describe('purchases fixture', () => {
  it('has orders and suppliers to show', () => {
    expect(orders.length).toBeGreaterThan(1);
    expect(suppliers.length).toBeGreaterThan(0);
  });

  it('every order total is its subtotal plus its tax', () => {
    for (const order of orders) {
      expect(money(order.total)).toBe(
        Math.round((money(order.subtotal) + money(order.tax_amount)) * 100) / 100,
      );
    }
  });

  it('every order points at a supplier that exists', () => {
    const known = new Set(suppliers.map((s) => s.id));
    for (const order of orders) expect(known.has(order.supplier_id)).toBe(true);
  });

  // THE PIN IS DELIBERATE, and it is the one assertion here that a person has to update by hand.
  // The list total is money the pharmacy commits to a supplier, so a fixture that grows by an order
  // should make somebody read the new total rather than absorb it. It was 6,957.50 over two orders;
  // the fixture now carries more orders against the same two suppliers and the sum is 21,657.50.
  // What it is NOT: a claim that 21,657.50 is the right figure. It is the figure the fixture says,
  // held so a change to it is a change somebody made on purpose.
  it('the orders sum to 21,657.50', () => {
    const total = orders.reduce((sum, o) => sum + money(o.total), 0);
    expect(Math.round(total * 100) / 100).toBe(21657.5);
  });

  it('more than one status is present, so a capture is not one-state', () => {
    expect(new Set(orders.map((o) => o.status)).size).toBeGreaterThan(1);
    expect(new Set(orders.map((o) => o.currency_code)).size).toBe(1);
  });
});
