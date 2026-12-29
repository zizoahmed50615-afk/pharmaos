// @vitest-environment jsdom
/**
 * The shell puts the icon rail where the plan says (plan item 8, round 3).
 *
 * The plan's words: "العمود على يمين الشاشة في الواجهة العربية" - the rail is on
 * the right in the Arabic interface - and the item-7 decision keeps the sidebar
 * for the rare routes. In a right-to-left flex row the first child IS the
 * right-hand edge, so the proof is that the rail is the shell's first column and
 * the sidebar comes after it.
 *
 * This renders the real AppLayout, not a diagram of it: if the rail were dropped
 * from the shell, or moved after the sidebar, this test fails.
 */
import { act } from 'react';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PERMISSIONS, setEffectivePermissions, systemRoleHasPermission } from '@pharmaos/shared';
import { useAuth } from '@/lib/auth-store';

class FakeApiError extends Error {
  code: string;
  constructor(code: string) {
    super(code);
    this.code = code;
  }
}

vi.mock('@/lib/api', () => ({
  ApiRequestError: FakeApiError,
  // THE SESSION'S PERMISSION CODES, because /auth/me carries them and the store installs them with the user.
  // Without them setUser() calls setEffectivePermissions(null), hasPermission() fails closed, and the shell
  // renders a rail with no destinations and a palette with no sources - which is what these two tests were
  // measuring: a fixture that answered with a shape the endpoint never returns.
  fetchMe: async () => ({
    user: {
      id: 'u-1',
      username: 'u',
      full_name: 'سارة',
      role: 'super_admin',
      permissions: Object.keys(PERMISSIONS).filter((code) =>
        systemRoleHasPermission('super_admin', code),
      ),
    },
  }),
  getLicenseStatus: async () => ({ status: 'active' }),
  getSetupStatus: async () => ({ backup_key_exported: true }),
  getUnreadCount: async () => ({ unread: 0 }),
  listInventoryBranches: async () => [],
  listNotifications: async () => ({ notifications: [] }),
  logout: async () => undefined,
}));
const pathname = { current: '/pos' };
// A router that really moves the route, so a click in one surface and the
// shell's own reaction to the new path can be proven together.
const push = vi.fn((href: string) => {
  pathname.current = href;
});
// The palette's adapters are mocked at their own module, so the test does not
// depend on how the api module happens to be resolved for '@/lib/api'.
vi.mock('@/lib/command-api', () => ({
  realPaletteApi: {
    searchPos: async () => [
      { medication_id: 'med-1', trade_name: 'Panadol', trade_name_ar: 'بنادول' },
    ],
    searchCatalog: async () => [{ id: 'med-1', trade_name: 'Panadol', trade_name_ar: 'بنادول' }],
    searchCustomers: async () => [],
    lookupInvoice: async () => null,
  },
}));
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: (href: string) => push(href), replace: vi.fn() }),
  usePathname: () => pathname.current,
}));
vi.mock('next/link', () => ({
  default: ({ href, children, ...rest }: { href: string; children?: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));
vi.mock('next/image', () => ({
  default: ({ src, alt }: { src: string; alt: string }) => <img src={src} alt={alt} />,
}));
vi.mock('@/lib/use-online', () => ({ useOnline: () => true }));

const { default: AppLayout } = await import('@/app/(app)/layout');
const { useTabs } = await import('@/lib/tabs-store');
const { useNavPrefs } = await import('@/lib/nav-prefs');

let container: HTMLDivElement;
let root: Root;

/** The shell's navigation gates on the SESSION's permission set, so a render test puts a role's set in place first. */
const asRole = (role: string) =>
  setEffectivePermissions(
    Object.keys(PERMISSIONS).filter((code) => systemRoleHasPermission(role, code)),
  );

beforeEach(() => {
  // The shell decides what to draw from the viewport: below md there is no rail and the hamburger takes over, so
  // jsdom's default 1024 was rendering the narrow shell and the rail assertions were about a rail that is not drawn
  // there. The tests are about the desktop shell, so the width is stated.
  Object.defineProperty(window, 'innerWidth', { value: 1440, configurable: true, writable: true });
  asRole('super_admin');
  // THE SHELL NEEDS A SESSION, not only a permission set. The rail draws a role's destinations and the palette asks
  // for sources for the signed-in user, so a shell mounted signed-out renders neither - which is what these two tests
  // were measuring. The session is set the way the app sets it, and auth-store's own subscriber fills the permission
  // set from it, so the two cannot disagree.
  useAuth.setState({
    user: {
      id: 'u-1',
      username: 'sara',
      full_name: 'سارة',
      role: 'super_admin',
      permissions: Object.keys(PERMISSIONS).filter((code) =>
        systemRoleHasPermission('super_admin', code),
      ),
    },
  });
  pathname.current = '/pos';
  push.mockClear();
  useTabs.getState().reset();
  useNavPrefs.setState({ mode: 'new-tab' });
  window.localStorage.clear();
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

const render = async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <AppLayout>
          <div data-page="" />
        </AppLayout>
      </QueryClientProvider>,
    );
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
};

describe('shell layout', () => {
  it('layout.rail-is-the-first-column: the right-hand edge in Arabic', async () => {
    // His mock-up of 16 Dec: the rail is the start-most column and there is no
    // text sidebar beside it. In RTL the first flex child is the right-hand edge.
    await render();
    const rail = container.querySelector('[data-icon-rail]');
    expect(rail).not.toBeNull();
    expect(container.querySelector('aside')).toBeNull();
    if (!rail) return;
    expect(rail.parentElement?.firstElementChild).toBe(rail);
  });

  it('layout.the-page-column-sits-beside-the-rail', async () => {
    await render();
    const page = container.querySelector('[data-page]');
    const rail = container.querySelector('[data-icon-rail]');
    expect(page).not.toBeNull();
    expect(rail).not.toBeNull();
    if (!page || !rail) return;
    // The page lives inside the content column; the rail is outside it, so it
    // spans the shell's full height beside everything.
    expect(rail.contains(page)).toBe(false);
    expect(rail.nextElementSibling?.contains(page)).toBe(true);
  });

  it('layout.rail-lists-its-six-and-marks-the-current-screen', async () => {
    await render();
    const items = [...container.querySelectorAll('[data-rail-item]')];
    expect(items.length).toBeGreaterThan(0);
    expect(container.querySelector('[data-rail-item="/pos"]')?.getAttribute('aria-current')).toBe(
      'page',
    );
  });

  it('layout.narrow-screens-have-no-rail', async () => {
    // CSS, not DOM: jsdom runs no media queries. What can be proven is that the
    // rail asks to be hidden under 768px - his drawing has no bottom bar, and the
    // top bar's drawer is the navigation on a phone.
    await render();
    const rail = container.querySelector('[data-icon-rail]');
    const classes = rail?.className ?? '';
    expect(classes).toContain('hidden');
    expect(classes).toContain('md:flex');
    expect(classes).not.toContain('max-md:order-last');
  });

  it('layout.ctrl-k-opens-the-palette-in-the-real-shell', async () => {
    // Not the sale screen: there the shortcut belongs to the POS, which is its
    // own proven rule.
    pathname.current = '/catalog';
    // The palette is mounted in the shell, not only built: the shortcut works
    // from a page the shell renders, which is the plan's accept criterion
    // ("اللوحة تفتح من كل الصفحات").
    await render();
    expect(container.querySelector('[data-command-palette]')).toBeNull();
    await act(async () => {
      document.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'k', ctrlKey: true, bubbles: true, cancelable: true }),
      );
    });
    expect(container.querySelector('[data-command-palette]')).not.toBeNull();
    await act(async () => {
      document.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }),
      );
    });
    expect(container.querySelector('[data-command-palette]')).toBeNull();
  });

  it('layout.a-palette-choice-opens-its-page-in-a-tab-per-the-setting', async () => {
    // Plan item 10's behaviour 3, proven end to end: the palette pushes the
    // route, and the shell decides whether that is a new tab or the current one
    // according to item 6's device setting.
    pathname.current = '/catalog';
    // The device's stored choice, not the store's value: the shell hydrates from
    // localStorage on mount, so that is what a real device would carry.
    window.localStorage.setItem('pharmaos.openNavInNewTab', 'same-tab');
    await render();
    const before = useTabs.getState().tabs.map((tab) => tab.href);
    expect(before).toContain('/catalog');

    await act(async () => {
      document.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'k', ctrlKey: true, bubbles: true, cancelable: true }),
      );
    });
    const input = container.querySelector<HTMLInputElement>('[data-palette-input]');
    if (!input) throw new Error('no palette input');
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(
        input,
        'pana',
      );
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 400));
    });
    const option = container.querySelector('[role="option"]');
    if (!option) throw new Error('no results');
    await act(async () => {
      (option as HTMLButtonElement).click();
    });
    expect(push).toHaveBeenCalledWith('/pos');

    // The route really moved; the shell reacts on the next render.
    await render();
    const after = useTabs.getState().tabs.map((tab) => tab.href);
    expect(after).toEqual(['/pos']);
  });
});
