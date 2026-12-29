/**
 * The variant fixtures: what a page answers when a state asks it a narrower question.
 *
 * Split out of `harness/entry.tsx` on 2026-12-19, commit 2 of 4. Each block is one page's variant answers -
 * the oversell rows and their payload, the settings fixture with its nullable fields, and the prescription
 * register's four shapes (list, empty, many, controlled).
 *
 * THE `if (RX_VARIANT !== 'off')` AT THE END IS NOT A DECLARATION AND MUST STAY AT MODULE LEVEL: it MUTATES
 * `fixtures`, adding /api/v1/prescriptions, /api/v1/prescriptions/rx-1 and two customers. It runs when this
 * module is imported, which is before `window.fetch` is installed in entry.tsx - the same order it ran in
 * when the two lived in one file. If it ever runs after the stub is installed, RX1 renders a page whose
 * fixtures were never applied, and the verdict comparison is what catches that.
 */
import type * as posApi from '@/lib/api';
import { fixtures } from '../fixtures';
import { params, BASELINE_FIXTURE } from './params';

export type DdiCheckResultFixture = Awaited<ReturnType<typeof posApi.checkPosDrugInteractions>>;

// ?query=not-enrolled and ?query=no-tax-profile put the compliance screen in the two states
// where the branch cannot issue an e-receipt, so the line that says so has a frame rather
// than only an assertion. Everything else about the page is the ordinary branch.
export const COMPLIANCE_VARIANT = params.get('query');

// OVERSELL VARIANCES (20261218000100). The record a pharmacy opens after a stock count: three
// sale lines that went out over the recorded count, one of them partly returned since, one
// valued at no known cost. The shapes are the route's own - every field the API sends, in the
// API's own spelling - because a fixture that invents a field photographs a state the product
// cannot be in.
//
// ?query= selects the state: oversell-empty (a period with nothing to show), oversell-nomoney
// (a caller without the financial permission: the money keys are ABSENT, not zero), plus
// oversell-loading, oversell-error and oversell-many in the fetch shim below.
export const OVERSELL_ROWS = [
  {
    variance_id: 'ov1',
    acknowledged_at: '2026-12-18T10:12:00+02:00',
    invoice_id: 'inv-1',
    invoice_number: 'INV-20261218-0004',
    medication_id: 'm1',
    trade_name: 'PANADOL TEST 500MG 20 TABS',
    trade_name_ar: 'باندول تجريبي 500 مجم 20 قرص',
    quantity_sold: '480.000',
    quantity_allocated: '126.000',
    shortfall: '354.000',
    shortfall_returned: '0.000',
    outstanding: '354.000',
    unit_cost_source: 'branch_last_batch',
    acknowledged_by: 'مصطفى',
    unit_cost: '2.0000',
    shortfall_value: '708.00',
    outstanding_value: '708.00',
  },
  {
    variance_id: 'ov2',
    acknowledged_at: '2026-12-17T16:40:00+02:00',
    invoice_id: 'inv-2',
    invoice_number: 'INV-20261217-0031',
    medication_id: 'm2',
    trade_name: 'AUGMENTIN 1G 14 TABS',
    trade_name_ar: 'أوجمنتين 1 جم 14 قرص',
    quantity_sold: '20.000',
    quantity_allocated: '12.000',
    shortfall: '8.000',
    shortfall_returned: '4.000',
    outstanding: '4.000',
    unit_cost_source: 'other_branch_last_batch',
    acknowledged_by: 'هدى',
    unit_cost: '18.5000',
    shortfall_value: '148.00',
    outstanding_value: '74.00',
  },
  {
    variance_id: 'ov3',
    acknowledged_at: '2026-12-16T09:05:00+02:00',
    invoice_id: 'inv-3',
    invoice_number: 'INV-20261216-0007',
    medication_id: 'm3',
    trade_name: 'VOLTAREN 50MG 20 TABS',
    trade_name_ar: 'فولتارين 50 مجم 20 قرص',
    quantity_sold: '6.000',
    quantity_allocated: '1.000',
    shortfall: '5.000',
    shortfall_returned: '0.000',
    outstanding: '5.000',
    unit_cost_source: 'none',
    acknowledged_by: null,
    unit_cost: '0.0000',
    shortfall_value: '0.00',
    outstanding_value: '0.00',
  },
  // THE ROW THAT TELLS THE TWO ROUNDING CONVENTIONS APART. One unit at a unit cost of 4.1650 is
  // exactly the price the adversarial lane used to put the summary a tenth of a pound over its own
  // column: Python's Decimal rounds it HALF EVEN to 4.16, Postgres' ROUND on numeric rounds it HALF
  // AWAY FROM ZERO to 4.17, and the old screen printed the first while the total counted the second.
  // A fixture whose every value rounds the same way under both conventions cannot tell you which one
  // the code uses - so this row exists, and the summary assertion now has to reconcile a cell that
  // only one of the two conventions can produce.
  {
    variance_id: 'ov4',
    acknowledged_at: '2026-12-16T11:20:00+02:00',
    invoice_id: 'inv-4',
    invoice_number: 'INV-20261216-0011',
    medication_id: 'm4',
    trade_name: 'ZITHROMAX 500MG 3 TABS',
    trade_name_ar: 'زيثروماكس 500 مجم 3 أقراص',
    quantity_sold: '2.000',
    quantity_allocated: '1.000',
    shortfall: '1.000',
    shortfall_returned: '0.000',
    outstanding: '1.000',
    unit_cost_source: 'branch_last_batch',
    acknowledged_by: 'هدى',
    unit_cost: '4.1650',
    shortfall_value: '4.17',
    outstanding_value: '4.17',
  },
];

