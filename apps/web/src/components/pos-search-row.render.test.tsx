/**
 * The POS search row, rendered: the price, the strength and the INN reach the screen.
 *
 * This is the end of a chain whose middle was broken for a week. The API sent no
 * price, the web type declared no price, the row drew no price, and the harness
 * fixture invented one - so every check was green and the cashier chose between
 * near-identical trade names with nothing but the name. The chain now reads:
 *
 *   PosSearchItemOut (server model) -> api-contract.json -> fixtures.ts
 *     -> PosSearchItem (web type) -> this row -> pixels
 *
 * The server end is proven in apps/api/tests/test_pos_api.py, the contract ends in
 * fixture-contract.test.ts and test_harness_contract.py. This file proves the last
 * link, because "the type has the field" is not the same claim as "the row draws
 * it" - the page mapped the three fields and the markup never read them, which is
 * exactly the shape of the original defect one layer down.
 */
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import { formatMoney } from '@/lib/format';

import { PosSearchRow, type PosSearchRowHit } from './pos-search-row';

const base: PosSearchRowHit = {
  id: 'm1',
  trade_name: 'CONCOR 5MG 30 F.C. TABS',
  trade_name_ar: 'كونكور 5 مجم 30 قرص مغلف',
  shelf_location: 'A1',
  on_hand: '12',
  price: '42.00',
  strength: '5mg',
  scientific_name: 'Bisoprolol',
  match: 'exact',
};

function render(hit: PosSearchRowHit): string {
  return renderToStaticMarkup(
    <PosSearchRow hit={hit} currency="EGP" active={false} onHover={() => {}} onPick={() => {}} />,
  );
}

describe('POS search row', () => {
  it('price.reaches-the-row: the number the choice is made on is on the screen', () => {
    const html = render(base);
    expect(html).toContain('data-pos-result-price');
    // The server's value, formatted for display - not a number this file derived.
    expect(html).toContain(formatMoney('42.00', 'EGP'));
    expect(html).toContain('42.00');
  });

  it('identity.reaches-the-row: strength and INN are drawn', () => {
    const html = render(base);
    expect(html).toContain('data-pos-result-identity');
    expect(html).toContain('5mg');
    expect(html).toContain('Bisoprolol');
  });

  it('identity.separates-near-identical-names: the two rows differ where the name does not', () => {
    const five = render(base);
    const ten = render({ ...base, id: 'm2', strength: '10mg', scientific_name: 'Bisoprolol' });
    // Same trade name, same INN, different pack strength: the only thing that
    // separates them is the field this row gained.
    expect(five).toContain('5mg');
    expect(ten).toContain('10mg');
    expect(five).not.toContain('10mg');
  });

  it('identity.reads-one-way: the INN leads, the strength follows, in one LTR island', () => {
    // At 390 the two values do not fit on one line. As separate inline runs in an
    // RTL paragraph the strength went first and the INN dropped below it, so the
    // row read "1g" and then the ingredient - the dose before the molecule - with
    // the separator left dangling at the end of the second line.
    const html = render({
      ...base,
      strength: '1g',
      scientific_name: 'Amoxicillin + Clavulanic acid',
    });
    const identity = html.slice(html.indexOf('data-pos-result-identity'));
    expect(identity).toContain('dir="ltr"');
    const inn = identity.indexOf('Amoxicillin + Clavulanic acid');
    const dose = identity.indexOf('1g');
    expect(inn).toBeGreaterThan(-1);
    expect(dose).toBeGreaterThan(inn);
    // The separator binds to the value that follows it, so a wrap can never end a
    // line on a dot with nothing after it.
    expect(identity).toContain('\u00a0');
  });

  it('identity.null-is-silence: a row the catalogue cannot describe invents nothing', () => {
    const html = render({ ...base, strength: null, scientific_name: null });
    expect(html).not.toContain('data-pos-result-identity');
    // Not inherited from the row above, and not a placeholder that reads as a value.
    expect(html).not.toContain('5mg');
    expect(html).not.toContain('Bisoprolol');
    expect(html).not.toContain('null');
  });

  it('price.null-is-not-zero: an unpriced pack says so instead of reading as free', () => {
    const html = render({ ...base, price: null });
    expect(html).toContain('data-pos-result-price');
    expect(html).toContain('—');
    expect(html).not.toContain('0.00');
  });

  it('stock.and-shelf-still-draw: the fields the row already had are untouched', () => {
    const html = render(base);
    expect(html).toContain('A1');
    expect(html).toContain('12');
  });
});
