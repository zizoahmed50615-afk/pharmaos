import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { EmptyState } from './empty-state';

describe('EmptyState', () => {
  it('says what is missing and carries the contract the harness measures', () => {
    const { container } = render(<EmptyState title="لا توجد مرتجعات" />);
    expect(screen.getByText('لا توجد مرتجعات')).toBeTruthy();
    const root = container.querySelector('[data-empty-state]');
    expect(root).toBeTruthy();
    expect(container.querySelector('[data-empty-title]')).toBeTruthy();
  });

  it('renders the description and the action only when they are given', () => {
    const { container, rerender } = render(<EmptyState title="فارغ" />);
    expect(container.querySelector('[data-empty-description]')).toBeNull();
    expect(container.querySelector('[data-empty-action]')).toBeNull();

    rerender(
      <EmptyState
        title="فارغ"
        description="امسح أول صنف لتظهر السلة"
        action={<button type="button">طلب جديد</button>}
      />,
    );
    expect(container.querySelector('[data-empty-description]')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'طلب جديد' })).toBeTruthy();
  });

  it('draws every colour and radius from a token, never a raw value', () => {
    const { container } = render(<EmptyState icon="search" title="فارغ" compact />);
    const root = container.querySelector('[data-empty-state]') as HTMLElement;
    // A raw hex or a raw px radius here would be a value no theme can move.
    expect(root.className).not.toMatch(/#[0-9a-f]{3,6}\b/i);
    expect(root.className).toContain('var(--radius-md)');
    expect(root.getAttribute('data-empty-compact')).toBe('true');
    expect(container.querySelector('[data-empty-icon]')).toBeTruthy();
  });
});
