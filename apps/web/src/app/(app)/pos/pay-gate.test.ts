import { describe, expect, it } from 'vitest';
import {
  cartPayBlocker,
  coerceTenderLines,
  ddiOutcome,
  tenderState,
  tenderSummary,
  type TenderLine,
} from './pay-gate';

const base = {
  clientTotal: 100,
  tendered: '',
  splitCash: '',
  scRemainder: 0,
  scRest: 'card' as const,
};

describe('tenderState', () => {
  it('blocks a mixed sale whose cash received was never entered', () => {
    // THE BUG THIS FILE EXISTS FOR. Split 40 off to cash, type nothing into the amount field:
    // the dialog printed «المطلوب إدخاله» and the submit button stayed enabled.
    const s = tenderState({ ...base, method: 'mixed', splitCash: '40', tendered: '' });
    expect(s.amountMissing).toBe(true);
    expect(s.blocked).toBe(true);
  });

  it('blocks a cash sale with no amount entered', () => {
    const s = tenderState({ ...base, method: 'cash', tendered: '' });
    expect(s.blocked).toBe(true);
  });

  it('blocks a store-credit sale whose cash remainder was not entered', () => {
    const s = tenderState({ ...base, method: 'store_credit', scRemainder: 30, scRest: 'cash' });
    expect(s.amountMissing).toBe(true);
    expect(s.blocked).toBe(true);
  });

  it('blocks a mixed sale whose cash received is short of the cash portion', () => {
    const s = tenderState({ ...base, method: 'mixed', splitCash: '40', tendered: '25' });
    expect(s.blocked).toBe(true);
  });

  it('lets a card sale through without an amount', () => {
    const s = tenderState({ ...base, method: 'card' });
    expect(s.amountMissing).toBe(false);
    expect(s.blocked).toBe(false);
  });

  it('lets a mixed sale through once the amount is entered and covers the cash portion', () => {
    const s = tenderState({ ...base, method: 'mixed', splitCash: '40', tendered: '40' });
    expect(s.blocked).toBe(false);
  });

  it('rejects a cash split that is not a real split of the total', () => {
    expect(
      tenderState({ ...base, method: 'mixed', splitCash: '100', tendered: '100' }).blocked,
    ).toBe(true);
    expect(tenderState({ ...base, method: 'mixed', splitCash: '0', tendered: '1' }).blocked).toBe(
      true,
    );
  });
});

describe('ddiOutcome', () => {
  it('blocks pay when the interaction check failed', () => {
    // The check threw, the result was null, and the old pay path read null as "no alerts".
    expect(ddiOutcome({ ackToken: null, checkFailed: true, alerts: 0 })).toBe('blocked');
  });

  it('blocks even when an old acknowledgment token is still in state', () => {
    expect(ddiOutcome({ ackToken: 'tok', checkFailed: true, alerts: 0 })).toBe('blocked');
  });

  it('sends a check with alerts to the review dialog when nothing was acknowledged', () => {
    expect(ddiOutcome({ ackToken: null, checkFailed: false, alerts: 2 })).toBe('review');
  });

  it('opens pay for a clean check', () => {
    expect(ddiOutcome({ ackToken: null, checkFailed: false, alerts: 0 })).toBe('checked');
  });

  it('opens pay when the alerts were acknowledged', () => {
    expect(ddiOutcome({ ackToken: 'tok', checkFailed: false, alerts: 2 })).toBe('checked');
  });
});

describe('cartPayBlocker', () => {
  const clean = {
    lineCount: 3,
    checking: false,
    hasInvalidQty: false,
    hasUnlinkedRx: false,
    hasExpiredLine: false,
    hasUnresolvedAttempt: false,
  };

  it('lets a clean cart through', () => {
    expect(cartPayBlocker(clean)).toBeNull();
  });

  it('blocks for an expired line exactly as it blocks for a bad quantity', () => {
    // M2. The bar printed «صنف واحد بحاجة إلى مراجعة: منتهي الصلاحية» and «دفع» stayed enabled,
    // because the expired case was a sentence beside the button rather than a term of it.
    expect(cartPayBlocker({ ...clean, hasExpiredLine: true })).toBe('expired');
    expect(cartPayBlocker({ ...clean, hasInvalidQty: true })).toBe('invalid_qty');
  });

  it('blocks for an unlinked prescription', () => {
    expect(cartPayBlocker({ ...clean, hasUnlinkedRx: true })).toBe('unlinked_rx');
  });

  it('names the most actionable reason first when several are true', () => {
    expect(cartPayBlocker({ ...clean, hasInvalidQty: true, hasExpiredLine: true })).toBe(
      'invalid_qty',
    );
    expect(cartPayBlocker({ ...clean, hasUnlinkedRx: true, hasExpiredLine: true })).toBe(
      'unlinked_rx',
    );
  });

  it('an empty cart is empty before it is anything else', () => {
    expect(cartPayBlocker({ ...clean, lineCount: 0, hasExpiredLine: true })).toBe('empty');
  });

  it('an unresolved attempt outranks every other reason, even a clean cart', () => {
    // A cart with nothing wrong in it still must not start a second sale on top of an attempt
    // whose outcome is unknown: if that one posted, this is a second invoice for the same box.
    expect(cartPayBlocker({ ...clean, hasUnresolvedAttempt: true })).toBe('unresolved_attempt');
    expect(
      cartPayBlocker({ ...clean, lineCount: 0, hasUnresolvedAttempt: true, hasExpiredLine: true }),
    ).toBe('unresolved_attempt');
  });
});

