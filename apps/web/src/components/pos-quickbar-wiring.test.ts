/**
 * Wiring: the 390 quick strip is three segments that fit, and it cannot be covered.
 *
 * Two frames caught what a vertical-clip check could not: the strip ran off both
 * edges of the card (three labelled buttons do not fit in 342px), and in the
 * quickbar state it was painted underneath the pinned scan row. Both are
 * structural, so both are guarded here: the strip is inside the pinned row, it
 * has no overflow container of its own, and every segment is a 44px target that
 * shares the width.
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const page = readFileSync(
  fileURLToPath(new URL('../app/(app)/pos/page.tsx', import.meta.url)),
  'utf8',
);

const strip = (() => {
  const start = page.indexOf('data-pos-quickbar=""');
  const open = page.lastIndexOf('<div', start);
  const end = page.indexOf('      </div>\n\n      {/* WAVE 2 / B18', start);
  return page.slice(open, end);
})();

describe('pos quick strip', () => {
  it('quickbar.sits-inside-the-pinned-scan-row: nothing can be painted over it', () => {
    // The scan row is pinned at every width now (round 9, item 9), so the marker
    // is the unprefixed sticky rather than the max-sm one.
    const pinned = page.indexOf('relative sticky top-0 z-20 bg-page');
    expect(pinned).toBeGreaterThan(-1);
    expect(pinned).toBeLessThan(page.indexOf('data-pos-quickbar=""'));
    expect(page.indexOf('data-pos-quickbar=""')).toBeLessThan(
      page.indexOf('lg:grid-cols-[minmax(0,1fr)_21rem]'),
    );
  });

  it('quickbar.one-row-no-overflow: it cannot run off the card', () => {
    expect(strip).toContain('flex items-stretch gap-2');
    expect(strip).not.toContain('flex-wrap');
    expect(strip).not.toContain('overflow-x-auto');
  });

  it('quickbar.three-shared-44px-segments: icon plus a short word each', () => {
    const segments = strip.match(/min-h-11 min-w-0 flex-1/g) ?? [];
    expect(segments).toHaveLength(3);
    // The key alone: the strip is the only place these three appear, and writing
    // a call-shaped string here would make the i18n gate try to resolve it.
    for (const key of ['pos.quick_customer', 'pos.quick_discount', 'pos.quick_serial']) {
      expect(strip).toContain(key);
    }
    for (const icon of ['users', 'finance']) {
      expect(strip).toContain(`<Icon name="${icon}"`);
    }
    // THE THIRD GLYPH IS A BARCODE, DRAWN INLINE. It used to be the shared package icon, the same
    // one the inventory tab wears, so the control read as "inventory" beside a person and a card.
    // The thing in the cashier's hand is the label, so the segment draws the label. The shared icon
    // map is the design lane's file, which is why this one is inline rather than an entry in it.
    // WHITESPACE IS NOT THE ASSERTION. The glyph carries six attributes, so it is written
    // across lines, and a test pinned to the literal spacing failed the moment the markup
    // was wrapped - which says nothing about whether the barcode is drawn. What the screen
    // promises is a 16px inline svg with the label's bars, so that is what this reads.
    expect(strip).toMatch(/<svg\s+width="16"\s+height="16"\s+viewBox="0 0 16 16"/);
    expect(strip).toContain('<rect x="1" y="2" width="1.4" height="12" />');
  });

  // THE PREMISE MOVED AND THE TEST MOVED WITH IT. This asserted that the customer
  // card is never drawn below lg, by slicing the source for `<CustomerPicker` after a
  // `hidden lg:block` wrapper. That was true when the card was the only place a
  // customer could appear - and it is why, on a phone, an attached customer left a
  // bare icon and no name anywhere on the screen. The card now draws at every width
  // when someone is attached, and the SEARCH FIELD is the part that stays lg-only.
  //
  // Asserting on the wrapper string could not have caught that: the string was there
  // and the defect was that it applied to the wrong thing. So this asserts the two
  // facts separately - the picker is rendered unconditionally when a customer is
  // attached, and its wrapper is conditional on the customer rather than on the width.
  // THE CUSTOMER IS ONE SURFACE AT EVERY WIDTH, AND THESE TWO ASSERTIONS MOVED WITH IT.
  //
  // They used to require `<CustomerPicker>` behind a `hidden lg:block` wrapper - a desktop card with a
  // hidden copy of the same picker, which at 390 was still the first match in the document and is exactly
  // how a capture typed into an invisible field and measured the cart twice. The lane removed that copy
  // and put one Drawer on the page (pos-customer-panel.tsx); these two tests kept asserting the surface
  // that was gone, so the web suite failed in all three zones (UTC, Africa/Cairo, Pacific/Kiritimati) on
  // every push after the merge. What they assert now is the property they were reaching for.
  it('quickbar.customer-is-named-at-every-width: one surface, and the name is a hook', () => {
    expect(page).toContain('<PosCustomerPanel');
    expect(page).not.toContain('<CustomerPicker');
    expect(page).not.toContain('hidden lg:block');
    // The name is a hook the audit can count, not a substring of body text - and it lives on the one
    // surface rather than on a second copy.
    const panel = readFileSync(
      fileURLToPath(new URL('./pos-customer-panel.tsx', import.meta.url)),
      'utf8',
    );
    expect(panel).toContain('data-pos-customer-name');
  });

  it('quickbar.customer-search-is-not-on-the-page: the field belongs to the surface', () => {
    // A search input on the page would be a field the quick bar can reach without opening the surface -
    // which is what the hidden copy was. The panel owns its own field, so the page carries none.
    expect(page).not.toMatch(/data-exchange-search|placeholder=.*عميل/);
    const panel = readFileSync(
      fileURLToPath(new URL('./pos-customer-panel.tsx', import.meta.url)),
      'utf8',
    );
    expect(panel).toContain('data-pos-customer-search');
  });
});
