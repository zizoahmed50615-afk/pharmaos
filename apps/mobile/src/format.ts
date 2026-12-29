/**
 * Money formatting for the mobile app, one place.
 *
 * The dashboard printed `String(card.value)` beside a «ج.م» suffix. The API declares that field
 * `string | number`, so a number arrived unformatted: no thousands separator, no fixed precision, and a value
 * that could read as an integer piastres count or a pound total depending on the row. The web app has had
 * formatMoney for exactly this; the phone had nothing, so it printed what it was given.
 *
 * Latin digits on purpose: the app's numerals rule is that a figure is printed in Latin digits inside an
 * isolated run, whatever the interface language.
 */

const SYMBOLS: Record<string, string> = { EGP: 'ج.م', USD: '$', EUR: '€', SAR: 'ر.س', AED: 'د.إ' };

export function currencySymbol(code: string): string {
  return SYMBOLS[code] ?? code;
}

export function formatMoney(amount: string | number | null | undefined, code: string): string {
  const symbol = currencySymbol(code);
  // A figure that is not there is not zero.
  if (amount === null || amount === undefined) return '—';
  const raw = typeof amount === 'number' ? String(amount) : amount.trim();
  if (raw === '' || !Number.isFinite(Number(raw))) return `${raw} ${symbol}`.trim();
  const formatted = new Intl.NumberFormat('en-EG-u-nu-latn', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(Number(raw));
  return `${formatted} ${symbol}`;
}
