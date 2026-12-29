/**
 * The reports endpoints, answered for the window the request asks for.
 *
 * WHY THIS FILE EXISTS. Until 18 Dec 2026 the reports fixtures were fixed payloads:
 * `/api/v1/reports/sales` answered 2026-12-01..16 whatever the query said. The page
 * defaults to today..today, so the frame showed a one-day filter beside a sixteen-day
 * chart and a sixteen-day total - and a review spent a night on "the filter and the chart
 * disagree", which was a defect of the instrument and not of the screen. A fixture that
 * ignores the query will keep manufacturing product defects, so every figure below is
 * computed from the requested date_from/date_to/granularity.
 *
 * THE ARITHMETIC IS THE API'S OWN, read off apps/api/src/pharmaos_api/services/
 * reporting_service.py rather than invented here, because a fixture that is arithmetically
 * different from the server produces a screen that cannot be checked:
 *   sales          net_sales = gross_sales - refunds_total; avg_invoice = gross_sales /
 *                  invoice_count; sum(by_payment_method) = gross_sales; sum(trend) =
 *                  gross_sales; tax is EXTRACTED from a VAT-inclusive total.
 *   profit-loss    net_revenue = subtotal - refunds; net_cogs = cogs_sold - cogs_returned;
 *                  gross_profit = net_revenue - net_cogs; operating_profit =
 *                  gross_profit - expenses_total; margin = profit / revenue * 100.
 *   suppliers      fill_rate = received_value / ordered_value * 100.
 *   valuation      totals.sellable_value = sum(items.value).
 *   customers      net_spend = gross_spend - refunds_total; avg_spend = net / customers.
 * reports-fixture-arithmetic.test.ts asserts each identity and fails when one figure moves
 * alone. That test is the reason a round can call a rendered total a claim and check it.
 *
 * DETERMINISM. Every draw is a hash of the date and a salt, so the same request answers the
 * same numbers on every run: a before/after pair can differ in the thing under review and
 * not in the data underneath it.
 */
import type {
  CustomerAnalyticsReport,
  ExpiryBucket,
  ExpiryBucketKey,
  ExpiryWasteReport,
  InventoryValuationReport,
  MovementReport,
  MovementType,
  ProfitLossReport,
  SalesReport,
  StockLevelReport,
  SupplierPerformanceReport,
} from '@/lib/api';

export type Gran = 'day' | 'week' | 'month' | 'year';

const DAY_MS = 86_400_000;
const MAX_DAYS = 400; // the API caps a report range; a fixture that answers more is not the product

const d = (iso: string) => new Date(`${iso}T00:00:00Z`);
const iso = (date: Date) => date.toISOString().slice(0, 10);
const addDays = (date: Date, n: number) => new Date(date.getTime() + n * DAY_MS);
const round2 = (n: number) => Math.round((n + Number.EPSILON) * 100) / 100;
const money = (n: number) => round2(n).toFixed(2);
const q3 = (n: number) => round2(n).toFixed(3);

/** A stable draw in [0,1) from a string key and a salt. No Math.random anywhere: a rerun of
 *  the same capture must show the same figures, or a before/after pair proves nothing. */
