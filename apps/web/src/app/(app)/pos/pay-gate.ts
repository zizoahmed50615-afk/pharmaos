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

export type PayMethod =
  | 'cash'
  | 'card'
  | 'wallet'
  | 'bank_transfer'
  | 'mixed'
  | 'credit'
  | 'store_credit';

/**
 * ONE TENDER LINE, as the split editor holds it.
 *
 * The list is the sale's payment: cash, card, the customer's account, store credit - in the order
 * the cashier entered them. A line with no amount is "the rest", and only the LAST line may be
 * one, because a rest in the middle is a number nobody has decided yet.
 *
 * The methods here are the closed set the API accepts (sales_service.SALE_PAYMENT_METHODS). A
 * method added to the API is a word in this union and a word in the picker; nothing else in this
 * file changes.
 */
export type TenderLineMethod =
  | 'cash'
  | 'card'
  | 'wallet'
  | 'bank_transfer'
  | 'credit'
  | 'store_credit';
export type TenderLine = { method: TenderLineMethod; amount: string };

export type TenderSummary = {
  /** The sum of the amounts the cashier typed. */
  linesTotal: number;
  /** Of that, how much is cash in the drawer - the figure change is measured against. */
  cashTotal: number;
  /**
   * WHAT THE SCREEN PRINTS AS «المتبقي». It is the server's arithmetic, not a second opinion:
   * `clientTotal - linesTotal`, from the same numbers the payload carries. When the server
   * disagrees, the server is right and the screen is wrong - which is why the payload never
   * contains a figure this function computed. The API decides the balance from its own total.
   */
  remainder: number;
  /** At least one line is an unpriced "rest". */
  restLine: boolean;
  overTendered: boolean;
  invalid: boolean;
  /** Exactly what goes on the wire, in order: priced lines carry their amount, the rest line does not. */
  payments: Array<{ method: TenderLineMethod; amount?: string }>;
};

const round2 = (n: number) => Math.round(n * 100) / 100;

/**
 * A TENDER THAT IS NO LONGER AVAILABLE BECOMES ONE THAT IS, VISIBLY.
 *
 * «آجل» is a tender only when a customer is attached: the API refuses credit without one because
 * there is nobody to owe it. The picker offers it only in that case - so when the customer is
 * cleared mid-sale, a credit line has no option to show and the select falls back to its first
 * option, printing «نقدي» over a line that is still credit underneath. The cashier reads one
 * method and the sale sends another. A capture of a four-line split produced exactly that.
 *
 * The rule here is not "hide the problem": the line is moved to cash, which is the method a
 * cashier can actually take, and `coerced` lets the screen say that it happened.
 */
export function coerceTenderLines(
  lines: TenderLine[],
  hasCustomer: boolean,
): { lines: TenderLine[]; coerced: boolean } {
  if (hasCustomer) return { lines, coerced: false };
  let coerced = false;
  const next = lines.map((line) => {
    if (line.method !== 'credit') return line;
    coerced = true;
    return { ...line, method: 'cash' as const };
  });
  return { lines: next, coerced };
}

export function tenderSummary(i: { clientTotal: number; lines: TenderLine[] }): TenderSummary {
  const lines = i.lines.filter((line) => line.amount !== '' || true);
  let linesTotal = 0;
  let cashTotal = 0;
  let invalid = false;
  let restLine = false;
  const payments: TenderSummary['payments'] = [];
  lines.forEach((line, index) => {
    const priced = line.amount.trim() !== '';
    if (!priced) {
      // "The rest" is a decision about the LAST line. Anywhere else it is a gap the cashier has
      // not filled, and a sale that goes through on a guess about which gap they meant is worse
      // than a button that stays disabled.
      if (index !== lines.length - 1) invalid = true;
      restLine = true;
      payments.push({ method: line.method });
      return;
    }
    const amount = Number(line.amount);
    if (!Number.isFinite(amount) || amount < 0) {
      invalid = true;
      return;
    }
    linesTotal = round2(linesTotal + amount);
    if (line.method === 'cash') cashTotal = round2(cashTotal + amount);
    payments.push({ method: line.method, amount: String(amount) });
  });
  const overTendered = linesTotal > round2(i.clientTotal + 0.005);
  if (overTendered) invalid = true;
  return {
    linesTotal,
    cashTotal,
    remainder: round2(i.clientTotal - linesTotal),
    restLine,
    overTendered,
    invalid,
    payments,
  };
}

export type TenderInput = {
  method: PayMethod;
  /** The amount received, as typed. Empty string means "not entered". */
  tendered: string;
  clientTotal: number;
  /** mixed: the cash portion the cashier split off. */
  splitCash: string;
  /**
   * mixed, when the editor holds N lines: the same guard applied to the whole list. Present means
   * `splitCash` is ignored for the cash-due figure, so there is one source for it, not two.
   */
  tenderLines?: TenderLine[];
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
  const summary = i.tenderLines ? tenderSummary({ clientTotal: i.clientTotal, lines: i.tenderLines }) : null;
  const splitCashNum = summary ? summary.cashTotal : Number(i.splitCash);
  const splitInvalid = summary
    ? i.method === 'mixed' && summary.invalid
    : i.method === 'mixed' &&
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
        ? summary
          ? // Cash in the drawer has to be counted when there is cash in the tender; a card-only
            // split does not ask for a figure it cannot use.
            (summary.cashTotal > 0 && i.tendered === '') || i.tenderLines!.length === 0
          : i.splitCash === '' || i.tendered === ''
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
  | 'unresolved_attempt'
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
  /**
   * A PREVIOUS ATTEMPT'S OUTCOME IS UNKNOWN (lib/sale-attempt.ts).
   *
   * This is first, ahead of every other reason, because it is the only one the cart itself cannot
   * fix: the lines may be perfect and the shelf full, and the sale still must not start. If the
   * earlier attempt posted, a second one is a second invoice for the same box; if it did not, the
   * cashier has to be told that before charging again. Both answers come from the server, so the
   * control that ends a sale waits for one.
   */
  hasUnresolvedAttempt: boolean;
}): CartBlockReason {
  if (i.hasUnresolvedAttempt) return 'unresolved_attempt';
  if (i.lineCount === 0) return 'empty';
  if (i.checking) return 'checking';
  if (i.hasInvalidQty) return 'invalid_qty';
  if (i.hasUnlinkedRx) return 'unlinked_rx';
  if (i.hasExpiredLine) return 'expired';
  return null;
}
