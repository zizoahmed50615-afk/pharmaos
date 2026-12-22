'use client';

import { create } from 'zustand';

/**
 * Tab model for the app shell (plan item 3).
 *
 * Rules taken from the plan, in the order they matter:
 *  - One tab per href. Opening a screen that is already open activates it
 *    instead of adding a second tab.
 *  - The point of sale is a single tab. Opening /pos again never creates a
 *    second sale tab, because two tabs on one sale is how a sale gets lost.
 *  - A tab marked dirty (an unfinished sale) is never closed automatically.
 *  - The strip holds MAX_TABS and REFUSES a new tab at the limit. It used to evict the
 *    oldest clean, non-active tab to make room, which closed someone's screen without
 *    telling them. At the limit the + is disabled with its reason and the store says no;
 *    nothing is closed on the operator's behalf.
 *  - Closing the active tab activates the neighbour that was to its right in
 *    reading order (the previous tab), not the dashboard.
 */

// 15, his call at 12:59am, up from 10.
export const MAX_TABS = 15;
export const POS_HREF = '/pos';

/** Whether the strip is at its limit. One place decides, so the + and the store agree. */
export const atTabLimit = (count: number) => count >= MAX_TABS;

export interface TabState {
  /** Stable id; equal to the href because a screen has at most one tab. */
  id: string;
  href: string;
  titleKey: string;
  // The section (and so the colour) is derived from the href at render time by
  // sectionOf(), not stored here. A stored snapshot would keep a stale colour
  // after a screen moves section; the href is always current.
  /** True while the tab holds work that must not be thrown away. */
  dirty: boolean;
}

interface TabsStore {
  tabs: TabState[];
  activeId: string | null;
  /**
   * THE RECORD'S OWN NAME, per href, published by the page that holds the record (useTabTitle).
   *
   * Kept beside the tabs rather than on them, for two reasons. A page's effect runs before the
   * strip's when a record opens (children mount first), so a name published at mount would be lost
   * if the tab had to exist to receive it; keyed by href it waits for the tab. And a name is a fact
   * about the RECORD, not about the tab: closing and reopening the same customer shows the same name
   * without a second fetch, and two tabs cannot disagree about it.
   *
   * null (or absent) means the page is showing no record - still loading, erased, deleted - and the
   * strip falls back to the KIND of record, never to the id in the href.
   */
  names: Record<string, string | null>;
  /**
   * THE SHORT FACT THAT TELLS TWO SAME-NAMED RECORDS APART, per href - the last four digits of a
   * phone, a username. Published with the name and used ONLY when another open tab resolves to the
   * same name: two customers called «محمد أحمد» both open are the common case in a pharmacy, and a
   * tab named by its record then loses the one thing a tab is for. A lone tab never carries it.
   */
  hints: Record<string, string | null>;
  /**
   * Open a screen. A screen has at most one tab: opening an open screen activates it.
   *
   * `allowMultiple` is the one exception, and exactly one caller uses it - the strip's + control,
   * which opens an EMPTY launcher tab. It appends a suffix to the id so a second launcher tab is a
   * second tab rather than an activation of the first. With the flag absent or false every
   * behaviour in this store is unchanged, which is why the existing contract and its tests stand.
   */
  openTab: (input: { href: string; titleKey: string; allowMultiple?: boolean }) => string;
  /**
   * Open a screen IN PLACE of the active tab (plan item 6, the "same tab"
   * setting). Other tabs are untouched.
   */
  replaceActiveTab: (input: { href: string; titleKey: string }) => string;
  /**
   * Close a tab. A tab holding work (dirty) is refused unless the caller
   * passes `force` after asking its own operator: the strip's close control is
   * a two-step confirm for exactly that reason, and one stray tap on a phone
   * must not throw away a half-rung-up basket.
   */
  closeTab: (id: string, options?: { force?: boolean }) => void;
  activateTab: (id: string) => void;
  setDirty: (id: string, dirty: boolean) => void;
  /**
   * Name the tab for `href` after the record it shows, with an optional short hint used to tell two
   * same-named records apart. null withdraws the name (and the hint with it). Never opens a tab.
   */
  setTabName: (href: string, name: string | null, hint?: string | null) => void;
  reset: () => void;
}