function draw(key: string, salt: number): number {
  let h = 2166136261 ^ salt;
  for (let i = 0; i < key.length; i += 1) {
    h ^= key.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return ((h >>> 0) % 10000) / 10000;
}

/** Every calendar day in the inclusive window, bounded the way the API bounds it. */
export function windowDays(dateFrom: string, dateTo: string): string[] {
  const from = d(dateFrom);
  const to = d(dateTo);
  if (Number.isNaN(from.getTime()) || Number.isNaN(to.getTime()) || to < from) return [];
  const out: string[] = [];
  for (let cur = from; cur <= to && out.length < MAX_DAYS; cur = addDays(cur, 1))
    out.push(iso(cur));
  return out;
}

/** The bucket a day falls in. Week starts SATURDAY, which is the API's own rule
 *  (`date_trunc('week', ts + interval '2 days') - interval '2 days'`) and Egypt's week. */
export function bucketStart(day: string, gran: Gran): string {
  const date = d(day);
  if (gran === 'day') return day;
  if (gran === 'week') {
    const shifted = addDays(date, -((date.getUTCDay() + 1) % 7)); // Saturday -> 0
    return iso(shifted);
  }
  if (gran === 'month') return `${day.slice(0, 7)}-01`;
  return `${day.slice(0, 4)}-01-01`;
}

interface DayFigures {
  day: string;
  count: number;
  gross: number;
  subtotal: number;
  discount: number;
  tax: number;
  refunds: number;
  refundCount: number;
  cogs: number;
  cogsReturned: number;
  expenses: number;
}

const VAT_RATE = 0.14; // Egypt's standard rate; the API extracts it from a VAT-inclusive total

/** One day in a small pharmacy: 3 to 13 invoices, a 55 to 150 EGP ticket, the odd return. */
function dayFigures(day: string, seed: number): DayFigures {
  const count = 3 + Math.floor(draw(day, seed + 1) * 11);
  const ticket = 55 + draw(day, seed + 2) * 95;
  const gross = round2(count * ticket);
  const discount = round2(gross * (0.02 + draw(day, seed + 3) * 0.02));
  const tax = round2(gross - gross / (1 + VAT_RATE));
  const subtotal = round2(gross - tax);
  const refundCount = draw(day, seed + 4) > 0.82 ? 1 + Math.floor(draw(day, seed + 5) * 2) : 0;
  const refunds = refundCount ? round2(gross * (0.005 + draw(day, seed + 6) * 0.02)) : 0;
  // A pharmacy's margin on the goods it sells: cost is 62% to 78% of the net sale.
  const cogs = round2(subtotal * (0.62 + draw(day, seed + 7) * 0.16));
  const cogsReturned = round2(refunds * 0.7);
  const expenses = draw(day, seed + 8) > 0.86 ? round2(120 + draw(day, seed + 9) * 380) : 0;
  return {
    day,
    count,
    gross,
    subtotal,
    discount,
    tax,
    refunds,
    refundCount,
    cogs,
    cogsReturned,
    expenses,
  };
}

function series(dateFrom: string, dateTo: string, seed: number): DayFigures[] {
  return windowDays(dateFrom, dateTo).map((day) => dayFigures(day, seed));
}

const sum = (rows: DayFigures[], pick: (r: DayFigures) => number) =>
  round2(rows.reduce((acc, r) => acc + pick(r), 0));

export interface SalesRequest {
  dateFrom: string;
  dateTo: string;
  granularity?: Gran;
}

export function salesReport({ dateFrom, dateTo, granularity = 'day' }: SalesRequest): SalesReport {
  const rows = series(dateFrom, dateTo, 0);
  const gross = sum(rows, (r) => r.gross);
  const subtotal = sum(rows, (r) => r.subtotal);
  const discount = sum(rows, (r) => r.discount);
  const tax = sum(rows, (r) => r.tax);
  const refunds = sum(rows, (r) => r.refunds);
  const invoiceCount = rows.reduce((acc, r) => acc + r.count, 0);
  const refundCount = rows.reduce((acc, r) => acc + r.refundCount, 0);

  // The three payment methods the domain has (cash, card, store_credit), split so the
  // parts sum to the whole exactly: the last one takes the remainder rather than its own
  // rounded share, which is how a table of three figures can add up to the total beside it.
  const cashTotal = round2(gross * 0.62);
  const cardTotal = round2(gross * 0.33);
  const creditTotal = round2(gross - cashTotal - cardTotal);
  const cashCount = Math.round(invoiceCount * 0.62);
  const cardCount = Math.round(invoiceCount * 0.33);

  const buckets = new Map<string, { count: number; total: number }>();
  for (const row of rows) {
    const key = bucketStart(row.day, granularity);
    const cur = buckets.get(key) ?? { count: 0, total: 0 };
    cur.count += row.count;
    cur.total += row.gross;
    buckets.set(key, cur);
  }

  return {
    date_from: dateFrom,
    date_to: dateTo,
    granularity,
    summary: {
      gross_sales: money(gross),
      subtotal: money(subtotal),
      discount_total: money(discount),
      tax_total: money(tax),
      tax_rate_status: rows.length ? 'configured' : 'not_applicable',
      refunds_total: money(refunds),
      net_sales: money(gross - refunds),
      invoice_count: invoiceCount,
      refund_count: refundCount,
      avg_invoice: money(invoiceCount ? gross / invoiceCount : 0),
    },
    by_payment_method: [
      { method: 'cash', count: cashCount, total: money(cashTotal) },
      { method: 'card', count: cardCount, total: money(cardTotal) },
      {
        method: 'store_credit',
        count: invoiceCount - cashCount - cardCount,
        total: money(creditTotal),
      },
    ],
    // REFUNDS LEAVE BY THE TENDER THEY ARRIVED ON, and this table said cash was the only one. The
    // cashier's own session has 60.00 cash and 40.00 card refunds on 16 December, a day inside every
    // range this screen offers, so a table with no card row contradicted the card three lines above it.
    // The split is deterministic and sums exactly to the total: the remainder goes to the last row so
    // the parts cannot drift from the whole.
    by_refund_method: refundCount
      ? (() => {
          const cashShare = round2(refunds * 0.6);
          const cardShare = round2(refunds - cashShare);
          const cashCount = Math.max(1, Math.round(refundCount * 0.6));
          return [
            { method: 'cash', count: cashCount, total: money(cashShare) },
            { method: 'card', count: refundCount - cashCount, total: money(cardShare) },
          ].filter((row) => row.count > 0);
        })()
      : [],
    trend: [...buckets.entries()]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([bucket, v]) => ({ bucket, count: v.count, total: money(v.total) })),
    // Revenue per item is a share of the gross, so the top items reconcile with the total
    // the way the API's do (it sums line_total over the same window).
    top_items: TOP_ITEMS.map((item, index) => ({
      medication_id: item.id,
      name_ar: item.nameAr,
      name: item.nameEn,
      revenue: money(gross * item.share),
      qty_smallest: q3(
        Math.max(1, Math.round((gross * item.share) / (item.price * (1 + index * 0.1)))),
      ),
    })),
  };
}

