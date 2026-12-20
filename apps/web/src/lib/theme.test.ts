/**
 * The theme rules, before anything paints (plan item 12, round 1).
 *
 * The plan's unit test name for this item is theme.default-follows-system; the
 * other rules here are the ones that decide what a reload looks like: a manual
 * choice beats the system, a corrupted value is not a dark page, and the cookie
 * the server reads says the same thing as the device's stored choice.
 */
import { describe, expect, it } from 'vitest';

import {
  DEFAULT_THEME_MODE,
  THEME_COOKIE,
  THEME_STORAGE_KEY,
  parseThemeMode,
  readThemeMode,
  resolveTheme,
  systemPrefersDark,
  themeCookie,
  themeModeFromCookieHeader,
  writeThemeMode,
  type ThemeStorage,
} from './theme';

const memoryStorage = (initial: Record<string, string> = {}) => {
  const data = new Map(Object.entries(initial));
  const storage: ThemeStorage = {
    getItem: (key) => data.get(key) ?? null,
    setItem: (key, value) => {
      data.set(key, value);
    },
  };
  return { storage, data };
};

describe('theme', () => {
  it('theme.default-follows-system: a device that never chose follows the system', () => {
    expect(DEFAULT_THEME_MODE).toBe('system');
    expect(readThemeMode(memoryStorage().storage)).toBe('system');
    expect(resolveTheme('system', true)).toBe('dark');
    expect(resolveTheme('system', false)).toBe('light');
  });

  it('theme.manual-overrides-system: the choice wins over the system, both ways', () => {
    expect(resolveTheme('light', true)).toBe('light');
    expect(resolveTheme('dark', false)).toBe('dark');
    const { storage, data } = memoryStorage();
    writeThemeMode(storage, 'dark');
    expect(data.get(THEME_STORAGE_KEY)).toBe('dark');
    expect(readThemeMode(storage)).toBe('dark');
  });

  it('theme.a-corrupted-value-is-not-a-dark-page: it falls back to the default', () => {
    expect(parseThemeMode('true')).toBe('system');
    expect(parseThemeMode('')).toBe('system');
    expect(readThemeMode(memoryStorage({ [THEME_STORAGE_KEY]: 'midnight' }).storage)).toBe(
      'system',
    );
  });

  it('theme.the-server-cookie-says-what-the-device-chose: no flash on load', () => {
    // The server reads the cookie on the first request, so the first HTML is
    // already painted in the right theme.
    expect(themeCookie('dark')).toContain(`${THEME_COOKIE}=dark`);
    expect(themeModeFromCookieHeader(`${THEME_COOKIE}=dark; other=1`)).toBe('dark');
    expect(themeModeFromCookieHeader('other=1')).toBe('system');
    expect(themeModeFromCookieHeader(null)).toBe('system');
    expect(themeModeFromCookieHeader(`${THEME_COOKIE}=nonsense`)).toBe('system');
  });

  it('theme.system-preference-is-read-not-guessed', () => {
    expect(systemPrefersDark(() => ({ matches: true }))).toBe(true);
    expect(systemPrefersDark(() => ({ matches: false }))).toBe(false);
    // No matchMedia (server render) is "not dark", never a crash.
    expect(systemPrefersDark(() => null)).toBe(false);
  });

  it('theme.a-storage-that-throws-does-not-break-the-page', () => {
    const throwing: ThemeStorage = {
      getItem: () => {
        throw new Error('blocked');
      },
      setItem: () => {
        throw new Error('blocked');
      },
    };
    expect(readThemeMode(throwing)).toBe('system');
    expect(() => writeThemeMode(throwing, 'dark')).not.toThrow();
  });
});
