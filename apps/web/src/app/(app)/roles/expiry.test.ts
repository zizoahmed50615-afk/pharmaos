/**
 * The expiry field parses what a person types, and refuses what is not a date.
 *
 * It exists because `<input type="date">` showed `mm/dd/yyyy` in an Arabic screen: the control's
 * format is the browser's, not the product's. This is the parser behind the text field that replaced
 * it, tested for the two ways a hand-typed date goes wrong - a shape the reader did not expect, and a
 * day that does not exist.
 */

import { describe, expect, it } from 'vitest';

import { parseExpiry } from '@/app/(app)/roles/page';

describe('the grant expiry', () => {
  it('reads day/month/year, in Latin or Arabic-Indic digits', () => {
    expect(parseExpiry('31/01/2027')).toEqual({ ok: true, iso: '2027-01-31T23:59:59' });
    expect(parseExpiry('٣١/٠١/٢٠٢٧')).toEqual({ ok: true, iso: '2027-01-31T23:59:59' });
    expect(parseExpiry('1/2/2027')).toEqual({ ok: true, iso: '2027-02-01T23:59:59' });
  });

  it('keeps the whole of the last day, because a grant that expires on the 31st is good on the 31st', () => {
    expect(parseExpiry('31/01/2027')).toMatchObject({ iso: '2027-01-31T23:59:59' });
  });

  it('is empty when nothing is typed: expiry is optional', () => {
    expect(parseExpiry('   ')).toEqual({ ok: true, iso: null });
  });

  it('refuses a day that does not exist rather than rolling it into the next month', () => {
    expect(parseExpiry('31/02/2027')).toEqual({ ok: false });
    expect(parseExpiry('00/01/2027')).toEqual({ ok: false });
    expect(parseExpiry('01/13/2027')).toEqual({ ok: false });
  });

  it('refuses a shape it cannot read', () => {
    expect(parseExpiry('2027-01-31')).toEqual({ ok: false });
    expect(parseExpiry('31 يناير')).toEqual({ ok: false });
    expect(parseExpiry('31/1/27')).toEqual({ ok: false });
  });
});