const TOP_ITEMS = [
  {
    id: 'm4',
    nameAr: 'باراسيتامول 500 مجم 20 قرص',
    nameEn: 'Paracetamol 500',
    share: 0.178,
    price: 12,
  },
  { id: 'm1', nameAr: 'أموكسيسيلين 500 مجم', nameEn: 'Amoxicillin 500', share: 0.137, price: 35 },
  { id: 'm2', nameAr: 'أوجمنتين 1 جم 14 قرص', nameEn: 'Augmentin 1g', share: 0.105, price: 92 },
];

export function profitLossReport({
  dateFrom,
  dateTo,
  granularity = 'day',
}: SalesRequest): ProfitLossReport {
  const rows = series(dateFrom, dateTo, 0);
  const subtotal = sum(rows, (r) => r.subtotal);
  const refunds = sum(rows, (r) => r.refunds);
  const cogsSold = sum(rows, (r) => r.cogs);
  const cogsReturned = sum(rows, (r) => r.cogsReturned);
  const expenses = sum(rows, (r) => r.expenses);
  // Nothing in the harness leaves the shelf by expiring; the figure exists so the
  // summary carries the key the handler always sends.
  const stockLoss = 0;
  const netRevenue = round2(subtotal - refunds);
  const netCogs = round2(cogsSold - cogsReturned);
  const grossProfit = round2(netRevenue - netCogs);
  const invoiceCount = rows.reduce((acc, r) => acc + r.count, 0);
  const refundCount = rows.reduce((acc, r) => acc + r.refundCount, 0);

  // Two categories whose parts sum to the whole: the second takes the remainder.
  const otcRevenue = round2(netRevenue * 0.58);
  const rxRevenue = round2(netRevenue - otcRevenue);
  const otcCogs = round2(netCogs * 0.55);
  const rxCogs = round2(netCogs - otcCogs);
  const expenseRows = [
    { expense_category_id: 'ec1', name_ar: 'إيجار', name_en: 'Rent', share: 0.6 },
    { expense_category_id: 'ec2', name_ar: 'كهرباء ومياه', name_en: 'Utilities', share: 0.25 },
    { expense_category_id: 'ec3', name_ar: 'نقل ومصاريف', name_en: 'Transport', share: 0.15 },
  ];
  const byExpense = expenseRows.map((row, index) => ({
    expense_category_id: row.expense_category_id,
    name_ar: row.name_ar,
    name_en: row.name_en,
    // The last row takes the remainder so the column adds up to the total above it.
    total: money(
      index === expenseRows.length - 1
        ? expenses - round2(expenses * 0.6) - round2(expenses * 0.25)
        : expenses * row.share,
    ),
  }));

  const buckets = new Map<string, { revenue: number; cogs: number; expenses: number }>();
  for (const row of rows) {
    const key = bucketStart(row.day, granularity);
    const cur = buckets.get(key) ?? { revenue: 0, cogs: 0, expenses: 0 };
    cur.revenue += row.subtotal - row.refunds;
    cur.cogs += row.cogs - row.cogsReturned;
    cur.expenses += row.expenses;
    buckets.set(key, cur);
  }

  return {
    date_from: dateFrom,
    date_to: dateTo,
    granularity,
    summary: {
      gross_sales_subtotal: money(subtotal),
      refunds_subtotal: money(refunds),
      net_revenue: money(netRevenue),
      cogs_sold: money(cogsSold),
      cogs_returned: money(cogsReturned),
      net_cogs: money(netCogs),
      gross_profit: money(grossProfit),
      gross_margin_percent: netRevenue ? round2((grossProfit / netRevenue) * 100) : null,
      expenses_total: money(expenses),
      // What left the shelf without selling (5.12), and the drawer differences: both are
      // subtracted from operating profit, so the fixture has to carry them or the screen's
      // own arithmetic stops adding up.
      stock_loss: money(stockLoss),
      cash_difference_sessions: 0,
      operating_profit: money(grossProfit - expenses - stockLoss),
      invoice_count: invoiceCount,
      refund_count: refundCount,
    },
    by_expense_category: byExpense,
    by_category: [
      {
        category_id: 'c1',
        name_ar: 'بدون وصفة',
        name_en: 'OTC',
        revenue: money(otcRevenue),
        cogs: money(otcCogs),
        profit: money(round2(otcRevenue - otcCogs)),
        margin_percent: otcRevenue ? round2(((otcRevenue - otcCogs) / otcRevenue) * 100) : null,
      },
      {
        category_id: 'c2',
        name_ar: 'بوصفة طبية',
        name_en: 'Prescription',
        revenue: money(rxRevenue),
        cogs: money(rxCogs),
        profit: money(round2(rxRevenue - rxCogs)),
        margin_percent: rxRevenue ? round2(((rxRevenue - rxCogs) / rxRevenue) * 100) : null,
      },
    ],
    top_items: TOP_ITEMS.map((item) => {
      const revenue = round2(netRevenue * item.share);
      const cogs = round2(revenue * 0.69);
      return {
        medication_id: item.id,
        name: item.nameEn,
        name_ar: item.nameAr,
        qty_smallest: q3(Math.max(1, Math.round(revenue / item.price))),
        revenue: money(revenue),
        cogs: money(cogs),
        profit: money(round2(revenue - cogs)),
        margin_percent: revenue ? round2(((revenue - cogs) / revenue) * 100) : null,
      };
    }),
    trend: [...buckets.entries()]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([bucket, v]) => ({
        bucket,
        revenue: money(v.revenue),
        cogs: money(v.cogs),
        gross_profit: money(round2(v.revenue - v.cogs)),
        expenses: money(v.expenses),
      })),
  };
}

