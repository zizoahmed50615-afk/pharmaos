/**
 * Wiring: abandoning a sale is guarded, the way deleting a parked sale is.
 *
 * Round 7 added إلغاء البيع beside pay with a confirm, and nothing in the suite
 * said so - a later edit could have deleted the confirm and left every test
 * green while the screen gained a one-tap way to throw away a basket. This is
 * the guard the review asked for: the control exists, it is labelled with both
 * words, and it cannot clear anything without a second decision.
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const page = readFileSync(
  fileURLToPath(new URL('../app/(app)/pos/page.tsx', import.meta.url)),
  'utf8',
);

describe('pos cancel-sale wiring', () => {
  it('cancel-sale.is-a-control-in-the-bar: the cashier can see it', () => {
    expect(page).toContain('data-pos-cancel-sale=""');
    expect(page).toContain('onClick={() => setCancelSaleOpen(true)}');
  });

  it('cancel-sale.says-both-words: one label, never the bare verb', () => {
    expect(page).toContain("{t('pos.cancel_sale')}");
    // It never wraps - two lines in a 72px button is the defect this answers -
    // and it is never the pay button's 8px neighbour: at 1440 it takes the far
    // end of the bar, at 390 the far end of the pay row.
    expect(page).toContain('whitespace-nowrap border-danger-border text-danger');
    // Asserted one utility at a time: the three used to sit together and later utilities (h-11,
    // px-3) were added between them, which broke the substring without changing where the control
    // sits. The claim is the placement, not the order the classes are written in.
    for (const utility of ['md:me-auto', 'max-sm:order-last', 'max-sm:shrink-0']) {
      expect(page).toContain(utility);
    }
  });

  it('cancel-sale.asks-before-it-clears: a dialog, not a tap', () => {
    expect(page).toContain('{cancelSaleOpen && (');
    expect(page).toContain('<ConfirmDialog');
    expect(page).toContain("message={t('pos.cancel_sale_confirm')}");
    // The dismiss label is not the word the confirm uses, so the two controls
    // in the dialog cannot be confused for one another.
    expect(page).toContain("cancelLabel={t('pos.cancel_sale_keep')}");
  });

  it('cancel-sale.clears-everything-a-sale-holds: basket, customer, money', () => {
    const dialog = page.slice(
      page.indexOf('{cancelSaleOpen && ('),
      page.indexOf('{ddiModalOpen && ddiResult && ('),
    );
    for (const call of [
      'setCart([])',
      'setCustomer(null)',
      'setRedeemPoints(0)',
      "setDiscountPct('')",
    ]) {
      expect(dialog).toContain(call);
    }
    // Focus goes back to the scan field, so the next sale starts where a sale starts.
    expect(dialog).toContain('focusScan()');
  });
});
