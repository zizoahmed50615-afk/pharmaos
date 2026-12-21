// THE GUARD THE PAY DIALOG ACTUALLY APPLIES, IN ONE PLACE, SO IT CAN BE TESTED.
//
// The dialog computed `blocked` inline from five terms and computed `amountMissing` separately,
// after it. The two disagreed: a mixed payment with the cash portion typed and the amount
// RECEIVED left blank produced `amountMissing: true` - the dialog even printed the sentence that
// asks for it - while `blocked` stayed false, so the submit button was enabled and the form's
// own guard passed. The sale committed with no cash-received figure. A screen that asks for a
// number and then does not wait for it is worse than one that never asks.
//
// The same shape, second case: a drug-interaction check that threw was reported as an error and
// then ignored, because the pay path only looked at the check's alerts. A compliance surface
// that fails open is not a compliance surface.

export type PayMethod = 'cash' | 'card' | 'mixed' | 'credit' | 'store_credit';

export type TenderInput = {
  method: PayMethod;
  /** The amount received, as typed. Empty string means "not entered". */
  tendered: string;
  clientTotal: number;
  /** mixed: the cash portion the cashier split off. */
  splitCash: string;
  /** store_credit: what is left after the credit, and how it is paid. */
  scRemainder: number;
  scRest: 'cash' | 'card' | 'credit';
};

export type TenderState = {
  /** The cash the tender is measured against. */
  cashDue: number;
  /** An amount the screen asks for and has not been given. */
  amountMissing: boolean;
  splitInvalid: boolean;
  cashShort: boolean;
  splitTenderedShort: boolean;
  blocked: boolean;
};

export function tenderState(i: TenderInput): TenderState {
  const tenderedNum = Number(i.tendered);
  const splitCashNum = Number(i.splitCash);
  const splitInvalid =
    i.method === 'mixed' &&
    (!Number.isFinite(splitCashNum) || splitCashNum <= 0 || splitCashNum >= i.clientTotal);
  const scCashRest = i.method === 'store_credit' && i.scRemainder > 0 && i.scRest === 'cash';
  const cashDue = i.method === 'mixed' ? splitCashNum : scCashRest ? i.scRemainder : i.clientTotal;
  const cashShort =
    i.method === 'cash' && (!Number.isFinite(tenderedNum) || tenderedNum < i.clientTotal);
  const splitTenderedShort =
    (i.method === 'mixed' || scCashRest) &&
    i.tendered !== '' &&
    (!Number.isFinite(tenderedNum) || tenderedNum < cashDue);
  // THE SAME QUESTION THE BUTTON ASKS, ASKED OF THE GUARD. `amountMissing` is a term of
  // `blocked` now, not a caption beside it: an empty amount field is an answer the screen is
  // waiting for, so it blocks the same way a short one does.
  const amountMissing =
    i.method === 'cash'
      ? i.tendered === ''
      : i.method === 'mixed'
        ? i.splitCash === '' || i.tendered === ''
        : scCashRest
          ? i.tendered === ''
          : false;
  return {
    cashDue,
    amountMissing,
    splitInvalid,
    cashShort,
    splitTenderedShort,
    blocked: cashShort || splitInvalid || splitTenderedShort || amountMissing,
  };
}

export type DdiOutcome = 'checked' | 'review' | 'blocked' | 'checking';

/**
 * What the pay path does with the interaction check.
 *
 * `checkFailed` is the check that threw: the result is null, and the old code read that as
 * "no alerts" and opened the payment screen. It blocks now.
 *
 * A check that answered with alerts needs the cashier to have acknowledged them; the ack token
 * is single-use and bound to the basket's hash server-side. Without it the dialog is opened and
 * pay does not start.
 */
export function ddiOutcome(i: {
  ackToken: string | null;
  checkFailed: boolean;
  alerts: number;
  /**
   * A CHECK IS ALREADY RUNNING. `runDdiCheck` returns null while one is in flight, and null used to
   * mean "the check failed" - so a cashier who tapped pay during the effect's own check was told
   * the check had failed and was offered a manager override for a failure nobody observed. A false
   * positive on a safety control is how a safety control dies: the dialog starts to mean "the
   * machine is being slow", and the one time it means something it gets dismissed.
   */
  checking?: boolean;
}): DdiOutcome {
  if (i.checking) return 'checking';
  if (i.checkFailed) return 'blocked';
  if (i.alerts > 0 && !i.ackToken) return 'review';
  return 'checked';
}

/**
 * WHY THE PAY BUTTON IS DISABLED, as one answer instead of five terms copied into two places.
 *
 * The button's `disabled` and `openPay`'s early returns were written separately from the same
 * facts, which is how an expired line came to print «منتهي الصلاحية» beside an enabled «دفع»
 * while a missing prescription and a bad quantity both disabled it. The screen stopped a sale for
 * two of its three reasons and asked the cashier to notice the third by hand.
 *
 * `expired` is the third: an expired pack cannot be dispensed, so the control that ends the sale
 * must refuse for it exactly as it refuses for a quantity of zero. The order below is the order
 * the cashier should be told, most actionable first.
 */
export type CartBlockReason =
  | 'empty'
  | 'checking'
  | 'invalid_qty'
  | 'unlinked_rx'
  | 'expired'
  | null;

export function cartPayBlocker(i: {
  lineCount: number;
  checking: boolean;
  hasInvalidQty: boolean;
  hasUnlinkedRx: boolean;
  hasExpiredLine: boolean;
}): CartBlockReason {
  if (i.lineCount === 0) return 'empty';
  if (i.checking) return 'checking';
  if (i.hasInvalidQty) return 'invalid_qty';
  if (i.hasUnlinkedRx) return 'unlinked_rx';
  if (i.hasExpiredLine) return 'expired';
  return null;
}