export function supplierPerformanceReport({
  dateFrom,
  dateTo,
}: SalesRequest): SupplierPerformanceReport {
  // Supplier performance is a purchase-side fact: it does not scale with the sales window,
  // so the rows hold and only the window echoes. Stated here rather than left to look like
  // an oversight - the numbers a reader sees are the same two suppliers the branch buys from.
  const rows = [
    {
      supplier_id: 's1',
      name: 'شركة النيل للأدوية',
      poCount: 2,
      ordered: 16000,
      received: 14900,
      lead: 3,
    },
    {
      supplier_id: 's2',
      name: 'ابن سينا فارما',
      poCount: 1,
      ordered: 8800,
      received: 7250,
      lead: 6,
    },
  ];
  const ordered = round2(rows.reduce((a, r) => a + r.ordered, 0));
  const received = round2(rows.reduce((a, r) => a + r.received, 0));
  const poCount = rows.reduce((a, r) => a + r.poCount, 0);
  return {
    date_from: dateFrom,
    date_to: dateTo,
    summary: {
      supplier_count: rows.length,
      po_count: poCount,
      total_ordered_value: money(ordered),
      total_received_value: money(received),
      fill_rate_percent: round2((received / ordered) * 100),
      full_supply_rate_percent: round2(((1 + 1) / poCount) * 100),
      avg_lead_time_days: money(rows.reduce((a, r) => a + r.lead * r.poCount, 0) / poCount),
      received_po_count: rows.filter((r) => r.received > 0).length,
    },
    suppliers: rows.map((r) => ({
      supplier_id: r.supplier_id,
      name: r.name,
      po_count: r.poCount,
      ordered_value: money(r.ordered),
      received_value: money(r.received),
      fill_rate_percent: round2((r.received / r.ordered) * 100),
      full_supply_rate_percent: r.supplier_id === 's1' ? 50 : 100,
      avg_lead_time_days: money(r.lead),
    })),
  };
}

