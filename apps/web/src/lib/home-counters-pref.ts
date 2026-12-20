'use client';

import { create } from 'zustand';

/**
 * Whether the home buttons carry their counts, on this device.
 *
 * The owner's decision (14 Dec, plan item 18) is one sentence with two halves:
 * counters are ON by default, and a switch hides them. The first half lived in
 * CounterBadge's default `enabled` and had nothing to switch it off; this file is
 * the second half, and it is the only place the preference is read or written.
 *
 * Three rules, each with a reason:
 * - Default on. A device that has never been asked shows the counts, because that
 *   is the decision; the switch is a way to stop them, not a way to start them.
 * - Only an explicit "off" turns them off. A corrupted or missing value reads as
 *   on, the same rule font-size-prefs follows: a broken preference must not take
 *   information away from a pharmacist without anyone asking.
 * - The stored value is read after mount, never during render. The server has no
 *   localStorage, and reading it there would mismatch hydration - the badge would
 *   render on the server and vanish on the client.
 */

export const HOME_COUNTERS_KEY = 'pharmaos.homeCounters';

/** The slice of Storage this module needs, so the rule is testable without a browser. */
export interface CountersStorage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

/** Stored value -> what the screen shows. Anything but "off" is on. */
export function readHomeCounters(storage: CountersStorage | null | undefined): boolean {
  if (!storage) return true;
  try {
    return storage.getItem(HOME_COUNTERS_KEY) !== 'off';
  } catch {
    return true;
  }
}

export function writeHomeCounters(
  storage: CountersStorage | null | undefined,
  on: boolean,
): void {
  if (!storage) return;
  try {
    storage.setItem(HOME_COUNTERS_KEY, on ? 'on' : 'off');
  } catch {
    // A device that refuses to store the choice still honours it for this session:
    // the switch's job is to hide the numbers now, not to remember them forever.
  }
}

function browserStorage(): CountersStorage | null {
  if (typeof window === 'undefined') return null;
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

interface CountersPrefState {
  on: boolean;
  hydrated: boolean;
  hydrate: () => void;
  setOn: (on: boolean) => void;
}

export const useHomeCounters = create<CountersPrefState>((set) => ({
  // The default is the decision, so the first paint has it before storage is read.
  on: true,
  hydrated: false,
  hydrate: () => set({ on: readHomeCounters(browserStorage()), hydrated: true }),
  setOn: (on) => {
    writeHomeCounters(browserStorage(), on);
    set({ on });
  },
}));
