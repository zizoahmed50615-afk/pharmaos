import { describe, expect, it } from 'vitest';
import { dayReportChain, type DayTerms } from './day-report-chain';

// The fixture's own figures, as they read on the cashier screen on 2026-12-19.
const terms: DayTerms = {
  cashInSession: '2845.50',
  cardInSession: '1290.00',
  cashOutside: '0.00',
  cardOutside: '0.00',
  creditSales: '0.00',
  storeCreditSales: '0.00',
  exchangeSales: '0.00',
  totalSales: '4135.50',
  netTotalSales: '4051.00',
  refunds: '84.50',
};

describe('the day report chain', () => {
  it('adds the buckets to the gross the card prints', () => {
    const chain = dayReportChain(terms);
    expect(chain.gross).toBe('4135.50');
    expect(chain.grossAgrees).toBe(true);
  });

  it('subtracts the refunds to the net the card prints', () => {
    const chain = dayReportChain(terms);
    expect(chain.net).toBe('4051.00');
    expect(chain.netAgrees).toBe(true);
  });

  // THE WRONG ANSWER, PINNED. A refactor that read the refund as a sale, or that added the net
  // card total to a gross cash total, would produce 4,220.00 - which is what the eye produces
  // when the two halves of a payload are written independently. A test that only pins the right
  // answer lets a plausible refactor through; this one names the mistake someone will make.
  it('does not produce the double-counted gross', () => {
    const chain = dayReportChain(terms);
    expect(chain.gross).not.toBe('4220.00');
    expect(chain.net).not.toBe('4135.50');
  });

  it('is exact in piasters rather than floats', () => {
    const chain = dayReportChain({
      ...terms,
      cashInSession: '0.10',
      cardInSession: '0.20',
      totalSales: '0.30',
      refunds: '0.00',
      netTotalSales: '0.30',
    });
    expect(chain.gross).toBe('0.30');
  });

  it('reports disagreement instead of hiding it', () => {
    const chain = dayReportChain({ ...terms, totalSales: '4410.00', netTotalSales: '4325.50' });
    expect(chain.grossAgrees).toBe(false);
    expect(chain.netAgrees).toBe(false);
  });

  // THE TRADE-IN BUCKET. A trade-in is tendered value and the server counts it as sales, so a chain
  // that omits it reports a mismatch on a day that adds up - the failure that teaches a reader to
  // ignore the warning. This test is the one that would have failed before the client's type carried
  // the bucket, and it is written so it fails if the bucket is dropped again.
  it('counts a trade-in, because the server does', () => {
    const chain = dayReportChain({
      ...terms,
      exchangeSales: '250.00',
      totalSales: '4385.50',
      netTotalSales: '4301.00',
    });
    expect(chain.gross).toBe('4385.50');
    expect(chain.net).toBe('4301.00');
    expect(chain.grossAgrees).toBe(true);
  });
});
