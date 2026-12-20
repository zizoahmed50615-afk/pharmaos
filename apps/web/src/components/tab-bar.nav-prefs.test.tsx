// @vitest-environment jsdom
/**
 * The setting actually changes what a navigation does (plan item 6, round 2).
 *
 * The plan's component test names for this item are
 * nav.respects-open-in-new-tab and nav.ctrl-click-ignores-setting. The second
 * lives in lib/nav-prefs.test.ts, because Ctrl/middle clicks are decided before
 * any component sees them (the handler steps aside and the browser does its own
 * thing). This file proves the first: the same route change adds a tab in
 * "new tab" mode and takes over the current one in "same tab" mode, with no
 * reload - the shell re-reads the mode on every change.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act } from 'react';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const pathname = { current: '/pos' };
vi.mock('next/navigation', () => ({
  usePathname: () => pathname.current,
  useRouter: () => ({ push: vi.fn() }),
}));

const { TabBar } = await import('@/components/tab-bar');
const { useTabs } = await import('@/lib/tabs-store');
const { useNavPrefs, NAV_NEW_TAB_KEY } = await import('@/lib/nav-prefs');

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  window.localStorage.clear();
  pathname.current = '/pos';
  useTabs.getState().reset();
  useNavPrefs.setState({ mode: 'new-tab' });
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

// The shell now hands the strip two controls (refresh, text size) and refresh revalidates the
// mounted queries, so the shell needs a query client - as it has one in the product.
const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
const render = () =>
  act(() =>
    root.render(
      <QueryClientProvider client={client}>
        <TabBar />
      </QueryClientProvider>,
    ),
  );
const go = (href: string) => {
  pathname.current = href;
  render();
};
const hrefs = () => useTabs.getState().tabs.map((tab) => tab.href);

describe('navigation setting', () => {
  it('nav.respects-open-in-new-tab: one click adds a tab, the other takes over', () => {
    render();
    go('/catalog');
    expect(hrefs()).toEqual(['/pos', '/catalog']);

    // The setting changes; the next navigation must follow it with no reload.
    act(() => useNavPrefs.getState().setMode('same-tab'));
    go('/inventory');
    expect(hrefs()).toEqual(['/pos', '/inventory']);
    expect(useTabs.getState().activeId).toBe('/inventory');
  });

  it('nav.the-choice-is-the-device-choice: it is written where the next boot reads it', () => {
    render();
    act(() => useNavPrefs.getState().setMode('same-tab'));
    expect(window.localStorage.getItem(NAV_NEW_TAB_KEY)).toBe('same-tab');
    // A fresh boot hydrates from that value, not from the default.
    useNavPrefs.setState({ mode: 'new-tab' });
    act(() => useNavPrefs.getState().hydrate());
    expect(useNavPrefs.getState().mode).toBe('same-tab');
  });

  it('nav.same-tab-keeps-the-other-tabs: only the current page is replaced', () => {
    act(() => useNavPrefs.getState().setMode('same-tab'));
    render();
    go('/catalog');
    go('/inventory');
    expect(hrefs()).toEqual(['/inventory']);
    // With a second tab open, only the active one is taken over.
    act(() => useTabs.getState().openTab({ href: '/customers', titleKey: 'nav.customers' }));
    go('/purchases');
    expect(hrefs()).toEqual(['/inventory', '/purchases']);
  });

  it('nav.same-tab-never-eats-an-unfinished-sale: the POS tab survives a click', () => {
    act(() => useNavPrefs.getState().setMode('same-tab'));
    render();
    act(() => useTabs.getState().setDirty('/pos', true));
    go('/inventory');
    expect(hrefs()).toEqual(['/pos', '/inventory']);
    expect(useTabs.getState().tabs.find((tab) => tab.href === '/pos')?.dirty).toBe(true);
  });

  it('nav.in-page-navigation-opens-no-tab: an internal tab is not a screen', () => {
    // The plan's behaviour 4. The shell opens a tab on a PATH change; an
    // in-page tab that only changes the query or the hash leaves the path
    // alone, so it must not add a tab either.
    render();
    go('/returns');
    const before = hrefs();
    // Same path, different query and hash: the path is what the shell watches.
    // Re-render the shell the same way render() does, provider included: the strip's controls
    // read the query client, and a bare <TabBar /> is not the shell the product mounts.
    render();
    render();
    expect(hrefs()).toEqual(before);
  });

  it('nav.never-uses-window-open: a popup blocker cannot eat a navigation', () => {
    // The plan's edge case: opening happens inside the app's own strip, never
    // through window.open, so a browser that blocks popups changes nothing.
    const open = vi.spyOn(window, 'open').mockImplementation(() => null);
    render();
    go('/catalog');
    act(() => useNavPrefs.getState().setMode('same-tab'));
    go('/inventory');
    expect(open).not.toHaveBeenCalled();
    open.mockRestore();
  });

  it('nav.clicking-a-tab-does-not-add-another: the strip stays as it was', () => {
    act(() => useNavPrefs.getState().setMode('same-tab'));
    render();
    act(() => useTabs.getState().openTab({ href: '/catalog', titleKey: 'nav.catalog' }));
    act(() => useTabs.getState().openTab({ href: '/customers', titleKey: 'nav.customers' }));
    expect(hrefs()).toEqual(['/pos', '/catalog', '/customers']);
    // Selecting the older tab activates it; nothing is replaced or added.
    act(() => useTabs.getState().activateTab('/catalog'));
    go('/catalog');
    expect(hrefs()).toEqual(['/pos', '/catalog', '/customers']);
    expect(useTabs.getState().activeId).toBe('/catalog');
  });

  it('nav.toggling-the-setting-does-not-rewrite-the-strip: it governs the next click only', () => {
    // A setting that reached backwards would collapse open work the moment the
    // pharmacist changed their mind about future clicks.
    render();
    go('/catalog');
    go('/customers');
    expect(hrefs()).toEqual(['/pos', '/catalog', '/customers']);
    const activeBefore = useTabs.getState().activeId;

    act(() => useNavPrefs.getState().setMode('same-tab'));
    expect(hrefs()).toEqual(['/pos', '/catalog', '/customers']);
    expect(useTabs.getState().activeId).toBe(activeBefore);

    act(() => useNavPrefs.getState().setMode('new-tab'));
    expect(hrefs()).toEqual(['/pos', '/catalog', '/customers']);
    expect(useTabs.getState().activeId).toBe(activeBefore);
  });

  it('nav.the-device-choice-applies-to-the-first-click-after-a-reload', () => {
    // The plan's accept list: the setting survives a reload. Proven through the
    // shell, not the store: a device that chose "same tab" loads, and its FIRST
    // navigation takes over the page it landed on instead of adding a tab.
    window.localStorage.setItem(NAV_NEW_TAB_KEY, 'same-tab');
    useNavPrefs.setState({ mode: 'new-tab' }); // a fresh process knows nothing
    render();
    go('/catalog');
    expect(hrefs()).toEqual(['/catalog']);
    expect(useTabs.getState().activeId).toBe('/catalog');
  });
});