const idOf = (href: string) => href;

/** Only the + uses this: a suffix that makes a repeated launcher tab a distinct tab. */
let tabSeq = 0;

export const useTabs = create<TabsStore>((set, get) => ({
  tabs: [],
  activeId: null,
  names: {},
  hints: {},

  openTab: ({ href, titleKey, allowMultiple = false }) => {
    // A second launcher tab gets its own id. Nothing else passes this flag, so one-tab-per-screen
    // holds everywhere it held before.
    const id = allowMultiple ? `${idOf(href)}#${(tabSeq += 1)}` : idOf(href);
    const { tabs, activeId } = get();

    const existing = tabs.find((tab) => tab.id === id);
    if (existing) {
      set({ activeId: existing.id });
      return existing.id;
    }

    // The point of sale is one tab, always. If it is already open the branch
    // above returned; reaching here means it is not, so a new one is fine.
    const next: TabState = { id, href, titleKey, dirty: false };

    // At the limit the store refuses. It does NOT evict: closing a screen the operator did
    // not close is a decision the system is not allowed to make on their behalf, and the
    // strip shows the reason (a disabled +) rather than a hole where a control was.
    if (tabs.length >= MAX_TABS) {
      return activeId ?? id;
    }

    set({ tabs: [...tabs, next], activeId: next.id });
    return next.id;
  },

  replaceActiveTab: ({ href, titleKey }) => {
    const id = idOf(href);
    const { tabs, activeId } = get();

    // A screen that is already open is activated, never duplicated (item 3's
    // one-tab-per-href rule survives the setting).
    const existing = tabs.find((tab) => tab.id === id);
    if (existing) {
      set({ activeId: existing.id });
      return existing.id;
    }

    const activeIndex = tabs.findIndex((tab) => tab.id === activeId);
    if (activeIndex === -1) return get().openTab({ href, titleKey });

    // Replacing a tab that holds an unfinished sale would throw the sale away.
    // The plan's own rule is that a dirty tab is never closed automatically,
    // and a navigation click is not the cashier saying "discard this sale", so
    // the screen opens beside it instead.
    if (tabs[activeIndex]?.dirty) return get().openTab({ href, titleKey });

    const next = [...tabs];
    next[activeIndex] = { id, href, titleKey, dirty: false };
    set({ tabs: next, activeId: id });
    return id;
  },

  closeTab: (id, options) => {
    const { tabs, activeId } = get();
    const index = tabs.findIndex((tab) => tab.id === id);
    if (index === -1) return;
    // The plan's rule is that a dirty tab is never closed automatically; this
    // is the same rule for the explicit close, so an accidental tap cannot do
    // what a navigation is already forbidden to do.
    if (tabs[index]?.dirty && !options?.force) return;

    const remaining = tabs.filter((tab) => tab.id !== id);
    if (activeId !== id) {
      set({ tabs: remaining });
      return;
    }
    const neighbour = remaining[Math.max(0, index - 1)] ?? remaining[0] ?? null;
    set({ tabs: remaining, activeId: neighbour ? neighbour.id : null });
  },

  activateTab: (id) => {
    if (get().tabs.some((tab) => tab.id === id)) set({ activeId: id });
  },

  setDirty: (id, dirty) => {
    set({ tabs: get().tabs.map((tab) => (tab.id === id ? { ...tab, dirty } : tab)) });
  },

  // A PAGE NAMES ITS TAB; IT CANNOT OPEN ONE. The href is the key the strip already resolves names
  // by, and an href with no tab simply keeps the name until that record is opened - which is the
  // behaviour a list row wants when it seeds the name of the record it is about to open.
  setTabName: (href, name, hint = null) => {
    const nextHint = name ? (hint ?? null) : null;
    if (get().names[href] === name && (get().hints[href] ?? null) === nextHint) return;
    set({
      names: { ...get().names, [href]: name },
      hints: { ...get().hints, [href]: nextHint },
    });
  },

  reset: () => set({ tabs: [], activeId: null, names: {}, hints: {} }),
}));
