/**
 * The draft banner says whose cart it is, and whether it is this shift's.
 *
 * A counter is shared. The ordinary morning is a cart the night cashier left, and the
 * ordinary evening is a cart the day cashier left - both real, both on this till, and
 * neither built by the person reading the screen. The banner may not present one as the
 * cart the cashier just built, so the earlier-shift line is asserted to be there when the
 * API says so and absent when it does not: a label that is always on is not a label.
 */
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

import { PosDraftBanner, type DraftBannerState } from './pos-draft-banner';

function offer(fromEarlierShift: boolean): DraftBannerState {
  return {
    kind: 'offer',
    cashierName: 'منى',
    when: '21:40',
    lineCount: 3,
    fromEarlierShift,
    onRestore: vi.fn(),
    onDiscard: vi.fn(),
  };
}

describe('the draft banner', () => {
  it('marks a cart from an earlier shift with the Arabic label', () => {
    const markup = renderToStaticMarkup(
      <PosDraftBanner state={offer(true)} currency="EGP" onDiscard={vi.fn()} />,
    );
    expect(markup).toContain('data-pos-draft="earlier-shift"');
    expect(markup).toContain('مسودة من وردية سابقة');
    // The offer itself is still there: the label adds a fact, it does not replace the
    // sentence that names the owner, the time and the line count.
    expect(markup).toContain('data-pos-draft-banner="offer"');
    expect(markup).toContain('منى');
  });

  it('says nothing about a shift when the cashier built the cart', () => {
    const markup = renderToStaticMarkup(
      <PosDraftBanner state={offer(false)} currency="EGP" onDiscard={vi.fn()} />,
    );
    expect(markup).not.toContain('data-pos-draft="earlier-shift"');
    expect(markup).not.toContain('مسودة من وردية سابقة');
    expect(markup).toContain('data-pos-draft-banner="offer"');
  });

  it('an expired draft is not offered, so it carries no shift label', () => {
    const markup = renderToStaticMarkup(
      <PosDraftBanner
        state={{ kind: 'expired', when: '00:05' }}
        currency="EGP"
        onDiscard={vi.fn()}
      />,
    );
    expect(markup).toContain('data-pos-draft-banner="expired"');
    expect(markup).not.toContain('مسودة من وردية سابقة');
  });
});
