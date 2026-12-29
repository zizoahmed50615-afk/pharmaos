import { describe, expect, it } from 'vitest';

import { setI18nLocale } from './i18n';
import { parkedAge } from './parked-age';

const NOW = Date.parse('2026-12-20T20:00:00+02:00');
const ago = (ms: number) => new Date(NOW - ms).toISOString();

describe('parkedAge', () => {
  it('says "now" for a cart parked this minute', () => {
    setI18nLocale('ar');
    expect(parkedAge(ago(20_000), NOW)).toBe('الآن');
  });

  it('counts minutes under an hour', () => {
    setI18nLocale('ar');
    expect(parkedAge(ago(45 * 60_000), NOW)).toBe('قبل 45 دقيقة');
  });

  it('counts hours under a day', () => {
    setI18nLocale('ar');
    expect(parkedAge(ago(3 * 3_600_000), NOW)).toBe('قبل 3 ساعات');
  });

  it('counts days past a day, never "أمس" (the timestamp says that)', () => {
    setI18nLocale('ar');
    expect(parkedAge(ago(2 * 86_400_000), NOW)).toBe('قبل يومين');
    expect(parkedAge(ago(6 * 86_400_000), NOW)).toBe('قبل 6 أيام');
  });

  it('follows the active locale', () => {
    setI18nLocale('en');
    expect(parkedAge(ago(3 * 3_600_000), NOW)).toBe('3 hours ago');
    setI18nLocale('ar');
  });

  it('renders nothing for an unparseable timestamp', () => {
    expect(parkedAge('not-a-date', NOW)).toBe('');
  });
});