export function oversellPayload(withMoney: boolean) {
  const rows = (
    BASELINE_FIXTURE ? OVERSELL_ROWS.filter((r) => r.variance_id !== 'ov4') : OVERSELL_ROWS
  ).map((row) => {
    if (withMoney) return row;
    const { unit_cost, shortfall_value, outstanding_value, ...rest } = row;
    void unit_cost;
    void shortfall_value;
    void outstanding_value;
    return rest;
  });
  const empty = COMPLIANCE_VARIANT === 'oversell-empty';
  // A NEGATIVE OUTSTANDING IS A FIXTURE THE PRODUCT CANNOT PRODUCE, and it is here on purpose.
  // `outstanding = shortfall - shortfall_returned` is unclamped in the SQL and in the item builder, so
  // a negative is representable; the only route to it is returning more units than the line recorded as
  // unbatched, and return_service.py refuses that under a row lock with a 409. So no pharmacy can reach
  // this row, and nobody may read this frame as a state a pharmacy can be in. What it proves is the one
  // thing the other five states cannot: that a negative figure is ISOLATED - `dir="ltr"` - and paints as
  // "-1" rather than as "1-", which is what a bare minus does inside right-to-left text.
  const negative = COMPLIANCE_VARIANT === 'oversell-negative';
  const negativeRow = {
    variance_id: 'ov-negative',
    acknowledged_at: '2026-12-15T11:20:00+02:00',
    invoice_id: 'inv-neg',
    invoice_number: 'INV-20261215-0012',
    medication_id: 'm4',
    trade_name: 'CONGESTAL 20 TABS',
    trade_name_ar: 'كونجستال 20 قرص',
    quantity_sold: '4.000',
    quantity_allocated: '0.000',
    shortfall: '3.000',
    shortfall_returned: '4.000',
    outstanding: '-1.000',
    unit_cost_source: 'branch_last_batch',
    acknowledged_by: 'هدى',
    unit_cost: '7.2500',
    shortfall_value: '21.75',
    outstanding_value: '-7.25',
  };
  const shown = empty ? [] : negative ? [...rows, negativeRow] : rows;
  const num = (r: object, key: string): number => Number((r as Record<string, unknown>)[key] ?? 0);
  const totals = shown.reduce(
    (acc, r) => ({
      shortfall: acc.shortfall + num(r, 'shortfall'),
      returned: acc.returned + num(r, 'shortfall_returned'),
      outstanding: acc.outstanding + num(r, 'outstanding'),
      value: acc.value + (withMoney ? num(r, 'shortfall_value') : 0),
      outstandingValue: acc.outstandingValue + (withMoney ? num(r, 'outstanding_value') : 0),
    }),
    { shortfall: 0, returned: 0, outstanding: 0, value: 0, outstandingValue: 0 },
  );
  const data: Record<string, unknown> = {
    branch_id: 'b1',
    date_from: '2026-11-20',
    date_to: '2026-12-18',
    q: null,
    skip: 0,
    limit: 25,
    line_count: shown.length,
    shortfall_quantity: totals.shortfall.toFixed(3),
    returned_quantity: totals.returned.toFixed(3),
    outstanding_quantity: totals.outstanding.toFixed(3),
    items: shown,
  };
  if (withMoney) {
    data.value = totals.value.toFixed(2);
    data.outstanding_value = totals.outstandingValue.toFixed(2);
    // Counted over the whole set, not the page: the qualification and the total have to answer
    // about the same population.
    data.uncosted_units = shown
      .filter((r) => (r as { unit_cost_source?: string }).unit_cost_source === 'none')
      .reduce((n, r) => n + Number((r as { outstanding: string }).outstanding), 0)
      .toFixed(3);
  }
  return { success: true, data };
}

