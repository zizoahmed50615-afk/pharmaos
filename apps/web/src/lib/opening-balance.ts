/**
 * Opening balances, as a screen has to say them.
 *
 * The owner's rule (accepted 2026-12-14 23:50 EET): an opening balance is a draft
 * until somebody approves it, and locked after that. The rule's whole point is that
 * a figure nobody approved must not be able to look like a figure the branch owes,
 * so the screen may never render a draft as an amount or as a zero: it says the
 * balance is not approved yet, says who can approve it, and shows the claim apart
 * from the computed balance.
 *
 * FIVE SIDES, NOT TWO (plan 5.14, migration 20261230000900). The screen used to
 * switch on `side === 'customer'` and label everything else "supplier account", so
 * the cash in the safe, the stock on the shelves and the capital rendered under the
 * suppliers' heading with the suppliers' words. Two families instead:
 *
 *   party        customer, supplier - name a party, carry lines, and approving one
 *                posts opening entries to that party's ledger.
 *   operational  cash, stock, capital - the branch's own figures. They name no
 *                party, carry one figure, and approving one posts NOTHING: there is
 *                no cash, stock or capital account in this tree until 11.3/11.9, so
 *                an approved operational figure is a signed record and the screen
 *                must not call it "counted in the ledger".
 *
 * The states come from the API (opening_balance_service._side_state), which derives
 * them from the ledger: none / draft / approved / locked / predates_approval /
 * reversed. This module maps each one to copy and to what the viewer may do, and
 * the family decides which copy: "approved and counted" is true of a customer
 * balance and a lie about the cash in the safe.
 */

export type OpeningSideName = 'customer' | 'supplier' | 'cash' | 'stock' | 'capital';

/** The order plan 5.14 names them in, and the order the screen renders them. */
export const OPENING_PARTY_SIDES: readonly OpeningSideName[] = ['customer', 'supplier'];
export const OPENING_OPERATIONAL_SIDES: readonly OpeningSideName[] = ['cash', 'stock', 'capital'];

export type OpeningSideFamily = 'party' | 'operational';

/** Which words a side gets. A party side posts to its ledger; an operational side records a figure. */
export function openingSideFamily(side: OpeningSideName): OpeningSideFamily {
  return side === 'customer' || side === 'supplier' ? 'party' : 'operational';
}

export type OpeningState =
  | 'none'
  | 'draft'
  | 'approved'
  | 'locked'
  | 'predates_approval'
  | 'reversed';

export interface OpeningSide {
  side: OpeningSideName;
  state: OpeningState;
  id: string | null;
  version: number | null;
  currency_code: string | null;
  total_amount: string | null;
  note: string | null;
  posted_total: string;
  posted_rows: number;
  approved_by: string | null;
  approved_by_name: string | null;
  approved_at: string | null;
  self_approved: boolean;
  locked: boolean;
  switch_date: string | null;
  reversal_reason: string | null;
  reversed_at: string | null;
  /** What the tree computes for this side (stock at batch cost). Null where it has no figure. */
  operational_total: string | null;
  /** Recorded figure minus the computed one. Null when there is nothing to compare against. */
  difference: string | null;
}

export interface OpeningStateResponse {
  branch_id: string;
  sides: OpeningSide[];
}

export type OpeningTone = 'empty' | 'claim' | 'posted' | 'locked';

export interface OpeningCopy {
  tone: OpeningTone;
  headlineKey: string;
  detailKey: string;
  /** What this side IS, said once above the state: a party's ledger, or the branch's own figure. */
  sideDetailKey: string;
  /** The claimed figure is shown apart from the computed one, and labelled as a claim. */
  showsClaim: boolean;
  /** The amount the ledger actually holds on this side. */
  showsPosted: boolean;
  /** Label for `posted_total`: "counted in the ledger" is only true of a party side. */
  postedLabelKey: string;
  /** An operational side has no entries to count, so it never prints a row count. */
  showsPostedRows: boolean;
  /** Who can approve, said on the screen and not only in the permission matrix. */
  approverKey: string | null;
  canApprove: boolean;
  canReverse: boolean;
}

