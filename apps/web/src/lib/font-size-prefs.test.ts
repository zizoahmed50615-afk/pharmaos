import { describe, expect, it } from 'vitest';

import {
  DEFAULT_FONT_SIZE,
  FONT_SIZE_KEY,
  FONT_SIZE_ROOT,
  FONT_SIZES,
  applyFontSize,
  parseFontSize,
  readFontSize,
  writeFontSize,
} from './font-size-prefs';

const fakeStorage = (initial: Record<string, string> = {}) => {
  const map = new Map(Object.entries(initial));
  return {
    getItem: (key: string) => map.get(key) ?? null,
    setItem: (key: string, value: string) => void map.set(key, value),
    map,
  };
};

describe('font size preference', () => {
  it('font.default-is-normal: a device that never chose gets the browser size', () => {
    expect(readFontSize(fakeStorage())).toBe(DEFAULT_FONT_SIZE);
    expect(DEFAULT_FONT_SIZE).toBe('normal');
    expect(readFontSize(null)).toBe('normal');
  });

  it('font.a-corrupted-value-falls-back-to-normal-not-to-the-smallest', () => {
    for (const raw of ['', 'huge', 'tiny', '16', '{"size":2}', 'LARGE']) {
      expect(parseFontSize(raw)).toBe('normal');
    }
    expect(readFontSize(fakeStorage({ [FONT_SIZE_KEY]: 'tiny' }))).toBe('normal');
  });

  it('font.every-step-round-trips-through-storage', () => {
    for (const size of FONT_SIZES) {
      const storage = fakeStorage();
      writeFontSize(storage, size);
      expect(storage.map.get(FONT_SIZE_KEY)).toBe(size);
      expect(readFontSize(storage)).toBe(size);
    }
  });

  it('font.applying-a-step-sets-the-root-and-records-which-step', () => {
    const root: { style: { fontSize: string }; dataset: DOMStringMap } = {
      style: { fontSize: '' },
      dataset: {} as DOMStringMap,
    };
    for (const size of FONT_SIZES) {
      applyFontSize(size, root);
      expect(root.style.fontSize).toBe(FONT_SIZE_ROOT[size]);
      expect(root.dataset.fontSize).toBe(size);
    }
    // No root (server render) is a no-op, not a crash.
    expect(() => applyFontSize('large', null)).not.toThrow();
  });

  it('font.steps-are-monotonic: a larger step is a larger root, never equal', () => {
    const pixels = FONT_SIZES.map((size) => Number.parseFloat(FONT_SIZE_ROOT[size]));
    for (let i = 1; i < pixels.length; i += 1) {
      expect(pixels[i]!).toBeGreaterThan(pixels[i - 1]!);
    }
  });
});
