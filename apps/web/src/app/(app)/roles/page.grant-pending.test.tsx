// @vitest-environment jsdom
/**
 * A grant that is in flight freezes the form it was sent from.
 *
 * A form that can be edited under a running save is two states wearing one label: the manager changes
 * the code or the reason, the request that lands is the one that left, and the screen they are reading
 * is neither. The audit found this on the role-centric screen's bulk save; the person-first screen
 * sends one grant per request, so the window is smaller and the defect is the same.
 */

import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale, t } from '@/lib/i18n';

vi.mock('@/lib/api', () => ({
  listUsers: vi.fn(async () => [
    {
      id: 'u1',
      username: 'sara',
      full_name: 'سارة محمد',
      role: 'cashier',
      phone: null,
      is_active: true,
      created_at: '2026-12-01T00:00:00Z',
      permissions: [{ code: 'sales.create', source: 'role' }],
    },
  ]),
  listPermissions: vi.fn(async () =>
    ['inventory.count', 'sales.create', 'sales.discount'].map((code) => ({ code })),
  ),
  listRoles: vi.fn(async () => []),
  getUserPermissions: vi.fn(async () => ({
    user_id: 'u1',
    permissions: [{ code: 'sales.create', source: 'role' }],
    extras: [],
  })),
  // NEVER SETTLES: the request is in flight for the whole test, which is the state under test.
  grantUserPermission: vi.fn(() => new Promise(() => {})),
  createRole: vi.fn(async () => ({ ok: true })),
  changeUserRole: vi.fn(async () => ({ ok: true })),
  revokeUserPermission: vi.fn(async () => ({ ok: true })),
}));

vi.mock('@/lib/auth-store', () => ({
  useAuth: (selector: (state: { hasPermission: (p: string) => boolean }) => unknown) =>
    selector({ hasPermission: (permission: string) => permission === 'settings.users' }),
}));

vi.mock('@/lib/toast-store', () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

const RolesPage = (await import('@/app/(app)/roles/page')).default;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

async function flush(): Promise<void> {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

beforeEach(() => {
  setI18nLocale('ar');
  (globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
});

afterEach(async () => {
  await act(async () => {
    root?.unmount();
  });
  container?.remove();
  root = null;
  container = null;
});

describe('a grant in flight', () => {
  it('freezes the code, the reason, the expiry and the tick until it answers', async () => {
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    await act(async () => {
      root!.render(
        <QueryClientProvider client={client}>
          <RolesPage />
        </QueryClientProvider>,
      );
    });
    await flush();
    await flush();

    const host = container;
    await act(async () => {
      host.querySelector<HTMLInputElement>('#roles-extras-toggle')!.click();
    });
    await flush();

    const select = host.querySelector<HTMLSelectElement>('#extra-code')!;
    await act(async () => {
      const setValue = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')?.set;
      setValue?.call(select, 'inventory.count');
      select.dispatchEvent(new Event('change', { bubbles: true }));
    });
    const reason = host.querySelector<HTMLInputElement>('#extra-reason')!;
    await act(async () => {
      const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
      setValue?.call(reason, 'تغطية وردية');
      reason.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await flush();

    const grant = Array.from(host.querySelectorAll('button')).find(
      (button) => (button.textContent ?? '').trim() === t('roles.extraGrant'),
    )!;
    expect(grant.disabled).toBe(false);
    await act(async () => {
      grant.click();
    });
    await flush();

    // The request never answers, so this is the in-flight render.
    expect(host.querySelector<HTMLSelectElement>('#extra-code')!.disabled).toBe(true);
    expect(host.querySelector<HTMLInputElement>('#extra-reason')!.disabled).toBe(true);
    expect(host.querySelector<HTMLInputElement>('#extra-expiry')!.disabled).toBe(true);
    expect(host.querySelector<HTMLInputElement>('#roles-extras-toggle')!.disabled).toBe(true);
  });
});
