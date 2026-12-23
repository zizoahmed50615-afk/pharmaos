// @vitest-environment jsdom
/**
 * The top bar's menus in a real DOM (plan item 7, round 2).
 *
 * The plan's keyboard promise is the part a model cannot prove: focus has to
 * enter the menu, move between items, and come back to the button on Escape.
 */
import { act } from 'react';
import type { ReactNode } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { PERMISSIONS, setEffectivePermissions, systemRoleHasPermission } from '@pharmaos/shared';
import { setI18nLocale } from '@/lib/i18n';
import { menusForRole } from '@/lib/topbar-menus';
import { t } from '@/lib/i18n';
import { NAV_ITEMS } from '@/lib/nav';

import { MENU_TWO_COLUMN_OVER, TopMenus } from './top-menus';

/**
 * THE BAR READS A QUERY CLIENT. Without one every render throws "No QueryClient set", which is why all 19
 * tests in this file failed together on the 2026-12-19 tip while the rest of apps/web passed: a harness
 * defect, not a product one. The wrapper is per render so a retry in one test cannot leak into the next.
 */
const withClient = (node: ReactNode) => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{node}</QueryClientProvider>;
};

let container: HTMLDivElement;
let root: Root;

// THE COMPONENT NAVIGATES. It reads the router and the pathname, so the test has to provide them - the same
// mock command-palette.test.tsx uses. Without it every render throws "invariant expected app router to be mounted"
// before a single assertion runs, which is why all 19 failed together.
const push = vi.fn();
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }), usePathname: () => '/' }));

/** The bar gates on the session's permission set, so a test that renders a role puts that role's set in place. */
const asRole = (role: string) =>
  setEffectivePermissions(
    Object.keys(PERMISSIONS).filter((code) => systemRoleHasPermission(role, code)),
  );

