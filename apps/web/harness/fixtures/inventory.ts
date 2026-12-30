/**
 * Fixtures for the inventory surfaces, split out of `harness/fixtures.ts` on 2026-12-19.
 *
 * THE `satisfies` ON AN ENTRY IS THE GUARD, NOT DECORATION. Three times in one night a fixture
 * invented a value the domain does not have - payment_method 'bank' where the domain has
 * 'bank_transfer', readiness status 'ok' where ReadinessStatus is 'verified' | 'pending' | 'failed' |
 * 'warning' - and each time the screen rendered the raw i18n key and the frame looked like a product
 * defect until the type was read. A `satisfies <ApiType>` makes tsc reject those before a capture
 * exists. Entries are converted as they are touched; the ones without it are still unchecked, and that
 * is the remaining work in this file rather than a claim that it is done.
 *
 * THE SPLIT'S RULE: this file holds this family's routes and nothing else. A route another page also
 * reads belongs in the family that owns its shape, and `fixtures.ts` is the import list - the same
 * shape as `harness/states/<page>.mjs`. A key that lands in two files silently wins in the spread, so
 * `check:fixtures-queue` counts the sum against the total.
 */
export const inventoryFixtures: Record<string, unknown> = {
  '/api/v1/inventory/branches': {
    success: true,
    data: [{ id: 'b1', name: 'صيدلية النور', currency_code: 'EGP' }],
  },
  // The exchange screen: one completed sale, looked up by its number, with two lines that
  // can come back. The capture driver returns two of the first line (2 x 12.50 = 25.00) and
  // sells one أوجمنتين at 98.50, so the difference the screen shows is 73.50 and a customer
  // who tenders 100 gets 26.50 back.
  //
  // Every figure below is derived, not chosen: credit = quantity x unit_price x paid_ratio,
  // difference = new_total - return_total, and exchange_credit is the credit note (what came
  // back), never the difference. exchange-fixture.test.ts asserts each of those against this
  // object, so editing one number and not the others fails a test rather than reaching a frame.
  // ---- Setup: the readiness screen, with a real answer rather than a spinner --------------
  //
  // overall 'ready_with_warnings': three checks pass, one is a non-blocking warning about the
  // printer never having been tested. That is the state a pharmacy is actually in on day two,
  // and the only one that shows both the green rows and the warning row at once.
  '/api/v1/catalog/workbook-imports': {
    success: true,
    data: [
      {
        id: 'wi1',
        file_name: 'catalog-dec.xlsx',
        status: 'succeeded',
        stage: 'release',
        counts: {
          rows_read: 120,
          accepted: 96,
          quarantined: 18,
          deduped: 6,
          facts_ready: 96,
          quarantine_by_reason: { missing_manufacturer: 12, duplicate_barcode_in_file: 6 },
        },
        batch_code: 'WB-2026-1215-01',
        error_code: null,
        error_detail: null,
        started_at: '2026-12-15T09:18:00Z',
        finished_at: '2026-12-15T09:20:00Z',
        created_at: '2026-12-15T09:18:00Z',
        retryable: false,
        interrupted: false,
        recoverable: false,
      },
    ],
  },
  // ---- Receivables: who owes the pharmacy money ------------------------------------------
  //
  // Four debtors with balances; total_outstanding is their sum:
  //   1,240.50 + 640.00 + 315.75 + 90.00 = 2,286.25
  // receivables-fixture.test.ts holds that sum, so a screen leading with a total that does not
  // match the rows under it fails a test rather than shipping a frame with two answers.
  '/api/v1/inventory/counters/low-stock': { success: true, data: { count: 7 } },
  '/api/v1/inventory/counters/expired': { success: true, data: { count: 2 } },
  '/api/v1/inventory/counters/expiring-90': { success: true, data: { count: 11 } },
  // The full public view: the settings card shows the expiry, and `device_mismatch` is the
  // one that says this licence is running on a machine it was not issued for.
  '/api/v1/inventory': {
    success: true,
    data: [
      {
        medication_id: 'm1',
        trade_name: 'Amoxicillin 500',
        trade_name_ar: 'أموكسيسيلين 500 مجم',
        cached_quantity: '18',
        min_stock_level: '20',
        max_stock_level: '60',
        reorder_point: '24',
        shelf_location: 'A1',
        low_stock: true,
        selling_price: '35.00',
        batch_code: 'BN-2412-A',
        // THE THREE-FIGURE CASE: 18 recorded, 18 physically on the shelf, 12 sellable - the other 6
        // are an expired lot. This is the row the column exists for, and on the fixture it used to be
        // 12/12/12, which is why a wrong column looked right in the frame.
        on_hand_quantity: '18',
        sellable_quantity: '12',
        stock_disagrees: true,
      },
      {
        medication_id: 'm2',
        trade_name: 'Augmentin 1g',
        trade_name_ar: 'أوجمنتين 1 جم 14 قرص',
        cached_quantity: '6',
        min_stock_level: '10',
        max_stock_level: '40',
        reorder_point: '12',
        shelf_location: 'B4',
        low_stock: true,
        selling_price: '92.50',
        batch_code: 'BN-2418-C',
        on_hand_quantity: '6',
        sellable_quantity: '6',
        stock_disagrees: false,
      },
      {
        medication_id: 'm3',
        trade_name: 'Concor 5mg',
        trade_name_ar: 'كونكور 5 مجم 30 قرص',
        cached_quantity: '0',
        min_stock_level: '5',
        max_stock_level: '30',
        reorder_point: '10',
        shelf_location: null,
        low_stock: true,
        selling_price: '48.75',
        batch_code: null,
        on_hand_quantity: '0',
        sellable_quantity: '0',
        stock_disagrees: false,
      },
      {
        medication_id: 'm4',
        trade_name: 'Paracetamol 500',
        trade_name_ar: 'باراسيتامول 500 مجم 20 قرص',
        cached_quantity: '140',
        min_stock_level: '40',
        max_stock_level: '200',
        reorder_point: '60',
        shelf_location: 'A-3',
        low_stock: false,
        selling_price: '12.00',
        batch_code: 'BN-2405-B',
        on_hand_quantity: '140',
        sellable_quantity: '140',
        stock_disagrees: false,
      },
      {
        medication_id: 'm5',
        trade_name: 'Vitamin D3 5000',
        trade_name_ar: 'فيتامين د 5000 وحدة 30 كبسولة',
        cached_quantity: '12',
        min_stock_level: '15',
        max_stock_level: '50',
        reorder_point: '20',
        shelf_location: 'C2',
        low_stock: true,
        selling_price: '75.00',
        batch_code: 'BN-2412-A',
        on_hand_quantity: '12',
        sellable_quantity: '12',
        stock_disagrees: false,
      },
      {
        medication_id: 'm6',
        trade_name: 'Cefixime 400',
        trade_name_ar: 'سيفيكسيم 400 مجم 10 كبسولات',
        cached_quantity: '3',
        min_stock_level: '8',
        max_stock_level: '30',
        reorder_point: '12',
        shelf_location: 'D1',
        low_stock: true,
        selling_price: '120.00',
        batch_code: 'BN-2418-C',
        on_hand_quantity: '3',
        sellable_quantity: '3',
        stock_disagrees: false,
      },
    ],
    meta: { page: 1, total: 6, per_page: 100 },
  },
  // No drift on this branch: the banner stays away, which is the normal state.
  '/api/v1/inventory/drift': { success: true, data: { drift: [], ok: true } },
  // WHERE THE SOLD UNITS WENT. Two deliveries of one lot and three receipts, one of them walk-in: the
  // panel's header sentence and its per-receipt rows both need a real answer, and a fixture with one
  // batch could not show the case the panel exists for - a lot that arrived twice.
  // THE BATCHES OF ONE MEDICINE. Without this the batch sheet cannot open in a capture at all - it was
  // never fixtured - and the trace panel lives inside that sheet. Two lots, one of them received twice.
  '/api/v1/inventory/batches': {
    success: true,
    data: [
      { id: 'b-1', branch_id: 'b1', medication_id: 'm1', trade_name: 'باراسيتامول 500 مجم', trade_name_ar: 'باراسيتامول 500 مجم', price_check: null, held_quantity: '0', batch_number: 'LOT-2291', expiry_date: '2026-11-30', quantity: '6', purchase_price: '8.00', supplier_id: null, status: 'active', received_at: '2026-12-01T09:00:00+02:00' },
      { id: 'b-2', branch_id: 'b1', medication_id: 'm1', trade_name: 'باراسيتامول 500 مجم', trade_name_ar: 'باراسيتامول 500 مجم', price_check: null, held_quantity: '0', batch_number: 'LOT-2291', expiry_date: '2027-04-30', quantity: '10', purchase_price: '8.00', supplier_id: null, status: 'active', received_at: '2026-12-10T09:00:00+02:00' },
    ],
    meta: { total: 2 },
  },
  '/api/v1/inventory/lots/trace': {
    success: true,
    data: {
      lot: 'LOT-2291',
      batches: [
        { id: 'b-1', batch_number: 'LOT-2291', expiry_date: '2026-11-30', status: 'active', on_hand: '6', medication_name: 'باراسيتامول 500 مجم' },
        { id: 'b-2', batch_number: 'LOT-2291', expiry_date: '2027-04-30', status: 'active', on_hand: '10', medication_name: 'باراسيتامول 500 مجم' },
      ],
      invoices: [
        { invoice_number: 'INV-2026-0417', business_day: '2026-12-19', sold_at: '2026-12-19T11:42:00+02:00', status: 'completed', quantity: '2.000', qty_smallest: '2.000', customer_name: null },
        { invoice_number: 'INV-2026-0412', business_day: '2026-12-19', sold_at: '2026-12-19T10:05:00+02:00', status: 'completed', quantity: '1.000', qty_smallest: '1.000', customer_name: 'سارة أحمد' },
        { invoice_number: 'INV-2026-0403', business_day: '2026-12-18', sold_at: '2026-12-18T17:20:00+02:00', status: 'completed', quantity: '4.000', qty_smallest: '4.000', customer_name: null },
      ],
      totals: { batches: 2, invoices: 3, with_customer: 1, walk_in: 2 },
    },
  },
  // THE STOCK-SETTINGS DIALOG IS OPENED BY THE LABEL «ضبط الحدود والرف», not by the key
  // `inventory.stock_settings`. A driver written from the key finds no trigger and asserts against a
  // page with no dialog on it - and the history box below is the panel that has never been on a
  // frame, which is why two classes it carried were defined nowhere for as long as they were.
  // THE SHELF HISTORY. Nothing answered this path before 2026-12-20, so the stock-settings
  // dialog's history box had never been on a frame - and it was the box carrying two classes that
  // were defined nowhere (`border-line`, `text-brand`). Five moves, because the panel shows three
  // and discloses the rest behind a toggle, and a fixture with three could not exercise that.
  '/api/v1/inventory/shelf-history': {
    success: true,
    data: [
      {
        created_at: '2026-12-19T09:14:00Z',
        shelf_old: null,
        shelf_new: 'A-3',
        actor_username: 'mostafa',
        source: 'manual',
      },
      {
        created_at: '2026-12-18T17:40:00Z',
        shelf_old: 'A-3',
        shelf_new: 'B-1',
        actor_username: 'mostafa',
        source: 'manual',
      },
      {
        created_at: '2026-12-17T11:02:00Z',
        shelf_old: 'B-1',
        shelf_new: 'A-3',
        actor_username: 'sara',
        source: 'manual',
      },
      {
        created_at: '2026-12-15T08:20:00Z',
        shelf_old: 'C-2',
        shelf_new: 'B-1',
        actor_username: 'sara',
        source: 'manual',
      },
      {
        created_at: '2026-12-12T19:55:00Z',
        shelf_old: null,
        shelf_new: 'C-2',
        actor_username: 'mostafa',
        source: 'manual',
      },
    ],
  },
  // The reports page's default tab. Values are what the API returns (SalesReport):
  // every money figure is a string, because the page formats them rather than doing
  // arithmetic on numbers, and the summary's net is the subtraction the store performs.
  // The supplier-performance tab, with the rates as NUMBERS because that is what the API
  // answers now: a percentage is a number and the page formats it. These two entries exist
  // so the tab renders real figures in the harness instead of an empty state - a capture of
  // a screen with no data proves the layout, not the formatting.
};
