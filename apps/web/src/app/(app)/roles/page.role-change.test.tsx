// @vitest-environment jsdom
/**
 * Changing the role redraws the person's permissions, without a reload.
 *
 * The role select sits on part 2 because a role change's consequence IS the effective permissions,
 * and part 2 is the only place in the product where that consequence is visible. A select whose
 * effect arrives only after a reload has moved the control and not the consequence: the manager
 * changes the role, reads the old list, and concludes the change failed.
 *
 * Hand-rolled `act` on a jsdom root, rather than adding @testing-library/react: the app does not
 * have it, and one test is not a reason to add a dependency. The docblock above the imports is what
 * selects jsdom for this file; everything else in the web suite runs in node.
 *
 * So this test drives the real control, confirms the dialog, and then reads the rows. It fails if
 * anyone removes the refetch - the rows would still carry the old sources - and it covers the
 * collision rule across a role change rather than within one read: a code that was «إضافية»
 * because only a grant covered it must flip to «من الدور» once the new role covers it, while its
 * reason stays legible, because the grant still exists.
 */

import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale, t } from '@/lib/i18n';

import type { ManagedUser, UserEffectivePermissions } from '@/lib/api';

const mocks = vi.hoisted(() => ({
  canManage: true,
  role: 'cashier' as 'cashier' | 'branch_manager',
}));

vi.mock('@/lib/api', () => ({
  listUsers: vi.fn(async () => [
    {
      id: 'u1',
      username: 'sara',
      full_name: 'سارة محمد',
      role: mocks.role,
      phone: null,
      is_active: true,
      created_at: '2026-12-01T00:00:00Z',
      permissions: detailFor(mocks.role).permissions,
    },
  ]),
  listPermissions: vi.fn(async () =>
    ['inventory.add', 'sales.create', 'sales.discount', 'settings.users'].map((code) => ({ code })),
  ),
  listRoles: vi.fn(async () => [
    {
      id: 'r1',
      code: 'cashier',
      name_ar: 'كاشير',
      is_system: true,
      permissions: ['sales.create'],
      user_count: 1,
      holders: ['سارة'],
    },
    {
      id: 'r2',
      code: 'branch_manager',
      name_ar: 'مدير الفرع',
      is_system: true,
      permissions: ['sales.create', 'sales.discount', 'inventory.add'],
      user_count: 0,
      holders: [],
    },
  ]),
  getUserPermissions: vi.fn(async () => detailFor(mocks.role)),
  changeUserRole: vi.fn(async (_id: string, code: 'cashier' | 'branch_manager') => {
    mocks.role = code;
    return { ok: true };
  }),
  grantUserPermission: vi.fn(async () => {
    throw new Error('not used');
  }),
  revokeUserPermission: vi.fn(async () => {
    throw new Error('not used');
  }),
}));

vi.mock('@/lib/auth-store', () => ({
  useAuth: (selector: (state: { hasPermission: (p: string) => boolean }) => unknown) =>
    selector({
      hasPermission: (permission: string) => mocks.canManage && permission === 'settings.users',
    }),
}));

vi.mock('@/lib/toast-store', () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

// One grant on `sales.discount`, which the cashier role does NOT cover - so it reads «إضافية» -
// and which the branch_manager role DOES cover, so after the change the same grant is redundant.
const EXTRAS = [
  {
    code: 'sales.discount',
    reason: 'خصم للعروض الموسمية',
    expires_at: null,
    granted_at: '2026-12-11T00:00:00Z',
    granted_by: null,
  },
];

function detailFor(role: 'cashier' | 'branch_manager'): UserEffectivePermissions {
  const permissions =
    role === 'cashier'
      ? [
          { code: 'sales.create', source: 'role' as const },
          { code: 'sales.discount', source: 'grant' as const },
        ]
      : [
          { code: 'sales.create', source: 'role' as const },
          { code: 'sales.discount', source: 'role' as const },
          { code: 'inventory.add', source: 'role' as const },
        ];
  return { user_id: 'u1', permissions, extras: EXTRAS };
}

const RolesPage = (await import('@/app/(app)/roles/page')).default;
const api = await import('@/lib/api');

let root: Root | null = null;
let container: HTMLDivElement | null = null;

async function flush(): Promise<void> {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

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

function rowFor(host: HTMLElement, code: string): HTMLElement | null {
  return host.querySelector(`[data-permission="${code}"]`);
}

afterEach(async () => {
  await act(async () => {
    root?.unmount();
  });
  container?.remove();
  root = null;
  container = null;
});

beforeEach(() => {
  setI18nLocale('ar');
  mocks.canManage = true;
  mocks.role = 'cashier';
  // React 19 reads this to decide whether act() is in force.
  (globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
});

describe('changing the role on the person', () => {
  it('redraws the permission list, and a covered grant flips from extra to role', async () => {
    const host = await mount();

    // BEFORE: the grant is the only thing covering sales.discount, so it reads as an extra.
    expect(rowFor(host, 'sales.discount')?.getAttribute('data-source')).toBe('grant');
    expect(rowFor(host, 'sales.discount')?.textContent).toContain(t('roles.sourceGrant'));
    expect(rowFor(host, 'inventory.add')).toBeNull();
    expect(host.textContent).toContain('خصم للعروض الموسمية');

    const select = host.querySelector<HTMLSelectElement>('#person-role');
    expect(select).not.toBeNull();
    await act(async () => {
      const setValue = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')?.set;
      setValue?.call(select, 'branch_manager');
      select!.dispatchEvent(new Event('change', { bubbles: true }));
    });
    await flush();

    // The dialog stands between the choice and the write.
    const dialog = document.querySelector('[role="dialog"]');
    expect(dialog).not.toBeNull();
    const confirm = Array.from(dialog!.querySelectorAll('button')).find(
      (button) => (button.textContent ?? '').trim() === t('common.save'),
    );
    expect(confirm).toBeTruthy();
    await act(async () => {
      confirm!.click();
    });
    await flush();
    await flush();

    expect(vi.mocked(api.changeUserRole)).toHaveBeenCalledWith('u1', 'branch_manager');

    // AFTER: the same code is now covered by the role, and the screen says so rather than calling it
    // an extra - because removing the grant would leave it in place.
    const discount = rowFor(host, 'sales.discount');
    expect(discount?.getAttribute('data-source')).toBe('role');
    expect(discount?.textContent).toContain(t('roles.redundantExtra'));
    expect(discount?.textContent).not.toContain(t('roles.sourceGrant'));
    // The reason is still on it: the grant still exists and it is the record of why it was asked for.
    expect(discount?.textContent).toContain('خصم للعروض الموسمية');
    // And a permission the new role grants is on the screen, which is the proof the set was re-read
    // rather than re-derived from the previous answer.
    expect(rowFor(host, 'inventory.add')?.getAttribute('data-source')).toBe('role');
  });
});