const STOCK_ROWS = [
  {
    id: 'm1',
    ar: 'أموكسيسيلين 500 مجم',
    en: 'Amoxicillin 500',
    qty: 120,
    min: 30,
    reorder: 45,
    shelf: 'A-1',
  },
  {
    id: 'm2',
    ar: 'أوجمنتين 1 جم 14 قرص',
    en: 'Augmentin 1g',
    qty: 6,
    min: 10,
    reorder: 15,
    shelf: 'A-2',
  },
  {
    id: 'm3',
    ar: 'سيفيكسيم 400 مجم 10 كبسولات',
    en: 'Cefixime 400',
    qty: 0,
    min: 8,
    reorder: 12,
    shelf: 'D1',
  },
  {
    id: 'm4',
    ar: 'باراسيتامول 500 مجم 20 قرص',
    en: 'Paracetamol 500',
    qty: 240,
    min: 40,
    reorder: 60,
    shelf: 'B-3',
  },
  {
    id: 'm5',
    ar: 'أوميبرازول 20 مجم 14 كبسولة',
    en: 'Omeprazole 20',
    qty: 18,
    min: 20,
    reorder: 30,
    shelf: null,
  },
  {
    id: 'm6',
    ar: 'فيتامين د 50000 وحدة',
    en: 'Vitamin D 50000',
    qty: 42,
    min: 12,
    reorder: 18,
    shelf: 'C-2',
  },
];

export function stockLevelReport({ lowStockOnly }: { lowStockOnly: boolean }): StockLevelReport {
  const items = STOCK_ROWS.filter((r) => !lowStockOnly || r.qty <= r.min).map((r) => ({
    medication_id: r.id,
    trade_name: r.en,
    trade_name_ar: r.ar,
    cached_quantity: q3(r.qty),
    min_stock_level: q3(r.min),
    reorder_point: q3(r.reorder),
    shelf_location: r.shelf,
    low_stock: r.qty <= r.min,
    status: (r.qty === 0 ? 'out_of_stock' : r.qty <= r.min ? 'low_stock' : 'ok') as
      | 'ok'
      | 'low_stock'
      | 'out_of_stock',
  }));
  return {
    branch_id: 'b1',
    items,
    pagination: { skip: 0, limit: 100, total: items.length },
    summary: {
      total_skus: items.length,
      low_stock_count: items.filter((r) => r.status === 'low_stock').length,
      out_of_stock_count: items.filter((r) => r.status === 'out_of_stock').length,
    },
  };
}

