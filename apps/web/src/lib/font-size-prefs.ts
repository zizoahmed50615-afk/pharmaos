'use client';

import { create } from 'zustand';

/**
 * Text size, on this device (plan item 6, after item 9 was cut).
 *
 * The plan named four device preferences; with the two-screen item gone they all
 * live on the one settings screen. Locale has a store and a switcher already
 * (`locale-store.ts`, `locale-toggle.tsx`); navigation has `nav-prefs.ts`. This
 * is the third and last: the size the whole interface is drawn at.
 *
 * Three rules, each with a reason:
 * - The scale is a root font size, not a per-component class. The app is built
 *   on `rem`-free Tailwind sizes today, so a root size would move nothing; the
 *   rule is therefore a percentage on the root AND the token the shell reads,
 *   so one value moves every text that is expressed in tokens.
 * - A stored value that is not one of the three falls back to normal rather than
 *   to the smallest. A corrupted preference must not shrink a pharmacist's
 *   screen.
 * - Reading is hydrated after mount, never during render: the server has no
 *   localStorage, and reading it there would mismatch hydration.
 */

export const FONT_SIZE_KEY = 'pharmaos.fontSize';

export const FONT_SIZES = ['normal', 'large', 'larger'] as const;
export type FontSize = (typeof FONT_SIZES)[number];

export const DEFAULT_FONT_SIZE: FontSize = 'normal';

/** The root size each step paints. 16 is the browser default. */
export const FONT_SIZE_ROOT: Record<FontSize, string> = {
  normal: '16px',
  large: '18px',
  larger: '20px',
};

/** The slice of Storage this module needs, so it can be tested without a browser. */
export interface SizeStorage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

export function parseFontSize(raw: string | null | undefined): FontSize {
  return raw === 'large' || raw === 'larger' || raw === 'normal' ? raw : DEFAULT_FONT_SIZE;
}

export function readFontSize(storage: SizeStorage | null | undefined): FontSize {
  if (!storage) return DEFAULT_FONT_SIZE;
  try {
    return parseFontSize(storage.getItem(FONT_SIZE_KEY));
  } catch {
    return DEFAULT_FONT_SIZE;
  }
}

export function writeFontSize(storage: SizeStorage | null | undefined, size: FontSize): void {
  if (!storage) return;
  try {
    storage.setItem(FONT_SIZE_KEY, size);
  } catch {
    // A device that refuses storage still gets the size for this session.
  }
}

export function browserSizeStorage(): SizeStorage | null {
  if (typeof window === 'undefined') return null;
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

/** Apply a step to a root element. Separated so a test can pass a fake. */
export function applyFontSize(
  size: FontSize,
  root: { style: { fontSize: string }; dataset?: DOMStringMap } | null | undefined,
): void {
  if (!root) return;
  root.style.fontSize = FONT_SIZE_ROOT[size];
  if (root.dataset) root.dataset.fontSize = size;
}

interface FontSizeState {
  size: FontSize;
  /** Read the stored value once, after mount. */
  hydrate: () => void;
  setSize: (size: FontSize) => void;
}

export const useFontSize = create<FontSizeState>((set) => ({
  size: DEFAULT_FONT_SIZE,
  hydrate: () => {
    const size = readFontSize(browserSizeStorage());
    applyFontSize(size, typeof document === 'undefined' ? null : document.documentElement);
    set({ size });
  },
  setSize: (size) => {
    writeFontSize(browserSizeStorage(), size);
    applyFontSize(size, typeof document === 'undefined' ? null : document.documentElement);
    set({ size });
  },
}));
