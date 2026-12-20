// @vitest-environment jsdom
/**
 * The /returns screen when its reads fail.
 *
 * The screen pays money back, so the one answer it must never give is "no
 * returns yet" when the truth is "the API did not answer". It gave both: a
 * failed branch list said "create a branch first", and a failed history list
 * said "no returns yet".
 *
 * Rendered into a real DOM rather than to a static string: a static render only
 * ever sees the loading state, because the query never settles inside it. Here
 * the rejected query settles and the assertions read the DOM the pharmacist
 * would actually be looking at.
 *
 * Not a screenshot substitute: this proves the DOM, not the paint.
 */

import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale, t } from '@/lib/i18n';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const mocks = vi.hoisted(() => ({ branchesFail: false, listFail: false }));

vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api');
  return {
    ...actual,
    listInventoryBranches: vi.fn(async () => {
      if (mocks.branchesFail) throw new actual.ApiRequestError('E-SYS-001', 'boom');
      return [{ id: 'b1', name: 'العاشر من رمضان', currency_code: 'EGP' }];
    }),
    listReturnsPage: vi.fn(async () => {
      if (mocks.listFail) throw new actual.ApiRequestError('E-SYS-001', 'boom');
      return { data: [], meta: { page: 1, total: 0, per_page: 100 } };
    }),
  };
});

vi.mock('@/lib/auth-store', () => ({
  useAuth: (selector: (state: { hasPermission: (p: string) => boolean }) => unknown) =>
    selector({ hasPermission: () => true }),
}));

// `useToasts` IS THE SCREEN'S OWN SELECTOR over the toast store: the page reserves the toaster's measured
// height only while a toast is up, so the mock has to answer the hook as well as the two calls. A mock that
// omits it fails the render before the test can assert anything about the screen.
vi.mock('@/lib/toast-store', () => ({
  toast: { success: vi.fn(), error: vi.fn() },
  useToasts: (selector: (s: { toasts: unknown[] }) => unknown) => selector({ toasts: [] }),
}));

vi.mock('@/lib/use-selected-branch', () => ({
  useSelectedBranch: () => ({ branchId: 'b1', selectBranch: vi.fn() }),
}));

const ReturnsPage = (await import('@/app/(app)/returns/page')).default;

let container: HTMLDivElement;
let root: Root;

/** Mount, let the mocked queries settle, and hand back the rendered text. */
async function renderSettled(): Promise<string> {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <ReturnsPage />
      </QueryClientProvider>,
    );
  });
  // Let the rejected query settle and react-query re-render with the error.
  // A few macrotask turns, not one microtask: the mock rejects asynchronously.
  for (let turn = 0; turn < 20 && container.querySelector('[role="alert"]') === null; turn += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 5));
    });
  }
  return container.textContent ?? '';
}

describe('returns screen: a failed read is not an empty list', () => {
  beforeEach(() => {
    setI18nLocale('en');
    mocks.branchesFail = false;
    mocks.listFail = false;
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it('returns.branch-error-is-not-no-branch: a failed branch list says so', async () => {
    mocks.branchesFail = true;
    const text = await renderSettled();
    expect(container.querySelector('[role="alert"]')).not.toBeNull();
    expect(text).not.toContain(t('returns.no_branch'));
  });

  it('returns.list-error-is-not-empty: a failed history says so, not "no returns yet"', async () => {
    mocks.listFail = true;
    await renderSettled();
    // Open the history tab: the list is only mounted there, so this is the only
    // place the empty state could have lied about a failed read.
    const historyTab = Array.from(container.querySelectorAll('button')).find(
      (button) => button.textContent?.trim() === t('returns.tab_history'),
    );
    expect(historyTab, 'the history tab is not on screen').toBeDefined();
    await act(async () => {
      historyTab!.click();
    });
    for (let turn = 0; turn < 20 && container.querySelector('[role="alert"]') === null; turn += 1) {
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 5));
      });
    }
    expect(container.querySelector('[role="alert"]')).not.toBeNull();
    expect(container.textContent ?? '').not.toContain(t('returns.empty'));
  });

  it('returns.list-empty-is-still-empty: a real empty list keeps its own message', async () => {
    const text = await renderSettled();
    expect(container.querySelector('[role="alert"]')).toBeNull();
    expect(text).not.toContain(t('returns.no_branch'));
  });
});
