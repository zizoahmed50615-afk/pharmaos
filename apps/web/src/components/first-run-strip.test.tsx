// @vitest-environment jsdom
/**
 * The strip on the home screen that makes the first run a path.
 *
 * Three states, and the third is the one that matters as much as the others: a
 * finished setup with an open shift must show NOTHING. A banner that stays up
 * after the work is done teaches the reader to ignore banners, which is how the
 * one that matters gets ignored too.
 */

import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PERMISSIONS, setEffectivePermissions, systemRoleHasPermission } from '@pharmaos/shared';

import { setI18nLocale, t } from '@/lib/i18n';
import { useAuth } from '@/lib/auth-store';
import { FirstRunStrip } from './first-run-strip';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const plan = vi.hoisted(() => ({
  nextAction: 'create_branch' as string | null,
  shiftOpen: false,
}));

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }),
}));

vi.mock('@/lib/api', () => ({
  getSetupReadiness: async () => ({
    overall: plan.nextAction ? 'not_ready' : 'ready',
    ready: !plan.nextAction,
    setup_complete: !plan.nextAction,
    schema_version: '1',
    checks: [],
    open_blocking: [],
    warnings: [],
    next_action: plan.nextAction,
  }),
  getCurrentCashSession: async () => ({
    session: plan.shiftOpen ? { id: 's1' } : null,
    summary: null,
  }),
}));

let container: HTMLDivElement;
let root: Root;
let client: QueryClient;

const grant = (role: 'super_admin' | 'cashier') => {
  const codes = Object.keys(PERMISSIONS).filter((code) => systemRoleHasPermission(role, code));
  setEffectivePermissions(codes);
  act(() =>
    useAuth
      .getState()
      .setUser({ id: 'u', username: role, role, full_name: role, permissions: codes } as never),
  );
};

const settle = async () => {
  for (let turn = 0; turn < 30; turn += 1) {
    await act(async () => new Promise((resolve) => setTimeout(resolve, 5)));
  }
};

beforeEach(() => {
  setI18nLocale('ar');
  plan.nextAction = 'create_branch';
  plan.shiftOpen = false;
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

describe('FirstRunStrip', () => {
  it('names the one next action and sends the reader to the wizard', async () => {
    grant('super_admin');
    await act(async () =>
      root.render(
        <QueryClientProvider client={client}>
          <FirstRunStrip branchId="" />
        </QueryClientProvider>,
      ),
    );
    await settle();

    const strip = container.querySelector('[data-first-run-strip="setup"]');
    expect(strip).not.toBeNull();
    expect(strip?.textContent).toContain(t('first_run.title'));
    // The action is named in the reader's words, not as a server code.
    expect(strip?.textContent).toContain(t('setup.action.create_branch'));
    expect(strip?.querySelector('[data-first-run-action]')).not.toBeNull();
  });

  it('says the drawer is closed once setup is done and no shift is open', async () => {
    grant('super_admin');
    plan.nextAction = null;
    await act(async () =>
      root.render(
        <QueryClientProvider client={client}>
          <FirstRunStrip branchId="b1" />
        </QueryClientProvider>,
      ),
    );
    await settle();

    const strip = container.querySelector('[data-first-run-strip="shift"]');
    expect(strip).not.toBeNull();
    expect(strip?.textContent).toContain(t('first_run.shift_title'));
  });

  it('says nothing at all when setup is done and a shift is open', async () => {
    grant('super_admin');
    plan.nextAction = null;
    plan.shiftOpen = true;
    await act(async () =>
      root.render(
        <QueryClientProvider client={client}>
          <FirstRunStrip branchId="b1" />
        </QueryClientProvider>,
      ),
    );
    await settle();
    expect(container.querySelector('[data-first-run-strip]')).toBeNull();
  });

  it('is not shown to a reader who cannot run the wizard', async () => {
    grant('cashier');
    await act(async () =>
      root.render(
        <QueryClientProvider client={client}>
          <FirstRunStrip branchId="" />
        </QueryClientProvider>,
      ),
    );
    await settle();
    expect(container.querySelector('[data-first-run-strip="setup"]')).toBeNull();
  });
});
