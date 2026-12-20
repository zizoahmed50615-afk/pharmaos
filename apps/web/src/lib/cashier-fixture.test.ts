// The cashier fixture has to keep reconciling.
//
// A comment beside a fixture documents the drawer formula; this fails when someone edits one
// number and not the other, which is how a fixture that "looks plausible" reaches a test and
// then an expectation. The first version of this fixture was written with an invented
// expected_cash and did not add up - that is the failure this test exists to prevent.
//
// The formula is the service's own (apps/api/src/pharmaos_api/services/cashier_service.py):
//   expected = opening_float + cash_total - cash_expenses + movements_in - movements_out
// cash_total is already net of cash refunds, because the payments ledger is signed, so
// cash_refunded and cash_collections are display-only and must NOT be added again. Tendered
// and change cancel out and are not in the formula.
import { describe, expect, it } from 'vitest';

import { fixtures } from '../../harness/fixtures';

const money = (value: string) => Number(value.replace(/,/g, ''));

type CashierFixture = {
  data: {
    session: { opening_float: string; expected_cash: string | null };
    summary: {
      cash_total: string;
      cash_expenses: string;
      cash_in_total: string;
      cash_out_total: string;
      expected_cash: string;
      cash_refunded: string;
      cash_collections: string;
      tendered_total: string;
      change_total: string;
      card_total: string;
      cash_refund_count: number;
    };
  };
};

describe('cashier session fixture', () => {
  const entry = fixtures['/api/v1/cashier/sessions/current'] as unknown as CashierFixture;

  it('exists, with an open session and a summary', () => {
    expect(entry?.data?.session?.opening_float).toBeTruthy();
    expect(entry?.data?.summary?.expected_cash).toBeTruthy();
  });

  it('expected cash equals opening plus net cash less expenses plus movements', () => {
    const { session, summary } = entry.data;
    const expected =
      money(session.opening_float) +
      money(summary.cash_total) -
      money(summary.cash_expenses) +
      money(summary.cash_in_total) -
      money(summary.cash_out_total);
    expect(money(summary.expected_cash)).toBe(expected);
  });

  it('the session row carries the same expected cash as the summary', () => {
    // A frozen session field that disagrees with the computed summary is a screen showing
    // two answers to one question.
    expect(money(entry.data.session.expected_cash ?? '0')).toBe(
      money(entry.data.summary.expected_cash),
    );
  });

  it('the display-only fields are already inside cash_total and are not added again', () => {
    const { summary } = entry.data;
    // If someone "fixes" the sum by adding the refund back, this catches it: the refund is
    // money that already left cash_total, so adding it would double-count.
    const withRefundAdded =
      money(entry.data.session.opening_float) +
      money(summary.cash_total) +
      money(summary.cash_refunded) -
      money(summary.cash_expenses) +
      money(summary.cash_in_total) -
      money(summary.cash_out_total);
    expect(withRefundAdded).not.toBe(money(summary.expected_cash));
  });

  it('tendered less change equals cash plus card sales, and change is never negative', () => {
    const { summary } = entry.data;
    expect(money(summary.tendered_total) - money(summary.change_total)).toBe(
      money(summary.cash_total) + money(summary.card_total),
    );
    expect(money(summary.change_total)).toBeGreaterThanOrEqual(0);
  });
});
