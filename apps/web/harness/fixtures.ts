/**
 * Fixtures for the render harness. Invented, never his data: a pharmacy with one
 * branch, a handful of rows, Arabic names, so a page can be looked at.
 */
/**
 * THE IMPORT LIST. One file per route family under `fixtures/`, spread in this order.
 *
 * The split exists for the same reason `harness/states/<page>.mjs` does: 2,488 lines of routes in one
 * object meant two lanes adding fixtures conflicted on the same file, and the conflict was always
 * mechanical. `check:fixtures-queue` refuses a family file nothing imports, an import nothing spreads,
 * and a duplicate route key that would silently win.
 */
import { cashierFixtures } from './fixtures/cashier';
import { complianceFixtures } from './fixtures/compliance';
import { customersFixtures } from './fixtures/customers';
import { inventoryFixtures } from './fixtures/inventory';
import { posFixtures } from './fixtures/pos';
import { periodsFixtures } from './fixtures/periods';
import { purchasesFixtures } from './fixtures/purchases';
import { reportsFixtures } from './fixtures/reports';
import { rolesFixtures } from './fixtures/roles';
import { setupFixtures } from './fixtures/setup';
import { staffFixtures } from './fixtures/staff';
import { sharedFixtures } from './fixtures/shared';

export const fixtures: Record<string, unknown> = {
  ...cashierFixtures,
  ...complianceFixtures,
  ...customersFixtures,
  ...inventoryFixtures,
  ...posFixtures,
  ...periodsFixtures,
  ...purchasesFixtures,
  ...reportsFixtures,
  ...rolesFixtures,
  ...setupFixtures,
  ...staffFixtures,
  ...sharedFixtures,
};
