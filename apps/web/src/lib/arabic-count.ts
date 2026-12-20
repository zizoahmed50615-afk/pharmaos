// Arabic counted nouns take four forms, and the band that changes form is not the
// one a programmer types by hand. This exists because one screen shipped "2 صنف"
// in one place and "2 أصناف" in another, both wrong at two, and two is the count a
// blocked sale usually has.
//
//   0        0 صنف       the bare singular: zero governs the singular in Arabic,
//                        and "0 صنفاً" applies the 11-to-99 form to a number that
//                        is not in that band
//   1        صنف واحد   (or just the noun)
//   2        صنفان       the dual carries the number, so no digit
//   3 to 10  3 أصناف     plural genitive
//   11 and up 11 صنفاً   singular accusative
//
// English has two bands, so the helper covers both languages and a caller never
// writes a numeral next to a noun itself.
import type { Locale } from './i18n';
import { formatCount } from './format';

/**
 * Arabic counted nouns change with grammatical position in ONE band only: the
 * dual. صنفان is nominative, صنفين is accusative and genitive; the singular, the
 * 3-10 plural and the 11+ singular accusative are the same everywhere. So the
 * case is one optional flag that touches one form, not a second noun table and
 * not a case system.
 */
export type NounCase = 'nominative' | 'oblique';

export interface CountedNoun {
  /** The bare singular, which is the form zero governs. It is not `one`: one
   *  carries the word واحد ("صنف واحد"), and "0 صنف واحد" would read as one. */
  zero: string;
  /** Singular, used alone for one. */
  one: string;
  /** The dual, which carries the number itself. */
  two: string;
  /** The dual in the accusative and genitive - after a preposition, or in a
   *  construct like «رصيد صنفين». Falls back to `two` when a noun has no
   *  distinct form. */
  twoOblique?: string;
  /** Plural genitive, 3 to 10. */
  few: string;
  /** Singular accusative, 11 and up. */
  many: string;
  /** English plural, used for every count other than one. */
  pluralEn: string;
  /** English singular. */
  oneEn: string;
}

export const LINES: CountedNoun = {
  zero: 'صنف',
  one: 'صنف واحد',
  two: 'صنفان',
  twoOblique: 'صنفين',
  few: 'أصناف',
  many: 'صنفاً',
  oneEn: '1 line',
  pluralEn: 'lines',
};

/** Receipts, for a count of queued e-receipts. Masculine singular (إيصال), so
 *  the dual carries the number (إيصالان) and eleven and up take the singular
 *  accusative (إيصالاً), exactly as the four bands above. */
export const RECEIPTS: CountedNoun = {
  zero: 'إيصال',
  one: 'إيصال واحد',
  two: 'إيصالان',
  twoOblique: 'إيصالين',
  few: 'إيصالات',
  many: 'إيصالاً',
  oneEn: '1 receipt',
  pluralEn: 'receipts',
};

/** Hours, for an age or an overdue window. Feminine singular (ساعة), so one is
 *  ساعة واحدة, the dual is ساعتان, and eleven and up take ساعةً. */
export const HOURS: CountedNoun = {
  zero: 'ساعة',
  one: 'ساعة واحدة',
  two: 'ساعتان',
  twoOblique: 'ساعتين',
  few: 'ساعات',
  // The accusative singular carries the fatha: it is the form that differs from the
  // bare singular, and a table that repeats a form is a table the guard refuses.
  many: 'ساعةً',
  oneEn: '1 hour',
  pluralEn: 'hours',
};

/** Minutes, for a rate window. Feminine (دقيقة): دقيقة واحدة, دقيقتان, 3 دقائق. */
export const MINUTES: CountedNoun = {
  zero: 'دقيقة',
  one: 'دقيقة واحدة',
  two: 'دقيقتان',
  twoOblique: 'دقيقتين',
  few: 'دقائق',
  many: 'دقيقةً',
  oneEn: '1 minute',
  pluralEn: 'minutes',
};

