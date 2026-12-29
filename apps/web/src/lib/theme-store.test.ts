// @vitest-environment jsdom
/**
 * The theme at runtime (plan item 12, round 3).
 *
 * The plan's component test name for this item is theme.manual-overrides-system:
 * a manual choice must beat a system change. The other half - the system change
 * actually reaching the page while the mode is "system" - is what makes the
 * default useful, so both are proven here against a real document.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { THEME_COOKIE, THEME_STORAGE_KEY } from './theme';
import { storedThemeMode, useTheme } from './theme-store';

/** A controllable matchMedia, so the system can change mid-test. */
let prefersDark = false;
const listeners = new Set<(event: MediaQueryListEvent) => void>();

beforeEach(() => {
  prefersDark = false;
  listeners.clear();
  window.localStorage.clear();
  document.cookie = `${THEME_COOKIE}=; max-age=0; path=/`;
  delete document.documentElement.dataset.theme;
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query.includes('dark') ? prefersDark : false,
    media: query,
    addEventListener: (_: string, listener: (event: MediaQueryListEvent) => void) =>
      listeners.add(listener),
    removeEventListener: (_: string, listener: (event: MediaQueryListEvent) => void) =>
      listeners.delete(listener),
  }));
  useTheme.setState({ mode: 'system', resolved: 'light' });
});

describe('theme store', () => {
  it('theme.system-change-repaints-while-the-mode-follows-it', () => {
    useTheme.getState().init('system');
    expect(document.documentElement.dataset.theme).toBe('light');
    useTheme.getState().onSystemChange(true);
    expect(document.documentElement.dataset.theme).toBe('dark');
    useTheme.getState().onSystemChange(false);
    expect(document.documentElement.dataset.theme).toBe('light');
  });

  it('theme.manual-overrides-system: the system cannot move a chosen theme', () => {
    useTheme.getState().setMode('light');
    expect(document.documentElement.dataset.theme).toBe('light');
    useTheme.getState().onSystemChange(true);
    expect(useTheme.getState().mode).toBe('light');
    expect(document.documentElement.dataset.theme).toBe('light');

    useTheme.getState().setMode('dark');
    useTheme.getState().onSystemChange(false);
    expect(document.documentElement.dataset.theme).toBe('dark');
  });

  it('theme.a-choice-is-written-for-the-next-boot: storage and cookie together', () => {
    useTheme.getState().setMode('dark');
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark');
    expect(document.cookie).toContain(`${THEME_COOKIE}=dark`);
    expect(storedThemeMode()).toBe('dark');
  });

  it('theme.the-server-value-is-adopted-not-guessed', () => {
    // The cookie said dark, the server painted dark; init must not reset it to
    // the default before the first client frame.
    useTheme.getState().init('dark');
    expect(useTheme.getState().mode).toBe('dark');
    expect(document.documentElement.dataset.theme).toBe('dark');
  });
});
