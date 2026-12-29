/**
 * The day report's arithmetic, as a chain the screen can print and a test can check.
 *
 * Measured 2026-12-19 on the cashier screen: the till card showed 2,845.50 net cash, the day
 * card showed 1,290.00 net card, and below them a gross of 4,410.00 and a net of 4,325.50 that
 * did not follow from those two - because the fixture's halves were written independently. With
 * the fixture derived the chain reads:
 *
 *   gross = cash in sessions + card in sessions + cash outside + card outside
 *           + credit + store credit + exchange
 *   net   = gross - refunds
 *
 * and 2,845.50 + 1,290.00 = 4,135.50, then 4,135.50 - 84.50 = 4,051.00. The numbers were
 * verified by eye once; this module is the same claim as a property the tree holds, so a refactor
 * of the payload cannot quietly stop it being true.
 *
 * `cashier_service.py:700-712` builds `total_sales` from exactly those buckets and `:827` defines
 * `net_total_sales` as `total_sales - total_refunds`, which is the identity this mirrors.
 */
export interface DayTerms {
  cashInSession: string;
  cardInSession: string;
  cashOutside: string;
  cardOutside: string;
  creditSales: string;
  storeCreditSales: string;
  exchangeSales: string;
  /** What the payload says the day grossed, which is the figure the card prints. */
  totalSales: string;
  /** What the payload says the day netted, which is the figure the card prints. */
  netTotalSales: string;
  refunds: string;
}

export interface DayChain {
  /** The gross this payload's own buckets add up to. */
  gross: string;
  /** gross - refunds. */
  net: string;
  /** True when the payload's `total_sales` is the sum of its buckets. */
  grossAgrees: boolean;
  /** True when the payload's `net_total_sales` is its gross minus its refunds. */
  netAgrees: boolean;
}

// The API sends plain decimal strings ('2845.50'). A grouped string reaches this only from a
// fixture, and on 2026-12-19 one did - Number('2,845.50') is NaN. Separators are stripped here so
// a fixture's format can never make the screen print NaN, and the fixture was corrected as well.
const cents = (value: string | null | undefined): number =>
  Math.round(Number(String(value ?? '0').replace(/[^0-9.+-]/g, '')) * 100);
const money = (value: number): string => (value / 100).toFixed(2);

export function dayReportChain(terms: DayTerms): DayChain {
  const gross =
    cents(terms.cashInSession) +
    cents(terms.cardInSession) +
    cents(terms.cashOutside) +
    cents(terms.cardOutside) +
    cents(terms.creditSales) +
    cents(terms.storeCreditSales) +
    cents(terms.exchangeSales);
  const net = gross - cents(terms.refunds);
  return {
    gross: money(gross),
    net: money(net),
    grossAgrees: gross === cents(terms.totalSales),
    netAgrees: net === cents(terms.netTotalSales),
  };
}