const UNIT_COST: Record<string, number> = {
  m1: 22.5,
  m2: 61.4,
  m3: 74.2,
  m4: 6.8,
  m5: 31.9,
  m6: 55.3,
};
/** Quantities held in quarantine: a real state, and not derivable from the rows below
 *  because ValuationRow carries no status. Kept beside them so the locked total is a
 *  quantity times a cost, not a number invented to fill a card. */
const LOCKED_QTY: Record<string, number> = { m2: 4, m5: 2 };

export function valuationReport(): InventoryValuationReport {
  const items = STOCK_ROWS.map((r) => ({
    medication_id: r.id,
    trade_name: r.en,
    trade_name_ar: r.ar,
    quantity: q3(r.qty),
    value: money(r.qty * (UNIT_COST[r.id] ?? 0)),
  }));
  const sellable = round2(items.reduce((a, r) => a + Number(r.value), 0));
  const locked = round2(
    Object.entries(LOCKED_QTY).reduce((a, [id, qty]) => a + qty * (UNIT_COST[id] ?? 0), 0),
  );
  return {
    branch_id: 'b1',
    items,
    pagination: { skip: 0, limit: 100, total: items.length },
    totals: { sellable_value: money(sellable), locked_value: money(locked) },
  };
}

const MOVEMENT_TYPES: MovementType[] = [
  'purchase_in',
  'sale_out',
  'return_in',
  'return_out',
  'adjustment',
  'quarantine',
  'expiry_writeoff',
  'transfer_in',
  'transfer_out',
];

export function movementReport({ dateFrom, dateTo }: SalesRequest): MovementReport {
  const rows = series(dateFrom, dateTo, 0);
  const sold = rows.reduce((a, r) => a + r.count * 3, 0);
  const counts: Record<MovementType, number> = {
    // A PHARMACY THAT OPENED ON AN IMPORT: one opening balance, and purchases that start after it.
    // The purchase figure is the number an owner checks his buying against, so the fixture shows
    // the two side by side rather than leaving opening_in at zero where a frame could not prove
    // the bucket renders at all.
    opening_in: 1,
    purchase_in: Math.round(sold * 0.5),
    sale_out: sold,
    sale_cancelled: 1,
    return_in: rows.reduce((a, r) => a + r.refundCount, 0),
    return_out: 0,
    adjustment: 2,
    quarantine: 1,
    expiry_writeoff: 1,
    transfer_in: 0,
    transfer_out: 0,
  };
  const byType = Object.fromEntries(
    MOVEMENT_TYPES.map((type) => [
      type,
      {
        count: counts[type],
        net_quantity: q3(
          type === 'sale_out' || type === 'expiry_writeoff' || type === 'transfer_out'
            ? -counts[type] * 2
            : counts[type] * 2,
        ),
      },
    ]),
  ) as MovementReport['by_type'];
  return {
    date_from: dateFrom,
    date_to: dateTo,
    total_movements: MOVEMENT_TYPES.reduce((a, t) => a + counts[t], 0),
    by_type: byType,
    fast_movers: [
      {
        medication_id: 'm4',
        trade_name: 'Paracetamol 500',
        trade_name_ar: 'باراسيتامول 500 مجم 20 قرص',
        qty_sold: q3(sold * 0.4),
      },
      {
        medication_id: 'm1',
        trade_name: 'Amoxicillin 500',
        trade_name_ar: 'أموكسيسيلين 500 مجم',
        qty_sold: q3(sold * 0.22),
      },
    ],
    slow_movers: [
      {
        medication_id: 'm6',
        trade_name: 'Vitamin D 50000',
        trade_name_ar: 'فيتامين د 50000 وحدة',
        qty_sold: '0.000',
        cached_quantity: '42.000',
      },
      {
        medication_id: 'm3',
        trade_name: 'Cefixime 400',
        trade_name_ar: 'سيفيكسيم 400 مجم 10 كبسولات',
        qty_sold: '0.000',
        cached_quantity: '0.000',
      },
    ],
  };
}

