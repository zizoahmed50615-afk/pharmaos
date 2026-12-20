/**
 * Display formatting helpers (wave UX-1) — Arabic UI, LATIN digits always:
 * tabular-nums + Inter + the printed receipt + numeric inputs all assume
 * Western numerals, so number formatting is pinned to `nu-latn` (plan decision,
 * CLAUDE.md money rule — the SERVER remains the money authority; these only
 * polish display).
 *
 * `getLocale()` is a deliberate stub returning 'ar' until the language
 * switcher lands (plan phase 5) — a single swap point, nothing else changes.
 */

export type Locale = 'ar' | 'en';

// Single source of truth lives in i18n — re-exported so existing
// format.ts consumers keep their import path when the switcher lands.
import { getLocale, t } from './i18n';

export { getLocale };

/** Arabic-script currency symbols for the default (ar) locale. */
const CURRENCY_SYMBOLS: Record<string, string> = {
  EGP: 'ج.م',
  SAR: 'ر.س',
  AED: 'د.إ',
  KWD: 'د.ك',
  QAR: 'ر.ق',
  OMR: 'ر.ع',
  BHD: 'د.ب',
  JOD: 'د.أ',
  USD: '$',
  EUR: '€',
  GBP: '£',
};

/** Latin symbols shared by both locales; in 'en' any other code falls back to
 * the ISO code itself ("EGP", "SAR", …) instead of the Arabic script. */
const CURRENCY_SYMBOLS_EN: Record<string, string> = {
  USD: '$',
  EUR: '€',
  GBP: '£',
};

/** Currency symbol for display, per the active locale; unknown codes fall
 * back to the ISO code. */
export function currencySymbol(code: string): string {
  if (getLocale() === 'en') return CURRENCY_SYMBOLS_EN[code] ?? code;
  return CURRENCY_SYMBOLS[code] ?? code;
}

const moneyFormatters = new Map<string, Intl.NumberFormat>();

/**
 * Amount + currency for display: "443.74 ج.م". Amounts arrive as server
 * DECIMAL strings or client numbers — both accepted; invalid input renders
 * the raw text rather than NaN.
 */
