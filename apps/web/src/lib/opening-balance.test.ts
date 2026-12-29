/**
 * What the opening-balance screen must say, state by state.
 *
 * The test that matters is the first one: a branch whose draft nobody ever approved
 * must not look like a branch with no debt. A zero, an empty card or a blank amount
 * would all be the same lie, so the draft branch asserts the opposite of every one
 * of those.
 */

import { describe, expect, it } from 'vitest';

import { describeOpeningSide, hasUnapprovedDraft, type OpeningSide } from './opening-balance';

function side(over: Partial<OpeningSide> = {}): OpeningSide {
  return {
    side: 'customer',
    state: 'none',
    id: null,
    total_amount: null,
    posted_total: '0.00',
    posted_rows: 0,
    approved_by: null,
    approved_at: null,
    self_approved: false,
    locked: false,
    switch_date: null,
    reversal_reason: null,
    reversed_at: null,
    ...over,
  };
}

describe('a draft is never shown as an amount', () => {
  it('says it is not approved, shows the claim apart, and names who can approve', () => {
    const copy = describeOpeningSide(
      side({ state: 'draft', id: 'b1', total_amount: '1200.00', posted_total: '0.00' }),
      { canApprove: false },
    );

    expect(copy.headlineKey).toBe('opening.state_draft_headline');
    expect(copy.showsClaim).toBe(true);
    expect(copy.showsPosted).toBe(true);
    // The claim is labelled a claim, and the computed side is shown as zero rows -
    // not as a zero balance, which is why the screen renders the row count with it.
    expect(copy.approverKey).toBe('opening.state_draft_approver');
    // A viewer without the permission still learns who can approve: that is the
    // difference between "nobody knows" and "ask the branch manager".
    expect(copy.canApprove).toBe(false);
  });

  it('lets an approver approve a draft and nothing else', () => {
    const copy = describeOpeningSide(side({ state: 'draft', total_amount: '10.00' }), {
      canApprove: true,
    });
    expect(copy.canApprove).toBe(true);
    expect(copy.canReverse).toBe(false);
  });

  it('does not read as "no balance" - the empty state is a different sentence', () => {
    const draft = describeOpeningSide(side({ state: 'draft', total_amount: '1200.00' }), {
      canApprove: false,
    });
    const none = describeOpeningSide(side({ state: 'none' }), { canApprove: false });

    expect(draft.headlineKey).not.toBe(none.headlineKey);
    expect(draft.detailKey).not.toBe(none.detailKey);
    expect(draft.tone).not.toBe(none.tone);
    expect(none.showsClaim).toBe(false);
    expect(none.approverKey).toBeNull();
  });
});

describe('the rest of the states', () => {
  it('an approved balance is reversible by an approver and says so', () => {
    const copy = describeOpeningSide(
      side({ state: 'approved', id: 'b2', total_amount: '500.00', approved_by: 'u1' }),
      { canApprove: true },
    );
    expect(copy.tone).toBe('posted');
    expect(copy.canReverse).toBe(true);
    expect(copy.canApprove).toBe(false);
    expect(copy.showsPosted).toBe(true);
  });

  it('a locked balance offers no reversal, because the first payment already netted against it', () => {
    const copy = describeOpeningSide(
      side({ state: 'locked', id: 'b3', total_amount: '500.00', locked: true }),
      { canApprove: true },
    );
    expect(copy.canReverse).toBe(false);
    expect(copy.canApprove).toBe(false);
    expect(copy.headlineKey).toBe('opening.state_locked_headline');
  });

  it('a balance posted before approval existed never claims a signature', () => {
    const copy = describeOpeningSide(
      side({ state: 'predates_approval', posted_total: '500.00', posted_rows: 1, locked: true }),
      { canApprove: true },
    );
    expect(copy.headlineKey).toBe('opening.state_predates_headline');
    expect(copy.canReverse).toBe(false);
    expect(copy.canApprove).toBe(false);
  });

  it('a reversed balance keeps both rows visible and invites a new draft', () => {
    const copy = describeOpeningSide(
      side({
        state: 'reversed',
        posted_total: '0.00',
        posted_rows: 2,
        reversal_reason: 'wrong customer',
      }),
      { canApprove: true },
    );
    expect(copy.headlineKey).toBe('opening.state_reversed_headline');
    expect(copy.showsPosted).toBe(true);
    expect(copy.canApprove).toBe(false);
    expect(copy.canReverse).toBe(false);
  });
});

describe('hasUnapprovedDraft', () => {
  it('flags a branch with a draft on either side', () => {
    expect(hasUnapprovedDraft([side(), side({ side: 'supplier', state: 'draft' })])).toBe(true);
    expect(hasUnapprovedDraft([side(), side({ side: 'supplier', state: 'approved' })])).toBe(false);
  });
});
