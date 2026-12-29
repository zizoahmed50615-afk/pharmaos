/**
 * The navigation preference, before any click uses it (plan item 6, round 1).
 *
 * The plan's unit test name for this item is prefs.default-open-new-tab, so it
 * lives here; the click behaviour is proven in the component round, and the
 * settings toggle that changes it in the round after.
 */
import { describe, expect, it } from 'vitest';

import {
  DEFAULT_NAV_OPEN_MODE,
  NAV_NEW_TAB_KEY,
  parseNavOpenMode,
  readNavOpenMode,
  writeNavOpenMode,
  type PrefStorage,
} from './nav-prefs';

const memoryStorage = (initial: Record<string, string> = {}) => {
  const data = new Map(Object.entries(initial));
  const storage: PrefStorage = {
    getItem: (key) => data.get(key) ?? null,
    setItem: (key, value) => {
      data.set(key, value);
    },
  };
  return { storage, data };
};

describe('navigation preference', () => {
  it('prefs.default-open-new-tab: a device that never chose gets a new tab', () => {
    expect(DEFAULT_NAV_OPEN_MODE).toBe('new-tab');
    const { storage } = memoryStorage();
    expect(readNavOpenMode(storage)).toBe('new-tab');
    // No storage at all (server render, private mode) is still the default.
    expect(readNavOpenMode(null)).toBe('new-tab');
  });

  it('prefs.the-choice-survives-a-reload: written once, read by the next boot', () => {
    const { storage, data } = memoryStorage();
    writeNavOpenMode(storage, 'same-tab');
    expect(data.get(NAV_NEW_TAB_KEY)).toBe('same-tab');
    expect(readNavOpenMode(storage)).toBe('same-tab');
  });

  it('prefs.a-corrupted-value-falls-back-to-the-default: not to the smaller behaviour', () => {
    // A stored "yes"/"1"/"true" from an older build must not be read as
    // "same tab" - that would quietly start replacing the page the user is on.
    expect(parseNavOpenMode('1')).toBe('new-tab');
    expect(parseNavOpenMode('')).toBe('new-tab');
    expect(parseNavOpenMode(null)).toBe('new-tab');
    expect(readNavOpenMode(memoryStorage({ [NAV_NEW_TAB_KEY]: 'nonsense' }).storage)).toBe(
      'new-tab',
    );
  });

  it('prefs.a-storage-that-throws-does-not-break-navigation', () => {
    const throwing: PrefStorage = {
      getItem: () => {
        throw new Error('blocked');
      },
      setItem: () => {
        throw new Error('blocked');
      },
    };
    expect(readNavOpenMode(throwing)).toBe('new-tab');
    expect(() => writeNavOpenMode(throwing, 'same-tab')).not.toThrow();
  });
});
