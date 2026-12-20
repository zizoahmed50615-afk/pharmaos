/**
 * One scroller at 390, no stock banner there, and a bar that always says why.
 *
 * The history in one paragraph, because the next person will ask why a banner
 * that exists is not rendered. The cart card's body was a second vertical
 * scroller below sm, capped at `100dvh - 34rem`; the cap was written when the pay
 * bar sat in flow under the card, and round 1 then fixed the bar to the viewport
 * bottom, so the premise died and the cap stayed. At 390 the cap made a 300px
 * window whose content was 403px, and the stock banner sat in the clipped part of
 * it - 694..734 against a window of 355..655. 0009 made the card body content
 * again, so main is the only scroller below sm. The banner could then be measured
 * honestly, and it was covered by the pinned scan row at both ends of the page's
 * scroll: a card that starts 354px down cannot show its own lower half at scroll
 * zero, and sticky cannot pull an element up. What it says is already said, at
 * every scroll position, by the pay bar's own reason line.
 *
 * So below sm the banner is not rendered, and from sm up it keeps the sticky
 * offset that means something inside the card body's scrollport.
 *
 * WHAT THIS FILE CANNOT PROVE: the pixels. That the banner is absent from the DOM
 * at 390, that the bar's line is hit-testable at scroll 0, mid and end, and that
 * the banner is not half-covered at 390 are viewport facts, and jsdom has neither
 * layout nor media evaluation. They belong to the capture harness. What is proved
 * here is the structure, and it fails loudly if any of it is undone.
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const page = readFileSync(
  fileURLToPath(new URL('../app/(app)/pos/page.tsx', import.meta.url)),
  'utf8',
);

/** The className of the element whose opening tag contains `marker`, as tokens. */
function classTokensAfter(marker: string): string[] {
  const at = page.indexOf(marker);
  expect(at, `${marker} is not in the page`).toBeGreaterThan(-1);
  const start = page.lastIndexOf('<', at);
  const tag = page.slice(start, page.indexOf('>', at));
  const className = /className="([^"]*)"/.exec(tag)?.[1] ?? '';
  return className.split(/\s+/).filter(Boolean);
}

describe('the cart card body at 390', () => {
  it('scroll.is-not-a-second-scroller-below-sm: the page is the only one', () => {
    const tokens = classTokensAfter('<CardContent');
    expect(page).not.toContain('max-h-[calc(100dvh-34rem)]');
    expect(tokens.some((token) => token.startsWith('max-h-'))).toBe(false);
    expect(tokens).not.toContain('overflow-auto');
    expect(tokens).toContain('sm:overflow-auto');
  });

  it('scroll.the-column-case-survives: lg still lets the body fill the card', () => {
    const tokens = classTokensAfter('<CardContent');
    expect(tokens).toContain('lg:flex-1');
    expect(tokens).toContain('lg:min-h-0');
  });
});

describe('the stock banner', () => {
  it('banner.is-gone: the shortage is stated on the row and decided in the confirmation', () => {
    // THE BANNER WAS REPLACED, NOT HIDDEN. It existed to say "this line cannot be sold" and to
    // block pay for it. The audited-variance work changed the product's answer: pay is no longer
    // blocked on stock, the short line carries its own statement in the row, and the cashier's
    // decision - cancel, look for an alternative, or record the difference - happens in the
    // confirmation. A banner restating that would be the fourth announcement of one shortage.
    //
    // So this asserts the replacement rather than the removal: no banner element, and the two
    // surfaces that now carry the fact are present in the page.
    expect(page).not.toContain('data-pos-stock-banner');
    expect(page).not.toContain('bannerWidth');
    expect(page).toContain('data-pos-consequence');
    expect(page).toContain('data-pos-oversell-confirm');
  });

  it('banner.the-scan-height-machinery-is-gone: no measurement nothing reads', () => {
    // 0009 published the pinned scan row's height so the banner could stick below
    // it. The banner is not rendered where that offset applied, so the offset,
    // the property, the ref callback and the second observer all go together.
    expect(page).not.toContain('--pos-scan-h');
    expect(page).not.toContain('setScanRowNode');
    expect(page).not.toContain('scanObserver');
    expect(page).not.toContain('scanHeight');
    expect(page.match(/new ResizeObserver/g) ?? []).toHaveLength(1);
  });
});

describe('the pay bar carries the state at every scroll position', () => {
  it('bar.names-why-pay-is-blocked: one line, in the bar, not in the card', () => {
    expect(page).toContain('data-pos-pay-reason=""');
    expect(page).toContain('role="status"');
  });

  it('bar.the-stock-shortage-is-not-a-blocker: it is a decision the cashier makes', () => {
    // payBlocker is the single place that decides the bar's sentence, in the order a cashier has
    // to fix the problems - and stock is deliberately NOT one of them any more. Blocking pay on
    // stock stranded a cashier whose shelf was wrong but whose customer was waiting; the
    // confirmation records the difference against the cashier's name instead. What must stay true
    // is that the other three reasons still name themselves, and that stock is not among them.
    const at = page.indexOf('const payBlocker');
    expect(at).toBeGreaterThan(-1);
    const block = page.slice(at, at + 420);
    expect(block).toContain('pos.pay_blocked_drawer');
    expect(block).toContain('pos.pay_blocked_rx');
    expect(block).toContain('pos.pay_blocked_qty');
    expect(block).not.toContain('pos.pay_blocked_stock');
    // AND THE OBLIGATION THAT REPLACED THE BLOCKER. Removing stock from the bar means nothing in
    // the bar tells the cashier the sale is about to change shape - so the row must still carry the
    // shortage, and the confirmation must still be the thing that decides it. If a future change
    // deletes the row's sentence, this goes red, which is the job the removed assertion used to do.
    expect(page).toContain("t('pos.insufficient_stock_line'");
    expect(page).toContain('data-pos-consequence');
    expect(page).toContain('data-pos-oversell-confirm');
    // And the line is rendered whenever there is a blocker, with no width guard:
    // it is the only always-visible statement of the state.
    const rendered = page.slice(
      page.indexOf('{payBlocker && ('),
      page.indexOf('{payBlocker && (') + 220,
    );
    expect(rendered).toContain('data-pos-pay-reason');
  });
});

describe('the reserve, left alone', () => {
  it('reserve.is-still-the-measured-bar: no patch in this series touched it', () => {
    expect(page).toContain('pb-[var(--pos-bar-reserve)]');
    expect(page).toMatch(/barHeight > 0 \? barHeight : \d+/);
  });
});
