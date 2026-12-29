/**
 * Headless render of /roles with a mocked API - the person-first screen.
 *
 * The owner's model: «المفروض تتكون من ثلاث اجزاء: ١. اختيار المستخدم ٢. صلاحيته الفعلية ٣. إضافة
 * صلاحيات (بس لازم مأشر صلاحيات إضافية مفعل)». This file proves the three parts exist in that
 * order, that part 2 renders the server's set with its source rather than re-deriving it from the
 * role, and that part 3's form is not on the screen until the tick is on.
 */

import { writeFileSync } from 'node:fs';

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterAll, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale, t } from '@/lib/i18n';

import type { ManagedUser, PermissionCode, UserEffectivePermissions } from '@/lib/api';

const mocks = vi.hoisted(() => ({
  canManage: true,
}));

vi.mock('@/lib/api', () => ({
  listUsers: vi.fn(async () => []),
  listPermissions: vi.fn(async () => []),
  listRoles: vi.fn(async () => []),
  getUserPermissions: vi.fn(async () => {
    throw new Error('not used: seeded into the cache');
  }),
  grantUserPermission: vi.fn(async () => {
    throw new Error('not used');
  }),
  revokeUserPermission: vi.fn(async () => {
    throw new Error('not used');
  }),
  changeUserRole: vi.fn(async () => {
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

const PERMISSIONS: PermissionCode[] = [
  { code: 'inventory.view' },
  { code: 'inventory.edit' },
  { code: 'sales.create' },
  { code: 'sales.discount' },
  { code: 'settings.users' },
  { code: 'settings.edit' },
];

const ROLES = [
  {
    id: 'r1',
    code: 'cashier',
    name_ar: 'كاشير',
    is_system: true,
    permissions: ['sales.create', 'sales.discount'],
    user_count: 1,
    holders: ['سارة'],
  },
  // A CUSTOM ROLE WITH NOBODY ON IT, which is the only one that can be deleted. Both controls are
  // absent on the built-in role above, and that absence is what the test below reads.
  {
    id: 'r2',
    code: 'stock_helper',
    name_ar: 'مساعد مخزن',
    is_system: false,
    permissions: ['inventory.count'],
    user_count: 0,
    holders: [],
  },
  // A CUSTOM ROLE SOMEBODY HOLDS: editable, not deletable, and it says why.
  {
    id: 'r3',
    code: 'night_shift',
    name_ar: 'وردية ليلية',
    is_system: false,
    permissions: ['inventory.count'],
    user_count: 2,
    holders: ['حسن', 'منى'],
  },
];

// Sara holds three codes: one from her role, one granted to her personally, and one the role grants
// AND a grant duplicates - the case where the rendering has to stay honest about why she has it.
const USERS: ManagedUser[] = [
  {
    id: 'u1',
    username: 'sara',
    full_name: 'سارة محمد',
    role: 'cashier',
    phone: null,
    is_active: true,
    created_at: '2026-12-01T00:00:00Z',
    permissions: [
      { code: 'sales.create', source: 'role' },
      { code: 'inventory.view', source: 'grant' },
      { code: 'sales.discount', source: 'role' },
    ],
  },
  {
    id: 'u2',
    username: 'hassan',
    full_name: 'حسن علي',
    role: 'stock_clerk',
    phone: null,
    is_active: true,
    created_at: '2026-12-02T00:00:00Z',
    permissions: [],
  },
];

const SARA_DETAIL: UserEffectivePermissions = {
  user_id: 'u1',
  permissions: [
    { code: 'sales.create', source: 'role' },
    { code: 'inventory.view', source: 'grant' },
    { code: 'sales.discount', source: 'role' },
  ],
  extras: [
    {
      code: 'inventory.view',
      reason: 'تغطي وردية المخزن ليلاً',
      expires_at: null,
      granted_at: '2026-12-10T00:00:00Z',
      granted_by: null,
    },
    {
      code: 'sales.discount',
      reason: 'خصم للعروض الموسمية',
      expires_at: '2027-01-31T00:00:00Z',
      granted_at: '2026-12-11T00:00:00Z',
      granted_by: null,
    },
  ],
};

function render(): string {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(['users'], USERS);
  client.setQueryData(['permissions'], PERMISSIONS);
  client.setQueryData(['roles'], ROLES);
  client.setQueryData(['user-permissions', 'u1'], SARA_DETAIL);
  client.setQueryData(['user-permissions', 'u2'], {
    user_id: 'u2',
    permissions: [],
    extras: [],
  } satisfies UserEffectivePermissions);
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
    out.push({ tag: match[1] ?? '', attrs, disabled: /\bdisabled(=|\s|$)/.test(attrs) });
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

describe('roles screen, person first, rendered headless', () => {
  beforeEach(() => {
    setI18nLocale('ar');
    mocks.canManage = true;
  });

  it("renders the three parts in the owner's order", () => {
    const markup = render();
    const person = markup.indexOf(t('roles.stepPerson'));
    const effective = markup.indexOf(t('roles.stepEffective'));
    const extras = markup.indexOf(t('roles.stepExtras'));
    expect(person).toBeGreaterThan(-1);
    expect(effective).toBeGreaterThan(person);
    expect(extras).toBeGreaterThan(effective);
  });

  it('renders the Arabic dictionary with no raw i18n keys left', () => {
    const markup = render();
    expect(markup).toContain(t('roles.title'));
    expect(markup).toContain('سارة محمد');
    expect(markup).not.toMatch(/roles\.[a-zA-Z]+/);
  });

  it('part 1 lists the people with their role, and picks one', () => {
    const markup = render();
    expect(markup).toContain('حسن علي');
    expect(markup).toContain(t('role.cashier'));
    // Exactly one person is selected, and it is the first one until someone picks another.
    const selected = [...markup.matchAll(/data-person="([^"]+)" data-selected="true"/g)].map(
      (match) => match[1],
    );
    expect(selected).toEqual(['u1']);
  });

  it('part 2 shows what the server says they hold, with its source', () => {
    const markup = render();
    const rows = [...markup.matchAll(/data-permission="([^"]+)" data-source="([^"]+)"/g)].map(
      (match) => [match[1], match[2]],
    );
    expect(rows).toEqual([
      ['sales.create', 'role'],
      ['inventory.view', 'grant'],
      ['sales.discount', 'role'],
    ]);
    // The personal grant is marked as one; the role's grants are not, and the count is the union.
    expect(markup).toContain(t('roles.sourceGrant'));
    expect(markup).toContain(t('roles.sourceRole'));
    expect(markup.replace(/<!-- -->/g, '')).toContain('3 صلاحية سارية');
  });

  it('keeps the reason on a grant the role already covers, and says it is already covered', () => {
    const markup = render();
    // A redundant extra still has a reason on it, and the screen still shows it: it is the only
    // record of why someone asked for the permission.
    expect(markup).toContain(t('roles.redundantExtra'));
    expect(markup).toContain('خصم للعروض الموسمية');
    expect(markup).toContain('تغطي وردية المخزن ليلاً');
  });

  it('keeps part 3 shut until the tick is on, and the tick starts off', () => {
    const markup = render();
    // Part 3 draws exactly one box - the tick - and part 4's create form draws the rest. The count is
    // taken outside `data-new-role` so that a permission added to the create form cannot make this
    // assertion pass for the wrong reason.
    const partThree = markup.slice(0, markup.indexOf('data-new-role'));
    const boxes = [...partThree.matchAll(/<input[^>]*type="checkbox"[^>]*>/g)].map(
      (m) => m[0] ?? '',
    );
    expect(boxes).toHaveLength(1);
    expect(boxes[0]).not.toMatch(/\bchecked/);
    // The form is not merely disabled: it is not rendered.
    expect(markup).not.toContain(t('roles.extraGrant'));
    expect(markup).not.toContain(t('roles.extraReasonLabel'));
    expect(markup).toContain(t('roles.extrasHint'));
  });

  it('hides the extras section, and the role control, from someone without settings.users', () => {
    mocks.canManage = false;
    const markup = render();
    expect(markup).not.toContain(t('roles.extrasToggle'));
    expect(markup).not.toContain('data-new-role');
    expect(markup).not.toContain('id="person-role"');
    // Reading is still allowed: the effective set does not need the permission to edit.
    expect(markup).toContain(t('roles.stepEffective'));
    expect(markup).toContain('inventory.view');
  });

  it('part 4 lists the roles with what each grants, and offers a create form', () => {
    const markup = render();
    // The role's own permissions, not the person's: this section answers "what does the role mean".
    expect(markup).toContain('data-role="cashier"');
    expect(markup).toContain('sales.discount');
    expect(markup).toContain(t('roles.systemRole'));
    expect(markup).toContain('data-new-role');
    expect(markup).toContain(t('roles.createRole'));
    // Every permission is offered as a box in the create form, grouped by its prefix.
    expect([...markup.matchAll(/data-perm-group=/g)].length).toBeGreaterThanOrEqual(2);
    expect(markup).toContain('id="new-role-sales.discount"');
  });

  it('keeps every permission under its own heading, whatever wraps', () => {
    const markup = render();
    // The cheap check the frame taught: a group's boxes live inside that group's block, so a member
    // that wraps to a second row cannot land under the next heading. Read as blocks rather than
    // trusting the layout, because the defect was a layout one that DOM order alone would have hidden.
    const groups = [...markup.matchAll(/data-perm-group="([^"]+)"[\s\S]*?(?=data-perm-group=|$)/g)];
    expect(groups.length).toBeGreaterThanOrEqual(2);
    for (const group of groups) {
      const prefix = group[1];
      const boxes = [...(group[0] ?? '').matchAll(/id="new-role-([^"]+)"/g)].map((m) => m[1] ?? '');
      expect(boxes.length).toBeGreaterThan(0);
      for (const code of boxes) expect(code.startsWith(`${prefix}.`)).toBe(true);
    }
  });

  it('warns beside the create button when the new role would grant nothing', () => {
    const markup = render();
    // Not a disabled button: an empty role is legitimate, and building one up later is a real
    // workflow. What it may not do is happen silently.
    expect(markup).toContain('data-empty-role-warning');
    expect(markup).toContain(t('roles.noPermsWarning'));
  });

  it('offers editing and deletion only where they can work', () => {
    const markup = render();
    // Built-in roles draw neither control: the API refuses both on a system role, and a screen that
    // offers a control the server will refuse teaches the wrong thing.
    const builtIn = markup.slice(
      markup.indexOf('data-role="cashier"'),
      markup.indexOf('data-role="stock_helper"'),
    );
    expect(builtIn).not.toContain(t('roles.editPerms'));
    expect(builtIn).not.toContain(t('roles.deleteRole'));
    // A custom role with nobody on it gets both.
    const empty = markup.slice(
      markup.indexOf('data-role="stock_helper"'),
      markup.indexOf('data-role="night_shift"'),
    );
    expect(empty).toContain(t('roles.editPerms'));
    expect(empty).toContain(t('roles.deleteRole'));
    // A custom role somebody holds keeps the edit, loses the delete, and says what to do first.
    const held = markup.slice(markup.indexOf('data-role="night_shift"'));
    expect(held).toContain(t('roles.editPerms'));
    expect(held).toContain(t('roles.deleteBlocked').replace('{count}', '2'));
  });

  it('keeps Latin permission codes isolated inside the Arabic layout', () => {
    const markup = render();
    expect(markup).toContain('dir="ltr"');
    expect(markup).toContain('inventory.view');
  });

  it('keeps a keyboard path: no positive tabindex, and every checkbox has its label', () => {
    const markup = render();
    expect(focusables(markup).length).toBeGreaterThan(0);
    expect(markup).not.toMatch(/tabindex="[1-9]/);
    for (const match of markup.matchAll(/<input[^>]*id="([^"]+)"[^>]*type="checkbox"/g)) {
      expect(markup).toContain(`for="${match[1]}"`);
    }
  });
});
