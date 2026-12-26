import { describe, expect, it } from 'vitest';

import { ACK_DAYS, ackIsFresh } from './backup-key-notice';

/**
 * The dismissal says «إخفاء لمدة 7 أيام», so the store has to mean it.
 *
 * Before this, the flag was the string `1` and it never expired: a security notice
 * was hidden forever on the device that hid it, by a control whose label claimed a
 * week. The label and the store were two different promises; these cases pin the
 * store to the one the reader was given.
 */
describe('the recovery-key notice dismissal', () => {
  const DAY = 24 * 60 * 60 * 1000;
  const now = Date.parse('2026-12-19T21:00:00+02:00');

  it('shows the notice when nothing was ever dismissed', () => {
    expect(ackIsFresh(null, now).fresh).toBe(false);
    expect(ackIsFresh('', now).fresh).toBe(false);
  });

  it('hides it inside the week', () => {
    expect(ackIsFresh(new Date(now - 1 * DAY).toISOString(), now).fresh).toBe(true);
    expect(ackIsFresh(new Date(now - 6.9 * DAY).toISOString(), now).fresh).toBe(true);
  });

  it('brings it back when the week is over', () => {
    expect(ackIsFresh(new Date(now - ACK_DAYS * DAY).toISOString(), now).fresh).toBe(false);
    expect(ackIsFresh(new Date(now - 30 * DAY).toISOString(), now).fresh).toBe(false);
  });

  it('shows it rather than hide it when the stored value makes no sense', () => {
    expect(ackIsFresh('not a date', now).fresh).toBe(false);
    // A clock that moved backwards must not buy another week of silence.
    expect(ackIsFresh(new Date(now + 2 * DAY).toISOString(), now).fresh).toBe(false);
  });

  it('gives a legacy flag one more week and writes a real instant', () => {
    const legacy = ackIsFresh('1', now);
    expect(legacy.fresh).toBe(true);
    expect(legacy.rewrite).toBe(new Date(now).toISOString());
    // The rewritten value is itself a valid dismissal, and it expires.
    expect(ackIsFresh(legacy.rewrite ?? null, now).fresh).toBe(true);
    expect(ackIsFresh(legacy.rewrite ?? null, now + ACK_DAYS * DAY).fresh).toBe(false);
  });
});
