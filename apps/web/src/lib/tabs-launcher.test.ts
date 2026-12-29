import { describe, expect, it } from 'vitest';

import { POS_HREF, useTabs } from '@/lib/tabs-store';

// The + control's acceptance test, as an assertion rather than a note: pressing it twice must give
// TWO tabs that BOTH read الرئيسية (his call at 12:41am, reversing the تبويب جديد label). If either
// reads anything else the label drifted, and if there is only one tab the flag did nothing and the
// + is a home button again. Everything else in the store keeps one tab per screen.
describe('launcher tabs', () => {
  it('opening a screen twice still activates the existing tab', () => {
    useTabs.getState().reset();
    const first = useTabs.getState().openTab({ href: '/inventory', titleKey: 'nav.inventory' });
    const second = useTabs.getState().openTab({ href: '/inventory', titleKey: 'nav.inventory' });
    expect(second).toBe(first);
    expect(useTabs.getState().tabs).toHaveLength(1);
  });

  it('the point of sale stays single even when asked twice', () => {
    useTabs.getState().reset();
    const first = useTabs.getState().openTab({ href: POS_HREF, titleKey: 'nav.pos' });
    const second = useTabs.getState().openTab({ href: POS_HREF, titleKey: 'nav.pos' });
    expect(second).toBe(first);
    expect(useTabs.getState().tabs.filter((tab) => tab.href === POS_HREF)).toHaveLength(1);
  });

  it('pressing + twice gives two tabs, both titled الرئيسية and each with its own id', () => {
    useTabs.getState().reset();
    useTabs.getState().openTab({ href: '/', titleKey: 'nav.home', allowMultiple: true });
    useTabs.getState().openTab({ href: '/', titleKey: 'nav.home', allowMultiple: true });
    const tabs = useTabs.getState().tabs;
    // Two tabs, and neither is named anything but الرئيسية.
    expect(tabs).toHaveLength(2);
    expect(tabs.map((tab) => tab.titleKey)).toEqual(['nav.home', 'nav.home']);
    expect(tabs.some((tab) => tab.titleKey === 'shell.new_tab')).toBe(false);
    // Distinct ids, which is what makes them two tabs rather than one selected twice.
    expect(new Set(tabs.map((tab) => tab.id)).size).toBe(2);
  });
});

// The wiring: an empty launcher tab is FILLED by navigating, and the home tab is never treated as
// one. Both cases are asserted because the second is the one that silently swallows a navigation.
import { openRouteTab } from '@/components/tab-bar';

describe('filling a launcher tab', () => {
  it('navigating from an empty launcher tab fills it instead of opening another', () => {
    useTabs.getState().reset();
    const launcher = useTabs.getState().openTab({
      href: '/',
      titleKey: 'nav.home',
      allowMultiple: true,
    });
    expect(launcher.startsWith('/#')).toBe(true);
    const before = useTabs.getState().tabs.length;
    openRouteTab('/inventory');
    const tabs = useTabs.getState().tabs;
    // Filled, not duplicated: the id becomes the new href, which is why empty-versus-filled is the
    // id and not a stored flag that could go stale.
    expect(tabs).toHaveLength(before);
    expect(tabs.some((tab) => tab.href === '/inventory')).toBe(true);
    expect(tabs.some((tab) => tab.id.startsWith('/#'))).toBe(false);
  });

  it('navigating from the ordinary home tab opens a tab, it does not fill home', () => {
    useTabs.getState().reset();
    const home = useTabs.getState().openTab({ href: '/', titleKey: 'nav.home' });
    openRouteTab('/inventory');
    const tabs = useTabs.getState().tabs;
    expect(tabs.find((tab) => tab.id === home)?.href).toBe('/');
    expect(tabs.some((tab) => tab.href === '/inventory')).toBe(true);
  });
});