// The route is answered in the fetch shim below rather than from `fixtures`: the generic
// `/api/v1/reports/` handler answers every reports path it is asked for, and a fixture would
// never be reached. A fixture that is never consulted is worse than no fixture, because the
// screen then photographs the sales report's shape with the variance view's title on it.
if (COMPLIANCE_VARIANT === 'not-enrolled') {
  fixtures['/api/v1/branches/b1/settings'] = {
    success: true,
    data: {
      ...(fixtures['/api/v1/branches/b1/settings'] as { data: object }).data,
      eta_enrolled: false,
    },
  };
  // The same variant on the till: a branch that has never enrolled answers ready:false with the
  // six seller-block gaps (pos.py), and the notice reads as an invitation. The strings are the
  // API's own format, because the notice parses them; a fixture that invented a different shape
  // would photograph a state the product cannot be in.
  fixtures['/api/v1/pos/ereceipt-readiness'] = {
    success: true,
    data: {
      enrolled: false,
      ready: false,
      missing: [
        'seller block, branch صيدلية النور: eta_branch_code (seller.branchCode)',
        'seller block, branch صيدلية النور: eta_activity_code (seller.activityCode)',
        'seller block, branch صيدلية النور: eta_address_governate (seller.branchAddress.governate)',
        'seller block, branch صيدلية النور: eta_address_region_city (seller.branchAddress.regionCity)',
        'seller block, branch صيدلية النور: eta_address_street (seller.branchAddress.street)',
        'seller block, branch صيدلية النور: eta_address_building_number (seller.branchAddress.buildingNumber)',
      ],
    },
  };
}
// A device whose real ETA credentials are configured: `get_adapter()` returns HttpEtaAdapter,
// `adapter_state()` answers `credentials_configured` and `can_submit: true`. The compliance banner
// must then NOT print the simulator sentence - a conditional that has only ever been photographed
// in one state is half a fix, and this state exists to photograph the other half.
if (COMPLIANCE_VARIANT === 'real-credentials') {
  const services = fixtures['/api/v1/compliance/services'] as {
    data: { eta: Record<string, unknown> };
  };
  fixtures['/api/v1/compliance/services'] = {
    success: true,
    data: {
      ...services.data,
      eta: {
        ...services.data.eta,
        mode: 'credentials_configured',
        state: 'ready',
        detail: 'Real ETA credentials are configured.',
      },
    },
  };
}

