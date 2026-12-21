// @vitest-environment jsdom
/**
 * THE COLUMN AND THE FIELD LAND TOGETHER, OR NEITHER DOES.
 *
 * The owner asked for a catalogue that reads like a spreadsheet, and one of the columns he named is الرف.
 * The list endpoint had no shelf on it, so a shelf column could only ever have been drawn from a fixture -
 * a capability the API did not have, painted in a table. This test is the seam: the grid renders the slot
 * when the response carries one, and says «غير محدد» in words when it does not. A row whose slot was never
 * recorded is a fact about that product; an empty cell is a blank the reader has to interpret, and a column
 * with no field behind it is a promise.
 *
 * The price column gets the same treatment for the same reason: a product with no price is not priced at
 * zero, and the cell says so rather than printing 0.00 or nothing.
 */
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { CatalogGrid, type CatalogRow } from '@/components/catalog-grid';
import { setI18nLocale, t } from '@/lib/i18n';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const ROWS: CatalogRow[] = [
  {
    id: 'm1',
    trade_name: 'Amoxicillin 500 mg 20 caps',
    trade_name_ar: 'أموكسيسيلين 500 مجم',
    scientific_name: 'Amoxicillin',
    manufacturer: 'مصر للمستحضرات الطبية',
    primary_barcode: '6221034100112',
    on_hand: '12',
    selling_price: '35.00',
    selling_packaging_id: 'pk1',
    shelf_location: 'A3',
    provenance: 'imported',
    requires_prescription: true,
    controlled_substance: false,
    is_active: true,
  },
  {
    id: 'm2',
    trade_name: 'Sterile water 10 mL',
    trade_name_ar: 'ماء معقم 10 مل',
    scientific_name: null,
    manufacturer: null,
    primary_barcode: null,
    on_hand: '0',
    selling_price: null,
    selling_packaging_id: null,
    shelf_location: null,
    provenance: 'manual',
    requires_prescription: false,
    controlled_substance: false,
    is_active: true,
  },
];

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  setI18nLocale('ar');
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

function render(rows: CatalogRow[]) {
  act(() => {
    root.render(
      <CatalogGrid
        rows={rows}
        sort={{ column: 'name', direction: 'asc', sortable: true, onSort: vi.fn() }}
        canEdit
        branchId="b1"
        currency="EGP"
        totalInCatalogue={rows.length}
        onOpenRow={vi.fn()}
        onSaved={vi.fn()}
      />,
    );
  });
}

describe('the catalogue sheet', () => {
  it('renders the shelf column and the slot the response carries', () => {
    render(ROWS);
    const headers = Array.from(container.querySelectorAll('thead th')).map(
      (th) => th.textContent ?? '',
    );
    expect(headers.some((label) => label.includes(t('catalog.shelf')))).toBe(true);
    const shelfCells = Array.from(container.querySelectorAll('[data-catalog-cell="shelf"]'));
    expect(shelfCells).toHaveLength(2);
    expect(shelfCells[0]?.textContent).toContain('A3');
  });

  it('says a slot is not recorded instead of leaving the cell blank', () => {
    render(ROWS);
    const shelfCells = Array.from(container.querySelectorAll('[data-catalog-cell="shelf"]'));
    expect(shelfCells[1]?.textContent).toContain(t('catalog.grid_shelf_unset'));
    // The same absence, stated in words rather than as a zero, for the two facts that have one.
    const priceCells = Array.from(container.querySelectorAll('[data-catalog-cell="price"]'));
    expect(priceCells[0]?.textContent).toContain('35.00');
    expect(priceCells[1]?.textContent).toContain(t('catalog.unpriced'));
    const ingredientCells = Array.from(
      container.querySelectorAll('[data-catalog-cell="ingredient"]'),
    );
    expect(ingredientCells[1]?.textContent).toContain(t('catalog.grid_blank'));
  });

  it('carries every column the owner named, in one row of headers', () => {
    render(ROWS);
    const headers = Array.from(container.querySelectorAll('thead th')).map(
      (th) => th.textContent ?? '',
    );
    for (const label of [
      t('catalog.col_name'),
      t('catalog.scientific_name'),
      t('catalog.col_manufacturer'),
      t('catalog.barcode'),
      t('catalog.col_stock'),
      t('catalog.col_price'),
      t('catalog.shelf'),
      t('catalog.status'),
    ]) {
      expect(headers.some((text) => text.includes(label))).toBe(true);
    }
  });
});
