'use client';

import { create } from 'zustand';

/**
 * How a navigation click behaves (plan item 6).
 *
 * The plan's default is a new tab, and the plan's own decision list keeps
 * application settings on the device for now (decision 1: the app runs on one
 * pharmacy machine, so a device setting is the right scope until it has to
 * sync). So this is a device preference, stored in localStorage, read once at
 * boot and mirrored in a store so a change takes effect immediately - the plan
 * asks for "يسري فورًا بلا إعادة تحميل" (applies at once, no reload), which a
 * value read at render time would not give.
 *
 * Three rules, each with a reason:
 * - default is a new tab. The plan says so for a new device, and it is the
 *   safer default: a new tab never destroys what is on screen.
 * - a stored value that is neither "new" nor "same" falls back to the default
 *   rather than to the smaller behaviour. A corrupted preference must not
 *   silently change how the app navigates.
 * - the setting is only ever read for a plain click. Ctrl/Cmd/middle click
 *   stays the browser's own (the plan's behaviour 2), so the rule is applied at
 *   the call site, not here.
 */

export const NAV_NEW_TAB_KEY = 'pharmaos.openNavInNewTab';

/** The two values the setting can hold. */
export type NavOpenMode = 'new-tab' | 'same-tab';

export const DEFAULT_NAV_OPEN_MODE: NavOpenMode = 'new-tab';

/** The slice of Storage this module needs, so it can be tested without a browser. */
export interface PrefStorage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

/** What the stored value means, or the default when it means nothing. */
export function parseNavOpenMode(raw: string | null | undefined): NavOpenMode {
  if (raw === 'new-tab' || raw === 'same-tab') return raw;
  return DEFAULT_NAV_OPEN_MODE;
}

export function readNavOpenMode(storage: PrefStorage | null | undefined): NavOpenMode {
  if (!storage) return DEFAULT_NAV_OPEN_MODE;
  try {
    return parseNavOpenMode(storage.getItem(NAV_NEW_TAB_KEY));
  } catch {
    // A storage that throws (private mode, quota, a blocked origin) is not a
    // reason to fail navigation: the default applies.
    return DEFAULT_NAV_OPEN_MODE;
  }
}

export function writeNavOpenMode(storage: PrefStorage | null | undefined, mode: NavOpenMode): void {
  if (!storage) return;
  try {
    storage.setItem(NAV_NEW_TAB_KEY, mode);
  } catch {
    // Losing the preference is survivable; breaking the click is not.
  }
}

/** The storage this app uses, or null where there is no window. */
export function browserStorage(): PrefStorage | null {
  return typeof window === 'undefined' ? null : window.localStorage;
}

interface NavPrefsState {
  mode: NavOpenMode;
  /** Persist and apply at once - the plan asks for no reload. */
  setMode: (mode: NavOpenMode) => void;
  /** Read the device's choice after mount (never during render: the server has none). */
  hydrate: () => void;
}

export const useNavPrefs = create<NavPrefsState>((set) => ({
  mode: DEFAULT_NAV_OPEN_MODE,
  setMode: (mode) => {
    writeNavOpenMode(browserStorage(), mode);
    set({ mode });
  },
  hydrate: () => set({ mode: readNavOpenMode(browserStorage()) }),
}));

/** The mode as the shell should act on it, hydrated on first client render. */
export function useNavOpenMode(): NavOpenMode {
  return useNavPrefs((state) => state.mode);
}
