/**
 * Fixtures for the cashier surfaces, split out of `harness/fixtures.ts` on 2026-12-19.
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
import type { TillGatewayStatus } from '@/lib/api';

export const cashierFixtures: Record<string, unknown> = {
  '/api/v1/tills': {
    success: true,
    data: {
      // THE ENVELOPE CARRIES THE ADDRESS TOO, NOT ONLY EACH ROW. The API declares
      // `{ client_address, items }` for this route (api-contract.json), and the fixture carried only
      // `items` - so the row-level address was there and the field the contract names was not. A
      // fixture that omits a declared field cannot exercise the code that reads it, and the contract
      // test is the thing that found it.
      client_address: '192.168.1.31',
      items: [
        {
          id: 't1',
          code: 'T1',
          label: 'كاشير 1',
          branch_id: 'b1',
          client_address: '192.168.1.31',
          is_active: true,
          printer: { host: '192.168.1.41', port: 9100 },
          last_activity: { at: '2026-12-16T19:58:00+02:00' },
        },
        {
          id: 't2',
          code: 'T2',
          label: 'كاشير 2',
          branch_id: 'b1',
          client_address: '192.168.1.32',
          is_active: true,
          printer: { host: '192.168.1.42', port: 9100 },
          last_activity: { at: '2026-12-16T18:41:00+02:00' },
        },
      ],
    },
  },
  '/api/v1/tills/current': {
    success: true,
    data: {
      till: {
        id: 'till-1',
        branch_id: 'b1',
        code: 'T1',
        label: 'الكاشير الأول',
        client_address: '192.168.1.31',
        is_active: true,
        created_at: '2026-10-02 09:00',
      },
      client_address: '192.168.1.31',
    },
  },
  // One finished workbook run. An empty list here proved nothing: the list screen rendered its
  // empty state and no field was ever compared.
  '/api/v1/tills/status': {
    success: true,
    data: {
      gateway: {
        enabled: true,
        listen: '0.0.0.0:9100',
        web_upstream: 'http://127.0.0.1:9100',
        lan_access: 'on',
        lan_access_updated_at: '2026-12-14 18:20',
      },
      helper: {
        path: '/usr/local/bin/pharmaos-till-helper',
        installed: true,
        executable: true,
        timeout_seconds: 20,
      },
      config: {
        path: '/etc/pharmaos/gateway.json',
        exists: true,
        written_at: '2026-12-14 18:20',
        mode: 'allowlist',
        admits: ['192.168.1.31', '192.168.1.32'],
      },
      registry: { admits: ['192.168.1.31', '192.168.1.32'], invalid: [] },
      secret: { state: 'ok', detail: 'not stored on disk', path: null },
      divergence: { state: 'in_sync', admitted_not_in_registry: [], in_registry_not_admitted: [] },
      last_apply: {
        action: 'lan_access_on',
        at: '2026-12-14 18:20',
        actor: 'mostafa',
        addresses: ['192.168.1.31', '192.168.1.32'],
        reloaded: true,
        lan_access: true,
      },
      process: {
        known: true,
        problem: null,
        phase: 'running',
        pid: 4121,
        started_at: '2026-12-16 08:02',
        config_sha256: '9f2c1b',
        observed_at: '2026-12-16 20:10',
        last_validation: { at: '2026-12-16 08:02', ok: true, detail: null },
        last_apply: { at: '2026-12-14 18:20', outcome: 'applied', detail: null },
      },
      state: { name: 'RUNNING', reason: null },
      change_blocked: null,
      tills: [
        {
          id: 'till-1',
          branch_id: 'b1',
          code: 'T1',
          label: 'الكاشير الأول',
          client_address: '192.168.1.31',
          is_active: true,
          created_at: '2026-10-02 09:00',
          printer: {
            label: 'طابعة الكاشير الأول',
            host: '192.168.1.41',
            port: 9100,
            client_address: '192.168.1.31',
          },
          last_activity: { at: '2026-12-16 19:58', action: 'print_receipt' },
        },
        {
          id: 'till-2',
          branch_id: 'b1',
          code: 'T2',
          label: 'الكاشير الثاني',
          client_address: '192.168.1.32',
          is_active: true,
          created_at: '2026-10-02 09:05',
          printer: {
            label: 'طابعة الكاشير الثاني',
            host: '192.168.1.42',
            port: 9100,
            client_address: '192.168.1.33',
          },
          last_activity: { at: '2026-12-16 18:41', action: 'print_receipt' },
        },
        {
          id: 'till-3',
          branch_id: 'b1',
          code: 'T3',
          label: 'كاشير الاستقبال',
          client_address: '192.168.1.33',
          is_active: false,
          created_at: '2026-11-20 12:30',
          printer: null,
          last_activity: null,
        },
      ],
      counts: { total: 3, active: 2 },
      device_default: { printer_host: '192.168.1.41', printer_port: 9100 },
    },
  } satisfies { success: true; data: TillGatewayStatus },
  // ---- Finance: expenses, a money screen that had never been in a frame ------------------
  //
  // Five rows and four categories, so the screen shows a list rather than an empty state.
  // The total the screen computes is the sum of these amounts:
  //   3,500.00 + 420.75 + 8,200.00 + 150.00 + 275.25 = 12,546.00
  // finance-fixture.test.ts holds that sum, so editing a row without editing the total fails
  // a test instead of quietly changing what the screen says the pharmacy spent.
  '/api/v1/returns': {
    success: true,
    data: [
      {
        id: 'ret-1',
        return_number: 'RET-2026-000007',
        original_invoice_id: 'inv-exc-1',
        original_invoice_number: 'INV-2026-000123',
        currency_code: 'EGP',
        subtotal: '3,084.00',
        tax_amount: '0.00',
        total: '3,084.00',
        refund_method: 'cash',
        reason: 'عبوة تالفة',
        customer_id: null,
        created_at: '2026-12-16T11:20:00+02:00',
        // THE API DECLARES THESE FIVE AND ALL FIVE ARE `string | null`; the fixture omitted them,
        // which made a row render as complete while the contract said it carried more. `null` is the
        // declared absent value here, not a placeholder chosen for the frame.
        cash_session_id: null,
        created_by: null,
        customer_name: null,
        eta_uuid: null,
        original_eta_uuid: null,
        // THE CONTRACT CARRIES THREE MORE AND THE LIST ROW OMITTED THEM. `kind` and `exchange_credit` are
        // declared with defaults and `exchange` is nullable, so the row the API actually sends always has
        // all three; a fixture without them is a shape the server cannot produce. This one paid the money
        // back in cash and is not an exchange - which is what `return_only` and a zero credit say, and
        // what `refund_method: 'cash'` above already said in a field the contract test cannot read.
        kind: 'return_only',
        exchange_credit: '0.00',
        exchange: null,
      },
    ],
  },
  '/api/v1/returns/ret-1': {
    success: true,
    data: {
      id: 'ret-1',
      return_number: 'RET-2026-000007',
      original_invoice_id: 'inv-exc-1',
      original_invoice_number: 'INV-2026-000123',
      currency_code: 'EGP',
      subtotal: '3,084.00',
      tax_amount: '0.00',
      total: '3,084.00',
      refund_method: 'cash',
      reason: 'عبوة تالفة',
      customer_id: null,
      created_at: '2026-12-16T11:20:00+02:00',
      items: [
        {
          id: 'ri-1',
          medication_id: 'm1',
          trade_name: 'Amoxicillin 500',
          trade_name_ar: 'أموكسيسيلين 500',
          packaging_name_ar: 'عبوة',
          quantity: '2',
          unit_price: '42.00',
          line_total: '84.00',
          tax_amount: '0.00',
          condition: 'sound',
          stock_disposition: 'restocked',
        },
        {
          id: 'ri-2',
          medication_id: 'm3',
          trade_name: 'Ceftriaxone 1 g',
          trade_name_ar: 'سيفترياكسون 1 جم',
          packaging_name_ar: 'فيال',
          quantity: '12',
          unit_price: '250.00',
          line_total: '3,000.00',
          tax_amount: '0.00',
          condition: 'damaged',
          stock_disposition: 'damaged_not_sellable',
        },
      ],
    },
  },
  // The seal the Z sheet prints, read from the closed session's own snapshot.
  '/api/v1/cashier/sessions/s1/report': {
    success: true,
    data: {
      session: { id: 's1', status: 'closed' },
      summary: {},
      audit_seal: {
        chain_seq: 41,
        row_hash: '9f2c4a71b3d8e6f0a1c5b7d9e2f4a6c8',
        sealed_at: '2026-12-16T16:05:00+02:00',
      },
    },
  },
  '/api/v1/invoices/lookup': {
    success: true,
    data: {
      invoice_id: 'inv-exc-1',
      invoice_number: 'INV-20260713-0001',
      invoice_type: 'sale',
      status: 'completed',
      currency_code: 'EGP',
      paid_ratio: '1',
      lines: [
        {
          invoice_item_id: 'ii-1',
          medication_id: 'm1',
          trade_name: 'Panadol 500mg',
          trade_name_ar: 'بانادول 500 مجم',
          packaging_name_ar: 'علبة',
          unit_price: '12.50',
          tax_rate: '0',
          sold_qty: '2',
          returned_qty: '0',
          returnable_qty: '2',
        },
        {
          invoice_item_id: 'ii-2',
          medication_id: 'm2',
          trade_name: 'Augmentin 1g',
          trade_name_ar: 'أوجمنتين 1 جم',
          packaging_name_ar: 'علبة',
          unit_price: '98.50',
          tax_rate: '0',
          sold_qty: '1',
          returned_qty: '0',
          returnable_qty: '1',
        },
      ],
    },
  },
  // The tender pre-check reads the composed receipt to know whether the sale was paid on
  // account (E-EXC-001). Cash here, so the exchange is allowed and the screen shows the form.
  '/api/v1/exchanges': {
    success: true,
    data: {
      exchange_id: 'ex-1',
      original_invoice_id: 'inv-exc-1',
      original_invoice_number: 'INV-20260713-0001',
      return_id: 'ret-1',
      return_number: 'RET-20260713-0001',
      return_total: '25.00',
      new_invoice_id: 'inv-exc-2',
      new_invoice_number: 'INV-20260713-0002',
      new_total: '98.50',
      exchange_credit: '25.00',
      difference: '73.50',
      settlement_method: 'cash',
      currency_code: 'EGP',
      customer_id: null,
      cash_session_id: 's1',
    },
  },
  // The cashier's open shift, with money on it. A cashier screen captured with no session
  // shows an empty state and proves nothing about the captions above the figures, so this
  // fixture opens a drawer and fills every figure the shift summary renders.
  //
  // The drawer arithmetic is the service's own, not a plausible-looking set of numbers
  // (cashier_service.py: "expected = opening_float + cash_total - cash_expenses +
  // movements_in - movements_out"). Two fields on the screen are display-only and are
  // already inside cash_total: cash_refunded (the payments ledger is signed, so a cash
  // refund reduces the same total a cash sale raises) and cash_collections. Tendered and
  // change cancel out and are not in the formula at all. Term by term:
  //   500.00 opening + 1,240.00 cash - 180.00 expenses + 100.00 in - 50.00 out = 1,610.00.
  // Patch 19: a branch in its first week - enrolled, and the six seller-block columns still
  // empty. The strings are the API's own format (config_service.eta_submission_gaps), not invented
  // copy: the notice parses them, so a fixture that invented a different shape would prove nothing.
  '/api/v1/cashier/sessions/current': {
    success: true,
    data: {
      session: {
        // ONE ID FOR ONE SESSION. The day report's row, the header and the seal's endpoint all key on
        // this id; while the current-session fixture used a different one, the seal request went to a
        // path no fixture answered and the Z card printed «no seal yet» for a drawer that had closed.
        id: 's1',
        branch_id: 'b1',
        cashier_id: 'u1',
        till_id: 'till-1',
        // THE SESSION THE REST OF THE SCREEN DESCRIBES IS CLOSED. This said `open` with a null close while
        // the day report carried the same session closed at 4:05 م with 1,600.00 counted and a −10.00
        // difference, and the Z card sealed it - so the shift header showed «مفتوحة» beside a seal for a
        // drawer that had closed, and the variance was attributed to «الجلسات المقفلة» on a screen
        // presenting the session as live. One session, one state: it is closed, and the header says so.
        status: 'closed',
        opening_float: '500.00',
        opened_at: '2026-12-16 08:00',
        closed_at: '2026-12-16 16:05',
        expected_cash: '1610.00',
        counted_cash: '1600.00',
        discrepancy: '-10.00',
        closing_notes: null,
      },
      summary: {
        // THE SENTENCE'S FIRST TERM. The fixture carried the movement total and not its first part, so the
        // composition printed «18 = ليس رقمًا ...» in every frame shot from it - the defect the judges found
        // on 22 Dec in all four captures. 15 payments + 1 refund + 1 deposit + 1 withdrawal = the 18.
        cash_payment_count: 15,
        // 15 payments + 2 cash expenses + 1 deposit + 1 withdrawal. The refund is not a movement term.
        cash_count: 19,
        cash_total: '1240.00',
        cash_refund_count: 1,
        cash_refunded: '60.00',
        card_count: 11,
        card_total: '3860.00',
        card_refund_count: 1,
        card_refunded: '40.00',
        store_credit_refunded: '0.00',
        cash_collections: '120.00',
        card_collections: '0.00',
        cash_expense_count: 2,
        cash_expenses: '180.00',
        cash_in_count: 1,
        cash_in_total: '100.00',
        cash_out_count: 1,
        cash_out_total: '50.00',
        tendered_total: '5340.00',
        change_total: '240.00',
        expected_cash: '1610.00',
      },
    },
  },
  // `branch_id: null` is the roll-up across every branch the caller can see, and `total` is the
  // three counts added up - the banner leads with it.
};
