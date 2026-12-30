import { aboutStates } from './states/about.mjs';
import { alertsStates } from './states/alerts.mjs';
import { auditStates } from './states/audit.mjs';
import { catalogSheetStates } from './states/catalog.mjs';
import { cashierStates } from './states/cashier.mjs';
import { complianceStates } from './states/compliance.mjs';
import { customerStates } from './states/customers.mjs';
import { financeStates } from './states/finance.mjs';
import { homeStates } from './states/home.mjs';
import { inventoryStates } from './states/inventory.mjs';
import { privacyStates } from './states/privacy.mjs';
import { purchasesStates } from './states/purchases.mjs';
import { miscStates } from './states/misc.mjs';
import { notificationsStates } from './states/notifications.mjs';
import { parkedStates } from './states/parked.mjs';
import { periodsStates } from './states/periods.mjs';
import { posStates } from './states/pos.mjs';
import { prescriptionStates } from './states/prescriptions.mjs';
import { receivablesStates } from './states/receivables.mjs';
import { returnsStates } from './states/returns.mjs';
import { rolesStates } from './states/roles.mjs';
import { settingsStates } from './states/settings.mjs';
import { setupStates } from './states/setup.mjs';
import { staffStates } from './states/staff.mjs';
import { shortagesStates } from './states/shortages.mjs';
import { stocktakeStates } from './states/stocktake.mjs';
import { tillsStates } from './states/tills.mjs';
import { usersStates } from './states/users.mjs';

export const STATES = {
  ...aboutStates,
  ...alertsStates,
  ...auditStates,
  ...catalogSheetStates,
  ...cashierStates,
  ...complianceStates,
  ...customerStates,
  ...financeStates,
  ...homeStates,
  ...inventoryStates,
  ...privacyStates,
  ...purchasesStates,
  ...miscStates,
  ...notificationsStates,
  ...parkedStates,
  ...periodsStates,
  ...posStates,
  ...prescriptionStates,
  ...receivablesStates,
  ...returnsStates,
  ...rolesStates,
  ...settingsStates,
  ...setupStates,
  ...staffStates,
  ...shortagesStates,
  ...stocktakeStates,
  ...tillsStates,
  ...usersStates,
};
