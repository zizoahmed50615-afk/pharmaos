import { fireEvent, render } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { Checkbox } from './checkbox';

/**
 * THE BOX IS THE PRIMITIVE'S, AND THE ROW IS THE TARGET.
 *
 * The defect this replaces was twelve raw `<input type="checkbox" className="size-4">` in page files: the
 * box was the browser's, the press area was 20px, and no token reached either. These assertions are about
 * the three properties that made it a defect, not about the markup.
 */
describe('Checkbox', () => {
  it('checkbox.the-row-is-the-target-and-it-is-at-least-the-control-height', () => {
    const { container } = render(<Checkbox label="على الحساب" />);
    const label = container.querySelector('label');
    expect(label?.className).toContain('min-h-[var(--control-h-md)]');
    // The box is inside the label, so the press area is the row rather than the square.
    expect(label?.querySelector('input[type="checkbox"]')).not.toBeNull();
  });

  it('checkbox.the-accent-is-a-token-so-a-token-change-reaches-it', () => {
    const { container } = render(<Checkbox label="على الحساب" />);
    const box = container.querySelector('input[type="checkbox"]');
    expect(box?.className).toContain('accent-[var(--primary-600)]');
    expect(box?.className).toContain('focus-visible:outline-2');
  });

  it('checkbox.the-label-is-bound-to-the-box-by-id', () => {
    const { container } = render(<Checkbox label="على الحساب" />);
    const label = container.querySelector('label');
    const box = container.querySelector('input[type="checkbox"]');
    expect(label?.getAttribute('for')).toBeTruthy();
    expect(label?.getAttribute('for')).toBe(box?.id);
  });

  it('checkbox.a-press-reaches-the-caller-once', () => {
    const onChange = vi.fn();
    const { container } = render(<Checkbox label="على الحساب" onChange={onChange} />);
    const box = container.querySelector('input[type="checkbox"]') as HTMLInputElement;
    fireEvent.click(box);
    expect(onChange).toHaveBeenCalledTimes(1);
  });

  it('checkbox.the-callers-data-hooks-survive', () => {
    const { container } = render(<Checkbox label="على الحساب" data-pos-on-account="" />);
    expect(container.querySelector('[data-pos-on-account]')).not.toBeNull();
  });
});
