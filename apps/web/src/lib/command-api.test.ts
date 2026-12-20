/**
 * The palette's API adapters (plan item 10, round 4).
 *
 * The one rule worth a test: a missing invoice is "no row", but a real failure
 * must still reach the palette's failed-source line, or an outage would look
 * like an empty search.
 */
import { describe, expect, it, vi } from 'vitest';

const lookupInvoiceForReturn = vi.fn();
vi.mock('./api', async () => {
  const actual = await vi.importActual<typeof import('./api')>('./api');
  return {
    ...actual,
    lookupInvoiceForReturn: (...args: unknown[]) => lookupInvoiceForReturn(...args),
    listCustomers: async () => [],
    searchMedications: async () => [],
    searchPosMedications: async () => [],
  };
});

const { realPaletteApi } = await import('./command-api');
const { ApiRequestError } = await import('./api');

describe('palette api adapters', () => {
  it('palette.a-missing-invoice-is-no-row: the 404 code the API uses means "not found"', async () => {
    lookupInvoiceForReturn.mockRejectedValueOnce(new ApiRequestError('E-VAL-001', 'not found'));
    await expect(realPaletteApi.lookupInvoice('b-1', 'INV-NOPE')).resolves.toBeNull();
  });

  it('palette.a-real-failure-still-surfaces: an outage is not an empty search', async () => {
    lookupInvoiceForReturn.mockRejectedValueOnce(new ApiRequestError('E-SYS-001', 'boom'));
    await expect(realPaletteApi.lookupInvoice('b-1', '2026/0001')).rejects.toThrow('boom');
  });
});
