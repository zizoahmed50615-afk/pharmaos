/**
 * What the opening-balance screen must say, state by state.
 *
 * The test that matters is the first one: a branch whose draft nobody ever approved
 * must not look like a branch with no debt. A zero, an empty card or a blank amount
 * would all be the same lie, so the draft branch asserts the opposite of every one
 * of those.
 *
 * The second family of tests is plan 5.14 (migration 20261230000900): cash, stock and
 * capital are five sides, not two, and the words for them are not the words for a
 * party's ledger. "Approved and counted" is true of a customer balance and a lie
 * about the cash in the safe, so the family decides the copy.
 */

import { describe, expect, it } from 'vitest';

import {
  OPENING_OPERATIONAL_SIDES,
  OPENING_PARTY_SIDES,
  describeOpeningSide,
  hasUnapprovedDraft,
  isZeroAmount,
  openingSideFamily,
  openingCountsInCapital,
  openingSummaryFigure,
  type OpeningSide,
} from './opening-balance';

function side(over: Partial<OpeningSide> = {}): OpeningSide {
  return {
    side: 'customer',
    state: 'none',
    id: null,
    version: null,
    currency_code: null,
    total_amount: null,
    note: null,
    posted_total: '0.00',
    posted_rows: 0,
    approved_by: null,
    approved_by_name: null,
    approved_at: null,
    self_approved: false,
    locked: false,
    switch_date: null,
    reversal_reason: null,
    reversed_at: null,
    operational_total: null,
    difference: null,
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

describe('five sides, two families (plan 5.14)', () => {
  it('puts the two that name a party in one family and the three that do not in the other', () => {
    expect(OPENING_PARTY_SIDES).toEqual(['customer', 'supplier']);
    expect(OPENING_OPERATIONAL_SIDES).toEqual(['cash', 'stock', 'capital']);
    expect(openingSideFamily('customer')).toBe('party');
    expect(openingSideFamily('supplier')).toBe('party');
    expect(openingSideFamily('cash')).toBe('operational');
    expect(openingSideFamily('stock')).toBe('operational');
    expect(openingSideFamily('capital')).toBe('operational');
  });

  it('gives each of the five sides its own sentence about what it is', () => {
    const keys = (['customer', 'supplier', 'cash', 'stock', 'capital'] as const).map(
      (name) => describeOpeningSide(side({ side: name }), { canApprove: false }).sideDetailKey,
    );
    expect(new Set(keys).size).toBe(5);
  });

  it('an approved operational figure is recorded and signed, never "counted in the ledger"', () => {
    const cash = describeOpeningSide(
      side({ side: 'cash', state: 'approved', id: 'ob-cash', total_amount: '5000.00' }),
      { canApprove: true },
    );
    expect(cash.headlineKey).toBe('opening.state_approved_headline_operational');
    expect(cash.detailKey).toBe('opening.state_approved_detail_operational');
    expect(cash.postedLabelKey).toBe('opening.recorded_total');
    // There are no entries on an operational side, so the card never prints a row count.
    expect(cash.showsPostedRows).toBe(false);
    expect(cash.canReverse).toBe(true);
  });

  it('an approved party balance keeps the ledger words', () => {
    const customer = describeOpeningSide(
      side({ side: 'customer', state: 'approved', id: 'ob-c', total_amount: '1200.00' }),
      { canApprove: true },
    );
    expect(customer.headlineKey).toBe('opening.state_approved_headline');
    expect(customer.detailKey).toBe('opening.state_approved_detail');
    expect(customer.postedLabelKey).toBe('opening.posted_total');
    expect(customer.showsPostedRows).toBe(true);
  });

  it('an operational draft prints no recorded figure, because nothing is recorded', () => {
    const draft = describeOpeningSide(
      side({ side: 'stock', state: 'draft', id: 'ob-s', total_amount: '45000.00' }),
      { canApprove: false },
    );
    expect(draft.showsClaim).toBe(true);
    expect(draft.showsPosted).toBe(false);
    expect(draft.detailKey).toBe('opening.state_draft_detail_operational');
  });

  it('a locked operational figure explains what locked it: cash or stock moved', () => {
    const locked = describeOpeningSide(
      side({ side: 'cash', state: 'locked', id: 'ob-cash', total_amount: '5000.00', locked: true }),
      { canApprove: true },
    );
    expect(locked.detailKey).toBe('opening.state_locked_detail_operational');
    expect(locked.canReverse).toBe(false);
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

  it('flags a draft on an operational side too: a cash claim nobody signed is still a claim', () => {
    expect(hasUnapprovedDraft([side(), side({ side: 'capital', state: 'draft' })])).toBe(true);
  });
});

describe('isZeroAmount', () => {
  it('reads a decimal string without parsing it into money of its own', () => {
    expect(isZeroAmount('0.00')).toBe(true);
    expect(isZeroAmount('0')).toBe(true);
    expect(isZeroAmount('-0.00')).toBe(true);
    expect(isZeroAmount(null)).toBe(true);
    expect(isZeroAmount('350.00')).toBe(false);
    expect(isZeroAmount('-350.00')).toBe(false);
  });
});

describe('the summary and the chips (round 2)', () => {
  it('gives every state its own short word, and a signed figure is not the quiet one', () => {
    const states = [
      'none',
      'draft',
      'approved',
      'locked',
      'predates_approval',
      'reversed',
    ] as const;
    const copies = states.map((state) =>
      describeOpeningSide(side({ state }), { canApprove: false }),
    );
    expect(new Set(copies.map((copy) => copy.shortKey)).size).toBe(6);
    // The chip's tone: a draft is the amber one and an approved balance is the finished one. Before
    // this, approved was a neutral outline and the draft took the only colour on the card.
    // noUncheckedIndexedAccess: an index into an array is `T | undefined`, so the two the test
    // names are asserted to exist rather than assumed to. A TEST FILE IS PRODUCT CODE AS FAR AS THE
    // BUILD IS CONCERNED - this pair was the whole of `next build`'s refusal on 30 Dec.
    expect(copies[1]?.badgeTone).toBe('warning');
    expect(copies[2]?.badgeTone).toBe('success');
  });

  it('capital is not a claim against anybody: its own label and its own draft sentence', () => {
    const capital = describeOpeningSide(
      side({ side: 'capital', state: 'draft', total_amount: '5250.00' }),
      { canApprove: false },
    );
    expect(capital.claimLabelKey).toBe('opening.capital_claim_label');
    expect(capital.detailKey).toBe('opening.state_draft_detail_capital');

    const customer = describeOpeningSide(side({ side: 'customer', state: 'draft' }), {
      canApprove: false,
    });
    expect(customer.claimLabelKey).toBe('opening.state_draft_claim');
    expect(customer.detailKey).toBe('opening.state_draft_detail');
  });

  it('a draft prints no number in the summary, and a signed figure prints the recorded one', () => {
    expect(openingSummaryFigure(side({ state: 'draft', total_amount: '1200.00' }))).toEqual({
      kind: 'claim',
      amount: '1200.00',
    });
    expect(openingSummaryFigure(side({ state: 'approved', posted_total: '800.00' }))).toEqual({
      kind: 'amount',
      amount: '800.00',
    });
    expect(openingSummaryFigure(side({ state: 'locked', posted_total: '500.00' }))).toEqual({
      kind: 'amount',
      amount: '500.00',
    });
    expect(openingSummaryFigure(side({ state: 'none' }))).toEqual({ kind: 'none' });
    expect(openingSummaryFigure(side({ state: 'reversed', posted_total: '0.00' }))).toEqual({
      kind: 'none',
    });
  });
});

describe('what counts in the capital identity (round 3)', () => {
  it('counts a signed figure and not a draft', () => {
    expect(openingCountsInCapital(side({ state: 'approved' }))).toBe(true);
    expect(openingCountsInCapital(side({ state: 'locked' }))).toBe(true);
    expect(openingCountsInCapital(side({ state: 'predates_approval' }))).toBe(true);
    expect(openingCountsInCapital(side({ state: 'draft' }))).toBe(false);
    expect(openingCountsInCapital(side({ state: 'none' }))).toBe(false);
    expect(openingCountsInCapital(side({ state: 'reversed' }))).toBe(false);
  });
});