// THE SETTINGS SCREEN'S STATES (docs/design-rounds/settings.md). Each is an answer a server
// can actually send, not a picture-friendly variation:
//   settings-cleared  the manager emptied every nullable field - a state a person reaches now
//                     that the API writes an explicit null instead of skipping it
//   settings-short    an answer carrying only some keys: the shape the fixture used to have,
//                     kept because it is the state a save's body has to survive
//   settings-error    the read fails, and the page must refuse to offer the form at all
//   settings-loading  the read has not come back yet
//   tamper            the licence flag is up and the clock has caught up with the high-water
//   tamper-waiting    the flag is up and the clock is still behind, so the card can state what
//                     it is waiting for instead of refusing a press it invited
// THE ABOUT SCREEN'S LICENCE VARIANTS, page-guarded so `?query=` stays a search term everywhere else.
// Three of /about's answers are licence states one static fixture cannot express: an expired licence kept
// usable in read-only mode, one inside its last two weeks, and one in the grace window. `about-mismatch`
// is the fourth - a licence running on a machine it was not issued for, which the API has always sent and
// no screen said. `unlicensed` is deliberately absent: an unlicensed device never reaches /about, because
// the shell re-gates on any status outside active/grace/read_only and renders its own recovery card.
// THE NAME IS THE SUBJECT: this used to be ABOUT_VARIANT and it now answers two pages, because the
// licence states are not /about's private business. /settings carries the same licence card - status,
// valid-until, days left, the grace banner, the expiring-soon banner - and none of those states had a
// frame on that page: the fixture was bolted to /about, so `?page=settings&query=about-grace` rendered
// an ACTIVE licence and a green tick over a state that never happened. Measured 26 Dec 2026.
// `?query=` still stays a search term on every other page, and on /settings it was already the state
// selector (settings-loading), so nothing new is claimed there.
export const LICENCE_VARIANT = (() => {
  const page = params.get('page') ?? '';
  const asked = params.get('query') ?? '';
  // THE NAME HAS TO START WITH THE PAGE. A variant called about-grace asked for on /settings is not
  // answered there - it would be a fixture reporting on a subject it was not asked about - and the check
  // in harness/check-fixture-subjects.mjs fails if one ever leaks.
  return asked.startsWith(`${page}-`) ? asked : '';
})();

type LicenceBody = {
  status: string;
  hwid: string | null;
  valid_until: string | null;
  days_left: number | null;
  grace_until: string | null;
  needs_activation: boolean;
  diagnostic: string | null;
  device_mismatch: boolean;
  device_mismatch_deadline: string | null;
  clock_correction_until: string | null;
};

const LICENCE_BASE: LicenceBody = {
  status: 'active',
  hwid: 'HW-4F19-A2C7',
  valid_until: '2027-03-31T00:00:00+02:00',
  days_left: 102,
  grace_until: null,
  needs_activation: false,
  diagnostic: null,
  device_mismatch: false,
  device_mismatch_deadline: null,
  clock_correction_until: null,
};

// ONE BODY, TWO NAMES, AND THE NAME IS THE PAGE. The licence states were reachable only from /about, and
// the settings card - which reads the same endpoint and draws the same two banners and day counts - could
// not be put into any of them: `?page=settings&query=about-grace` rendered an ACTIVE licence with a green
// badge, which is a capture of a state that never happened. Widening the guard so `about-grace` answered
// both pages fixed the frame and broke the naming: a fixture called about-* that answers /settings is a
// fixture whose name and subject disagree, which is the class this file's check exists for.
// So each state is declared once and named per page, and LICENCE_VARIANT only answers a variant whose
// name starts with the page it is on. A request that names another page is ignored rather than served.
const LICENCE_STATES: Record<string, LicenceBody> = {
  readonly: {
    ...LICENCE_BASE,
    status: 'read_only',
    valid_until: '2026-12-15T00:00:00+02:00',
    days_left: 0,
  },
  expiring: {
    ...LICENCE_BASE,
    valid_until: '2026-12-31T00:00:00+02:00',
    days_left: 12,
  },
  grace: {
    ...LICENCE_BASE,
    status: 'grace',
    valid_until: '2026-12-15T00:00:00+02:00',
    days_left: 0,
    grace_until: '2026-12-29T00:00:00+02:00',
  },
  mismatch: {
    ...LICENCE_BASE,
    device_mismatch: true,
    device_mismatch_deadline: '2027-01-05T00:00:00+02:00',
    clock_correction_until: null,
  },
  // A DEVICE WITH NO CODE AT ALL, which is a state the API can answer: `LicenseStatusData.hwid` is
  // `str | None`, `runtime.public_view` sends null when the machine's identity could not be collected,
  // and `DIAGNOSTIC_HWID_UNAVAILABLE` is the diagnostic it sends with it (no OS keyring, a VM, a locked
  // down till). The card draws a line between "could not read the code" and "a code that is not there";
  // this is the second half of that line, and until it had a frame only the first half was proved.
  'no-hwid': {
    ...LICENCE_BASE,
    hwid: null,
    diagnostic: 'hwid_unavailable',
  },
};

