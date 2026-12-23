// @vitest-environment jsdom
/**
 * The top bar actually renders the grouped menus (plan item 7, round 3).
 *
 * top-menus.test.tsx proves the menu behaves; this file proves the shell shows
 * it, with the role's real permissions, and that mounting it did not put an
 * unpermitted destination on the screen. Without this, the component could be
 * perfect and unreachable.
 *
 * A real client render, not renderToStaticMarkup: the static render serves the
 * store's initial snapshot, so the session set here would never reach the
 * header and the test would pass while the top bar stayed empty.
 */
import { act } from 'react';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PERMISSIONS, setEffectivePermissions, systemRoleHasPermission } from '@pharmaos/shared';

import type { SessionUser } from '@/lib/api';

let branches: Array<{ id: string; name: string }> = [];
vi.mock('@/lib/api', () => ({
  getUnreadCount: async () => ({ unread: 0 }),
  listInventoryBranches: async () => branches,
  getSettings: async () => null,
  listNotifications: async () => ({ notifications: [] }),
  logout: async () => undefined,
}));
// The bar reads the route now: the sale screen collapses its row of menus into
// one labelled menu, so the bar needs to know which screen it is on.
const currentPath = '/catalog';
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => currentPath,
}));
vi.mock('next/link', () => ({
  default: ({ href, children, ...rest }: { href: string; children?: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));
vi.mock('@/lib/use-online', () => ({ useOnline: () => true }));

const { Topbar } = await import('@/components/topbar');
const { useAuth } = await import('@/lib/auth-store');

let container: HTMLDivElement;
let root: Root;

const asUser = (role: string | null): SessionUser => ({
  id: 'u-1',
  username: 'u',
  full_name: 'سارة',
  role,
});

/** The shell's navigation gates on the SESSION's permission set, so a render test puts a role's set in place first. */
const asRole = (role: string) =>
  setEffectivePermissions(
    Object.keys(PERMISSIONS).filter((code) => systemRoleHasPermission(role, code)),
  );

beforeEach(() => {
  asRole('super_admin');
  useAuth.setState({ user: null });
  window.localStorage.clear();
  branches = [
    { id: 'b-1', name: 'الفرع الرئيسي' },
    { id: 'b-2', name: 'فرع المعادي' },
  ];
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

const render = async () => {
  // THE SESSION DECIDES THE SET. The bar reads useAuth for the role and hasPermission for the set, and the two have to
  // describe the same session - so render() derives the set from whoever is signed in, exactly as the shell does at
  // login. Without this a cashier's test renders a super_admin's bar.
  const role = useAuth.getState().user?.role;
  setEffectivePermissions(
    role ? Object.keys(PERMISSIONS).filter((code) => systemRoleHasPermission(role, code)) : [],
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <Topbar />
      </QueryClientProvider>,
    );
  });
  // The branch list is a query: let its promise land before reading the bar.
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
};

describe('top bar menus', () => {
  it('topbar.mounts-the-grouped-menus: the shell renders them, not just the component file', async () => {
    // Nine sections are buttons at 1360 and up; jsdom's 1024 puts four of them behind «المزيد». The bar is right,
    // the viewport is what the test has to state.
    Object.defineProperty(window, 'innerWidth', {
      value: 1440,
      configurable: true,
      writable: true,
    });
    useAuth.setState({ user: asUser('super_admin') });
    await render();
    expect(document.querySelector('[data-top-menus]')).not.toBeNull();
    // His ten: eight buttons and two route-less menus, one of which is inert.
    // TEN, because the staff section gained its route with the employee page. His ten sections
    // are unchanged; what changed is that the last of them is a button rather than a label.
    expect(document.querySelectorAll('[data-menu-button]')).toHaveLength(10);
    expect(document.querySelector('[data-menu-button="items"]')).not.toBeNull();
    expect(document.querySelector('[data-menu-button="app"]')).not.toBeNull();
    // NO SECTION IS INERT: every one of his ten has a route now, so the shell draws ten buttons
    // and no labels. The inert rule itself is measured in lib/topbar-menus.test.ts.
    expect(document.querySelector('[data-menu-inert]')).toBeNull();
  });

  it('topbar.signed-out-has-no-navigation: no role means no menu to open', async () => {
    // A signed-out session carries NO permissions, which is the state this test is about; the beforeEach's
    // super_admin set would otherwise leave the bar something to open.
    setEffectivePermissions([]);
    await render();
    expect(document.querySelector('[data-top-menus]')).not.toBeNull();
    expect(document.querySelector('[data-menu-button]')).toBeNull();
    expect(document.querySelector('[data-menu-item]')).toBeNull();
  });

  it('topbar.cashier-menu-cannot-reach-settings: mounting did not widen who sees what', async () => {
    useAuth.setState({ user: asUser('cashier') });
    await render();
    // Items only exist in the DOM while their menu is open, and one menu is
    // open at a time, so walk the buttons: open, read, close.
    const hrefs: (string | null)[] = [];
    for (const button of [...document.querySelectorAll<HTMLButtonElement>('[data-menu-button]')]) {
      act(() => button.click());
      hrefs.push(
        ...[...document.querySelectorAll('[data-menu-item]')].map((a) => a.getAttribute('href')),
      );
      act(() => button.click());
    }
    expect(hrefs).toContain('/pos');
    expect(hrefs).not.toContain('/users');
    expect(document.querySelector('[data-menu="settings"]')).toBeNull();
  });

  it('topbar.names-the-branch-on-screen: the plan puts it in the bar', async () => {
    useAuth.setState({ user: asUser('super_admin') });
    await render();
    const branch = document.querySelector('[data-topbar-branch]');
    expect(branch?.textContent).toBe('الفرع الرئيسي');
  });

  it('topbar.branch-is-the-one-remembered-on-this-device: not always the first', async () => {
    window.localStorage.setItem('pharmaos.selectedBranchId', 'b-2');
    useAuth.setState({ user: asUser('super_admin') });
    await render();
    expect(document.querySelector('[data-topbar-branch]')?.textContent).toBe('فرع المعادي');
  });

  it('topbar.a-cashier-still-sees-the-branch: the name is not a notifications privilege', async () => {
    useAuth.setState({ user: asUser('cashier') });
    await render();
    expect(document.querySelector('[data-topbar-branch]')?.textContent).toBe('الفرع الرئيسي');
  });

  it('topbar.no-branches-means-no-name: an empty list is not an empty box', async () => {
    branches = [];
    useAuth.setState({ user: asUser('super_admin') });
    await render();
    expect(document.querySelector('[data-topbar-branch]')).toBeNull();
  });
});