/**
 * Seconds, for a wait the screen names («هيرجع بعد ثانيتين»). Feminine (ثانية): ثانية واحدة,
 * ثانيتان, 3 ثوانٍ - and the oblique dual is ثانيتين, which is also how a cashier says it.
 */
export const SECONDS: CountedNoun = {
  zero: 'ثانية',
  one: 'ثانية واحدة',
  two: 'ثانيتان',
  twoOblique: 'ثانيتين',
  few: 'ثوانٍ',
  many: 'ثانيةً',
  oneEn: '1 second',
  pluralEn: 'seconds',
};

/** Days. Masculine (يوم): يوم واحد, يومان, 3 أيام, 11 يوماً. */
export const DAYS: CountedNoun = {
  zero: 'يوم',
  one: 'يوم واحد',
  two: 'يومان',
  twoOblique: 'يومين',
  few: 'أيام',
  many: 'يوماً',
  oneEn: '1 day',
  pluralEn: 'days',
};

/** Characters, for a password rule. Masculine (حرف): حرف واحد, حرفان, 3 أحرف, 11 حرفاً. */
export const CHARACTERS: CountedNoun = {
  zero: 'حرف',
  one: 'حرف واحد',
  two: 'حرفان',
  twoOblique: 'حرفين',
  few: 'أحرف',
  many: 'حرفاً',
  oneEn: '1 character',
  pluralEn: 'characters',
};

/** Catalogue items (صنف), for a coverage line that counts what the catalogue holds.
 *  Masculine: صنف واحد, صنفان, 3 أصناف, 11 صنفاً - and the dual is the only band whose
 *  form changes with case, which is why a caller passing «من أصل» asks for the oblique. */
export const ITEMS: CountedNoun = {
  zero: 'صنف',
  one: 'صنف واحد',
  two: 'صنفان',
  twoOblique: 'صنفين',
  few: 'أصناف',
  many: 'صنفاً',
  oneEn: '1 item',
  pluralEn: 'items',
};

/** Permissions, for a role's grant count. Feminine (صلاحية): صلاحية واحدة, صلاحيتان, 3 صلاحيات,
 *  and the singular again from 11 - which is why «4 صلاحية» is wrong and «4 صلاحيات» is right. */
export const PERMISSIONS: CountedNoun = {
  zero: 'صلاحية',
  one: 'صلاحية واحدة',
  two: 'صلاحيتان',
  twoOblique: 'صلاحيتين',
  few: 'صلاحيات',
  // Accusative singular, like ITEMS' «صنفاً» and RESULTS' «نتيجةً». Without the tanween
  // this was the same string as `zero`, so the table had one word for two bands and a
  // reader could not tell «0 صلاحية» from «11 صلاحية» - which is exactly what the
  // table exists to distinguish.
  many: 'صلاحيةً',
  oneEn: '1 permission',
  pluralEn: 'permissions',
};

/** Results, for a capped list. Feminine (نتيجة): نتيجة واحدة, نتيجتان, 3 نتائج. */
export const RESULTS: CountedNoun = {
  zero: 'نتيجة',
  one: 'نتيجة واحدة',
  two: 'نتيجتان',
  twoOblique: 'نتيجتين',
  few: 'نتائج',
  many: 'نتيجةً',
  oneEn: '1 result',
  pluralEn: 'results',
};

/** Packs on the shelf (علبة). Feminine: علبة واحدة, علبتان, 3 علب. */
export const PACKS: CountedNoun = {
  zero: 'علبة',
  one: 'علبة واحدة',
  two: 'علبتان',
  twoOblique: 'علبتين',
  few: 'علب',
  many: 'علبةً',
  oneEn: '1 pack',
  pluralEn: 'packs',
};

/** Till shifts (وردية). Feminine: وردية واحدة, ورديتان, 3 ورديات. */
export const SHIFTS: CountedNoun = {
  zero: 'وردية',
  one: 'وردية واحدة',
  two: 'ورديتان',
  twoOblique: 'ورديتين',
  few: 'ورديات',
  many: 'ورديةً',
  oneEn: '1 shift',
  pluralEn: 'shifts',
};

