/**
 * Wiring: the space reserved for the pay bar is the bar's measured height.
 *
 * The bar is not a constant. It carries the reason sentence in every blocked
 * state and measures 209px there against about 110px in a plain sale, so a page
 * that reserves a fixed 11rem lets its last 33px - and anything pinned to the
 * bottom of the card - sit under the bar. This holds the two places that reserve
 * space to the one measurement, and fails if either goes back to a constant.
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const page = readFileSync(
  fileURLToPath(new URL('../app/(app)/pos/page.tsx', import.meta.url)),
  'utf8',
);

describe('pay bar reserve', () => {
  it('reserve.is-the-measured-bar: not a constant sized for the sale state', () => {
    expect(page).toContain("'--pos-bar-reserve'");
    expect(page).toContain('pb-[var(--pos-bar-reserve)]');
    expect(page).not.toContain('gap-4 pb-44');
    expect(page).toMatch(/barHeight > 0 \? barHeight : \d+/);
  });

  it('reserve.fails-safe-before-measurement: zero never means unconstrained', () => {
    const at = page.indexOf("'--pos-bar-reserve'");
    const style = page.slice(at, at + 200);
    const fallback = Number(/(?::|>)\s*(\d{3})/.exec(style)?.[1] ?? 0);
    expect(fallback).toBeGreaterThanOrEqual(209);
  });

  it('sheet.uses-the-same-measurement: one bar, one number', () => {
    expect(page).toContain('bottom: (barHeight > 0 ? barHeight : ');
  });
});