describe('ddiOutcome', () => {
  it('does not call an in-flight check a failure', () => {
    // THE FALSE POSITIVE THAT OPENED A MANAGER OVERRIDE FOR NOTHING. `runDdiCheck` returns null
    // while a check is out, and null meant "failed" - so tapping pay during the screen's own check
    // asked a cashier to fetch a manager for a failure nobody observed.
    expect(ddiOutcome({ ackToken: null, checkFailed: true, alerts: 0, checking: true })).toBe(
      'checking',
    );
  });

  it('still blocks a check that ran and did not complete', () => {
    expect(ddiOutcome({ ackToken: null, checkFailed: true, alerts: 0, checking: false })).toBe(
      'blocked',
    );
  });

  it('reviews alerts, and passes a clean check', () => {
    expect(ddiOutcome({ ackToken: null, checkFailed: false, alerts: 2 })).toBe('review');
    expect(ddiOutcome({ ackToken: 't', checkFailed: false, alerts: 2 })).toBe('checked');
    expect(ddiOutcome({ ackToken: null, checkFailed: false, alerts: 0 })).toBe('checked');
  });
});

describe('tenderSummary: the split is a list, and the screen is not the ledger', () => {
  // The sale the spec names: 1,000 as 300 cash, 400 card, 100 on the customer's wallet app and
  // 200 on their account. The API's own test asserts four payment rows and payment_method
  // "mixed"; this one asserts the screen can produce that request at all.
  const lines: TenderLine[] = [
    { method: 'cash', amount: '300' },
    { method: 'card', amount: '400' },
    { method: 'wallet', amount: '100' },
    { method: 'credit', amount: '200' },
  ];

  it('pay-gate.a-four-line-sale-goes-on-the-wire-in-order-and-reconciles', () => {
    const s = tenderSummary({ clientTotal: 1000, lines });
    expect(s.payments).toEqual([
      { method: 'cash', amount: '300' },
      { method: 'card', amount: '400' },
      { method: 'wallet', amount: '100' },
      { method: 'credit', amount: '200' },
    ]);
    expect(s.linesTotal).toBe(1000);
    expect(s.remainder).toBe(0);
    expect(s.invalid).toBe(false);
    // Cash in the drawer is the cash line only: a wallet payment is money received but it is not
    // in this drawer, so it cannot be part of the figure change is measured against.
    expect(s.cashTotal).toBe(300);
  });

  it('pay-gate.the-remainder-is-a-display-of-the-same-numbers-that-are-sent', () => {
    // The screen prints `clientTotal - lines` and sends the lines. It never sends a balance it
    // computed: if the two ever disagree the API refuses, and the refusal is the truth.
    const s = tenderSummary({ clientTotal: 1000, lines: lines.slice(0, 3) });
    expect(s.remainder).toBe(200);
    expect(s.payments.map((p) => p.amount ?? 'rest')).toEqual(['300', '400', '100']);
    expect(s.invalid).toBe(false);
  });

  it('pay-gate.an-over-tender-is-refused-not-clamped', () => {
    const s = tenderSummary({
      clientTotal: 1000,
      lines: [...lines.slice(0, 3), { method: 'credit', amount: '250' }],
    });
    expect(s.overTendered).toBe(true);
    expect(s.invalid).toBe(true);
    // The figure is left exactly as typed, so the cashier sees what they entered against a total
    // they can read, rather than a number the screen quietly corrected.
    expect(s.linesTotal).toBe(1050);
  });

  it('pay-gate.a-rest-line-is-allowed-only-last', () => {
    const last = tenderSummary({
      clientTotal: 1000,
      lines: [{ method: 'cash', amount: '300' }, { method: 'card', amount: '' }],
    });
    expect(last.restLine).toBe(true);
    expect(last.invalid).toBe(false);
    expect(last.payments).toEqual([{ method: 'cash', amount: '300' }, { method: 'card' }]);

    const middle = tenderSummary({
      clientTotal: 1000,
      lines: [{ method: 'cash', amount: '300' }, { method: 'card', amount: '' }, { method: 'wallet', amount: '100' }],
    });
    expect(middle.invalid).toBe(true);
  });

  it('pay-gate.a-negative-amount-is-invalid', () => {
    const s = tenderSummary({ clientTotal: 1000, lines: [{ method: 'cash', amount: '-5' }] });
    expect(s.invalid).toBe(true);
  });
});

describe('coerceTenderLines: a tender that stopped being available becomes one that is', () => {
  it('pay-gate.a-credit-line-becomes-cash-when-the-customer-goes-and-says-so', () => {
    const lines: TenderLine[] = [
      { method: 'cash', amount: '300' },
      { method: 'credit', amount: '200' },
    ];
    const out = coerceTenderLines(lines, false);
    // Both halves: the line is cash (what the API will accept, and what the select can show), and
    // the caller is told it happened so the screen can say it instead of re-rendering silently.
    expect(out.lines[1]!).toEqual({ method: 'cash', amount: '200' });
    expect(out.coerced).toBe(true);
  });

  it('pay-gate.nothing-moves-while-a-customer-is-attached', () => {
    const lines: TenderLine[] = [{ method: 'credit', amount: '200' }];
    const out = coerceTenderLines(lines, true);
    expect(out.lines[0]!.method).toBe('credit');
    expect(out.coerced).toBe(false);
  });
});
