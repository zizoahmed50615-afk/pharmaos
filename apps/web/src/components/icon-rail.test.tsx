// @vitest-environment jsdom
/**
 * The icon rail in a real DOM (plan item 8, round 2).
 *
 * The plan's accept list is the test list: every icon opens its screen, the
 * order is the same in every session, the rail does not show in fullscreen.
 * Its edge cases add: no gap where an icon was hidden, one-line labels with the
 * full name on hover, and a narrow layout that is the same six icons.
 *
 * What jsdom cannot show: the 768px breakpoint is CSS, so the narrow layout is
 * proven by its classes and by the same six items, not by a rendered phone.
 */
import { act } from 'react';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { PERMISSIONS, setEffectivePermissions, systemRoleHasPermission } from '@pharmaos/shared';
import { setI18nLocale, t } from '@/lib/i18n';
import { RAIL_MAX, RAIL_SLOTS } from '@/lib/rail-items';

const pathname = { current: '/' };
vi.mock('next/navigation', () => ({ usePathname: () => pathname.current }));
// The rail carries the unread count now that the bell left the top bar, so it
// reads the counter endpoint.
vi.mock('@/lib/api', () => ({ getUnreadCount: async () => ({ unread: 0 }) }));

const { IconRail, railActiveHref, TILL_HREFS } = await import('./icon-rail');

let container: HTMLDivElement;
let root: Root;

/**
 * THE RAIL GATES ON THE SERVER'S PERMISSION SET, not on the role code (hasPermission ignores the code now), so a
 * test that renders a role has to fill the set the way the shell does. Derived from the static matrix, which is
 * still the record of which role may do what.
 */
const permissionsFor = (role: string) => {
  setEffectivePermissions(
    Object.keys(PERMISSIONS).filter((code) => systemRoleHasPermission(role, code)),
  );
};

