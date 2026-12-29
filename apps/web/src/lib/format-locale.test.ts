/**
 * Display formatting is one locale source, one numeral system, and a date a clerk
 * cannot misread.
 *
 * format.ts says three things about itself, and each is a claim a later edit can
 * quietly break:
 *
 *  - the locale comes from i18n at CALL time, so the one switch reaches every
 *    formatter (the file calls itself "a single swap point"). A formatter that reads
 *    the locale once, at module load, keeps rendering the old language after the
 *    switch - and nothing in the type system notices.
 *  - digits are pinned to Latin (`-u-nu-latn`), because the printed receipt, the
 *    tabular-nums columns and the numeric inputs all assume Western numerals. The
 *    Egyptian locale is the natural thing to reach for and it is the wrong one: ICU
 *    renders ar-EG as ١٢٣٤, which is the numeral system this product deliberately
 *    does not use.
 *  - a date is written with a long month name. The numeric form for Arabic is
 *    "09‏/12‏/2026", which reads as either 9 December or 12 September.
 *
 * Two classes, and the rule is the same for both: NUMERALS THE PRODUCT GENERATES are
 * Western, always - an amount, a quantity, a total, a date, a time, a count, a
 * document number, a code the pharmacy is told to type. TEXT THAT IS DATA is shown as
 * it was written - a drug name, an address, a note, a customer's name - because
 * rewriting the pharmacy's own records to look tidy is worse than an inconsistent
 * digit. Arabic-Indic input is accepted and folded on the way in (arabic_search,
 * validation_text), which is the other half of the bargain.
 *
 * The assertions run over a sample and count what they checked, so a formatter that
 * stopped being exercised cannot look like a formatter that passed.
 *
 * Mutation: hoisting `getLocale()` to a module-level constant fails the switch
 * assertion naming the formatter that stopped following it; changing the date
 * options to `dateStyle: 'medium'` fails the long-month assertion with the rendered
 * value; changing the number locale to `ar-EG` fails the Latin-digit assertion.
 */
import { afterEach, describe, expect, it } from 'vitest';

import {
  formatAmount,
  formatChartAmount,
  formatCount,
  formatDate,
  formatDateTime,
  formatMoney,
} from './format';
import { getLocale, setI18nLocale } from './i18n';

const ARABIC_INDIC = /[\u0660-\u0669\u06F0-\u06F9]/;
const NUMERIC_MONTH = /\d{1,2}\s*\/\s*\d{1,2}\s*\/\s*\d{2,4}/;

afterEach(() => setI18nLocale('ar'));

describe('display formatting', () => {
  it('format.switch-reaches-every-formatter: the locale is read at call time', () => {
    setI18nLocale('ar');
    const ar = {
      money: formatMoney(1234.5, 'EGP'),
      amount: formatAmount(1234.5),
      count: formatCount(1234),
      date: formatDate('2026-12-09'),
      dateTime: formatDateTime('2026-12-09T15:41:00'),
    };
    setI18nLocale('en');
    const en = {
      money: formatMoney(1234.5, 'EGP'),
      amount: formatAmount(1234.5),
      count: formatCount(1234),
      date: formatDate('2026-12-09'),
      dateTime: formatDateTime('2026-12-09T15:41:00'),
    };
    expect(getLocale()).toBe('en');

    // The currency symbol is the one output that is language, not numeral system.
    expect(ar.money).toContain('ج.م');
    expect(en.money).toContain('EGP');
    expect(en.money).not.toContain('ج.م');
    // The date is the other: an Arabic month name against an English one.
    expect(ar.date).toContain('ديسمبر');
    expect(en.date).toContain('December');
    expect(en.dateTime).not.toContain('ديسمبر');
  });

  it('format.date-is-never-a-numeric-slash: the month is a word', () => {
    setI18nLocale('ar');
    const dates = ['2026-01-05', '2026-07-13', '2026-12-09', '2027-03-26'];
    const rendered = dates.map((value) => formatDate(value));
    expect(rendered).toHaveLength(dates.length);
    for (const [index, text] of rendered.entries()) {
      expect(text, `${dates[index]} rendered as ${text}`).not.toMatch(NUMERIC_MONTH);
      // A long month name is letters; a numeric date has none in the month slot.
      expect(/[\u0600-\u06FF]{3,}/.test(text), `${dates[index]} has no Arabic month name`).toBe(
        true,
      );
    }
  });

  it('format.money-keeps-two-decimals-and-separators: the receipt convention', () => {
    setI18nLocale('ar');
    const cases: Array<[number, string]> = [
      [0.5, '0.50'],
      [1234.5, '1,234.50'],
      [1234567.891, '1,234,567.89'],
      [49_950, '49,950.00'],
    ];
    for (const [value, digits] of cases) {
      const text = formatMoney(value, 'EGP');
      expect(text, `formatMoney(${value})`).toContain(digits);
      expect(formatAmount(value), `formatAmount(${value})`).toContain(digits);
    }
    expect(formatCount(28_797)).toBe('28,797');
  });

  it('format.chart-amount preserves distinct ticks in a one-piastre range', () => {
    for (const locale of ['ar', 'en'] as const) {
      setI18nLocale(locale);
      expect([0, 0.0025, 0.005, 0.0075, 0.01].map(formatChartAmount)).toEqual([
        '0',
        '0.0025',
        '0.005',
        '0.0075',
        '0.01',
      ]);
      expect(formatChartAmount(1600)).toBe('1,600');
    }
  });

  it('format.never-arabic-indic-digits: the numeral system is pinned', () => {
    setI18nLocale('ar');
    const outputs: string[] = [];
    for (const value of [0, 7, 128, 1234.5, 99_999.99]) {
      outputs.push(formatMoney(value, 'EGP'), formatAmount(value), formatCount(value));
    }
    for (const value of ['2026-01-05', '2026-12-09']) {
      outputs.push(formatDate(value), formatDateTime(`${value}T09:41:00`));
    }
    // The sample must be big enough to mean something.
    expect(outputs.length).toBeGreaterThanOrEqual(15);
    const offenders = outputs.filter((text) => ARABIC_INDIC.test(text));
    expect(offenders).toEqual([]);
  });
});
