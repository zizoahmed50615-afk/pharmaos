import { describe, expect, it } from 'vitest';

import { HOME_COUNTERS_KEY, readHomeCounters, writeHomeCounters } from './home-counters-pref';

const fakeStorage = (initial: Record<string, string> = {}) => {
  const map = new Map(Object.entries(initial));
  return {
    getItem: (key: string) => map.get(key) ?? null,
    setItem: (key: string, value: string) => void map.set(key, value),
    map,
  };
};

describe('home counters switch', () => {
  it('home.counters-default-on: a device that has never chosen shows the counts', () => {
    expect(readHomeCounters(fakeStorage())).toBe(true);
  });

  it('home.counters-off: the switch hides them and the choice is remembered', () => {
    const storage = fakeStorage();
    writeHomeCounters(storage, false);
    expect(storage.map.get(HOME_COUNTERS_KEY)).toBe('off');
    expect(readHomeCounters(storage)).toBe(false);
  });

  it('home.counters-on-again: switching back stores the on state', () => {
    const storage = fakeStorage({ [HOME_COUNTERS_KEY]: 'off' });
    writeHomeCounters(storage, true);
    expect(storage.map.get(HOME_COUNTERS_KEY)).toBe('on');
    expect(readHomeCounters(storage)).toBe(true);
  });

  it('home.counters-corrupt: a value nobody wrote leaves them on rather than hiding a number', () => {
    expect(readHomeCounters(fakeStorage({ [HOME_COUNTERS_KEY]: 'maybe' }))).toBe(true);
  });

  it('home.counters-storage-fails: unreadable storage is the default, not off', () => {
    const throwing = {
      getItem: () => {
        throw new Error('denied');
      },
      setItem: () => {
        throw new Error('denied');
      },
    };
    expect(readHomeCounters(throwing)).toBe(true);
    expect(() => writeHomeCounters(throwing, false)).not.toThrow();
  });
});
