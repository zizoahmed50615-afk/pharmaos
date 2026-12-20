/**
 * The app's theme choice (plan item 12).
 *
 * The plan's model is three values on the device - light, dark, follow the
 * system - and its rules are:
 * - the default follows the system, and it changes with it without a reload;
 * - a manual choice beats the system and is remembered on the device;
 * - the mode is read from a cookie before the first paint, so a reload does not
 *   flash the wrong theme.
 *
 * Two stores, deliberately: localStorage carries the choice, the cookie carries
 * the same value so the server can render the right `data-theme` on the very
 * first HTML. A device that has never chosen has no cookie and no stored value,
 * and then the system decides.
 *
 * Everything here is pure: the storage, the cookie jar and the system preference
 * are passed in, so the rules are testable without a browser.
 */

export const THEME_COOKIE = 'pharmaos_theme';
export const THEME_STORAGE_KEY = 'pharmaos.theme';

export const THEME_MODES = ['light', 'dark', 'system'] as const;
export type ThemeMode = (typeof THEME_MODES)[number];

/** What the page actually paints. */
export type ResolvedTheme = 'light' | 'dark';

/** The plan's default: follow the system. */
export const DEFAULT_THEME_MODE: ThemeMode = 'system';

/** The slice of storage and cookies this module needs. */
export interface ThemeStorage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

export function parseThemeMode(raw: string | null | undefined): ThemeMode {
  return raw === 'light' || raw === 'dark' || raw === 'system' ? raw : DEFAULT_THEME_MODE;
}

/** The theme to paint, given the mode and what the system prefers right now. */
export function resolveTheme(mode: ThemeMode, systemPrefersDark: boolean): ResolvedTheme {
  if (mode === 'light' || mode === 'dark') return mode;
  return systemPrefersDark ? 'dark' : 'light';
}

export function readThemeMode(storage: ThemeStorage | null | undefined): ThemeMode {
  if (!storage) return DEFAULT_THEME_MODE;
  try {
    return parseThemeMode(storage.getItem(THEME_STORAGE_KEY));
  } catch {
    return DEFAULT_THEME_MODE;
  }
}

export function writeThemeMode(storage: ThemeStorage | null | undefined, mode: ThemeMode): void {
  if (!storage) return;
  try {
    storage.setItem(THEME_STORAGE_KEY, mode);
  } catch {
    // Losing the preference is survivable; breaking the page is not.
  }
}

/** The mode a cookie jar carries, for the server's first render. */
export function themeModeFromCookieHeader(cookieHeader: string | null | undefined): ThemeMode {
  if (!cookieHeader) return DEFAULT_THEME_MODE;
  for (const part of cookieHeader.split(';')) {
    const [name, ...rest] = part.trim().split('=');
    if (name === THEME_COOKIE) return parseThemeMode(rest.join('='));
  }
  return DEFAULT_THEME_MODE;
}

/** The cookie the client writes beside the stored choice. */
export function themeCookie(mode: ThemeMode): string {
  return `${THEME_COOKIE}=${mode}; path=/; max-age=31536000; samesite=lax`;
}

export function readThemeModeFromDocumentCookie(cookie: string): ThemeMode {
  return themeModeFromCookieHeader(cookie);
}

/** Does the device currently ask for a dark system theme? */
export function systemPrefersDark(query: (q: string) => { matches: boolean } | null): boolean {
  return Boolean(query('(prefers-color-scheme: dark)')?.matches);
}