/** Attempts, for a count of retries. Feminine (محاولة): محاولة واحدة, محاولتان,
 *  3 محاولات, 11 محاولةً. Every sentence that uses it puts it after «أكثر من», so
 *  the caller asks for the oblique dual. */
export const NOTIFICATIONS: CountedNoun = {
  zero: 'تنبيه',
  one: 'تنبيه واحد',
  two: 'تنبيهان',
  twoOblique: 'تنبيهين',
  few: 'تنبيهات',
  many: 'تنبيهًا',
  oneEn: '1 notification',
  pluralEn: 'notifications',
};

export const ATTEMPTS: CountedNoun = {
  zero: 'محاولة',
  one: 'محاولة واحدة',
  two: 'محاولتان',
  twoOblique: 'محاولتين',
  few: 'محاولات',
  many: 'محاولةً',
  oneEn: '1 attempt',
  pluralEn: 'attempts',
};

/** Products in the catalogue (صنف), as opposed to lines in a cart. The Arabic noun
 *  is the same word LINES carries - a pharmacy calls both صنف - but the English is
 *  not: a coverage figure is about products, and "complete on 2 lines" is a
 *  sentence about a cart. Two tables rather than one table with two English
 *  plurals, because a caller should not choose a noun by locale. */
export const PRODUCTS: CountedNoun = {
  zero: 'صنف',
  one: 'صنف واحد',
  two: 'صنفان',
  twoOblique: 'صنفين',
  few: 'أصناف',
  many: 'صنفاً',
  oneEn: '1 product',
  pluralEn: 'products',
};

/** A strip of a blister (شريط). Masculine: شريط واحد, شريطان, 3 شرائط, 11 شريطاً. */
export const STRIPS: CountedNoun = {
  zero: 'شريط',
  one: 'شريط واحد',
  two: 'شريطان',
  twoOblique: 'شريطين',
  few: 'شرائط',
  many: 'شريطاً',
  oneEn: '1 strip',
  pluralEn: 'strips',
};

/** A tablet (قرص). Masculine: قرص واحد, قرصان, 3 أقراص, 11 قرصاً. */
export const TABLETS: CountedNoun = {
  zero: 'قرص',
  one: 'قرص واحد',
  two: 'قرصان',
  twoOblique: 'قرصين',
  few: 'أقراص',
  many: 'قرصاً',
  oneEn: '1 tablet',
  pluralEn: 'tablets',
};

/**
 * THE UNIT TABLE: the singular unit name the API already sends, mapped to its four
 * forms.
 *
 * The POS sends `unitName` as a free string - «علبة», «شريط», «قرص» today - and a
 * quantity printed next to it was «2 علبة» at every count: the four bands could not
 * reach it, because a free string has no table. This is the table, keyed by the name
 * itself rather than by a code, so nothing about the API changes: when the API
 * eventually sends a code, this map moves and the call sites do not.
 *
 * IT IS A TABLE AND NOT A FALLBACK LIST, and the difference is the failure mode. A
 * list of known names with a silent default ships a mis-inflected noun the first time
 * a pharmacy stocks something in أمبول; a table that reports the name it does not
 * know puts that in the log on the day it happens. Unknown names still render - a
 * sentence with a numeral and a name is better than a blank - and they render
 * UNCHANGED, with no band applied, because a guess is the one outcome nobody can see.
 */
export const UNIT_NOUNS: Readonly<Record<string, CountedNoun>> = {
  علبة: PACKS,
  شريط: STRIPS,
  قرص: TABLETS,
};

/** Units reported this session, so a shelf of أنبوبة lines reports once, not once
 *  per row. Exported for the guard test, not for call sites. */
const unknownUnitsReported = new Set<string>();

export function unknownUnitsReportedThisSession(): string[] {
  return [...unknownUnitsReported];
}

/** Test hook: a session boundary, without which a second test could not observe the
 *  first report of a name the earlier test already reported. */
export function resetUnknownUnitsReported(): void {
  unknownUnitsReported.clear();
}

