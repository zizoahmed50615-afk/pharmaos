/**
 * Counter badge (plan item 18): the component that mounts the counter rules on
 * a dashboard button.
 *
 * Rendered headless, so a read is always still in flight at first paint — which
 * is exactly the state that must show a dash and never a zero. The error and
 * untrusted-value paths are covered where they live, in home-counters.test.ts
 * and in the api test that proves a 404 rejects instead of returning 0.
 */

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

import { COUNTERS } from '@/lib/home-counters';

const getCounterCount = vi.fn(async () => 4);
vi.mock('@/lib/api', () => ({ getCounterCount: () => getCounterCount() }));

const { CounterBadge } = await import('@/components/counter-badge');

const render = (element: React.ReactElement) => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return renderToStaticMarkup(<QueryClientProvider client={client}>{element}</QueryClientProvider>);
};

describe('counter badge', () => {
  it('home.badge-pending-is-a-neutral-bar: an unanswered read is not a dash and not a zero', () => {
    // THE DASH WAS THE DEFECT (scorer, 19 Dec): an en dash in the counter's severity colour - red
    // for expired, amber for shortages - reads as "none" in the colour that means urgent. The
    // pending state is now a neutral bar the width of the value it will hold, so the row does not
    // jump when the number arrives.
    const markup = render(<CounterBadge counter={COUNTERS[0]!} branchId="b-1" />);
    expect(markup).toContain(`data-counter="${COUNTERS[0]!.key}"`);
    expect(markup).toContain('data-counter-state="pending"');
    expect(markup).not.toContain('–');
    expect(markup).not.toContain('>0<');
  });

  // The FAILED state cannot be seen here: renderToStaticMarkup never settles a query, so a
  // rejection is invisible and a test written against it would assert the loading state and pass
  // for the wrong reason. It is covered in app/(app)/home-failure-states.test.tsx, where the
  // rejected query actually settles in a DOM.

  it('home.badge-hidden-when-switched-off: the hide switch removes the badge entirely', () => {
    expect(render(<CounterBadge counter={COUNTERS[0]!} branchId="b-1" enabled={false} />)).toBe('');
  });

  it('home.badge-waits-for-a-branch: no branch means no request and no badge', () => {
    // Empty until the branch list resolves. Asking without one would be a
    // request the API refuses, and a dash that never fills.
    expect(render(<CounterBadge counter={COUNTERS[0]!} branchId="" />)).toBe('');
  });

  it('home.badge-unserved-counter-is-silent: no route means no request, not a 404 per load', () => {
    const outForDelivery = COUNTERS.find((counter) => !counter.served)!;
    expect(render(<CounterBadge counter={outForDelivery} branchId="b-1" />)).toBe('');
  });
});
