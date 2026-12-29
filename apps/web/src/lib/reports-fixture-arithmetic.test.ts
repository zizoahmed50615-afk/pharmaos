/**
 * The reports fixtures are claims about a screen, so their arithmetic has to hold.
 *
 * CONTRACT.md, "Adding a page or a state", rule 3: if a page shows money or a total, add an
 * arithmetic test beside it before capturing anything, the fixture's numbers must be derived
 * from each other, and the test must fail when one of them changes alone. This is that test
 * for the reports fixtures, and it is the reason a round can call a rendered total a claim
 * and check it against the arithmetic that produced it rather than against the picture.
 *
 * Every identity here is the API's own, read from apps/api/src/pharmaos_api/services/
 * reporting_service.py: net_sales is gross minus refunds (discounts are inside the
 * VAT-inclusive gross), avg_invoice is gross over invoice count, and the parts of a
 * breakdown sum to the whole they break down.
 */
import { describe, expect, it } from 'vitest';

import {
  bucketStart,
  customerAnalyticsReport,
  expiryWasteReport,
  movementReport,
  profitLossReport,
  salesReport,
  stockLevelReport,
  supplierPerformanceReport,
  valuationReport,
  windowDays,
} from '../../harness/reports-data';

const num = (value: string | number | null | undefined) => Number(value ?? 0);
const WINDOWS = [
  { dateFrom: '2026-12-18', dateTo: '2026-12-18', granularity: 'day' as const },
  { dateFrom: '2026-12-01', dateTo: '2026-12-18', granularity: 'day' as const },
  { dateFrom: '2026-10-01', dateTo: '2026-12-18', granularity: 'month' as const },
  { dateFrom: '2026-01-01', dateTo: '2026-12-18', granularity: 'year' as const },
];

describe('the window the fixture answers', () => {
  it('is the window the request asked for', () => {
    for (const w of WINDOWS) {
      const report = salesReport(w);
      expect(report.date_from).toBe(w.dateFrom);
      expect(report.date_to).toBe(w.dateTo);
    }
  });

  it('gives a one-day range exactly one bucket, which is what the API does', () => {
    const one = salesReport({ dateFrom: '2026-12-18', dateTo: '2026-12-18' });
    expect(one.trend).toHaveLength(1);
    expect(one.trend[0]!.bucket).toBe('2026-12-18');
    // and a sixteen-day range does not: the defect this fixture used to manufacture.
    const many = salesReport({ dateFrom: '2026-12-01', dateTo: '2026-12-16' });
    expect(many.trend.length).toBe(16);
  });

  it("starts a week on Saturday, the API rule and Egypt's week", () => {
    // 2026-12-18 is a Friday; its week began on Saturday 2026-12-12.
    expect(bucketStart('2026-12-18', 'week')).toBe('2026-12-12');
    expect(bucketStart('2026-12-12', 'week')).toBe('2026-12-12');
    expect(bucketStart('2026-12-11', 'week')).toBe('2026-12-05');
  });

  it('counts the days of an inclusive window', () => {
    expect(windowDays('2026-12-01', '2026-12-16')).toHaveLength(16);
    expect(windowDays('2026-12-18', '2026-12-18')).toHaveLength(1);
    expect(windowDays('2026-12-19', '2026-12-18')).toHaveLength(0);
  });
});