const SIDE_DETAIL_KEYS: Record<OpeningSideName, string> = {
  customer: 'opening.side_customer_detail',
  supplier: 'opening.side_supplier_detail',
  cash: 'opening.side_cash_detail',
  stock: 'opening.side_stock_detail',
  capital: 'opening.side_capital_detail',
};

export function describeOpeningSide(side: OpeningSide, opts: { canApprove: boolean }): OpeningCopy {
  const operational = openingSideFamily(side.side) === 'operational';
  const shared = {
    sideDetailKey: SIDE_DETAIL_KEYS[side.side],
    postedLabelKey: operational ? 'opening.recorded_total' : 'opening.posted_total',
    showsPostedRows: !operational,
  };
  switch (side.state) {
    case 'none':
      return {
        ...shared,
        tone: 'empty',
        headlineKey: 'opening.state_none_headline',
        detailKey: 'opening.state_none_detail',
        showsClaim: false,
        showsPosted: false,
        approverKey: null,
        canApprove: false,
        canReverse: false,
      };
    case 'draft':
      return {
        ...shared,
        tone: 'claim',
        headlineKey: 'opening.state_draft_headline',
        // An operational draft is not "not counted in the ledger" - there is no ledger line for it
        // to be counted in. It is not recorded, and it does not enter the capital figure.
        detailKey: operational
          ? 'opening.state_draft_detail_operational'
          : 'opening.state_draft_detail',
        showsClaim: true,
        // A party draft shows "0 entries counted" and that is the truth. An operational draft has
        // no entries and its recorded figure is zero because nothing is recorded, so printing
        // "recorded figure 0.00" would be the zero-balance lie this module exists to prevent.
        showsPosted: !operational,
        approverKey: 'opening.state_draft_approver',
        canApprove: opts.canApprove,
        canReverse: false,
      };
    case 'approved':
      return {
        ...shared,
        tone: 'posted',
        headlineKey: operational
          ? 'opening.state_approved_headline_operational'
          : 'opening.state_approved_headline',
        detailKey: operational
          ? 'opening.state_approved_detail_operational'
          : 'opening.state_approved_detail',
        showsClaim: false,
        showsPosted: true,
        approverKey: null,
        canApprove: false,
        canReverse: opts.canApprove,
      };
    case 'locked':
      return {
        ...shared,
        tone: 'locked',
        headlineKey: 'opening.state_locked_headline',
        detailKey: operational
          ? 'opening.state_locked_detail_operational'
          : 'opening.state_locked_detail',
        showsClaim: false,
        showsPosted: true,
        approverKey: null,
        canApprove: false,
        canReverse: false,
      };
    case 'predates_approval':
      return {
        ...shared,
        tone: 'locked',
        headlineKey: 'opening.state_predates_headline',
        detailKey: 'opening.state_predates_detail',
        showsClaim: false,
        showsPosted: true,
        approverKey: null,
        canApprove: false,
        canReverse: false,
      };
    case 'reversed':
      return {
        ...shared,
        tone: 'empty',
        headlineKey: 'opening.state_reversed_headline',
        detailKey: 'opening.state_reversed_detail',
        showsClaim: false,
        showsPosted: true,
        approverKey: null,
        canApprove: false,
        canReverse: false,
      };
  }
}

/** A branch with a draft nobody approved is a branch to look at, not a branch with no debt. */
export function hasUnapprovedDraft(sides: readonly OpeningSide[]): boolean {
  return sides.some((side) => side.state === 'draft');
}

/**
 * Is this figure zero?
 *
 * A decimal STRING, tested as a string: the amount the API sends is the amount the screen prints,
 * and a client that parses money to decide what to say about it is a second arithmetic on the one
 * number this tree keeps in one place. "-0.00", "0.00" and "0" are all zero.
 */
export function isZeroAmount(amount: string | null): boolean {
  return amount === null || /^-?0(\.0+)?$/.test(amount.trim());
}