beforeEach(() => {
  setI18nLocale('ar');
  permissionsFor('super_admin');
  pathname.current = '/';
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

const render = (role: string | null = 'super_admin') => {
  // The rendered role decides the permission set, exactly as the shell does: a test that renders a viewer must
  // give the module a viewer's set, or it proves nothing about a viewer.
  permissionsFor(role ?? '');
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  act(() =>
    root.render(
      <QueryClientProvider client={client}>
        <IconRail role={role} />
      </QueryClientProvider>,
    ),
  );
};

const items = () => [...container.querySelectorAll('[data-rail-item]')];
/** The live slots only: a slot with no screen behind it is not a link. */
const LIVE = RAIL_SLOTS.filter((slot) => slot.kind === 'route').map((slot) => slot.href);
const soon = () => [...container.querySelectorAll('[data-rail-soon]')];

describe('icon rail', () => {
  it('rail.opens-screen: every icon is a link to its own route, in the plan order', () => {
    render();
    // The rail is his twelve: live slots are links, the route-less four are
    // drawn and disabled, in his order.
    //
    // REVERSED AND REVERSED BACK, 19 Dec 2026. The four route-less slots were taken out of the rail on the
    // argument that a nav item nobody can use does not belong in nav, and put back the same evening: the
    // owner drew twelve (mock-up of 16 Dec) and ruled that drawing them disabled beats hiding them, because
    // a rail that silently drops four reads as the shell ignoring his design. A recorded owner decision
    // outranks a general principle, and this test is where that decision is written as something a person
    // can fail. The slots stay inert - dimmed, aria-disabled, not a focus stop - and their title is not the
    // only copy of the reason: «قريباً» is in the accessible name and in an sr-only span.
    const rendered = [...container.querySelectorAll('[data-rail-item],[data-rail-soon]')];
    expect(rendered.length).toBe(RAIL_MAX);
    expect(items().map((a) => a.getAttribute('href'))).toEqual(LIVE);
  });

  it('rail.every-icon-carries-its-name: no printed label, a name on the icon', () => {
    // His drawing has no text in the rail at all. The name a person needs is the
    // hover title; the name a screen reader needs is the accessible name. Both
    // are the same string, and neither is a printed label - a column of words is
    // the sidebar he rejected.
    render();
    for (const anchor of items()) {
      expect(anchor.textContent?.trim()).toBe('');
      const title = anchor.getAttribute('title');
      expect(title, anchor.getAttribute('href') ?? '').toBeTruthy();
      expect(anchor.getAttribute('aria-label')).toBe(title);
    }
    // The disabled slots carry the same contract, with one difference that is the point of them: nothing is
    // PRINTED in the rail, and «قريباً» is carried for a screen reader by an sr-only span and the accessible
    // name. So the assertion is about visible text, not about textContent - an sr-only copy is text without
    // being a printed label, and a test that refuses it would push the reason back into the title, which is
    // the hover-only affordance this whole family of guards exists to stop.
    for (const slot of soon()) {
      const visible = (slot.textContent ?? '').replace(
        (slot.querySelector('.sr-only')?.textContent ?? '\u0000').trim(),
        '',
      );
      expect(visible.trim()).toBe('');
      expect(slot.getAttribute('title')).toBeTruthy();
      expect(slot.getAttribute('aria-label')).toBe(slot.getAttribute('title'));
      expect(slot.querySelector('.sr-only')?.textContent?.trim()).toBeTruthy();
    }
  });

  it('rail.active-icon-wears-its-section-colour: the same tone the tabs use', () => {
    pathname.current = '/pos';
    render();
    const active = container.querySelector('[data-rail-item="/pos"]');
    expect(active?.getAttribute('aria-current')).toBe('page');
    expect(active?.getAttribute('style') ?? '').toContain('--tab-tone-');
    // Exactly one icon is current.
    expect(container.querySelectorAll('[aria-current="page"]')).toHaveLength(1);
  });

  it('rail.hidden-icon-leaves-no-gap: a viewer has fewer icons, not blanks', () => {
    render('viewer');
    const shown = items().map((a) => a.getAttribute('href'));
    expect(shown).not.toContain('/pos');
    expect(shown).toEqual(LIVE.filter((href) => shown.includes(href)));
    expect(container.querySelector('[data-rail-item=""]')).toBeNull();
  });

  it('rail.does-not-show-in-fullscreen: a fullscreen sale has no chrome', () => {
    render();
    expect(items().length).toBeGreaterThan(0);
    const doc = document as Document & { fullscreenElement: Element | null };
    act(() => {
      Object.defineProperty(document, 'fullscreenElement', {
        configurable: true,
        get: () => document.body,
      });
      document.dispatchEvent(new Event('fullscreenchange'));
    });
    expect(container.querySelector('[data-icon-rail]')).toBeNull();
    act(() => {
      Object.defineProperty(document, 'fullscreenElement', {
        configurable: true,
        get: () => null,
      });
      document.dispatchEvent(new Event('fullscreenchange'));
    });
    expect(items()).toHaveLength(LIVE.length);
    void doc;
  });

  it('rail.narrow-screen-hands-over-to-the-drawer: no bottom bar', () => {
    // His drawing has no bottom bar, and two navigation surfaces on a 390px
    // screen is one too many: under md the rail is not drawn, and the top bar's
    // drawer is the navigation there.
    render();
    const rail = container.querySelector('[data-icon-rail]');
    const classes = rail?.className ?? '';
    expect(classes).toContain('hidden');
    expect(classes).toContain('md:flex');
    expect(classes).not.toContain('max-md:flex-row');
    expect(items()).toHaveLength(LIVE.length);
    // A short screen scrolls the rail inside itself.
    expect(classes).toContain('overflow-y-auto');
  });

  it('rail.keeps-every-destination-on-the-sale-screen: twelve, not three', () => {
    // REVERSED 17 Dec 2026 on his word: «اه رجعهم كاملين» - bring them back
    // complete. ce2e923 had the rail recede to the till's three destinations on /pos
    // because the sale is one page the cashier does not leave; he decided the receding
    // shell made the product feel smaller and hid navigation he uses, so the rail shows
    // every item the role allows on every screen. This test asserted the opposite and is
    // now the regression check against a route condition creeping back in.
    pathname.current = '/pos';
    render();
    const hrefs = items().map((item) => item.getAttribute('data-rail-item'));
    expect(hrefs).toHaveLength(LIVE.length);
    // TILL_HREFS is still the till's own set, so the sale screen must at least contain
    // it - and now it contains everything else too.
    for (const href of TILL_HREFS) expect(hrefs).toContain(href);
    act(() => root.unmount());
    container.remove();
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
    pathname.current = '/inventory';
    render();
    expect(items().length).toBe(LIVE.length);
  });

  it('rail.no-role-no-rail: an empty rail is not drawn at all', () => {
    render(null);
    expect(container.querySelector('[data-icon-rail]')).toBeNull();
  });

  it('rail.active-route-is-the-deepest-match: /catalog/trust keeps the catalog icon lit', () => {
    expect(railActiveHref('/catalog/trust', ['/catalog', '/pos'])).toBe('/catalog');
    expect(railActiveHref('/pos', ['/catalog', '/pos'])).toBe('/pos');
    expect(railActiveHref('/pos-anything', ['/catalog', '/pos'])).toBeNull();
    // None of the rail's six nests inside another today, so the longest-match
    // rule is proven on a synthetic overlapping pair: without it, whichever
    // href happened to be listed last would win.
    expect(railActiveHref('/catalog/trust/x', ['/catalog', '/catalog/trust'])).toBe(
      '/catalog/trust',
    );
    expect(railActiveHref('/catalog/trust/x', ['/catalog/trust', '/catalog'])).toBe(
      '/catalog/trust',
    );
    expect(railActiveHref('/', ['/catalog'])).toBeNull();
  });

  it('rail.labels-follow-the-language: the same rail in English', () => {
    try {
      const arabicLabel = t('nav.dashboard');
      render();
      const arabic = items()[0]?.getAttribute('title');
      setI18nLocale('en');
      const englishLabel = t('nav.dashboard');
      render();
      const english = items()[0]?.getAttribute('title');
      expect(arabic).toBe(arabicLabel);
      expect(english).toBe(englishLabel);
      expect(english).not.toBe(arabic);
    } finally {
      setI18nLocale('ar');
    }
  });

  it('rail.keyboard-alone: every icon is in the tab order and can take focus', () => {
    render();
    const anchors = items() as HTMLAnchorElement[];
    for (const anchor of anchors) {
      expect(anchor.getAttribute('href')).toBeTruthy();
      expect(anchor.tabIndex).not.toBe(-1);
      act(() => anchor.focus());
      expect(document.activeElement).toBe(anchor);
    }
    // A keyboard user must be able to see where they are.
    expect(anchors[0]?.className).toContain('focus-visible:outline');
  });

  it('rail.uses-logical-directions-only: one rail, both languages', () => {
    // An RTL-first app cannot afford left/right classes in the shell: the rail
    // must sit on the start edge in Arabic and the start edge in English
    // without a second rule, so only logical utilities are allowed.
    render();
    const classes = (container.querySelector('[data-icon-rail]')?.className ?? '').split(/\s+/);
    const physical = classes.filter(
      (name) =>
        /(^|:)(border|ps|pe|ms|me)?-(l|r)(-|$)/.test(name) &&
        !name.includes('-e') &&
        !name.includes('-s'),
    );
    expect(physical).toEqual([]);
    expect(container.querySelector('[data-icon-rail]')?.className).toContain('border-e');
  });

  it('rail.reads-as-a-list-of-his-twelve: the shape a screen reader announces', () => {
    // Any screen but the sale: /pos is the one place the rail recedes, which
    // the next test owns. His twelve are the shell, and the shell is what this
    // test is about.
    pathname.current = '/inventory';
    render();
    const nav = container.querySelector('[data-icon-rail]');
    expect(nav?.tagName).toBe('NAV');
    expect(nav?.getAttribute('aria-label')).toBe(t('rail.label'));
    const lists = nav?.querySelectorAll('ul') ?? [];
    expect(lists).toHaveLength(1);
    expect(lists[0]?.querySelectorAll('li')).toHaveLength(RAIL_MAX);
    // The icon is decoration: the label is the text, so it must not be
    // announced twice.
    expect(nav?.querySelector('svg')?.getAttribute('aria-hidden')).not.toBeNull();
    // One item, the current screen, is marked as the current page.
    expect(nav?.querySelectorAll('[aria-current="page"]')).toHaveLength(1);
  });

  it('rail.a-deeper-screen-keeps-its-icon-lit: a nested route lights its parent', () => {
    // None of his twelve nests today (his rail is eight live screens, none of
    // them a parent), so the rule is proven on the resolver with a pair that
    // does: without the longest-match rule the icon would go blank on a nested
    // screen, which is the bug this guards.
    expect(railActiveHref('/settings/branches', ['/settings', '/pos'])).toBe('/settings');
    expect(railActiveHref('/catalog/trust', ['/catalog', '/catalog/trust'])).toBe('/catalog/trust');
    // And on the rail itself: no route is nested, so nothing goes blank on a
    // path the rail does not own - the active icon is simply absent.
    pathname.current = '/settings/branches';
    render();
    expect(container.querySelectorAll('[aria-current="page"]')).toHaveLength(0);
  });

  it('rail.ctrl-click-ignores-the-setting: the browser keeps its own gesture', () => {
    // The plan's behaviour 2. Nothing here calls preventDefault on a modified
    // click, so the browser opens its own tab and the app's setting is not
    // consulted. That is the rule, proven where the clicks happen.
    render();
    const anchor = items()[0];
    if (!anchor) throw new Error('no rail item');
    const event = new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true });
    act(() => {
      anchor.dispatchEvent(event);
    });
    expect(event.defaultPrevented).toBe(false);
    expect(anchor.getAttribute('href')).toBeTruthy();
  });
});
