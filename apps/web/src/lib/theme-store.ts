'use client';

/**
 * The theme, live (plan item 12, round 3).
 *
 * lib/theme.ts holds the rules; this holds the running state. Two things the
 * plan asks for and this file owns:
 * - the mode follows the system while it is set to "system", without a reload;
 * - a manual choice beats the system, and it applies immediately.
 *
 * The first paint is not this file's job: the root layout reads the cookie and
 * puts `data-theme` on <html> before any JavaScript runs, which is what stops
 * the flash. This store only keeps the attribute in step afterwards.
 */
import { create } from 'zustand';

import {
  DEFAULT_THEME_MODE,
  parseThemeMode,
  readThemeMode,
  resolveTheme,
  systemPrefersDark,
  themeCookie,
  writeThemeMode,
  type ResolvedTheme,
  type ThemeMode,
} from './theme';

interface ThemeState {
  mode: ThemeMode;
  resolved: ResolvedTheme;
  /** Adopt the mode the server already rendered from the cookie. */
  init: (mode: ThemeMode) => void;
  /** A manual choice: persists on the device and beats the system. */
  setMode: (mode: ThemeMode) => void;
  /** The system changed under us; only matters while the mode is "system". */
  onSystemChange: (prefersDark: boolean) => void;
}

/** The system's preference right now, or "not dark" where there is no matchMedia. */
function prefersDarkNow(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false;
  return systemPrefersDark((query) => window.matchMedia(query));
}

function applyDocument(mode: ThemeMode, prefersDark: boolean): ResolvedTheme {
  const resolved = resolveTheme(mode, prefersDark);
  if (typeof document !== 'undefined') {
    document.documentElement.dataset.theme = resolved;
  }
  return resolved;
}

export const useTheme = create<ThemeState>((set, get) => ({
  mode: DEFAULT_THEME_MODE,
  resolved: 'light',

  init: (mode) => {
    set({ mode, resolved: applyDocument(mode, prefersDarkNow()) });
  },

  setMode: (mode) => {
    if (typeof window !== 'undefined') {
      writeThemeMode(window.localStorage, mode);
      document.cookie = themeCookie(mode);
    }
    set({ mode, resolved: applyDocument(mode, prefersDarkNow()) });
  },

  onSystemChange: (prefersDark) => {
    // No guard here on purpose: resolveTheme already ignores the system for an
    // explicit light or dark mode, so a manual choice cannot be moved by a
    // system change. A guard would be a second copy of that rule - and a
    // mutation proved it indistinguishable from not having one.
    set({ resolved: applyDocument(get().mode, prefersDark) });
  },
}));

/** The stored mode, for a client that has no server-rendered value. */
export function storedThemeMode(): ThemeMode {
  if (typeof window === 'undefined') return DEFAULT_THEME_MODE;
  return parseThemeMode(readThemeMode(window.localStorage));
}
