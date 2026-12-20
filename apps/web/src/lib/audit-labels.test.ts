/**
 * THE AUDIT DETAILS BLOCK PRINTS THE PRODUCT'S WORDS AND THE ROW'S UNITS.
 *
 * Written against the defect a scorer found on the screen at 8/10: the expanded panel printed
 * eight labels, seven in Arabic and one a stored column name - `discount_amount 37.50` beside
 * «العملة EGP» - and the panel's two amounts carried no unit while the row directly above printed
 * «37.50 ج.م». So the two things this file holds true are the two things that failed:
 *
 *   1. the money list the web copy carries is the API's list, because the API decides which
 *      metadata key becomes the row's amount and the panel must agree with the row. A copy that
 *      drifts is exactly the defect: the API prices `discount_amount`, the screen does not, and
 *      one amount is printed two ways on one screen;
 *   2. every key on that list has a name in Arabic, so a money line can never be the line that
 *      leaks a raw identifier into the label position.
 */

import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

import {
  currencyDisplay,
  isCurrencyMetaKey,
  isMoneyMetaKey,
  META_UNKNOWN_LABEL_KEY,
  metaLabelKey,
  metaValueText,
  MONEY_META_KEYS,
} from './audit-labels';
import { formatMoney } from './format';

/** The API's own list, read from the file that owns it - not a second hand-kept copy. */
const API_SOURCE = readFileSync(
  new URL('../../../api/src/pharmaos_api/services/audit_query_service.py', import.meta.url),
  'utf8',
);
const API_MONEY_KEYS = [
  ...((API_SOURCE.match(/MONEY_KEYS: tuple\[str, \.\.\.\] = \(([\s\S]*?)\)/) ?? [])[1] ?? '').matchAll(
    /"([a-z_]+)"/g,
  ),
].map((match) => match[1]);

describe('the audit details block', () => {
  it('reads the money keys from the API rather than a list of its own', () => {
    // A parser that found nothing would pass every assertion below by comparing two empty lists.
    expect(API_MONEY_KEYS.length).toBeGreaterThan(10);
    expect([...MONEY_META_KEYS]).toEqual(API_MONEY_KEYS);
  });

  it('formats a money value through the same function the row uses', () => {
    expect(metaValueText('discount_amount', '37.50', 'EGP')).toBe(formatMoney('37.50', 'EGP'));
    expect(metaValueText('total', '337.50', 'EGP')).toBe('337.50\u00A0ج.م');
    expect(isMoneyMetaKey('discount_amount')).toBe(true);
  });

  it('keeps a figure whose currency nobody recorded, and says what is missing', () => {
    // The API's own rule: money without a currency travels as written instead of posing as an
    // amount. The screen follows it rather than inventing a unit.
    expect(metaValueText('total', '12.00', null)).toBe('12.00 (العملة مش مسجّلة)');
  });

  it('leaves every other value exactly as it was stored', () => {
    expect(metaValueText('invoice_number', 'INV-2026-009704', 'EGP')).toBe('INV-2026-009704');
    expect(metaValueText('line_count', 4, 'EGP')).toBe('4');
    expect(metaValueText('note', null, null)).toBe('—');
  });

  it('names every money key in Arabic, so no money line can leak a raw key', () => {
    const unnamed = MONEY_META_KEYS.filter((key) => metaLabelKey(key) === null);
    expect(unnamed).toEqual([]);
  });

  it('says a currency in the reader\'s language, and keeps a code it has no symbol for', () => {
    // The panel printed «العملة EGP» beside amounts reading «37.50 ج.م»: one currency, two
    // languages. The same table the amounts use now decides, and a code with no entry prints as
    // itself in a literal island rather than being guessed at.
    expect(isCurrencyMetaKey('currency_code')).toBe(true);
    expect(currencyDisplay('EGP')).toEqual({ text: 'ج.م', literal: false });
    expect(currencyDisplay('XAF')).toEqual({ text: 'XAF', literal: true });
  });

  it('names an unknown key with a generic label instead of the key itself', () => {
    expect(metaLabelKey('discount_amount')).toBe('audit.meta.discount_amount');
    expect(metaLabelKey('a_key_the_product_has_never_written')).toBeNull();
    // The generic label is a sentence about the line, not a guess at the key's meaning.
    expect(META_UNKNOWN_LABEL_KEY).toBe('audit.meta.unknown');
  });
});