function reportUnknownUnit(name: string): void {
  if (name === '' || unknownUnitsReported.has(name)) return;
  unknownUnitsReported.add(name);
  // Loud on purpose: one line, once per session, naming the unit and the file that
  // owns the fix. A silent default here is how «2 أمبول» ships unnoticed.
  console.warn(
    `[arabic-count] no noun table for unit «${name}»: rendering the numeral and the name unchanged. Add it to UNIT_NOUNS in lib/arabic-count.ts.`,
  );
}

/**
 * The counted phrase for a quantity in a named unit: «علبتان», «3 شرائط», «11 قرصاً»,
 * «2 packs».
 *
 * Three cases, and only the first one applies a band:
 *   1. the unit is in UNIT_NOUNS - the four bands, exactly as `counted`.
 *   2. the unit is not in the table - the numeral and the name, unchanged, and the
 *      name is reported once per session.
 *   3. the quantity is not a whole number - the numeral and the name, unchanged. The
 *      bands count wholes: «2.9 علبة» is the figure the shelf holds and it takes the
 *      singular name, where «علبتان» would claim two.
 */
// DECLARED BEFORE ITS FIRST READER, NOT AFTER IT. check:use-before-define reported this file: the
// digit formatter sat below countedUnit, which calls it. The read is inside a function body, so it is not a
// module-scope temporal-dead-zone throw - the const is initialised when the module evaluates, before any
// screen calls countedUnit - but a reader should not have to work that out to know the file is safe, and a
// gate should not have to either.
const arabicDigits = (n: number): string => String(n);

export function countedUnit(
  n: number,
  unitName: string,
  locale: Locale = 'ar',
  grammaticalCase: NounCase = 'nominative',
): string {
  const name = typeof unitName === 'string' ? unitName.trim() : '';
  const value = Number.isFinite(n) ? Math.max(0, n) : 0;
  const numeral = locale === 'en' ? String(value) : arabicDigits(value);
  const noun = UNIT_NOUNS[name];
  if (noun === undefined) {
    reportUnknownUnit(name);
    return `${numeral} ${name}`.trim();
  }
  if (!Number.isInteger(value)) return `${numeral} ${name}`.trim();
  return counted(value, noun, locale, grammaticalCase);
}

export interface CountedOptions {
  /** Group thousands in the numeral. Off by default, because most counts on a
   *  screen are small and a separator in a two-digit number is noise; a count a
   *  reader has to read digit by digit (27617) is the case this exists for. */
  group?: boolean;
}

/** The counted phrase for a number: "صنفان", "3 أصناف", "11 صنفاً", "2 lines". */
export function counted(
  n: number,
  noun: CountedNoun,
  locale: Locale = 'ar',
  grammaticalCase: NounCase = 'nominative',
  options: CountedOptions = {},
): string {
  const value = Math.max(0, Math.trunc(Number.isFinite(n) ? n : 0));
  // ONE NUMERAL, TWO SPELLINGS. The grammatical form comes from the value; only
  // the digits change when a caller asks for grouping, so the noun can never
  // disagree with the number it was chosen for.
  const digits = (v: number) => (options.group ? formatCount(v) : arabicDigits(v));
  if (locale === 'en') {
    return value === 1 ? noun.oneEn : `${value} ${noun.pluralEn}`;
  }
  // Zero is its own band in Arabic: the bare singular, with the digit. A screen
  // that would rather say «لا أصناف» writes that sentence itself - this function
  // owns the grammatical form, not the message.
  if (value === 0) return `${digits(value)}\u00A0${noun.zero}`;
  if (value === 1) return noun.one;
  if (value === 2) {
    return grammaticalCase === 'oblique' ? (noun.twoOblique ?? noun.two) : noun.two;
  }
  // A NON-BREAKING SPACE BETWEEN THE NUMERAL AND ITS NOUN. At 320 a caveat wrapped between «(20» and
  // «وحدة», leaving a number with no unit on one line and a unit with no number on the next. The pair
  // is one token; it never breaks.
  if (value >= 3 && value <= 10) return `${digits(value)}\u00A0${noun.few}`;
  return `${digits(value)}\u00A0${noun.many}`;
}
