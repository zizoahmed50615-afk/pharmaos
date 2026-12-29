/**
 * The catalogue's two day-one facts, guarded where they are read.
 *
 * A product this branch has never received is not a product that sold out, and a product created
 * from the catalogue is not sellable until it has a packaging level and a barcode. Both were true
 * in the API and invisible on the screen: the stock cell printed a bare 0 for a product nobody had
 * received, and the create form produced a row the till then refused.
 *
 * Source scans, not renders: the failures being guarded are deletions and regressions of ORDER
 * (a number printed before the never-received check is a number, whatever follows it).
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const read = (rel: string) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8');

const grid = read('../components/catalog-grid.tsx');
const page = read('../app/(app)/catalog/page.tsx');
const i18n = read('../lib/i18n.ts');
const [arHalf = '', enHalf = ''] = i18n.split(/\n {2}en: \{/);

describe('catalogue: zero on hand is two facts', () => {
  it('never-received.is-checked-before-the-number-is-printed', () => {
    const cell = grid.slice(grid.indexOf("if (column.key === 'on_hand')"));
    const check = cell.indexOf('row.never_received === true');
    const number = cell.indexOf("{row.on_hand ?? '0'}");
    expect(check, 'the never-received check is missing from the stock cell').toBeGreaterThan(-1);
    expect(number, 'the zero badge is gone; a sold-out product still prints 0').toBeGreaterThan(-1);
    // The check must come first: a 0 printed above the sentence is still a 0 to a reader.
    expect(check).toBeLessThan(number);
    expect(cell).toContain("t('catalog.stock_never_received')");
  });

  it('never-received.is-not-out-of-stock-in-the-status-column', () => {
    const facts = grid.slice(
      grid.indexOf('function statusFacts('),
      grid.indexOf('interface EditState'),
    );
    expect(facts).toContain('row.never_received === true');
    expect(facts).toContain("t('catalog.status_never_received')");
    // The sold-out fact stays for a product that was received: the two are exclusive, not merged.
    expect(facts).toContain("t('catalog.status_out')");
    expect(facts.indexOf('catalog.status_never_received')).toBeLessThan(
      facts.indexOf('catalog.status_out'),
    );
  });

  it('never-received.the-row-type-carries-the-fact', () => {
    expect(grid).toContain('never_received?: boolean;');
    expect(page).toContain('never_received?: boolean;');
  });
});

describe('catalogue: the create form produces a sellable product', () => {
  it('create.sends-packaging-and-barcode-in-the-same-request', () => {
    const mut = page.slice(page.indexOf('const createMut = useMutation('));
    expect(mut).toContain("apiFetch<Med>('/api/v1/medications'");
    expect(mut).toContain('packaging: {');
    // The landed body: level, a REAL unit id, its name, qty_in_parent null, the price, and the two
    // flags. A packaging level with no unit is the 422 this shape exists to avoid.
    for (const field of [
      'level: 1',
      'unit_id: unit.id',
      'name_ar: unit.name_ar',
      'qty_in_parent: null',
      'selling_price: price',
      'is_sellable: true',
      'is_default_sale: true',
    ]) {
      expect(mut, 'packaging is missing ' + field).toContain(field);
    }
    // The barcode is a PLAIN STRING: the service types it (EAN13) and attaches it to the level the
    // till sells by default, so a client that sends a type invents a field the API does not take.
    expect(mut).toContain("...(barcode !== '' ? { barcode } : {})");
    expect(mut).not.toContain('barcode_type');
    // Only when asked for: an untouched form creates what it created before.
    expect(mut).toContain('const price = form.selling_price.trim();');
    expect(mut).toContain('const barcode = form.barcode.trim();');
  });

  it('create.the-unit-is-chosen-deliberately-and-never-invented', () => {
    // The unit decides what the price means. No default, no invented unit, no null: the form asks.
    expect(page).toContain("unit_id: ''");
    expect(page).toContain("t('catalog.new_unit_choose')");
    expect(page).toContain("form.selling_price.trim() !== '' && !form.unit_id");
    expect(page).toContain('listUnits');
  });

  it('create.invents-no-stock', () => {
    const mut = page.slice(page.indexOf('const createMut = useMutation('));
    // Stock is a fact about a delivery. A quantity or a batch typed on a product form is stock
    // nobody received, and the first stocktake finds it missing.
    expect(mut).not.toContain('quantity');
    expect(mut).not.toContain('batch');
    expect(mut).not.toContain('on_hand');
  });

  it('create.the-form-asks-for-the-two-fields', () => {
    const form = page.slice(page.indexOf('className="grid grid-cols-1 gap-4 sm:grid-cols-2"'));
    expect(form).toContain("t('catalog.new_selling_price')");
    expect(form).toContain("t('catalog.barcode')");
    expect(page).toContain("selling_price: '',");
    expect(page).toContain("barcode: '',");
    expect(page).toContain("unit_id: '',");
  });
});

describe('dictionary text', () => {
  it('keys.exist-in-both-languages', () => {
    for (const key of [
      'catalog.stock_never_received',
      'catalog.status_never_received',
      'catalog.new_selling_price',
    ]) {
      expect(arHalf.includes("'" + key + "':"), 'missing in ar: ' + key).toBe(true);
      expect(enHalf.includes("'" + key + "':"), 'missing in en: ' + key).toBe(true);
    }
  });
});
