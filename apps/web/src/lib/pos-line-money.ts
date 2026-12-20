/**
 * A money figure on a screen must survive the trip back.
 *
 * The row's total is computed in integer cents (`lineCents`) and then handed to `formatMoney`,
 * which groups thousands and appends the currency. Everything downstream of that - a screenshot, a
 * printed receipt, a cashier adding up a column - reads the TEXT, not the cents. So the text is
 * parsed back and compared with the number it came from: if a formatter ever drops a group, moves a
 * decimal point, prints a unit the reader cannot parse, or is replaced by a locale that writes
 * 1.200,00, this returns false and the row says so instead of quietly displaying a number that no
 * longer means what the ledger charged.
 *
 * It cannot catch a wrong quantity or a wrong price - those are the engine's - but it is the one
 * check that can catch a wrong RENDERING, which is the family the baseline council found.
 */

const ARABIC_INDIC = '٠١٢٣٤٥٦٧٨٩';
const EXTENDED_ARABIC_INDIC = '۰۱۲۳۴۵۶۷۸۹';

/** Western digits, one decimal separator, no grouping: the canonical shape for parsing. */
function normalizeDigits(text: string): string {
  let out = '';
  for (const ch of text) {
    const a = ARABIC_INDIC.indexOf(ch);
    if (a !== -1) {
      out += String(a);
      continue;
    }
    const e = EXTENDED_ARABIC_INDIC.indexOf(ch);
    if (e !== -1) {
      out += String(e);
      continue;
    }
    // The Arabic decimal separator is a decimal point; the Arabic thousands separator is grouping.
    // A comma stays a comma: in this product it is grouping, and turning it into a dot here is how
    // "1,200.00" became two decimal points.
    if (ch === '٫') {
      out += '.';
      continue;
    }
    if (ch === '٬') {
      out += ',';
      continue;
    }
    out += ch;
  }
  return out;
}

/**
 * The value a person reads off the screen, in cents, or null when the text is not a money figure.
 *
 * Accepts the currency token anywhere (it is Arabic script or a symbol, and both are dropped), the
 * grouping comma, and a leading minus for a return. Rejects anything with two decimal separators,
 * more than two decimals, or a non-numeric body - because "1.200,00" and "1,200.00" are the same
 * digits and different money, and a parser that guesses is worse than one that refuses.
 */
export function parseMoneyText(text: string | null | undefined): number | null {
  if (text === null || text === undefined) return null;
  const raw = normalizeDigits(String(text)).trim();
  if (raw === '') return null;
  // The FIRST numeric run, and nothing else. A currency token can contain a dot - «ج.م» does - so
  // stripping punctuation out of the whole string turns one money figure into two decimal points.
  const match = raw.match(/[\u2212-]?[\d][\d.,]*/);
  if (!match) return null;
  let body = match[0];
  const negative = body.startsWith('-') || body.startsWith('\u2212');
  if (negative) body = body.slice(1);
  if (body === '') return null;
  const dots = (body.match(/\./g) ?? []).length;
  if (dots > 1) return null;
  if (dots === 1) {
    // A dot is the decimal point we write; every comma beside it must be grouping, which means
    // three digits in every group after the first. "1,200.00" is money; "1.200,00" is not ours.
    const parts = body.split('.');
    const whole = parts[0] ?? '';
    const frac = parts[1] ?? '';
    const groups = whole.split(',');
    if (!groups.slice(1).every((g) => g.length === 3)) return null;
    body = `${groups.join('')}.${frac}`;
  } else {
    const groups = body.split(',');
    if (groups.length === 1) {
      body = groups[0] ?? '';
    } else if (groups.slice(1).every((g) => g.length === 3)) {
      body = groups.join('');
    } else {
      // A comma with a one- or two-digit tail is a decimal comma: a locale we do not write.
      return null;
    }
  }
  if (!/^\d+(\.\d{1,2})?$/.test(body)) return null;
  const value = Number(body);
  if (!Number.isFinite(value)) return null;
  return Math.round(value * 100) * (negative ? -1 : 1);
}

/** True when the text a person reads is the amount the ledger charged, to the piastre. */
export function moneyTextMatches(text: string | null | undefined, cents: number): boolean {
  const parsed = parseMoneyText(text);
  return parsed !== null && parsed === Math.round(cents);
}
