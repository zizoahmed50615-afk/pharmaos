/**
 * How long a parked cart has been waiting, in the cashier's words
 * ("قبل 3 ساعات"). The list already prints the clock time; a queue at the
 * counter is judged by age, and a cart parked two days ago should not need
 * mental arithmetic.
 *
 * numeric:'always' on purpose — 'auto' renders one day as "أمس", which the
 * absolute timestamp right beside it already says.
 */
import { getLocale, t } from './i18n';

export function parkedAge(iso: string, now: number = Date.now()): string {
  const then = new Date(iso).getTime();
  if (!Number.isFinite(then)) return '';
  const minutes = Math.max(0, Math.round((now - then) / 60_000));
  if (minutes < 1) return t('parked.age_now');
  const locale = getLocale() === 'ar' ? 'ar-u-nu-latn' : 'en-u-nu-latn';
  const rtf = new Intl.RelativeTimeFormat(locale, { numeric: 'always' });
  if (minutes < 60) return rtf.format(-minutes, 'minute');
  const hours = Math.round(minutes / 60);
  if (hours < 24) return rtf.format(-hours, 'hour');
  return rtf.format(-Math.round(hours / 24), 'day');
}
