/**
 * The ten accent sets a person can choose between.
 *
 * He decided on 25 Dec, after rejecting both the colour wheel and a free picker: ten named colour sets
 * and nothing else - "اعمل قائمة من 10 مجموعات الوان بدل ما المستخدم يختار الوان تخلي تجربة المستخدم
 * سيئة". A free picker produces white-on-pale in the drawer and a danger red that reads as a brand, so
 * the choice is between ten sets that were measured rather than a colour that was not.
 *
 * The VALUES live in `app/globals.css`, because that is where every other token lives and because the
 * theme blocks there already own the light/dark split. This file owns only what a screen needs: the ids
 * a person picks by, the names they read, and the two calls that remember the choice on the device.
 *
 * A test reads the stylesheet back and measures it (`accent-sets.test.ts`), so a set added here without
 * its CSS, or a CSS block whose pairs fail, is a failing test rather than a colour nobody checked.
 */

import { textForKeyIn } from '@/lib/i18n';

export const ACCENT_COOKIE = 'pharmaos_accent';
export const ACCENT_STORAGE_KEY = 'pharmaos.accent';

export interface AccentSet {
  /** The value carried in `data-accent` and in the cookie. */
  id: string;
  /** The dictionary key the swatch's name comes from, in whichever language the card is in. */
  nameKey: string;
}

/** Ten sets, and the first one is the product's own colour so a device that never chose looks unchanged. */
export const ACCENT_SETS: readonly AccentSet[] = [
  { id: 'blue', nameKey: 'accent.blue' },
  { id: 'teal', nameKey: 'accent.teal' },
  { id: 'emerald', nameKey: 'accent.emerald' },
  { id: 'olive', nameKey: 'accent.olive' },
  { id: 'amber', nameKey: 'accent.amber' },
  { id: 'orange', nameKey: 'accent.orange' },
  { id: 'rose', nameKey: 'accent.rose' },
  { id: 'violet', nameKey: 'accent.violet' },
  { id: 'indigo', nameKey: 'accent.indigo' },
  { id: 'slate', nameKey: 'accent.slate' },
] as const;

export const DEFAULT_ACCENT: string = ACCENT_SETS[0]!.id;

const IDS = new Set(ACCENT_SETS.map((s) => s.id));

/** An unknown or missing value is the default, never a blank accent that paints nothing. */
export function parseAccent(raw: string | null | undefined): string {
  return raw && IDS.has(raw) ? raw : DEFAULT_ACCENT;
}

export function accentName(set: AccentSet, language: 'ar' | 'en'): string {
  // THE DICTIONARY IS THE ONLY PLACE A NAME LIVES. It was two literals per set here, and the rtl-i18n
  // guard counted them as ten hardcoded Arabic strings; the fallback is the id, which is legible and
  // cannot be mistaken for a translation.
  return textForKeyIn(set.nameKey, language) ?? set.id;
}

/**
 * THE DEVICE'S COPY, AND THE ONLY PLACE THAT TOUCHES `window`.
 *
 * The picker used to pass `window.localStorage` into these calls from the component, which the
 * product's storage guard forbids for a reason: persistence in a component is a second owner of a
 * device key, and the guard found exactly that on 26 Dec 2026 (check-storage-keys, accent-picker.tsx
 * lines 53 and 61, ceiling 0). The component now asks the library to remember and recall, and the
 * library is the one place that knows the key, the parse and the storage object.
 */
export function rememberAccent(id: string): void {
  writeAccent(typeof window === 'undefined' ? null : window.localStorage, id);
}

export function recallAccent(): string {
  return readAccent(typeof window === 'undefined' ? null : window.localStorage);
}

/** The cookie the server reads before the first paint, so a reload does not flash the default accent. */
export function accentCookie(id: string): string {
  return `${ACCENT_COOKIE}=${parseAccent(id)}; path=/; max-age=31536000; samesite=lax`;
}

export function readAccent(
  storage: { getItem(key: string): string | null } | null | undefined,
): string {
  if (!storage) return DEFAULT_ACCENT;
  try {
    return parseAccent(storage.getItem(ACCENT_STORAGE_KEY));
  } catch {
    return DEFAULT_ACCENT;
  }
}

export function writeAccent(
  storage: { setItem(key: string, value: string): void } | null | undefined,
  id: string,
): string {
  const next = parseAccent(id);
  try {
    storage?.setItem(ACCENT_STORAGE_KEY, next);
  } catch {
    // A device with storage switched off keeps the accent for this session only; the choice is not
    // worth an error dialog, and the next paint still gets the cookie.
  }
  return next;
}
