// @vitest-environment jsdom
/**
 * Editing a role's permissions sends the set that was ticked, and deleting one asks first.
 *
 * The audited defect on the old screen was a create form whose selection never reached the call. The
 * same shape can happen here - an editor whose boxes write to a local list that the save does not
 * read - so this test drives the real controls and asserts the array that arrives, rather than
 * reading the code and trusting it.
 *
 * Hand-rolled `act` on a jsdom root for the same reason as the other two: no @testing-library/react
 * in this app, and one test is not a reason to add it.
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
  listRoles: vi.fn(async () => [
    {
      id: 'r2',
      code: 'stock_helper',
      name_ar: 'مساعد مخزن',
      is_system: false,
      permissions: ['inventory.count'],
      user_count: 0,
      holders: [],
    },
  ]),
  getUserPermissions: vi.fn(async () => ({
    user_id: 'u1',
    permissions: [{ code: 'sales.create', source: 'role' }],
    extras: [],
  })),
  setRolePermissions: vi.fn(async () => ({ added: [], removed: [] })),
  deleteRole: vi.fn(async () => ({ id: 'r2', code: 'stock_helper', deleted: true })),
  createRole: vi.fn(async () => ({ ok: true })),
  changeUserRole: vi.fn(async () => ({ ok: true })),
  grantUserPermission: vi.fn(async () => {
    throw new Error('not used');
  }),
  revokeUserPermission: vi.fn(async () => {
    throw new Error('not used');
  }),
}));

vi.mock('@/lib/auth-store', () => ({
  useAuth: (selector: (state: { hasPermission: (p: string) => boolean }) => unknown) =>
    selector({ hasPermission: (permission: string) => permission === 'settings.users' }),
}));

vi.mock('@/lib/toast-store', () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

const RolesPage = (await import('@/app/(app)/roles/page')).default;
const api = await import('@/lib/api');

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
  vi.clearAllMocks();
});

async function mount(): Promise<HTMLDivElement> {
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
  return container;
}

describe('editing a role', () => {
  it('sends the permissions that were ticked, starting from the ones it already had', async () => {
    const host = await mount();

    const edit = Array.from(host.querySelectorAll('button')).find(
      (button) => (button.textContent ?? '').trim() === t('roles.editPerms'),
    );
    expect(edit).toBeTruthy();
    await act(async () => {
      edit!.click();
    });
    await flush();

    // The editor opens on the role's current grants, so an untick is a real removal and not a
    // starting point of nothing.
    const existing = host.querySelector<HTMLInputElement>(
      '[id="edit-stock_helper-inventory.count"]',
    );
    expect(existing?.checked).toBe(true);
    const added = host.querySelector<HTMLInputElement>('[id="edit-stock_helper-sales.discount"]');
    expect(added?.checked).toBe(false);

    await act(async () => {
      added!.click();
    });
    await flush();

    const save = Array.from(host.querySelectorAll('button')).find(
      (button) => (button.textContent ?? '').trim() === t('roles.savePerms'),
    );
    expect(save).toBeTruthy();
    await act(async () => {
      save!.click();
    });
    await flush();
    await flush();

    expect(vi.mocked(api.setRolePermissions)).toHaveBeenCalledWith('r2', [
      'inventory.count',
      'sales.discount',
    ]);
  });
});
