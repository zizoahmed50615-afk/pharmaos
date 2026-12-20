/**
 * Running the palette's sources, including the case where one of them breaks
 * (plan item 10, round 2).
 *
 * The plan's edge case: a failing or slow source must not take the panel down -
 * the rest still show, and the failed one is named. That is a property of this
 * module, so it is proven here with fake APIs, including the negative controls
 * (no permission, no term, a term that is not an invoice number).
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { PERMISSIONS, setEffectivePermissions, systemRoleHasPermission } from '@pharmaos/shared';

import { PALETTE_MAX_PER_KIND } from './command-sources';
import {
  looksLikeInvoiceNumber,
  runnableSources,
  searchPalette,
  type PaletteApi,
} from './command-search';

const fakeApi = (overrides: Partial<PaletteApi> = {}): PaletteApi => ({
  searchPos: vi.fn(async () => [
    { medication_id: 'med-1', trade_name: 'Panadol', trade_name_ar: 'بنادول' },
  ]),
  searchCatalog: vi.fn(async () => [
    { id: 'med-1', trade_name: 'Panadol', trade_name_ar: 'بنادول' },
  ]),
  searchCustomers: vi.fn(async () => [{ id: 'cus-1', name: 'سارة', phone: '0100' }]),
  lookupInvoice: vi.fn(async () => ({
    invoice_id: 'inv-1',
    invoice_number: '2026/0001',
    status: 'paid',
  })),
  ...overrides,
});

describe('palette search', () => {
  // The sources are gated on the SERVER's permission set now (hasPermission ignores the role code), so a unit
  // test has to fill it the way the shell does - through setEffectivePermissions - or every source is filtered
  // out and the module looks broken. Same cause, same fix as command-palette.test.tsx.
  beforeEach(() => {
    setEffectivePermissions(
      Object.keys(PERMISSIONS).filter((code) => systemRoleHasPermission('super_admin', code)),
    );
  });

  it('palette.partial-failure: one source down, the rest still answer', async () => {
    const api = fakeApi({
      searchCatalog: vi.fn(async () => {
        throw new Error('catalog is down');
      }),
    });
    const out = await searchPalette({
      role: 'super_admin',
      term: 'pana',
      branchId: 'b-1',
      api,
    });
    expect(out.failed).toEqual(['catalog']);
    expect(out.results.map((result) => result.kind)).toEqual(['pos', 'customers']);
  });

  it('palette.no-permission-no-call: the route is never asked', async () => {
    // THE NEGATIVE CONTROL, and it has to set the state it is testing: a session whose permission set does not
    // carry the source's permission. Without this the beforeEach's super_admin set makes the assertion
    // untestable, and a negative control that cannot fail is not one.
    setEffectivePermissions([]);
    const api = fakeApi();
    const out = await searchPalette({ role: 'viewer', term: 'pana', branchId: 'b-1', api });
    expect(api.searchPos).not.toHaveBeenCalled();
    expect(out.results.map((result) => result.kind)).not.toContain('pos');
  });

  it('palette.an-empty-term-calls-nothing: opening the panel is not a search', async () => {
    const api = fakeApi();
    const out = await searchPalette({ role: 'super_admin', term: '   ', branchId: 'b-1', api });
    expect(out).toEqual({ results: [], failed: [], truncated: [] });
    expect(api.searchPos).not.toHaveBeenCalled();
    expect(api.searchCatalog).not.toHaveBeenCalled();
    expect(api.searchCustomers).not.toHaveBeenCalled();
    expect(api.lookupInvoice).not.toHaveBeenCalled();
  });

  it('palette.invoice-source-only-for-a-number: no 404 per letter', () => {
    expect(looksLikeInvoiceNumber('2026/0001')).toBe(true);
    expect(looksLikeInvoiceNumber('1234')).toBe(true);
    expect(looksLikeInvoiceNumber('pana')).toBe(false);
    expect(looksLikeInvoiceNumber('12')).toBe(false);
    expect(runnableSources('super_admin', 'pana').map((source) => source.kind)).not.toContain(
      'invoices',
    );
    expect(runnableSources('super_admin', '2026/0001').map((source) => source.kind)).toContain(
      'invoices',
    );
  });

  it('palette.results-carry-the-five-fields-and-the-right-screen', async () => {
    const out = await searchPalette({
      role: 'super_admin',
      term: '2026/0001',
      branchId: 'b-1',
      api: fakeApi(),
    });
    for (const result of out.results) {
      expect(Object.keys(result).sort()).toEqual(['href', 'id', 'kind', 'subtitle', 'title']);
      expect(result.href.startsWith('/')).toBe(true);
    }
    const invoice = out.results.find((result) => result.kind === 'invoices');
    expect(invoice).toMatchObject({ href: '/returns', title: '2026/0001', subtitle: 'paid' });
    // An Arabic trade name is what the pharmacist reads.
    const pos = out.results.find((result) => result.kind === 'pos');
    expect(pos?.title).toBe('بنادول');
  });

  it('palette.a-missing-invoice-is-not-an-error: no row, no failure', async () => {
    const out = await searchPalette({
      role: 'super_admin',
      term: '9999/9999',
      branchId: 'b-1',
      api: fakeApi({ lookupInvoice: vi.fn(async () => null) }),
    });
    expect(out.failed).toEqual([]);
    expect(out.results.some((result) => result.kind === 'invoices')).toBe(false);
  });

  it('palette.a-kind-is-capped-and-says-so: five rows, then the screen itself', async () => {
    const many = Array.from({ length: PALETTE_MAX_PER_KIND + 3 }, (_, i) => ({
      id: `med-${i}`,
      trade_name: `Med ${i}`,
      trade_name_ar: null,
    }));
    const out = await searchPalette({
      role: 'super_admin',
      term: 'med',
      branchId: 'b-1',
      api: fakeApi({ searchCatalog: vi.fn(async () => many) }),
    });
    expect(out.results.filter((row) => row.kind === 'catalog')).toHaveLength(PALETTE_MAX_PER_KIND);
    expect(out.truncated).toEqual(['catalog']);
  });

  it('palette.exactly-at-the-cap-is-not-truncated: no "more" line for nothing', async () => {
    const exact = Array.from({ length: PALETTE_MAX_PER_KIND }, (_, i) => ({
      id: `med-${i}`,
      trade_name: `Med ${i}`,
      trade_name_ar: null,
    }));
    const out = await searchPalette({
      role: 'super_admin',
      term: 'med',
      branchId: 'b-1',
      api: fakeApi({ searchCatalog: vi.fn(async () => exact) }),
    });
    expect(out.truncated).toEqual([]);
    expect(out.results.filter((row) => row.kind === 'catalog')).toHaveLength(PALETTE_MAX_PER_KIND);
  });
});
