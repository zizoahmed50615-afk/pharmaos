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
 * The states come from the API (opening_balance_service._side_state), which derives
 * them from the ledger: none / draft / approved / locked / predates_approval /
 * reversed. This module maps each one to copy and to what the viewer may do.
 */

export type OpeningSideName = 'customer' | 'supplier';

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
  total_amount: string | null;
  posted_total: string;
  posted_rows: number;
  approved_by: string | null;
  approved_at: string | null;
  self_approved: boolean;
  locked: boolean;
  switch_date: string | null;
  reversal_reason: string | null;
  reversed_at: string | null;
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
  /** The claimed figure is shown apart from the computed one, and labelled as a claim. */
  showsClaim: boolean;
  /** The amount the ledger actually holds on this side. */
  showsPosted: boolean;
  /** Who can approve, said on the screen and not only in the permission matrix. */
  approverKey: string | null;
  canApprove: boolean;
  canReverse: boolean;
}

export function describeOpeningSide(side: OpeningSide, opts: { canApprove: boolean }): OpeningCopy {
  switch (side.state) {
    case 'none':
      return {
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
        tone: 'claim',
        headlineKey: 'opening.state_draft_headline',
        detailKey: 'opening.state_draft_detail',
        showsClaim: true,
        showsPosted: true,
        approverKey: 'opening.state_draft_approver',
        canApprove: opts.canApprove,
        canReverse: false,
      };
    case 'approved':
      return {
        tone: 'posted',
        headlineKey: 'opening.state_approved_headline',
        detailKey: 'opening.state_approved_detail',
        showsClaim: false,
        showsPosted: true,
        approverKey: null,
        canApprove: false,
        canReverse: opts.canApprove,
      };
    case 'locked':
      return {
        tone: 'locked',
        headlineKey: 'opening.state_locked_headline',
        detailKey: 'opening.state_locked_detail',
        showsClaim: false,
        showsPosted: true,
        approverKey: null,
        canApprove: false,
        canReverse: false,
      };
    case 'predates_approval':
      return {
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
