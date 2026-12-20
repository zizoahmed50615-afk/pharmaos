/**
 * Headless render of /roles with a mocked API (F-13b).
 *
 * Proves the DOM the screen produces: Arabic dictionary active with no raw i18n
 * keys left, Latin role codes isolated inside RTL, built-in roles shown but not
 * editable, custom roles editable, and the create form present only for a person
 * who holds settings.users.
 */

import { writeFileSync } from 'node:fs';

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterAll, beforeEach, describe, expect, it, vi } from 'vitest';

import { ALL_ROLES } from '@pharmaos/shared';

import { setI18nLocale, t } from '@/lib/i18n';

import type { ManagedRole, PermissionCode } from '@/lib/api';

const mocks = vi.hoisted(() => ({
  canManage: true,
}));

vi.mock('@/lib/api', () => ({
  listRoles: vi.fn(async () => []),
  listPermissions: vi.fn(async () => []),
  createRole: vi.fn(async () => {
    throw new Error('not used');
  }),
  setRolePermissions: vi.fn(async () => {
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

const RolesPage = (await import('@/app/(app)/roles/page')).default;

// Enough codes per prefix to exercise the two-column grid: a fixture with one
// code per group renders a single column and proves nothing about layout.
const PERMISSIONS: PermissionCode[] = [
  { code: 'inventory.view' },
  { code: 'inventory.edit' },
  { code: 'inventory.cost_view' },
  { code: 'sales.create' },
  { code: 'sales.void' },
  { code: 'sales.discount' },
  { code: 'settings.users' },
  { code: 'settings.edit' },
];

const ROLES: ManagedRole[] = [
  {
    id: 'r1',
    code: 'cashier',
    name_ar: 'كاشير',
    is_system: true,
    permissions: ['sales.create'],
    user_count: 3,
    holders: ['أحمد', 'سارة', 'منى'],
  },
  {
    id: 'r2',
    code: 'stock_clerk',
    name_ar: 'كاتب مخزن',
    is_system: false,
    permissions: ['inventory.view'],
    user_count: 1,
    holders: ['حسن'],
  },
];

function render(roles: ManagedRole[] = ROLES): string {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(['roles'], roles);
  client.setQueryData(['permissions'], PERMISSIONS);
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <RolesPage />
    </QueryClientProvider>,
  );
}

interface Focusable {
  tag: string;
  attrs: string;
  disabled: boolean;
}

function focusables(markup: string): Focusable[] {
  const out: Focusable[] = [];
  for (const match of markup.matchAll(/<(button|input|select|textarea)\b([^>]*)>/g)) {
    const attrs = match[2] ?? '';
    out.push({
      tag: match[1] ?? '',
      attrs,
      disabled: /\bdisabled(=|\s|$)/.test(attrs),
    });
  }
  return out;
}

afterAll(() => {
  const out = process.env.PHARMAOS_RENDER_OUT;
  if (!out) return;
  setI18nLocale('ar');
  mocks.canManage = true;
  writeFileSync(out, render());
});

describe('roles screen, rendered headless', () => {
  beforeEach(() => {
    setI18nLocale('ar');
    mocks.canManage = true;
  });

  it('renders the Arabic dictionary with no raw i18n keys left', () => {
    const markup = render();
    expect(markup).toContain(t('roles.title'));
    expect(markup).toContain('كاتب مخزن');
    expect(markup).not.toMatch(/roles\.[a-zA-Z]+/);
  });

  it('teaches no unresolvable code, and names the six the screens resolve', () => {
    const markup = render();
    // The field used to carry `stock_clerk` as its placeholder - an example the product cannot
    // resolve, which is the exact case that creates a role whose screens are blank.
    expect(markup).not.toContain('placeholder="stock_clerk"');
    // The six real codes are listed where the code is typed, because "outside the table" means
    // nothing to someone who has not seen the table.
    for (const code of ALL_ROLES) expect(markup).toContain(code);
  });

  it('shows a built-in role as its grants and a custom role as editable boxes', () => {
    const markup = render();
    // A BUILT-IN ROLE DRAWS NO CONTROLS AT ALL. It used to draw one disabled checkbox per permission
    // code - 54 greyed boxes for a role nobody can edit, on each of the six built-ins - which reads as
    // broken rather than as read-only and hides the nine ticked boxes among the forty-five that never
    // can be. What it holds is what it shows.
    const boxes = [...markup.matchAll(/<input[^>]*type="checkbox"[^>]*>/g)].map((m) => m[0] ?? '');
    expect(boxes.filter((box) => box.includes('r1-')).length).toBe(0);
    expect(boxes.filter((box) => box.includes('r2-')).length).toBeGreaterThan(0);
    expect(boxes.every((box) => !box.includes('disabled'))).toBe(true);
    // WHAT IT HOLDS IS WHAT IT SHOWS: the built-in role's grant is named on the card, and its code stays
    // visible beside it, so the reader can still match the API's vocabulary.
    expect(markup).toContain(t('perm.sales.create'));
    expect(markup).toContain('sales.create');
    // AND THE RULE BEHIND THE RENDERING FACT. The screen not offering a control is a claim about a
    // screen; the product refusing the write is the rule, and it is asserted where it lives -
    // apps/api/tests/test_roles_admin.py refuses a grant change and a delete on a system role with 422.
    expect(markup).toContain(t('roles.subtitle'));
  });

  it('lays the codes out in a responsive grid, not one long column', () => {
    const markup = render();
    expect(markup).toContain('sm:grid-cols-2');
    // A single card at 1366px: two columns waste the width (F-13b review).
    expect(markup).toContain('lg:grid-cols-3');
    // One group per permission prefix, each with its own heading element.
    const groups = [...markup.matchAll(/data-perm-group=/g)].length;
    expect(groups).toBeGreaterThanOrEqual(3);
  });

  it('keeps Latin permission codes isolated inside the Arabic layout', () => {
    const markup = render();
    expect(markup).toContain('dir="ltr"');
    expect(markup).toContain('sales.create');
  });

  it('grants nothing on a built-in role, and offers save only where it can work', () => {
    const markup = render();
    // One save button per custom role, none for the built-in one.
    const saves = markup.match(new RegExp(t('roles.save'), 'g')) ?? [];
    expect(saves).toHaveLength(ROLES.filter((role) => !role.is_system).length);
  });

  it('hides the create form from someone without settings.users', () => {
    mocks.canManage = false;
    const markup = render();
    expect(markup).not.toContain(t('roles.newTitle'));
    // Everything is read-only in that case, including the custom role.
    const boxes = [...markup.matchAll(/<input[^>]*type="checkbox"[^>]*>/g)].map((m) => m[0] ?? '');
    expect(boxes.every((box) => box.includes('disabled'))).toBe(true);
  });

  it('keeps a keyboard path: every control is a native focusable with a label', () => {
    const markup = render();
    const controls = focusables(markup);
    expect(controls.length).toBeGreaterThan(0);
    // No positive tabindex anywhere: DOM order is the tab order.
    expect(markup).not.toMatch(/tabindex="[1-9]/);
    // Every checkbox has an id and a matching <label for>.
    for (const match of markup.matchAll(/<input[^>]*id="([^"]+)"[^>]*type="checkbox"/g)) {
      expect(markup).toContain(`for="${match[1]}"`);
    }
  });
});
