/**
 * The palette's four sources, bound to the app's own API module (plan item 10).
 *
 * The plan requires that the palette adds no route: each function here calls the
 * route its own screen already uses. Two behaviours are worth naming:
 * - a missing invoice is not an error. For an unknown number the lookup route
 *   answers 404 with the code E-VAL-001 (pinned by the API's own test,
 *   apps/api/tests/test_returns_m7.py, the "INV-NOPE-9999" case). For a search
 *   box that means "no row", not "a source is down", so it returns null and the
 *   palette shows the other sources instead of a failed-source line. Every other
 *   error still propagates, so a real outage is still named.
 * - customers are searched among active ones, which is who a cashier can sell to.
 */
import {
  ApiRequestError,
  listCustomers,
  lookupInvoiceForReturn,
  searchMedications,
  searchPosMedications,
} from './api';
import type { PaletteApi } from './command-search';

export const realPaletteApi: PaletteApi = {
  searchPos: (branchId, term) => searchPosMedications(branchId, term),
  searchCatalog: (term) => searchMedications(term),
  searchCustomers: (term) => listCustomers({ search: term, activeOnly: true }),
  lookupInvoice: async (branchId, invoiceNumber) => {
    try {
      return await lookupInvoiceForReturn(branchId, invoiceNumber);
    } catch (error) {
      // The envelope carries a code, not an HTTP status, so the code decides.
      // Only this one call treats it as "no such invoice": its only inputs are a
      // branch and a non-empty number, so E-VAL-001 here cannot mean anything
      // else.
      if (error instanceof ApiRequestError && error.code === 'E-VAL-001') return null;
      throw error;
    }
  },
};