// EXPLICIT KEYS, ONE PER PAGE AND STATE, because the check that proves a fixture answers the page it
// names reads these names out of this file. A computed key would be invisible to it, and a fixture no
// check can see is a fixture nobody is measuring.
export const LICENCE_VARIANTS: Record<string, LicenceBody> = {
  'about-readonly': LICENCE_STATES.readonly!,
  'about-expiring': LICENCE_STATES.expiring!,
  'about-grace': LICENCE_STATES.grace!,
  'about-mismatch': LICENCE_STATES.mismatch!,
  'about-no-hwid': LICENCE_STATES['no-hwid']!,
  'settings-readonly': LICENCE_STATES.readonly!,
  'settings-expiring': LICENCE_STATES.expiring!,
  'settings-grace': LICENCE_STATES.grace!,
  'settings-mismatch': LICENCE_STATES.mismatch!,
  'settings-no-hwid': LICENCE_STATES['no-hwid']!,
};

export const SETTINGS_VARIANT = params.get('query');
export const settingsFixture = fixtures['/api/v1/branches/b1/settings'] as {
  success: true;
  data: Record<string, unknown>;
};
export const NULLABLE_SETTINGS_FIELDS = [
  'license_number',
  'address',
  'phone',
  'tax_registration_no',
  'eta_branch_code',
  'eta_activity_code',
  'eta_address_country',
  'eta_address_governate',
  'eta_address_region_city',
  'eta_address_street',
  'eta_address_building_number',
  'return_policy',
  'thank_you_message',
];
if (SETTINGS_VARIANT === 'settings-cleared') {
  const data = { ...settingsFixture.data };
  for (const key of NULLABLE_SETTINGS_FIELDS) data[key] = null;
  fixtures['/api/v1/branches/b1/settings'] = { success: true, data };
}
if (SETTINGS_VARIANT === 'settings-short') {
  fixtures['/api/v1/branches/b1/settings'] = {
    success: true,
    data: { pharmacy_name: 'صيدلية النور', branch_id: 'b1', eta_enrolled: true },
  };
}
if (SETTINGS_VARIANT === 'settings-error') {
  fixtures['/api/v1/branches/b1/settings'] = {
    success: false,
    error: { code: 'E-SYS-001', message: 'boom' },
    __status: 500,
  };
}
// THE REFUSAL THAT NAMES A CAUSE. A damaged licence record cannot be cleared, and the server
// answers with the cause and the numbers a person has to type back. The screen that shows this
// cannot be reached from a real server in this tree yet - the acceptance routes are still with the
// queue - so the shape here is the contract as it was described to me, and the frame is round
// evidence rather than the state of the product.
// AN UNEXPECTED FAILURE THAT NAMES ITS KIND. The catch-all used to answer E-SYS-001 with an
// incident id and nothing else, so a refused database connection and a real bug looked the same on
// screen. ?query=failure-connection makes /me answer with a class.
if (SETTINGS_VARIANT === 'failure-connection') {
  fixtures['/api/v1/auth/me'] = {
    success: false,
    error: {
      code: 'E-SYS-001',
      message: 'Unexpected error.',
      details: { failure_class: 'connection', incident_id: 'inc-9f2c4a' },
    },
    __status: 500,
  };
}
if (SETTINGS_VARIANT === 'tamper-cause') {
  fixtures['/api/v1/license/tamper/clear'] = {
    success: false,
    error: {
      code: 'E-LIC-006',
      message: 'The licence record is damaged.',
      details: {
        cause: 'chain_damaged',
        can_accept: true,
        first_bad_seq: 42,
        failure: 'hmac mismatch',
      },
    },
    __status: 409,
  };
}
if (SETTINGS_VARIANT === 'tamper-corrupt') {
  fixtures['/api/v1/license/tamper/clear'] = {
    success: false,
    error: {
      code: 'E-LIC-006',
      message: 'The licence store cannot be read.',
      details: { cause: 'store_corrupt', can_accept: false },
    },
    __status: 409,
  };
}
if (
  SETTINGS_VARIANT === 'tamper' ||
  SETTINGS_VARIANT === 'tamper-waiting' ||
  SETTINGS_VARIANT === 'tamper-cause' ||
  SETTINGS_VARIANT === 'tamper-corrupt'
) {
  const licence = fixtures['/api/v1/license/status'] as {
    success: true;
    data: Record<string, unknown>;
  };
  fixtures['/api/v1/license/status'] = {
    success: true,
    data: { ...licence.data, status: 'tamper', diagnostic: 'clock rollback detected' },
  };
  fixtures['/api/v1/license/tamper'] = {
    success: true,
    data: {
      tampered: true,
      // The instant the clearance is waiting for. A future date, because a waiting state with
      // a past one is a state no server sends.
      waiting_until: SETTINGS_VARIANT === 'tamper-waiting' ? '2026-12-20T09:00:00+02:00' : null,
      cleared_at: null,
      reason: null,
    },
  };
}