export function formatMoney(amount: string | number | null | undefined, code: string): string {
  const symbol = currencySymbol(code);
  // A figure that is not there is not a figure of zero, and it is not a reason to throw: a
  // screen that renders every money cell through this must survive a response that is missing
  // one of them.
  if (amount === null || amount === undefined) return '—';
  const raw = typeof amount === 'number' ? String(amount) : amount.trim();
  if (raw === '' || !Number.isFinite(Number(raw))) return `${raw} ${symbol}`.trim();
  const locale = `${getLocale()}-u-nu-latn`;
  let fmt = moneyFormatters.get(locale);
  if (!fmt) {
    fmt = new Intl.NumberFormat(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    moneyFormatters.set(locale, fmt);
  }
  // MONEY NEVER BREAKS BETWEEN THE FIGURE AND ITS UNIT. A normal space let «1,200.00» end a line and
  // leave «ج.م» alone on the next one - measured in the alternatives sheet's primary exit at 390,
  // where the amount is a sentence inside a button label and the break lands inside the value. The
  // unit is part of the figure, so the space that joins them is a non-breaking one. \s in JS
  // matches \u00A0, so parsers that read this string back are unaffected.
  return `${fmt.format(Number(raw))}\u00A0${symbol}`;
}

/**
 * Amount without the currency: "49,950.00". For columns that compare two
 * figures - a reconciliation, a variance report - the symbol belongs on the
 * column header, not repeated in every cell, and both sides must be formatted
 * by the same function or the reader is comparing two different notations.
 */
export function formatAmount(amount: string | number): string {
  const raw = typeof amount === 'number' ? String(amount) : amount.trim();
  if (raw === '' || !Number.isFinite(Number(raw))) return raw;
  return amountFmt().format(Number(raw));
}

const chartAmountFormatters = new Map<string, Intl.NumberFormat>();

/** An axis tick is a scale marker, not a posted money amount. Keep fractional
 * steps (0.0025, 0.005, ...) distinct on a single-piastre chart. The tooltip
 * still uses the normal currency formatter for the actual sale amount. */
export function formatChartAmount(value: number | string): string {
  const amount = Number(value);
  if (!Number.isFinite(amount)) return String(value);
  const locale = `${getLocale()}-u-nu-latn`;
  let formatter = chartAmountFormatters.get(locale);
  if (!formatter) {
    formatter = new Intl.NumberFormat(locale, { maximumFractionDigits: 4 });
    chartAmountFormatters.set(locale, formatter);
  }
  return formatter.format(amount);
}

const countFormatters = new Map<string, Intl.NumberFormat>();

/** A whole number for display: "28,797". Same latin-digit convention as the
 * money and amount formatters, so a count in a footer is not written in a
 * different numeral system from the figures in the table. */
/**
 * A percentage the API sends as a number, formatted for display.
 *
 * The API answers a rate as a number and this is where it becomes text, which is the
 * division of labour that let `_pct` stop returning strings. Null and undefined render as
 * an em dash rather than "0%": a rate that could not be computed is not a rate of zero.
 */
/**
 * A money value for the VALUE OF AN INPUT, never for display: plain digits, a dot, two places, no grouping
 * and no currency. The distinction matters because the two are not interchangeable - `formatAmount` groups
 * and `formatMoney` adds a symbol, and either one put into an `<input value>` produces a field that cannot be
 * parsed back. That is why six call sites in the POS wrote `toFixed(2)` by hand: the module had no name for
 * "a number an input can hold", so each site invented one and the formatting gate counted every one.
 *
 * Anything the reader SEES goes through formatAmount/formatMoney/formatQty; anything a form SUBMITS or holds
 * goes through this. Non-finite input returns an empty string, because a field that cannot be filled is
 * better than a field holding "NaN".
 */
export function toInputAmount(value: string | number | null | undefined): string {
  if (value === null || value === undefined) return '';
  // AN EMPTY STRING IS AN EMPTY FIELD, not a zero. `Number('')` is 0, so without this a field the cashier had
  // cleared would be handed back "0.00" and look like a value they had entered.
  if (typeof value === 'string' && value.trim() === '') return '';
  const n = Number(value);
  if (!Number.isFinite(n)) return '';
  return n.toFixed(2);
}

export function formatPercent(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—';
  return `${value.toFixed(digits)}%`;
}

export function formatCount(value: number): string {
  const locale = `${getLocale()}-u-nu-latn`;
  let fmt = countFormatters.get(locale);
  if (!fmt) {
    fmt = new Intl.NumberFormat(locale, { maximumFractionDigits: 0 });
    countFormatters.set(locale, fmt);
  }
  return fmt.format(value);
}

const amountFormatters = new Map<string, Intl.NumberFormat>();
function amountFmt(): Intl.NumberFormat {
  const locale = `${getLocale()}-u-nu-latn`;
  let fmt = amountFormatters.get(locale);
  if (!fmt) {
    fmt = new Intl.NumberFormat(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    amountFormatters.set(locale, fmt);
  }
  return fmt;
}

const dateTimeFormatters = new Map<
  string,
  { date: Intl.DateTimeFormat; time: Intl.DateTimeFormat }
>();

function dateTimeFmt(): { date: Intl.DateTimeFormat; time: Intl.DateTimeFormat } {
  const locale = `${getLocale()}-u-nu-latn`;
  let fmt = dateTimeFormatters.get(locale);
  if (!fmt) {
    fmt = {
      // Explicit long month, not dateStyle 'medium': ICU renders medium for
      // Arabic as "09‏/12‏/2026", which a clerk reads as either 9 December or
      // 12 September. "9 ديسمبر 2026" cannot be misread.
      date: new Intl.DateTimeFormat(locale, {
        day: 'numeric',
        month: 'long',
        year: 'numeric',
      }),
      time: new Intl.DateTimeFormat(locale, { timeStyle: 'short' }),
    };
    dateTimeFormatters.set(locale, fmt);
  }
  return fmt;
}

/**
 * THE DEVICE'S OWN DAY AS A yyyy-mm-dd KEY, which is what an <input type="date"> and a query
 * parameter need. It is the machine key, not a display value, so it is not formatDate.
 *
 * `new Date().toISOString().slice(0, 10)` is the same shape and the wrong day: toISOString is UTC,
 * so in Cairo (UTC+2) it answers yesterday between 00:00 and 02:00 local. Four screens defaulted a
 * return date, an expense date and a report range with it, and a pharmacy's late shift is exactly
 * the window where the default lands in the wrong day's takings.
 */
export function todayKey(value: Date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${value.getFullYear()}-${pad(value.getMonth() + 1)}-${pad(value.getDate())}`;
}

/** LOCAL calendar day key of an instant — "today/last-seen" comparisons use
 * the device's own day (pilot-checklist contract), never UTC. */
function localDayKey(d: Date): string {
  return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
}

/**
 * Timestamps (created_at / last_seen, server TIMESTAMPTZ) in device-local
 * time: "اليوم 3:41 م" / "أمس 9:02 ص" / otherwise "1 نوفمبر 2026، 3:41 م" —
 * Latin digits, pinned locale; اليوم/أمس labels route through i18n so the
 * English UI reads "Today 3:41 PM".
 */
export function formatDateTime(value: string | Date): string {
  const d = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  const { date, time } = dateTimeFmt();
  const stamp = (d: Date) => stripBidiMarks(time.format(d));
  const now = new Date();
  if (localDayKey(d) === localDayKey(now)) return `${t('date.today')}\u00a0${stamp(d)}`;
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  if (localDayKey(d) === localDayKey(yesterday)) return `${t('date.yesterday')}\u00a0${stamp(d)}`;
  const sep = getLocale() === 'ar' ? '،' : ',';
  return `${stripBidiMarks(date.format(d))}${sep} ${stamp(d)}`;
}

/**
 * A UNIT COST, UP TO FOUR DECIMALS. A purchase price per unit arrives with more precision than a
 * shelf price - a box of 100 at 12.50 is 0.125 a tablet - so this keeps 2 to 4 decimals where
 * `formatMoney` keeps 2. It lives here because the inventory page had its own `Intl.NumberFormat`,
 * which is the same decision made in a second place, and the second place is where the non-breaking
 * space between figure and unit gets forgotten.
 */
export function formatUnitCost(amount: string, code: string): string {
  const symbol = currencySymbol(code);
  const num = Number(amount);
  if (!Number.isFinite(num)) return `${amount}\u00A0${symbol}`.trim();
  const formatted = new Intl.NumberFormat(`${getLocale()}-u-nu-latn`, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 4,
  }).format(num);
  return `${formatted}\u00A0${symbol}`;
}

/**
 * AN ABSOLUTE DATE AND TIME, FOR PAPER. `formatDateTime` is written for a screen and a screen is
 * always now: it says «اليوم» and «أمس», which is right there and FALSE on a printed prescription
 * read tomorrow, next week, or at an audit in two years. The print sheet carried its own
 * `Intl.DateTimeFormat` to get the absolute form, which is the same fact decided in a second place -
 * so the rule lives here instead and the sheet calls it.
 *
 * Numeric day/month/year with the year always present, device-local, Latin digits, bidi marks
 * stripped: on paper «2026» is not noise, it is the part that says which year was audited.
 */
export function formatDateTimeAbsolute(value: string | Date): string {
  const d = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  const parts = new Intl.DateTimeFormat('ar-EG-u-nu-latn', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).formatToParts(d);
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? '';
  return stripBidiMarks(
    `${get('day')}/${get('month')}/${get('year')} ${get('hour')}:${get('minute')}`,
  );
}

/**
 * A date with NO time part (an API DATE column such as expense_date) in the
 * same long-month style as formatDateTime: "9 ديسمبر 2026". Accepts
 * "YYYY-MM-DD" or a Date; an unparseable value renders as-is.
 */
/**
 * Strip the bidi marks Intl adds.
 *
 * A FORMATTER THAT ADDS INVISIBLE CHARACTERS IS A FORMATTER THAT CHANGES RENDERING. Intl puts an RLM in an
 * Arabic day/month pattern; that mark is a strong right-to-left run, so inside an LTR island (a chart tick,
 * a table cell pinned ltr, a date inside a Latin sentence) «20/11» renders as «2011/». The reports lane
 * found it on the x axis of a chart on 2026-12-18 - every tick read as the wrong date, silently, because a
 * date that is wrong by a character still looks like a date.
 *
 * The marks: LRM U+200E, RLM U+200F, ALM U+061C. Stripped at the one place a date is composed, so no
 * caller has to know this exists.
 */
const BIDI_MARKS = /[\u200E\u200F\u061C]/g;
// A DECLARATION, NOT AN ARROW CONST: it is used by the stamp functions above it, and a `const` read before
// its own line is a temporal-dead-zone hazard the lint rule is right to name. A function declaration hoists,
// so the order of this file stops being load-bearing.
export function stripBidiMarks(value: string): string {
  return value.replace(BIDI_MARKS, '');
}

export function formatDate(value: string | Date): string {
  // A DATE-ONLY STRING MEANS LOCAL MIDNIGHT; A TIMESTAMP MEANS THE INSTANT IT SAYS. `new Date('2026-12-19')`
  // is UTC midnight, which is the previous day west of Greenwich - so a date-only value gets the
  // midnight suffix that pins it to local time, and a full timestamp is parsed as the instant it is
  // and formatted in the reader's zone. Callers used to slice the first ten characters off a
  // timestamp to get here, which took the UTC day and called it the reader's.
  const d =
    value instanceof Date
      ? value
      : new Date(value.length > 10 ? value : `${value}T00:00:00`);
  if (Number.isNaN(d.getTime())) return String(value);
  return stripBidiMarks(dateTimeFmt().date.format(d));
}

/**
 * A report bucket label for a chart axis: the API sends an ISO date for EVERY granularity
 * (`reporting_service._bucket_ts` returns a local DATE), so a month bucket is 2026-12-01 and
 * printing it verbatim says "the first of December" when it means December, and a year bucket
 * says "the first of January" when it means the year.
 *
 * Short on purpose: an axis tick carries a position, not a record. Thirty daily ticks at 11px
 * fit "19/11" and collide as "2026-11-19". The tooltip, which has room, says the full date
 * through formatDate.
 */
export function formatBucketDate(
  value: string,
  granularity: 'day' | 'week' | 'month' | 'year' = 'day',
): string {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return value;
  const d = new Date(`${value}T00:00:00`);
  if (Number.isNaN(d.getTime())) return value;
  const locale = `${getLocale()}-u-nu-latn`;
  // THE BIDI MARKS COME OUT. `Intl` inserts RLM/LRM around the numeric runs of an Arabic date
  // pattern. In an RTL document that reads correctly; a chart axis is a coordinate space and its
  // wrapper is LTR (see the reports page), and there the mark turns "20/11" into "2011/" - the
  // separator jumps to the end and the label reads as a different date. Measured, not guessed:
  // the crop of the x axis showed 2011/, 2211/, 2411/ after the wrapper became LTR.
  const strip = (text: string) => text.replace(/[\u200e\u200f\u061c]/g, '');
  if (granularity === 'year') {
    return strip(new Intl.DateTimeFormat(locale, { year: 'numeric' }).format(d));
  }
  if (granularity === 'month') {
    return strip(new Intl.DateTimeFormat(locale, { month: 'short', year: '2-digit' }).format(d));
  }
  return strip(new Intl.DateTimeFormat(locale, { day: '2-digit', month: '2-digit' }).format(d));
}

/**
 * Quantity-like DECIMAL strings rendered to humans: "240.000" → "240",
 * "12.500" → "12.5". Keeps integers tight in badges/alerts without touching
 * server money formatting.
 */
export function formatQty(value: string | number | null | undefined): string {
  if (value === null || value === undefined) return '—';
  const raw = String(value).trim();
  if (raw === '' || !Number.isFinite(Number(raw))) return raw;
  return String(Number(raw));
}

/**
 * A byte count for a person: "512 B", "1.5 GB". The precision follows the size, because the reader's
 * question changes with it: free space needs one decimal in megabytes and none in terabytes. A missing
 * figure is an em dash, not a zero.
 */
export function formatBytes(value: number | null | undefined): string {
  if (value === null || value === undefined) return '\u2014';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let size = value;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  return `${size.toFixed(size >= 10 || unit === 0 ? 0 : 1)} ${units[unit]}`;
}

/**
 * Money formatted the way the SERVER rounds it.
 *
 * Python's `Decimal.quantize` defaults to ROUND_HALF_EVEN; JavaScript's
 * `toFixed` rounds half AWAY from zero. They agree everywhere except an exact
 * half piaster, where the screen quoted one piaster more than the refund the API
 * actually computes (returns screen: half a box at 24.69 shows 12.35, the server
 * refunds 12.34). Round in integer piasters, half to even, then format.
 */
export function formatMoneyHalfEven(value: number): string {
  const piasters = value * 100;
  const floor = Math.floor(piasters);
  const rest = piasters - floor;
  let rounded = floor;
  if (rest > 0.5 + 1e-9) rounded = floor + 1;
  else if (Math.abs(rest - 0.5) <= 1e-9) rounded = floor % 2 === 0 ? floor : floor + 1;
  const sign = rounded < 0 ? '-' : '';
  const abs = Math.abs(rounded);
  return `${sign}${Math.floor(abs / 100)}.${String(abs % 100).padStart(2, '0')}`;
}

/**
 * A deduction printed on paper or on screen: a discount, a return, a credit
 * note line. It carries its own minus sign, because a reader should not have to
 * know from the label that the number is taken away rather than added - on a
 * receipt the one line that subtracts must say so itself. One convention for
 * every deduction, so the sign is not a per-screen decision.
 *
 * U+2212 MINUS SIGN, not the hyphen: it is the same width as the digits beside
 * it, so the column still lines up.
 */
export function formatDeduction(amount: string | number): string {
  const raw = typeof amount === 'number' ? String(amount) : amount.trim();
  if (raw === '') return raw;
  if (raw.startsWith('-') || raw.startsWith('\u2212')) return raw;
  return Number(raw) === 0 ? raw : `\u2212${raw}`;
}
