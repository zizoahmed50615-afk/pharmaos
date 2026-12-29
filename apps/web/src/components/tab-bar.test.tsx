/**
 * Tab strip: the shell's consumer of the tab store (plan item 3).
 *
 * Two layers, both headless. TabStrip takes its tabs as props, so the DOM it
 * produces for a given strip can be rendered and inspected. The functions that
 * do the wiring are called directly: a route opens its tab with its navigation
 * label, and selecting a tab activates it and navigates. Which tabs may exist
 * at all is decided in lib/tabs-store.ts and tested there.
 */

import { renderToStaticMarkup } from 'react-dom/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale } from '@/lib/i18n';
import { POS_HREF, type TabState, useTabs } from '@/lib/tabs-store';

const push = vi.fn();

vi.mock('next/navigation', () => ({
  usePathname: () => '/pos',
  useRouter: () => ({ push }),
}));

const { TabStrip, openRouteTab, selectTab, tabTitleKey } = await import('@/components/tab-bar');

const tab = (href: string, dirty = false, titleKey = tabTitleKey(href)): TabState => ({
  id: href,
  href,
  titleKey,
  dirty,
});

const strip = (tabs: TabState[], activeId: string | null) =>
  renderToStaticMarkup(
    <TabStrip tabs={tabs} activeId={activeId} onSelect={() => {}} onClose={() => {}} />,
  );

const state = () => useTabs.getState();

describe('tab bar', () => {
  beforeEach(() => {
    setI18nLocale('en');
    state().reset();
    push.mockClear();
  });

  it('tabs.route-opens-its-tab: a route opens one tab carrying its navigation label', () => {
    expect(tabTitleKey(POS_HREF)).toBe('nav.pos');
    openRouteTab(POS_HREF);
    expect(state().tabs).toHaveLength(1);
    expect(state().tabs[0]).toMatchObject({ href: POS_HREF, titleKey: 'nav.pos' });
    expect(state().activeId).toBe(POS_HREF);
  });

  it('tabs.route-without-a-label-shows-its-path: an unknown route is not rendered as a raw key', () => {
    openRouteTab('/not-a-screen');
    expect(state().tabs[0]?.titleKey).toBe('');
    expect(strip([tab('/not-a-screen')], '/not-a-screen')).toContain('/not-a-screen');
  });

  it('tabs.bar-draws-the-strip: every open tab is a tab, and only the active one is selected', () => {
    const tabs = [tab(POS_HREF), tab('/prescriptions')];
    const markup = strip(tabs, '/prescriptions');

    // Semantics changed on purpose: the strip is route navigation with no
    // tabpanel anywhere, so it is a nav with aria-current, not an ARIA tablist.
    expect(markup).toMatch(/<nav[^>]*aria-label="Tabs"/);
    expect(markup).toContain('data-tab="/pos"');
    expect(markup).toContain('data-tab="/prescriptions"');
    expect(markup).toContain('Point of Sale');
    expect(markup).toContain('Prescriptions');
    expect(markup.match(/aria-current="page"/g)).toHaveLength(1);
    expect(markup).toMatch(/data-tab="\/prescriptions"[^>]*aria-current="page"/);
  });

  it('tabs.dirty-tab-is-marked: a tab holding an unfinished sale is drawn as dirty', () => {
    expect(strip([tab(POS_HREF, true)], POS_HREF)).toContain('data-dirty="true"');
    expect(strip([tab(POS_HREF, false)], POS_HREF)).not.toContain('data-dirty');
  });

  it('tabs.empty-strip-is-not-drawn: with no tabs open the shell renders nothing', () => {
    expect(strip([], null)).toBe('');
  });

  it('tabs.select-switches-and-navigates: picking a tab activates it and goes to its screen', () => {
    openRouteTab(POS_HREF);
    openRouteTab('/prescriptions');
    selectTab(POS_HREF, push);
    expect(state().activeId).toBe(POS_HREF);
    expect(push).toHaveBeenCalledWith(POS_HREF);
  });
});

describe('tab strip: selecting a tab', () => {
  it('tabs.select-makes-it-active-and-navigates-once: the contract, not the order', () => {
    useTabs.getState().reset();
    const id = useTabs.getState().openTab({ href: '/inventory', titleKey: 'nav.inventory' });
    const navigated: string[] = [];
    selectTab(id, (href) => navigated.push(href));
    expect(useTabs.getState().activeId).toBe(id);
    expect(navigated).toEqual(['/inventory']);
  });

  it('tabs.strip-is-hidden-below-md: the tab strip is a desktop control', () => {
    // The user's decision, 16 Dec: below md the strip is hidden. A clipped
    // 226px window onto a scrolling row with a close control on the current
    // tab is a hazard on a phone, not a tab bar.
    const markup = strip([tab('/pos')], '/pos');
    // The hidden/md:flex pair now lives on the strip's FRAME, not on the scrolling nav: the frame
    // is what holds the pinned controls, so it is the thing that must be absent below md. The nav
    // inside it carries the scroll and nothing about breakpoints.
    // Two elements carry a border-b now: the compact chip below md, and the strip's frame
    // from md up. The invariant is unchanged - the full strip is a desktop control - and
    // the chip is asserted to be the narrow one, so neither can drift into the other's width.
    const frames = markup.match(/<div[^>]*border-b[^>]*>/g) ?? [];
    const frame = frames.find((tag) => tag.includes('md:flex')) ?? '';
    expect(frame).toContain('hidden');
    // 18 Dec: the compact chip below md is GONE. It was a 41px row of its own between the
    // top bar and the page, holding the open document's name (which the page states again
    // 40px below it) and a + that opened a tab no phone screen could then show. Measured on
    // the real catalogue at 390 it pushed the page's title and first control down 41px.
    expect(markup).not.toContain('data-tab-compact');
    const scroll = markup.match(/<nav[^>]*data-tab-scroll[^>]*>/)?.[0] ?? '';
    // A bare `hidden` token, not the substring: the nav legitimately hides its own scrollbar with
    // [&::-webkit-scrollbar]:hidden, and a substring check would call that a hidden strip.
    expect(scroll).not.toMatch(/\shidden(\s|")/);
    expect(scroll).not.toContain('md:flex');
  });

  it('tabs.dirty-tab-close-arms-before-it-closes: the close control starts unarmed', () => {
    // The dirty tab is not the one on screen here, so the arming rule is proved on
    // a tab the operator is not working in.
    const markup = strip([tab('/dashboard'), tab('/pos', true)], '/dashboard');
    // Unarmed, the control is the plain close with the plain label and no
    // confirm flag; arming happens on the first tap, in the DOM.
    expect(markup).toContain('aria-label="Close tab"');
    expect(markup).not.toContain('data-confirming');
    // And the tab that is on screen carries one too, which is the opposite of what
    // this asserted until 17 Dec 2026: his answer on the resting frames -
    // «التابات كويس بس مفيش علامة × الإغلاق التابة» - is that every chip has a close. The safety the old rule got
    // from hiding it comes from the confirmation dialog now.
    const activeChip = markup.slice(markup.indexOf('data-tab-active="true"'));
    expect(activeChip.slice(0, activeChip.indexOf('data-tab-chip')).includes('Close tab')).toBe(
      true,
    );
  });
});