if (COMPLIANCE_VARIANT === 'no-tax-profile') {
  fixtures['/api/v1/branches/b1/tax-profile'] = { success: true, data: null };
}

// THE DRAWER A SALE BELONGS TO. Every capture until now answered this endpoint with
// nothing, so the POS was permanently in its "open the shift first" state: the
// primary control in the frame was افتح الوردية and the Pay control was never in the
// picture at all. That is how a screenshot of an enabled primary came to stand for a
// sale that could not happen. ?drawer=open answers with a shift already open, which
// is the state a cashier is in when they take money.
if (params.get('drawer') === 'open') {
  fixtures['/api/v1/cashier/sessions/current'] = {
    success: true,
    data: {
      session: {
        id: 's1',
        branch_id: 'b1',
        status: 'open',
        opening_float: '200.00',
        opened_at: new Date(Date.now() - 60 * 60 * 1000).toISOString(),
      },
      summary: null,
    },
  };
}

// ======================= prescriptions (الوصفات) =======================
// The register's own shapes, spelled the way the routes spell them (PrescriptionListRow,
// PrescriptionOut, ControlledSubstanceLogData), because a fixture that invents a field
// photographs a state the product cannot be in.
//
// THE QUANTITIES ARE THE SERVICE'S, NOT A PLAUSIBLE SET. `prescribed_qty` is in the packaging
// the line was written against (2 boxes) while `dispensed_qty_smallest` and
// `remaining_qty_smallest` are in the smallest countable unit (28 tablets). A fixture where
// both are 2 would hide the question of whether the screen says which unit it is printing.
export const RX_VARIANT = params.get('rx') ?? params.get('query') ?? 'list';

export const RX_ROWS = [
  {
    id: 'rx-1',
    customer_id: 'cu-1',
    customer_name: 'سعاد إبراهيم',
    doctor_name: 'د. هالة منصور',
    prescription_date: '2026-12-18',
    status: 'partially_fulfilled',
    remaining_lines: 2,
    created_at: '2026-12-18T10:12:00+02:00',
  },
  {
    id: 'rx-2',
    customer_id: null,
    customer_name: null,
    doctor_name: 'د. أحمد الشريف',
    prescription_date: '2026-12-17',
    status: 'pending',
    remaining_lines: 1,
    created_at: '2026-12-17T19:40:00+02:00',
  },
  {
    id: 'rx-3',
    customer_id: 'cu-2',
    customer_name: 'كريم السيد',
    doctor_name: 'د. مرفت عبد الله',
    prescription_date: '2026-11-02',
    status: 'fulfilled',
    remaining_lines: 1,
    created_at: '2026-11-02T09:05:00+02:00',
  },
  {
    id: 'rx-4',
    customer_id: 'cu-1',
    customer_name: null,
    doctor_name: 'د. هالة منصور',
    prescription_date: '2026-10-11',
    status: 'expired',
    remaining_lines: 0,
    created_at: '2026-10-11T17:20:00+02:00',
  },
];

export const RX_DETAIL = {
  id: 'rx-1',
  branch_id: 'b1',
  customer_id: 'cu-1',
  doctor_name: 'د. هالة منصور',
  doctor_license_no: 'EG-128374',
  prescription_date: '2026-12-18',
  notes: 'المريضة حساسة من البنسلين',
  status: 'partially_fulfilled',
  created_at: '2026-12-18T10:12:00+02:00',
  items: [
    {
      id: 'it-1',
      medication_id: 'm1',
      trade_name: 'Augmentin 1g',
      trade_name_ar: 'أوجمنتين ١ جم',
      packaging_id: 'p1',
      packaging_name_ar: 'علبة ١٤ قرص',
      prescribed_qty: '2',
      prescribed_qty_smallest: '28',
      dispensed_qty_smallest: '14',
      remaining_qty_smallest: '14',
    },
    {
      id: 'it-2',
      medication_id: 'm2',
      trade_name: 'Panadol Extra',
      trade_name_ar: 'بانادول إكسترا',
      packaging_id: 'p2',
      packaging_name_ar: 'شريط ١٠ أقراص',
      prescribed_qty: '1',
      prescribed_qty_smallest: '10',
      dispensed_qty_smallest: '10',
      remaining_qty_smallest: '0',
    },
    {
      id: 'it-3',
      medication_id: 'm3',
      trade_name: 'Tramal 50mg',
      trade_name_ar: 'ترامال ٥٠ مجم',
      packaging_id: 'p3',
      packaging_name_ar: 'علبة ٢٠ كبسولة',
      prescribed_qty: '1',
      prescribed_qty_smallest: '20',
      dispensed_qty_smallest: '0',
      remaining_qty_smallest: '20',
    },
  ],
};

