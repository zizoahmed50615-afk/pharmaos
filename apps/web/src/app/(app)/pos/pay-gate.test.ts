import { describe, expect, it } from 'vitest';
import { cartPayBlocker, ddiOutcome, tenderState } from './pay-gate';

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