describe('sales', () => {
  it('keeps every identity the screen states', () => {
    for (const w of WINDOWS) {
      const { summary, by_payment_method, by_refund_method, trend } = salesReport(w);
      // net = gross - refunds. NOT minus discounts: the API's gross is VAT-inclusive and
      // already net of the loyalty discount.
      expect(num(summary.net_sales)).toBeCloseTo(
        num(summary.gross_sales) - num(summary.refunds_total),
        2,
      );
      // average ticket = gross / invoice count
      expect(num(summary.avg_invoice)).toBeCloseTo(
        num(summary.gross_sales) / summary.invoice_count,
        2,
      );
      // the VAT is extracted from the gross, not added to it
      expect(num(summary.subtotal) + num(summary.tax_total)).toBeCloseTo(
        num(summary.gross_sales),
        2,
      );
      // the breakdowns sum to the totals above them
      expect(by_payment_method.reduce((a, r) => a + num(r.total), 0)).toBeCloseTo(
        num(summary.gross_sales),
        2,
      );
      expect(by_payment_method.reduce((a, r) => a + r.count, 0)).toBe(summary.invoice_count);
      expect(by_refund_method.reduce((a, r) => a + num(r.total), 0)).toBeCloseTo(
        num(summary.refunds_total),
        2,
      );
      expect(by_refund_method.reduce((a, r) => a + r.count, 0)).toBe(summary.refund_count);
      // the chart's points sum to the same total as the card beside it
      expect(trend.reduce((a, r) => a + num(r.total), 0)).toBeCloseTo(num(summary.gross_sales), 2);
      expect(trend.reduce((a, r) => a + r.count, 0)).toBe(summary.invoice_count);
      // top items are a subset of the sales, never more than the whole
      expect(salesReport(w).top_items.reduce((a, r) => a + num(r.revenue), 0)).toBeLessThanOrEqual(
        num(summary.gross_sales),
      );
    }
  });
});

describe('profit and loss', () => {
  it('keeps revenue, cost and profit tied together', () => {
    for (const w of WINDOWS) {
      const { summary, by_category, by_expense_category, trend } = profitLossReport(w);
      expect(num(summary.net_revenue)).toBeCloseTo(
        num(summary.gross_sales_subtotal) - num(summary.refunds_subtotal),
        2,
      );
      expect(num(summary.net_cogs)).toBeCloseTo(
        num(summary.cogs_sold) - num(summary.cogs_returned),
        2,
      );
      expect(num(summary.gross_profit)).toBeCloseTo(
        num(summary.net_revenue) - num(summary.net_cogs),
        2,
      );
      expect(num(summary.operating_profit)).toBeCloseTo(
        num(summary.gross_profit) - num(summary.expenses_total) - num(summary.stock_loss),
        2,
      );
      expect(summary.gross_margin_percent).toBeCloseTo(
        (num(summary.gross_profit) / num(summary.net_revenue)) * 100,
        1,
      );
      expect(by_category.reduce((a, r) => a + num(r.revenue), 0)).toBeCloseTo(
        num(summary.net_revenue),
        2,
      );
      expect(by_category.reduce((a, r) => a + num(r.cogs), 0)).toBeCloseTo(
        num(summary.net_cogs),
        2,
      );
      expect(by_category.reduce((a, r) => a + num(r.profit), 0)).toBeCloseTo(
        num(summary.gross_profit),
        2,
      );
      expect(by_expense_category.reduce((a, r) => a + num(r.total), 0)).toBeCloseTo(
        num(summary.expenses_total),
        2,
      );
      expect(trend.reduce((a, r) => a + num(r.revenue), 0)).toBeCloseTo(
        num(summary.net_revenue),
        2,
      );
      expect(trend.reduce((a, r) => a + num(r.gross_profit), 0)).toBeCloseTo(
        num(summary.gross_profit),
        2,
      );
    }
  });

  it('reports no margin when there is no revenue to take a margin against', () => {
    const empty = profitLossReport({ dateFrom: '2026-12-19', dateTo: '2026-12-18' });
    expect(empty.summary.gross_margin_percent).toBeNull();
    expect(num(empty.summary.net_revenue)).toBe(0);
  });
});

