import { beforeEach, describe, expect, it } from 'vitest';

import { MAX_TABS, POS_HREF, atTabLimit, useTabs } from './tabs-store';

const open = (href: string, titleKey = href) => useTabs.getState().openTab({ href, titleKey });

const state = () => useTabs.getState();

describe('tabs store', () => {
  beforeEach(() => {
    state().reset();
  });

  it('tabs.open-existing-activates: opening an open screen does not add a second tab', () => {
    const first = open('/catalog');
    open('/inventory');
    expect(state().tabs).toHaveLength(2);

    const again = open('/catalog');
    expect(again).toBe(first);
    expect(state().tabs).toHaveLength(2);
    expect(state().activeId).toBe(first);
  });

  it('tabs.pos-single: the point of sale never opens a second tab', () => {
    open(POS_HREF);
    open('/prescriptions');
    open(POS_HREF);

    expect(state().tabs.filter((tab) => tab.href === POS_HREF)).toHaveLength(1);
    expect(state().activeId).toBe(POS_HREF);
  });

  it('tabs.close-returns-previous: closing the active tab activates its neighbour, not the dashboard', () => {
    open('/');
    open('/catalog');
    open('/inventory');

    state().closeTab('/inventory');
    expect(state().activeId).toBe('/catalog');
  });

  it('tabs.close-inactive-keeps-active: closing another tab leaves the active one alone', () => {
    open('/catalog');
    open('/inventory');

    state().closeTab('/catalog');
    expect(state().activeId).toBe('/inventory');
    expect(state().tabs.map((tab) => tab.href)).toEqual(['/inventory']);
  });

  // THE CONTRACT CHANGED HERE, deliberately, and these tests are its record. The store used to
  // evict the oldest clean, non-active tab at the limit; it now refuses and closes nothing. The
  // tests that asserted eviction were rewritten to assert the refusal rather than deleted, because
  // the defect they exist to catch - a strip that closes a screen the operator did not close - is
  // the same defect seen from the other side.
  it('tabs.limit-refuses-instead-of-evicting: nothing is closed to make room', () => {
    for (let i = 0; i < MAX_TABS; i += 1) open(`/screen-${i}`);
    expect(state().tabs).toHaveLength(MAX_TABS);
    const before = state().tabs.map((tab) => tab.href);
    const activeBefore = state().activeId;

    open('/screen-new');
    expect(state().tabs.map((tab) => tab.href)).toEqual(before);
    expect(state().tabs.map((tab) => tab.href)).toContain('/screen-0');
    expect(state().tabs.map((tab) => tab.href)).not.toContain('/screen-new');
    expect(state().activeId).toBe(activeBefore);
  });

  it('tabs.dirty-tab-is-untouched-at-the-limit: an unfinished sale survives the refusal', () => {
    open('/catalog');
    state().setDirty('/catalog', true);
    for (let i = 0; i < MAX_TABS - 1; i += 1) open(`/screen-${i}`);

    open('/screen-new');
    expect(state().tabs.map((tab) => tab.href)).toContain('/catalog');
    expect(state().tabs.map((tab) => tab.href)).not.toContain('/screen-new');
  });

  it('tabs.pos-tab-is-untouched-at-the-limit: the sale stays open', () => {
    open(POS_HREF);
    for (let i = 0; i < MAX_TABS - 1; i += 1) open(`/screen-${i}`);

    open('/screen-new');
    expect(state().tabs.map((tab) => tab.href)).toContain(POS_HREF);
    expect(state().tabs.map((tab) => tab.href)).not.toContain('/screen-new');
  });

  it('tabs.limit-is-a-predicate: the strip and the store read the same number', () => {
    expect(atTabLimit(MAX_TABS - 1)).toBe(false);
    expect(atTabLimit(MAX_TABS)).toBe(true);
    expect(atTabLimit(MAX_TABS + 1)).toBe(true);
  });

  it('tabs.activate-missing-is-noop: activating an unknown id changes nothing', () => {
    open('/catalog');
    const before = state().activeId;
    state().activateTab('/nope');
    expect(state().activeId).toBe(before);
  });

  it('tabs.same-tab-mode-replaces-in-place: the page becomes the new screen', () => {
    const store = useTabs.getState();
    store.openTab({ href: '/pos', titleKey: 'nav.pos' });
    store.openTab({ href: '/catalog', titleKey: 'nav.catalog' });
    // Active is /catalog; a navigation in "same tab" mode takes its place.
    useTabs.getState().replaceActiveTab({ href: '/inventory', titleKey: 'nav.inventory' });
    const state = useTabs.getState();
    expect(state.tabs.map((tab) => tab.href)).toEqual(['/pos', '/inventory']);
    expect(state.activeId).toBe('/inventory');
  });

  it('tabs.same-tab-mode-never-replaces-a-dirty-tab: the sale survives', () => {
    const store = useTabs.getState();
    store.openTab({ href: '/pos', titleKey: 'nav.pos' });
    useTabs.getState().setDirty('/pos', true);
    useTabs.getState().replaceActiveTab({ href: '/inventory', titleKey: 'nav.inventory' });
    const state = useTabs.getState();
    // The dirty POS tab is still there with its sale, and the new screen
    // opened beside it rather than on top of it.
    expect(state.tabs.map((tab) => tab.href)).toEqual(['/pos', '/inventory']);
    expect(state.tabs.find((tab) => tab.href === '/pos')?.dirty).toBe(true);
  });

  it('tabs.same-tab-mode-activates-an-open-screen: no second copy', () => {
    const store = useTabs.getState();
    store.openTab({ href: '/pos', titleKey: 'nav.pos' });
    store.openTab({ href: '/catalog', titleKey: 'nav.catalog' });
    useTabs.getState().replaceActiveTab({ href: '/pos', titleKey: 'nav.pos' });
    const state = useTabs.getState();
    expect(state.tabs.map((tab) => tab.href)).toEqual(['/pos', '/catalog']);
    expect(state.activeId).toBe('/pos');
  });

  it('tabs.close-refuses-a-tab-holding-work: one tap cannot destroy a sale', () => {
    const store = useTabs.getState();
    store.openTab({ href: '/pos', titleKey: 'nav.pos' });
    store.openTab({ href: '/catalog', titleKey: 'nav.catalog' });
    useTabs.getState().setDirty('/pos', true);
    useTabs.getState().closeTab('/pos');
    // Refused: the dirty tab is still there, sale intact.
    expect(useTabs.getState().tabs.map((tab) => tab.href)).toEqual(['/pos', '/catalog']);
  });

  it('tabs.close-forces-a-dirty-tab-once-confirmed: the second tap closes it', () => {
    const store = useTabs.getState();
    store.openTab({ href: '/pos', titleKey: 'nav.pos' });
    store.openTab({ href: '/catalog', titleKey: 'nav.catalog' });
    useTabs.getState().setDirty('/pos', true);
    useTabs.getState().closeTab('/pos', { force: true });
    expect(useTabs.getState().tabs.map((tab) => tab.href)).toEqual(['/catalog']);
  });
});
