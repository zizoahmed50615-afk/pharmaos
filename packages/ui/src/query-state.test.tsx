import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { QueryState } from './query-state';

describe('QueryState', () => {
  it('renders the spinner while loading', () => {
    const { container } = render(
      <QueryState
        isLoading
        isError={false}
        onRetry={vi.fn()}
        isEmpty={false}
        emptyText="empty"
        errorText="err"
        retryLabel="Retry"
      >
        <p>data</p>
      </QueryState>,
    );
    expect(container.querySelector('.animate-spin, [role="status"], svg')).toBeTruthy();
    expect(screen.queryByText('data')).toBeNull();
  });

  it('renders the error text + retry button on failure — never the empty copy', () => {
    const onRetry = vi.fn();
    const { container } = render(
      <QueryState
        isLoading={false}
        isError
        onRetry={onRetry}
        isEmpty
        emptyText="empty"
        errorText="فشل الاتصال"
        retryLabel="Retry"
      >
        <p>data</p>
      </QueryState>,
    );
    expect(screen.getByText('فشل الاتصال')).toBeInTheDocument();
    expect(screen.queryByText('empty')).toBeNull();
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
    // THE FAILURE IS ANNOUNCED, NOT ONLY PAINTED. role="alert" sits on the sentence rather than on the
    // panel, so the announcement is the message and not the retry control's label.
    expect(screen.getByRole('alert').textContent).toBe('فشل الاتصال');
    // AND NOTHING ELSE IS PAINTED. Four `//` lines in this branch's children position were read by JSX as
    // literal text and rendered as body copy above the retry button on every failed list in the product.
    expect(container.textContent).not.toMatch(/THE FLOOR FOLLOWS|max-sm:h-11|C2-2|C2-4/);
  });

  it('renders the empty message when loaded empty', () => {
    render(
      <QueryState
        isLoading={false}
        isError={false}
        onRetry={vi.fn()}
        isEmpty
        emptyText="لا بيانات"
        errorText="err"
        retryLabel="Retry"
      >
        <p>data</p>
      </QueryState>,
    );
    // Stricter than the text assertion it replaces: the empty branch must be the EmptyState
    // primitive, carrying its data-empty-state contract. A bare <p> passed the old assertion and
    // left eight screens with one grey line and no next step.
    expect(screen.getByText('لا بيانات')).toBeInTheDocument();
    expect(document.querySelector('[data-empty-state]')).toBeTruthy();
    expect(document.querySelector('[data-empty-title]')?.textContent).toBe('لا بيانات');
    expect(screen.queryByText('data')).toBeNull();
  });

  it('renders children when loaded and non-empty', () => {
    render(
      <QueryState
        isLoading={false}
        isError={false}
        onRetry={vi.fn()}
        isEmpty={false}
        emptyText="empty"
        errorText="err"
        retryLabel="Retry"
      >
        <p>data</p>
      </QueryState>,
    );
    expect(screen.getByText('data')).toBeInTheDocument();
  });
});