describe('the inventory and customer reports', () => {
  it('values the shelf as the sum of its rows', () => {
    const valuation = valuationReport();
    const rows = valuation.items.reduce((a, r) => a + num(r.value), 0);
    expect(num(valuation.totals.sellable_value)).toBeCloseTo(rows, 2);
    // value is a quantity at a cost, so a row with more units is worth more
    const sorted = [...valuation.items].sort((a, b) => num(b.quantity) - num(a.quantity));
    expect(num(sorted[0]!.value)).toBeGreaterThan(num(sorted[sorted.length - 1]!.value));
  });

  it('counts the stock rows it lists', () => {
    const all = stockLevelReport({ lowStockOnly: false });
    expect(all.summary.total_skus).toBe(all.items.length);
    expect(all.summary.low_stock_count).toBe(
      all.items.filter((r) => r.status === 'low_stock').length,
    );
    expect(all.summary.out_of_stock_count).toBe(
      all.items.filter((r) => r.status === 'out_of_stock').length,
    );
    const low = stockLevelReport({ lowStockOnly: true });
    expect(low.items.length).toBeLessThan(all.items.length);
    expect(low.items.every((r) => r.low_stock)).toBe(true);
  });

  it('totals the movement rows it lists', () => {
    const movement = movementReport(WINDOWS[1]!);
    expect(movement.total_movements).toBe(
      Object.values(movement.by_type).reduce((a, r) => a + r.count, 0),
    );
  });

  it('sums each expiry bucket from its batches, and the locked value from the buckets', () => {
    const expiry = expiryWasteReport(WINDOWS[1]!);
    for (const bucket of Object.values(expiry.buckets)) {
      expect(num(bucket.total_value)).toBeCloseTo(
        bucket.batches.reduce((a, b) => a + num(b.value), 0),
        2,
      );
      expect(num(bucket.total_quantity)).toBeCloseTo(
        bucket.batches.reduce((a, b) => a + num(b.quantity), 0),
        3,
      );
    }
    expect(num(expiry.expired_value)).toBeCloseTo(num(expiry.buckets.expired.total_value), 2);
    expect(num(expiry.locked_value)).toBeCloseTo(
      Object.values(expiry.buckets).reduce((a, b) => a + num(b.total_value), 0),
      2,
    );
  });

  it('counts only customers, and derives every summary figure from the rows it lists', () => {
    for (const w of WINDOWS) {
      const customers = customerAnalyticsReport(w);
      const sales = salesReport(w);
      // The API excludes walk-in sales (customer_id IS NULL) from this report, so its gross is a
      // SUBSET of the sales tab's and can never exceed it. An identity that equated the two would
      // encode a fixture that counted anonymous trade as a customer.
      expect(num(customers.summary.gross_spend)).toBeLessThanOrEqual(
        num(sales.summary.gross_sales),
      );
      expect(customers.customers.every((r) => r.name !== null)).toBe(true);
      expect(customers.summary.customer_count).toBe(customers.customers.length);
      expect(num(customers.summary.net_spend)).toBeCloseTo(
        num(customers.summary.gross_spend) - num(customers.summary.refunds_total),
        2,
      );
      expect(customers.customers.reduce((a, r) => a + num(r.gross_spend), 0)).toBeCloseTo(
        num(customers.summary.gross_spend),
        2,
      );
      expect(customers.summary.invoice_count).toBe(
        customers.customers.reduce((a, r) => a + r.invoice_count, 0),
      );
      expect(num(customers.summary.avg_spend_per_customer)).toBeCloseTo(
        num(customers.summary.net_spend) / customers.summary.customer_count,
        2,
      );
    }
  });

  it('reports supplier fill rates from the values it lists', () => {
    const suppliers = supplierPerformanceReport(WINDOWS[1]!);
    const ordered = suppliers.suppliers.reduce((a, r) => a + num(r.ordered_value), 0);
    const received = suppliers.suppliers.reduce((a, r) => a + num(r.received_value), 0);
    expect(num(suppliers.summary.total_ordered_value)).toBeCloseTo(ordered, 2);
    expect(num(suppliers.summary.total_received_value)).toBeCloseTo(received, 2);
    expect(suppliers.summary.fill_rate_percent).toBeCloseTo((received / ordered) * 100, 1);
    for (const row of suppliers.suppliers) {
      expect(row.fill_rate_percent).toBeCloseTo(
        (num(row.received_value) / num(row.ordered_value)) * 100,
        1,
      );
    }
  });
});
