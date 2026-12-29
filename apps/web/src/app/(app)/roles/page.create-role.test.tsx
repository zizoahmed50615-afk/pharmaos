// @vitest-environment jsdom
/**
 * The permissions a manager ticks in the create form are the permissions the role is created with.
 *
 * This is the audited defect, closed and proved: the role-centric screen sent `permissions: []` from a
 * map nothing ever wrote to, so every role it created could do nothing while the form looked complete.
 * A test that the array arrives is the only thing that would have caught it, so it is the acceptance
 * criterion here.
 *
 * Hand-rolled `act` on a jsdom root for the same reason as the role-change test: the app does not have
 * @testing-library/react, and one test is not a reason to add a dependency.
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
    ['inventory.add', 'inventory.count', 'sales.create', 'sales.discount'].map((code) => ({
      code,
    })),
  ),
  listRoles: vi.fn(async () => []),
  getUserPermissions: vi.fn(async () => ({
    user_id: 'u1',
    permissions: [{ code: 'sales.create', source: 'role' }],
    extras: [],
  })),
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

function type(host: HTMLElement, selector: string, value: string): void {
  const field = host.querySelector<HTMLInputElement>(selector);
  if (!field) throw new Error(`no field ${selector}`);
  const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
  setValue?.call(field, value);
  field.dispatchEvent(new Event('input', { bubbles: true }));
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

describe('creating a role', () => {
  it('creates it with the permissions that were ticked, and warns before it grants nothing', async () => {
    const host = await mount();

    // BEFORE ANY TICK: the warning is on the screen and the button is not disabled by it.
    expect(host.querySelector('[data-empty-role-warning]')?.textContent).toContain(
      t('roles.noPermsWarning'),
    );

    await act(async () => {
      type(host, '#new-role-name', 'مساعد مخزن');
      type(host, '#new-role-code', 'stock_helper');
    });
    await flush();

    // Tick two permissions through their labels, the way a person ticks them.
    for (const code of ['inventory.count', 'sales.discount']) {
      // An attribute selector, not `#id`: a permission code contains a dot, which in a CSS id
      // selector is a class boundary - `#new-role-inventory.count` looks for id `new-role-inventory`
      // with class `count`, and finds nothing.
      const box = host.querySelector<HTMLInputElement>(`[id="new-role-${code}"]`);
      expect(box).not.toBeNull();
      await act(async () => {
        box!.click();
      });
      await flush();
    }
    // The warning is gone once something is ticked.
    expect(host.querySelector('[data-empty-role-warning]')).toBeNull();

    const create = Array.from(host.querySelectorAll('button')).find(
      (button) => (button.textContent ?? '').trim() === t('roles.createRole'),
    );
    expect(create).toBeTruthy();
    await act(async () => {
      create!.click();
    });
    await flush();
    await flush();

    expect(vi.mocked(api.createRole)).toHaveBeenCalledTimes(1);
    expect(vi.mocked(api.createRole)).toHaveBeenCalledWith({
      code: 'stock_helper',
      name_ar: 'مساعد مخزن',
      permissions: ['inventory.count', 'sales.discount'],
    });
  });
});