const EXPIRY_BATCHES: {
  key: ExpiryBucketKey;
  severity: 'danger' | 'critical' | 'warning';
  rows: [string, string, string, string, number, number, number][];
}[] = [
  {
    key: 'expired',
    severity: 'danger',
    rows: [['m3', 'سيفيكسيم 400 مجم 10 كبسولات', 'LOT-2026-A1', '2026-11-30', -18, 6, 74.2]],
  },
  {
    key: 'within_30',
    severity: 'critical',
    rows: [['m5', 'أوميبرازول 20 مجم 14 كبسولة', 'LOT-2026-B7', '2027-01-04', 17, 9, 31.9]],
  },
  {
    key: 'within_60',
    severity: 'warning',
    rows: [['m2', 'أوجمنتين 1 جم 14 قرص', 'LOT-2026-C2', '2027-02-09', 53, 4, 61.4]],
  },
  {
    key: 'within_90',
    severity: 'warning',
    rows: [
      ['m1', 'أموكسيسيلين 500 مجم', 'LOT-2026-D4', '2027-03-12', 84, 20, 22.5],
      ['m4', 'باراسيتامول 500 مجم 20 قرص', 'LOT-2026-D9', '2027-03-15', 87, 30, 6.8],
    ],
  },
];

export function expiryWasteReport({ dateFrom, dateTo }: SalesRequest): ExpiryWasteReport {
  const buckets = Object.fromEntries(
    EXPIRY_BATCHES.map((bucket) => {
      const batches = bucket.rows.map(([medId, nameAr, batch, expiry, daysLeft, qty, cost]) => ({
        batch_id: `b-${batch}`,
        medication_id: medId,
        trade_name: nameAr,
        trade_name_ar: nameAr,
        batch_number: batch,
        expiry_date: expiry,
        days_left: daysLeft,
        quantity: q3(qty),
        purchase_price: money(cost),
        value: money(qty * cost),
        // The real expiry_alerts sends the batch status with every row so the list can say
        // which batches are still on the shelf; the harness fixture is sellable stock, so active.
        status: 'active' as const,
      }));
      return [
        bucket.key,
        {
          severity: bucket.severity,
          count: batches.length,
          total_quantity: q3(batches.reduce((a, b) => a + Number(b.quantity), 0)),
          total_value: money(batches.reduce((a, b) => a + Number(b.value), 0)),
          batches,
        } satisfies ExpiryBucket,
      ];
    }),
  ) as Record<ExpiryBucketKey, ExpiryBucket>;
  const locked = round2(Object.values(buckets).reduce((a, b) => a + Number(b.total_value), 0));
  const sweptQty = 11;
  const sweptValue = round2(sweptQty * 18.4);
  return {
    date_from: dateFrom,
    date_to: dateTo,
    as_of: dateTo,
    buckets,
    expired_value: buckets.expired.total_value,
    locked_value: money(locked),
    waste_swept: { count: 3, quantity: q3(sweptQty), value: money(sweptValue) },
    trend: [
      { week: 48, count: 2, quantity: '7.000', value: money(7 * 18.4) },
      { week: 49, count: 1, quantity: '4.000', value: money(4 * 18.4) },
      { week: 50, count: 3, quantity: q3(sweptQty), value: money(sweptValue) },
    ],
  };
}

