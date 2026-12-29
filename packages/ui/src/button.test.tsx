import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { Button } from './button';

/**
 * A disabled primary button must not keep its primary fill.
 *
 * Measured on a real disabled button before this test existed: the element
 * carried both `bg-primary-600` and `disabled:bg-surface`, the plain utility won,
 * and the label faded to 1.41:1 against the fill it kept. The button looked
 * enabled and read badly - the worst combination for the product's most
 * important control.
 */
describe('Button, disabled', () => {
  it('button.a-disabled-primary-button-does-not-keep-the-primary-fill', () => {
    const { container } = render(<Button disabled>دفع</Button>);
    // Token by token: `disabled:bg-surface` is part of the variant string and a
    // substring check would call the enabled button disabled.
    const tokens = (container.querySelector('button')?.className ?? '').split(/\s+/);
    expect(tokens).toContain('bg-surface');
    expect(tokens).not.toContain('bg-primary-600');
    expect(tokens).toContain('text-ink-faint');
  });

  it('button.an-enabled-button-keeps-its-primary-fill', () => {
    const { container } = render(<Button>دفع</Button>);
    const tokens = (container.querySelector('button')?.className ?? '').split(/\s+/);
    expect(tokens).toContain('bg-primary-600');
    expect(tokens).not.toContain('bg-surface');
  });

  it('button.a-disabled-outline-button-does-not-keep-a-panel-fill', () => {
    const { container } = render(
      <Button variant="outline" disabled>
        إلغاء
      </Button>,
    );
    const tokens = (container.querySelector('button')?.className ?? '').split(/\s+/);
    expect(tokens).toContain('bg-surface');
    expect(tokens).not.toContain('bg-panel');
  });
});

/**
 * A FOCUSED FILLED BUTTON HAS TO READ AS FOCUSED, WHICH MEANS THE RING STANDS OFF THE FILL.
 *
 * Measured on the pay dialog's «إتمام البيع» before the offset: the ring was 2px of rgb(37, 99, 235) against a
 * rgb(29, 78, 216) fill with no gap between them, so the indicator was a slightly lighter edge of the button.
 * With the offset the same row reads ring, gap, fill - rgb(37, 99, 235) at x37-38, the panel's own colour at
 * x39-40, the fill at x41 onwards, identical in dark with rgb(96, 165, 250) and rgb(17, 24, 39).
 *
 * jsdom computes no Tailwind, so this holds the structure the paint depends on: an offset width, and an offset
 * colour that is a token rather than a literal - the gap is the surface the control sits on, and in dark a
 * white gap would be a hole in the dialog.
 */
describe('Button, focus ring', () => {
  it('stands the indicator off the fill, as an outline', () => {
    const { container } = render(<Button>إتمام البيع</Button>);
    const tokens = (container.querySelector('button')?.className ?? '').split(/\s+/);
    expect(tokens).toContain('focus-visible:outline-2');
    expect(tokens).toContain('focus-visible:outline-offset-2');
    expect(tokens).toContain('focus-visible:outline-primary-500');
    // the outline is the indicator now, so nothing may remove it and nothing may reintroduce a hugging ring
    expect(tokens).not.toContain('focus-visible:outline-none');
    expect(tokens.some((t) => /focus-visible:ring-\d/.test(t))).toBe(false);
  });
});