beforeEach(() => {
  // THE BAR COLLAPSES BY MEASURED WIDTH, NOT BY A BREAKPOINT: at 1360 and up every section is a button, at 1120
  // nine, below that five and the rest go into the «المزيد» overflow. jsdom's default innerWidth is 1024, so the
  // suite was asserting a five-section bar and calling the other five missing. The tests are about the bar at the
  // width it is designed for, so the width is set rather than assumed.
  Object.defineProperty(window, 'innerWidth', { value: 1440, configurable: true, writable: true });
  setI18nLocale('ar');
  asRole('super_admin');
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

function render(role: 'super_admin' | 'cashier' = 'super_admin') {
  // The rendered role decides the set, exactly as the shell does - otherwise a cashier's test renders against a
  // super_admin's permissions and the assertion is about the wrong session.
  asRole(role);
  act(() => root.render(withClient(<TopMenus role={role} />)));
}

const button = (key: string) =>
  document.querySelector<HTMLButtonElement>(`[data-menu-button="${key}"]`);
const items = (key: string) =>
  Array.from(document.querySelectorAll<HTMLAnchorElement>(`[data-menu-list="${key}"] a`));

describe('top menus', () => {
  it('menus.one-button-per-section: the grouping the sidebar had, now in the bar', () => {
    render();
    const keys = Array.from(document.querySelectorAll('[data-menu-button]')).map((el) =>
      el.getAttribute('data-menu-button'),
    );
    // His ten, in his order (mock-up of 16 Dec). ALL TEN ARE BUTTONS NOW: شئون عاملين was a label
    // because the employee page had no route, and the page landed - so the section he asked for is
    // live rather than inert, and the inert state is asserted where it still applies below.
    expect(keys).toEqual([
      'items',
      'sales',
      'stores',
      'customers',
      'purchases',
      'accounts',
      'reports',
      'records',
      'hr',
      'app',
    ]);
    // NO SECTION IS INERT, because every one of his ten now has a route. The rule the inert state
    // encodes - a section with no route is drawn and marked, not silently dropped - is still
    // measured in lib/topbar-menus.test.ts against a group that declares none.
    expect(document.querySelector('[data-menu-inert]')).toBeNull();
  });

  it('menus.a-click-opens-the-section: the items are the sidebar routes, unchanged', () => {
    render();
    act(() => button('sales')?.click());
    const hrefs = items('sales').map((a) => a.getAttribute('href'));
    const sidebar = NAV_ITEMS.filter((n) =>
      ['/pos', '/returns', '/prescriptions'].includes(n.href),
    ).map((n) => n.href);
    expect(hrefs).toEqual(sidebar);
    expect(button('sales')?.getAttribute('aria-expanded')).toBe('true');
  });

  it('menus.arrow-down-from-the-button-enters-the-menu: the keyboard path exists', () => {
    render();
    const btn = button('sales');
    if (!btn) throw new Error('no button');
    act(() => {
      btn.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
    });
    // The list renders, then focus lands on the first item on the next frame.
    return new Promise<void>((resolve) =>
      requestAnimationFrame(() => {
        const first = items('sales')[0];
        expect(document.activeElement).toBe(first);
        resolve();
      }),
    );
  });

  it('menus.escape-closes-and-returns-focus: the cashier is not left in a dead menu', () => {
    render();
    act(() => button('sales')?.click());
    const first = items('sales')[0];
    if (!first) throw new Error('no items');
    act(() => {
      first.focus();
      first.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    });
    expect(document.querySelector('[data-menu-list="sales"]')).toBeNull();
    expect(document.activeElement).toBe(button('sales'));
  });

  it('menus.an-unpermitted-item-is-absent-not-greyed: a cashier never sees the users screen', () => {
    render('cashier');
    // The admin section is not empty for a cashier (alerts and notifications are
    // theirs), so the rule is proven at the item: /users needs a permission the
    // cashier does not hold, and it is not in the DOM at all.
    act(() => button('app')?.click());
    const hrefs = items('app').map((a) => a.getAttribute('href'));
    expect(hrefs).not.toContain('/users');
    expect(hrefs.length).toBeGreaterThan(0);
    act(() => button('app')?.click());
  });

  it('menus.a-smaller-role-sees-fewer-items: permission narrows the bar, it does not reshape it', () => {
    render('super_admin');
    const all = document.querySelectorAll('[data-menu-button]').length;
    act(() => root.unmount());
    root = createRoot(container);
    render('cashier');
    const mine = document.querySelectorAll('[data-menu-button]').length;
    expect(mine).toBeLessThanOrEqual(all);
    expect(mine).toBeGreaterThan(0);
  });

  it('menus.no-empty-menu-renders: every drawn button opens something', () => {
    render('cashier');
    for (const el of Array.from(document.querySelectorAll('[data-menu-button]'))) {
      const key = el.getAttribute('data-menu-button') as string;
      act(() => button(key)?.click());
      expect(items(key).length).toBeGreaterThan(0);
      act(() => button(key)?.click());
    }
  });

  it('menus.expanded-is-false-until-opened-and-after-closing: the button does not lie', () => {
    render();
    expect(button('sales')?.getAttribute('aria-expanded')).toBe('false');
    act(() => button('sales')?.click());
    expect(button('sales')?.getAttribute('aria-expanded')).toBe('true');
    act(() => button('sales')?.click());
    expect(button('sales')?.getAttribute('aria-expanded')).toBe('false');
  });

  it('menus.the-panel-is-painted-outside-the-scrolling-row: a clipped panel is a menu that never opens', () => {
    // The menus sit in a row that scrolls horizontally, and CSS clips a descendant on
    // both axes. The panel was drawn at y 59 inside a row whose box ends at y 55, so every
    // dropdown in the bar opened into nothing - measured on 2026-12-19 at 1440 and 1024,
    // where `elementsFromPoint` inside the panel returned the page behind it. jsdom has no
    // layout, so this asserts the structure that makes the clipping impossible.
    render();
    act(() => button('sales')?.click());
    const panel = document.querySelector<HTMLElement>('[data-menu-panel="sales"]');
    expect(panel).not.toBeNull();
    expect(panel?.parentElement).toBe(document.body);
    expect(panel?.style.position).toBe('fixed');
    expect(document.querySelector('[data-top-menus]')?.contains(panel as Node)).toBe(false);
  });

  it('menus.a-click-inside-the-open-menu-does-not-close-it: only an outside click does', () => {
    render();
    act(() => button('sales')?.click());
    const list = document.querySelector('[data-menu-list="sales"]');
    if (!list) throw new Error('no list');
    act(() => {
      list.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
    });
    expect(document.querySelector('[data-menu-list="sales"]')).not.toBeNull();
    act(() => {
      document.body.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
    });
    expect(document.querySelector('[data-menu-list="sales"]')).toBeNull();
  });

  it('menus.not-ready-route-is-not-a-destination: shown, greyed, unfocusable', () => {
    const menus = [
      {
        key: 'sales' as const,
        labelKey: 'nav.group.sales',
        // The unbuilt route is FIRST on purpose: a focus list indexed by the
        // raw item position would then skip past the first real link.
        items: [
          { href: '/ghost', labelKey: 'nav.catalog', permission: 'sales.create', ready: false },
          { href: '/pos', labelKey: 'nav.pos', permission: 'sales.create', ready: true },
        ],
      },
    ];
    act(() => root.render(withClient(<TopMenus role="super_admin" menus={menus} />)));
    act(() => button('sales')?.click());
    expect(document.querySelector('[data-menu-item="/ghost"]')).toBeNull();
    const ghost = document.querySelector('[data-menu-item-disabled="/ghost"]');
    expect(ghost?.getAttribute('aria-disabled')).not.toBeNull();
    // Arrow navigation must not land on a route that cannot be opened.
    act(() => {
      button('sales')?.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }),
      );
    });
    return new Promise<void>((resolve) =>
      requestAnimationFrame(() => {
        expect(document.activeElement?.getAttribute('data-menu-item')).toBe('/pos');
        resolve();
      }),
    );
  });

  it('menus.two-columns-and-a-search-past-ten-items: the plan decision, at the boundary', () => {
    const build = (count: number) => [
      {
        key: 'app' as const,
        labelKey: 'nav.group.app',
        items: Array.from({ length: count }, (_, i) => ({
          href: `/r${i}`,
          labelKey: 'nav.settings',
          permission: 'settings.view',
          ready: true,
        })),
      },
    ];
    act(() =>
      root.render(withClient(<TopMenus role="super_admin" menus={build(MENU_TWO_COLUMN_OVER)} />)),
    );
    act(() => button('app')?.click());
    expect(document.querySelector('[data-menu-columns="2"]')).toBeNull();
    // Every one of his ten menus is at or under the ten-item boundary, so the
    // bar itself has no search box; a menu that crosses it gets one (below).
    expect(document.querySelector('[data-menu-search]')).toBeNull();
    act(() => button('app')?.click());

    act(() =>
      root.render(
        withClient(<TopMenus role="super_admin" menus={build(MENU_TWO_COLUMN_OVER + 1)} />),
      ),
    );
    act(() => button('app')?.click());
    expect(document.querySelector('[data-menu-columns="2"]')).not.toBeNull();
    // The section with more than ten items: الإدارة, which holds eleven routes.
    expect(document.querySelector('[data-menu-search="app"]')).not.toBeNull();
  });

  it('menus.search-narrows-the-list-and-says-when-nothing-matches', () => {
    const menus = [
      {
        key: 'app' as const,
        labelKey: 'nav.group.app',
        items: Array.from({ length: 11 }, (_, i) => ({
          href: `/r${i}`,
          // Two distinct labels: one item matches "users", the rest do not.
          labelKey: i === 3 ? 'nav.users' : 'nav.settings',
          permission: 'settings.view',
          ready: true,
        })),
      },
    ];
    act(() => root.render(withClient(<TopMenus role="super_admin" menus={menus} />)));
    act(() => button('app')?.click());
    const input = document.querySelector<HTMLInputElement>('[data-menu-search="app"]');
    if (!input) throw new Error('no search box');
    const type = (value: string) => {
      act(() => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(
          input,
          value,
        );
        input.dispatchEvent(new Event('input', { bubbles: true }));
      });
    };
    expect(document.querySelectorAll('[data-menu-item]')).toHaveLength(11);
    type('zzz');
    expect(document.querySelectorAll('[data-menu-item]')).toHaveLength(0);
    expect(document.querySelector('[data-menu-empty="app"]')?.textContent).toBe(t('menu.no_match'));
    type(t('nav.users'));
    const shown = [...document.querySelectorAll('[data-menu-item]')];
    expect(shown).toHaveLength(1);
    expect(shown[0]?.getAttribute('href')).toBe('/r3');
    // Arrow from the box lands on the single match, not on a hidden item.
    act(() => {
      input.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
    });
    expect(document.activeElement?.getAttribute('data-menu-item')).toBe('/r3');
  });

  it('menus.search-text-does-not-follow-you-to-the-next-menu: reopen starts clean', () => {
    const menus = [
      {
        key: 'app' as const,
        labelKey: 'nav.group.app',
        items: Array.from({ length: 11 }, (_, i) => ({
          href: `/r${i}`,
          labelKey: 'nav.settings',
          permission: 'settings.view',
          ready: true,
        })),
      },
      {
        key: 'sales' as const,
        labelKey: 'nav.group.sales',
        items: Array.from({ length: 11 }, (_, i) => ({
          href: `/o${i}`,
          labelKey: 'nav.pos',
          permission: 'settings.view',
          ready: true,
        })),
      },
    ];
    act(() => root.render(withClient(<TopMenus role="super_admin" menus={menus} />)));
    act(() => button('app')?.click());
    const input = document.querySelector<HTMLInputElement>('[data-menu-search="app"]');
    if (!input) throw new Error('no search box');
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(input, 'zzz');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(document.querySelectorAll('[data-menu-item]')).toHaveLength(0);
    act(() => button('app')?.click());
    act(() => button('app')?.click());
    expect(document.querySelectorAll('[data-menu-item]')).toHaveLength(11);
    expect(document.querySelector<HTMLInputElement>('[data-menu-search="app"]')?.value).toBe('');
    act(() => button('app')?.click());
    act(() => button('sales')?.click());
    expect(document.querySelectorAll('[data-menu-item]')).toHaveLength(11);
  });

  it('menus.unbuilt-route-says-so-in-words: a tooltip is not a label', () => {
    const menus = [
      {
        key: 'sales' as const,
        labelKey: 'nav.group.sales',
        items: [
          { href: '/ghost', labelKey: 'nav.catalog', permission: 'sales.create', ready: false },
        ],
      },
    ];
    act(() => root.render(withClient(<TopMenus role="super_admin" menus={menus} />)));
    act(() => button('sales')?.click());
    expect(document.querySelector('[data-menu-soon]')?.textContent).toBe(t('menu.soon'));
  });

  it('menus.every-item-is-a-tab-stop: keyboard alone can walk the menu', () => {
    // jsdom does not move focus on Tab, so this proves the property Tab
    // depends on: every item is a link in the tab order and nothing is
    // hidden from it with tabIndex=-1.
    act(() => root.render(withClient(<TopMenus role="super_admin" />)));
    act(() => button('sales')?.click());
    const anchors = [...document.querySelectorAll<HTMLAnchorElement>('[data-menu-item]')];
    expect(anchors.length).toBeGreaterThan(0);
    for (const anchor of anchors) {
      expect(anchor.getAttribute('href')).toBeTruthy();
      expect(anchor.tabIndex).not.toBe(-1);
    }
  });

  it('menus.follow-the-language: the same menus, in English', () => {
    try {
      const arabic = t('nav.group.sales');
      act(() => root.render(withClient(<TopMenus role="super_admin" />)));
      const before = button('sales')?.textContent;
      setI18nLocale('en');
      const english = t('nav.group.sales');
      act(() => root.render(withClient(<TopMenus role="super_admin" />)));
      const after = button('sales')?.textContent;
      expect(before).toBe(arabic);
      expect(after).toBe(english);
      expect(after).not.toBe(before);
      // The same menus are offered, only the words changed: every menu that has routes is a
      // button, and a menu with no routes is a label. No section is route-less today - the staff
      // section gained its route with the employee page - so the label count is zero and the
      // button count is asserted against the menus the role can actually use.
      const withRoutes = menusForRole('super_admin').filter((menu) => !menu.inert);
      expect(document.querySelectorAll('[data-menu-button]')).toHaveLength(withRoutes.length);
      expect(document.querySelector('[data-menu-inert]')).toBeNull();
    } finally {
      setI18nLocale('ar');
    }
  });

  it('menus.narrow-screen-gets-one-list-with-every-destination', () => {
    act(() => root.render(withClient(<TopMenus role="super_admin" />)));
    const toggle = document.querySelector<HTMLButtonElement>('[data-top-menus-toggle]');
    if (!toggle) throw new Error('no narrow-screen toggle');
    expect(document.querySelector('[data-top-menus-mobile]')).toBeNull();
    act(() => toggle.click());
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
    const mobileHrefs = [...document.querySelectorAll('[data-mobile-item]')].map((a) =>
      a.getAttribute('href'),
    );
    const desktopHrefs = [
      '/',
      ...menusForRole('super_admin').flatMap((menu) => menu.items.map((item) => item.href)),
    ];
    expect([...mobileHrefs].sort()).toEqual([...desktopHrefs].sort());
    // Escape closes it, like every other menu here.
    act(() => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    });
    expect(document.querySelector('[data-top-menus-mobile]')).toBeNull();
  });

  it('menus.narrow-list-also-marks-an-unbuilt-route', () => {
    const menus = [
      {
        key: 'sales' as const,
        labelKey: 'nav.group.sales',
        items: [
          { href: '/ghost', labelKey: 'nav.catalog', permission: 'sales.create', ready: false },
          { href: '/pos', labelKey: 'nav.pos', permission: 'sales.create', ready: true },
        ],
      },
    ];
    act(() => root.render(withClient(<TopMenus role="super_admin" menus={menus} />)));
    act(() => document.querySelector<HTMLButtonElement>('[data-top-menus-toggle]')?.click());
    expect(document.querySelector('[data-mobile-item="/ghost"]')).toBeNull();
    expect(document.querySelector('[data-mobile-item-disabled="/ghost"]')).not.toBeNull();
    expect(document.querySelector('[data-mobile-item="/pos"]')).not.toBeNull();
  });

  it('menus.narrow-list-draws-an-inert-section-as-a-row, not a heading over nothing', () => {
    // THE RULE: a section the product has not built is DRAWN on the phone, dimmed, with the reason
    // on it - never a heading over an empty list, which reads as broken.
    //
    // WHAT CHANGED AND WHY THIS TEST READS DIFFERENTLY: the section it was written for,
    // «شئون عاملين», has a route now (the employee page), so there is no inert section left to
    // photograph. The rule is still measured - every group is drawn, a group with items draws its
    // list, and the inert row count equals the number of menus with no routes - so it keeps
    // biting the day a route-less section is added back.
    act(() => root.render(withClient(<TopMenus role="super_admin" />)));
    act(() => document.querySelector<HTMLButtonElement>('[data-top-menus-toggle]')?.click());

    const menus = menusForRole('super_admin');
    // Every section is drawn at this width, whether or not it has items.
    expect(document.querySelectorAll('[data-mobile-group]')).toHaveLength(menus.length);

    const routeLess = menus.filter((menu) => menu.inert);
    expect(document.querySelectorAll('[data-mobile-group-inert]')).toHaveLength(routeLess.length);
    for (const menu of menus.filter((m) => !m.inert)) {
      // A section with items draws a list of them; a heading over nothing is the defect.
      expect(
        document.querySelector(`[data-mobile-group="${menu.key}"] ul`),
        `${menu.key}: drawn with items but no list`,
      ).not.toBeNull();
    }

    // And a section with no route still says the reason, visibly, to a screen reader and on screen.
    // There is none today, so this half is asserted through the menus themselves rather than the
    // DOM: the day one exists, the two assertions above start counting it.
    expect(routeLess.every((menu) => menu.items.length === 0)).toBe(true);
  });

  it("menus.ctrl-click-ignores-the-setting: a modified click is the browser's", () => {
    act(() => root.render(withClient(<TopMenus role="super_admin" />)));
    act(() => button('sales')?.click());
    const item = document.querySelector('[data-menu-item]');
    if (!item) throw new Error('no item');
    const event = new MouseEvent('click', { bubbles: true, cancelable: true, metaKey: true });
    act(() => {
      item.dispatchEvent(event);
    });
    expect(event.defaultPrevented).toBe(false);
  });
});
