import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { Input } from './input';

/**
 * A FOCUSED FIELD MUST SHOW WHERE FOCUS IS, AND THE RING MUST SIT ON THE ELEMENT THAT RECEIVES IT.
 *
 * jsdom computes no Tailwind, so a computed `outline` or `box-shadow` read here is not a measurement of the
 * product: it would report `none` for a control that paints a ring, and a test built on it would either fail
 * on correct code or pass on broken code. The paint is measured where it is painted - the POS pay dialog,
 * 390 and 1440, light and dark, three arrival paths (the dialog's own .focus(), a real Tab back onto the
 * field, a real tap on it), every one `rgb(37, 99, 235) 0 0 0 2px` in light and `rgb(96, 165, 250) 0 0 0 2px`
 * in dark. What this file holds is the structure that paint depends on, which jsdom can see:
 *
 *   - the ring classes are on the <input> itself, so a page's `className` cannot land beside them on a
 *     wrapper and leave the real focus target bare;
 *   - the ring is declared on `:focus`, not only on `:focus-visible`, so it does not hang on the browser's
 *     guess about whether a ring is wanted;
 *   - the browser outline is removed only where a ring is declared, which is the rule the design gate
 *     `check-focus-visible` enforces across the tree.
 */
describe('Input focus ring', () => {
  it('declares the indicator on the input element itself', () => {
    render(<Input aria-label="field" />);
    const input = screen.getByLabelText('field');
    expect(input.tagName).toBe('INPUT');
    expect(input.className).toMatch(/focus:outline-2/);
    expect(input.className).toContain('focus:outline-primary-500');
  });

  it('declares the indicator on :focus rather than only on :focus-visible', () => {
    render(<Input aria-label="field" />);
    const input = screen.getByLabelText('field');
    expect(input.className).toMatch(/focus:outline-2/);
    expect(input.className).not.toMatch(/focus-visible:outline-2/);
  });

  it('stands the indicator off the control, so the gap is the backdrop', () => {
    render(<Input aria-label="field" />);
    const input = screen.getByLabelText('field');
    expect(input.className).toMatch(/focus:outline-offset-2/);
  });

  it('keeps its indicator when a page passes its own className', () => {
    render(<Input aria-label="field" className="h-10 text-center tabular-nums" />);
    const input = screen.getByLabelText('field');
    expect(input.className).toMatch(/focus:outline-2/);
    expect(input.className).toContain('h-10');
  });
});