export function customerAnalyticsReport({
  dateFrom,
  dateTo,
}: SalesRequest): CustomerAnalyticsReport {
  const rows = series(dateFrom, dateTo, 0);
  const gross = sum(rows, (r) => r.gross);
  const invoiceCount = rows.reduce((a, r) => a + r.count, 0);
  // WALK-INS ARE NOT CUSTOMERS. Read off customer_analytics_report's own docstring: "Walk-in
  // sales (invoice.customer_id IS NULL) have no customer to attribute them to and are excluded."
  // This fixture used to carry a null-name remainder row and count it in customer_count and in
  // the average, which manufactured a wrong tile and a phantom row - the same class of mistake
  // the sales fixture made, one screen over. Three named customers now, and every summary figure
  // derived from those three rows only.
  const shares: {
    id: string;
    name: string;
    phone: string;
    share: number;
    invoices: number;
    points: number;
  }[] = [
    {
      id: 'c1',
      name: 'محمود عبد الرحمن',
      phone: '0100 123 4567',
      share: 0.14,
      invoices: Math.round(invoiceCount * 0.14),
      points: 356,
    },
    {
      id: 'c2',
      name: 'سارة إبراهيم',
      phone: '0111 987 6543',
      share: 0.09,
      invoices: Math.round(invoiceCount * 0.09),
      points: 229,
    },
    {
      id: 'c3',
      name: 'عمرو حسن',
      phone: '0122 555 8899',
      share: 0.05,
      invoices: Math.round(invoiceCount * 0.05),
      points: 127,
    },
  ];
  const customers = shares.map((s) => ({
    customer_id: s.id,
    name: s.name,
    phone: s.phone,
    invoice_count: s.invoices,
    refund_count: 0,
    gross_spend: money(gross * s.share),
    refunds_total: '0.00',
    net_spend: money(gross * s.share),
    last_purchase: dateTo,
    recency_days: 0,
    loyalty_points: s.points,
  }));
  const namedGross = round2(customers.reduce((a, r) => a + Number(r.gross_spend), 0));
  const namedInvoices = customers.reduce((a, r) => a + r.invoice_count, 0);
  const customerCount = customers.length;
  return {
    date_from: dateFrom,
    date_to: dateTo,
    summary: {
      customer_count: customerCount,
      invoice_count: namedInvoices,
      refund_count: 0,
      gross_spend: money(namedGross),
      refunds_total: '0.00',
      net_spend: money(namedGross),
      avg_spend_per_customer: money(namedGross / customerCount),
    },
    customers,
  };
}

/** The empty answer, for the state a branch with no trade in the window actually meets. */
export function emptySalesReport({
  dateFrom,
  dateTo,
  granularity = 'day',
}: SalesRequest): SalesReport {
  return {
    date_from: dateFrom,
    date_to: dateTo,
    granularity,
    summary: {
      gross_sales: '0.00',
      subtotal: '0.00',
      discount_total: '0.00',
      tax_total: '0.00',
      tax_rate_status: 'not_applicable',
      refunds_total: '0.00',
      net_sales: '0.00',
      invoice_count: 0,
      refund_count: 0,
      avg_invoice: '0.00',
    },
    by_payment_method: [],
    by_refund_method: [],
    trend: [],
    top_items: [],
  };
}

/** Same one-sale arithmetic in both cases. Only the server-provided tax provenance changes. */
export function zeroTaxSalesReport(
  period: SalesRequest,
  status: 'exempt' | 'unread' | 'configured',
): SalesReport {
  const report = emptySalesReport(period);
  // A non-medicine one-piastre sale at 14% has a positive rate, but rounds to zero tax.
  const total = status === 'configured' ? '0.01' : '30.00';
  return {
    ...report,
    summary: {
      ...report.summary,
      gross_sales: total,
      subtotal: total,
      net_sales: total,
      invoice_count: 1,
      avg_invoice: total,
      tax_rate_status: status,
    },
    by_payment_method: [{ method: 'cash', count: 1, total }],
    trend: [{ bucket: bucketStart(period.dateFrom, report.granularity), count: 1, total }],
  };
}

/** A sale belongs to the prior day; this window includes only the cash refund. */
export function refundOnlySalesReport(period: SalesRequest): SalesReport {
  const report = emptySalesReport(period);
  return {
    ...report,
    summary: { ...report.summary, refunds_total: '30.00', net_sales: '-30.00', refund_count: 1 },
    by_refund_method: [{ method: 'cash', count: 1, total: '30.00' }],
  };
}

/** Sales in this date range were walk-ins, so none are attributable to a customer. */
export function emptyCustomerAnalyticsReport({
  dateFrom,
  dateTo,
}: SalesRequest): CustomerAnalyticsReport {
  return {
    date_from: dateFrom,
    date_to: dateTo,
    summary: {
      customer_count: 0,
      invoice_count: 0,
      refund_count: 0,
      gross_spend: '0.00',
      refunds_total: '0.00',
      net_spend: '0.00',
      avg_spend_per_customer: null,
    },
    customers: [],
  };
}