export const RX_CONTROLLED_ROWS = [
  {
    id: 'cl-1',
    medication_id: 'm3',
    trade_name: 'Tramal 50mg',
    trade_name_ar: 'ترامال ٥٠ مجم',
    batch_id: 'bt-1',
    batch_number: 'TRM-2291',
    invoice_id: 'inv-1',
    invoice_number: 'INV-20261218-0042',
    prescription_id: 'rx-1',
    quantity_dispensed: '20',
    // THE UNIT, THE PATIENT AND THE AUTHORITY, which the API has always returned and the screen
    // used to drop. A fixture without them would let a frame pass while the row still read «20».
    unit_name: 'كبسولة',
    customer_name: 'سعاد إبراهيم',
    prescription_doctor_name: 'د. هالة منصور',
    prescription_date: '2026-12-18',
    dispensed_by: 'u1',
    dispensed_by_name: 'مصطفى 3fyfy',
    created_at: '2026-12-18T11:02:00+02:00',
  },
  {
    id: 'cl-2',
    medication_id: 'm4',
    trade_name: 'Ketolac 30mg',
    trade_name_ar: 'كيتولاك ٣٠ مجم',
    batch_id: 'bt-2',
    batch_number: 'KTL-1180',
    invoice_id: 'inv-2',
    invoice_number: 'INV-20261217-0031',
    prescription_id: null,
    quantity_dispensed: '5',
    unit_name: 'أمبولة',
    customer_name: null,
    prescription_doctor_name: null,
    prescription_date: null,
    dispensed_by: 'u2',
    dispensed_by_name: 'سلمى فتحي',
    created_at: '2026-12-17T20:15:00+02:00',
  },
];

if (RX_VARIANT !== 'off') {
  const rxEmpty = RX_VARIANT === 'empty';
  // ?rx=many draws a hundred rows out of three hundred and forty: the population the API counts
  // and the client used to throw away, so the sentence that reports it has a frame.
  const rxMany = RX_VARIANT === 'many';
  const rxRows = rxMany
    ? Array.from({ length: 100 }, (_, i) => ({
        ...RX_ROWS[i % RX_ROWS.length]!,
        id: `rx-many-${i}`,
      }))
    : RX_ROWS;
  fixtures['/api/v1/prescriptions'] = {
    success: true,
    data: rxEmpty ? [] : rxRows,
    meta: { page: 1, total: rxEmpty ? 0 : rxMany ? 340 : RX_ROWS.length, per_page: 100 },
  };
  fixtures['/api/v1/prescriptions/rx-1'] = { success: true, data: RX_DETAIL };
  fixtures['/api/v1/customers/cu-1'] = {
    success: true,
    data: {
      id: 'cu-1',
      name: 'سعاد إبراهيم',
      phone: '01001234567',
      is_active: true,
      balance: '0.00',
    },
  };
  fixtures['/api/v1/customers/cu-2'] = {
    success: true,
    data: {
      id: 'cu-2',
      name: 'كريم السيد',
      phone: '01115550987',
      is_active: true,
      balance: '0.00',
    },
  };
  fixtures['/api/v1/controlled-substances/log'] = {
    success: true,
    data: RX_VARIANT === 'log-empty' ? [] : RX_CONTROLLED_ROWS,
    meta: {
      page: 1,
      total: RX_VARIANT === 'log-empty' ? 0 : RX_CONTROLLED_ROWS.length,
      per_page: 100,
    },
  };
}
