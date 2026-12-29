/**
 * Fixtures for the purchases family, split out of `harness/fixtures.ts` on 2026-12-19.
 *
 * THE SHAPE IS THE API'S. The orders here carried `settlement.paid_total` - a field the route has
 * never written - so the screen was right about a response that does not exist. `attach_settlement`
 * sends state, invoiced, settled and outstanding, and the four orders below cover the four payment
 * states the list has to distinguish: nothing settled, part settled, settled, and billed-not-paid.
 *
 * A THIRD SUPPLIER WITH NO ORDERS. The empty-under-filter state needs a filter that legitimately
 * matches nothing while the list is not empty; without it the only reachable empty was "no orders
 * at all", and the sentence that names the filter was never on screen to be judged.
 */
import planShoot from './plan-shoot.json';

export const purchasesFixtures: Record<string, unknown> = {
  // THE PLAN THE SCREEN READS IS THE ENGINE'S, CAPTURED FROM A LIVE API.
  // apps/web/harness/fixtures/shoot_plan.py builds a pharmacy with nothing, gives it a shortfall,
  // asks GET /purchases/replenishment, records that answer through POST /purchases/plan/runs and
  // writes what the plan endpoint returns. Nothing here is typed by hand: plan-shoot.json carries
  // the run's inputs, the run id, the licence it was captured under and the command that rebuilds
  // it. Rebuild with that script rather than editing this entry.
  '/api/v1/purchases/plan': {
    success: true,
    data: {
      run: {
        run_id: planShoot.run_id,
        as_of: planShoot.recorded_plan[0]?.as_of ?? null,
        rule_name: planShoot.recorded_plan[0]?.rule_name ?? null,
        rule_version: planShoot.recorded_plan[0]?.rule_version ?? null,
      },
      lines: planShoot.recorded_plan,
      count: planShoot.recorded_plan.length,
    },
  },
  '/api/v1/purchases/replenishment': {
    success: true,
    data: planShoot.engine_rows,
    meta: {
      page: 1,
      total: planShoot.engine_rows.length,
      per_page: 50,
      population: planShoot.engine_rows.length,
      as_of_day: planShoot.recorded_plan[0]?.as_of ?? null,
      window_days: planShoot.recorded_plan[0]?.demand_window_days ?? 30,
      expiry_days: 90,
      rule_name: planShoot.recorded_plan[0]?.rule_name ?? null,
      rule_version: planShoot.recorded_plan[0]?.rule_version ?? null,
    },
  },
  '/api/v1/purchases/orders': {
    success: true,
    data: [
      {
        id: 'po1',
        branch_id: 'b1',
        supplier_id: 's1',
        po_number: 'PO-2026-0007',
        status: 'draft',
        order_date: '2026-12-14',
        expected_date: '2026-12-18',
        currency_code: 'EGP',
        subtotal: '4200.00',
        tax_amount: '630.00',
        total: '4830.00',
        // Null until a payment is recorded against the order, which is the ordinary state of a
        // draft: it says "nothing settled", not "settlement unknown".
        settlement: null,
        notes: 'أمر شراء أسبوعي',
        approved_by: null,
        approved_at: null,
        created_at: '2026-12-14 09:12',
      },
      {
        id: 'po2',
        branch_id: 'b1',
        supplier_id: 's2',
        po_number: 'PO-2026-0006',
        status: 'received',
        order_date: '2026-12-09',
        expected_date: null,
        currency_code: 'EGP',
        subtotal: '1850.00',
        tax_amount: '277.50',
        total: '2127.50',
        // A received order carries what has been settled against it: the whole invoice here.
        // THE SHAPE IS THE API'S, not an older one: attach_settlement sends state, invoiced,
        // settled and outstanding, and this fixture used to send `paid_total` - a field the
        // route has never written - which is the class of fixture value that renders a screen
        // which is right about a response that does not exist.
        settlement: {
          state: 'paid',
          invoiced: '2127.50',
          settled: '2127.50',
          outstanding: '0.00',
        },
        notes: null,
        approved_by: 'mostafa',
        approved_at: '2026-12-09 11:40',
        created_at: '2026-12-09 10:05',
      },
      // A PARTLY DELIVERED ORDER THAT IS PARTLY PAID: the two states a pharmacy spends its week
      // in, and the only two the list had no row for. Status and payment are different facts -
      // the goods arrived in part, the invoice is half settled - and a row that shows one of them
      // without the other is the reason the payment column exists.
      {
        id: 'po3',
        branch_id: 'b1',
        supplier_id: 's1',
        po_number: 'PO-2026-0005',
        status: 'partially_received',
        order_date: '2026-11-28',
        expected_date: '2026-12-02',
        currency_code: 'EGP',
        subtotal: '12000.00',
        tax_amount: '1800.00',
        total: '13800.00',
        settlement: {
          state: 'part_paid',
          invoiced: '13800.00',
          settled: '5000.00',
          outstanding: '8800.00',
        },
        notes: 'دفعة مقدمة 5000 جنيه عند التوريد',
        approved_by: 'mostafa',
        approved_at: '2026-11-28 12:20',
        created_at: '2026-11-28 11:15',
      },
      // BILLED AND NOT PAID: the debt the screen exists to show.
      {
        id: 'po4',
        branch_id: 'b1',
        supplier_id: 's2',
        po_number: 'PO-2026-0004',
        status: 'approved',
        order_date: '2026-11-20',
        expected_date: '2026-11-24',
        currency_code: 'EGP',
        subtotal: '750.00',
        tax_amount: '150.00',
        total: '900.00',
        settlement: {
          state: 'unpaid',
          invoiced: '900.00',
          settled: '0.00',
          outstanding: '900.00',
        },
        notes: null,
        approved_by: 'mostafa',
        approved_at: '2026-11-20 09:00',
        created_at: '2026-11-20 08:30',
      },
    ],
  },

  '/api/v1/purchases/suppliers/s1/balance': {
    success: true,
    data: { supplier_id: 's1', balance: '4,830.00', payments_recorded: 2 },
  },

  '/api/v1/purchases/suppliers/s2/balance': {
    success: true,
    data: { supplier_id: 's2', balance: '900.00', payments_recorded: 0 },
  },

  '/api/v1/purchases/suppliers': {
    success: true,
    data: [
      {
        id: 's1',
        name: 'شركة النيل للأدوية',
        contact_name: 'أحمد سمير',
        phone: '0223456789',
        email: null,
        address: 'القاهرة',
        tax_registration_no: '123-456-789',
        payment_terms: '30 يوم',
        notes: null,
        is_active: true,
      },
      {
        id: 's2',
        name: 'مخازن الشفاء',
        contact_name: null,
        phone: null,
        email: null,
        address: null,
        tax_registration_no: null,
        payment_terms: null,
        notes: null,
        is_active: true,
      },
      // A SUPPLIER THE PHARMACY HAS NEVER ORDERED FROM. The empty-under-filter state needs a
      // filter that legitimately matches nothing while the list is not empty; without this the
      // only reachable empty was "no orders at all", and the sentence that names the filter was
      // never on screen to be judged.
      {
        id: 's3',
        name: 'ابن سينا فارما',
        contact_name: null,
        phone: null,
        email: null,
        address: null,
        tax_registration_no: null,
        payment_terms: null,
        notes: null,
        is_active: true,
      },
    ],
  },
};

/**
 * The list states a single fixture cannot show, kept beside the fixtures they read so the queue
 * sees one purchases file. `entry.tsx` calls `purchasesVariantResponse` once, which is the whole
 * footprint on a file every lane shares.
 */

/** What the API blanks for a caller without the financial permission (D53). */
const MONEY_FIELDS = ['subtotal', 'tax_amount', 'total', 'unit_cost', 'line_total', 'settlement'];

function walk(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(walk);
  if (value && typeof value === 'object') {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
      out[k] = MONEY_FIELDS.includes(k) ? null : walk(v);
    }
    return out;
  }
  return value;
}

/** The redaction the server performs, so the withheld state is photographed rather than asserted. */
export function redactPurchasesMoney(value: unknown, params: URLSearchParams): unknown {
  return params.get('query') === 'purchases-redacted' ? walk(value) : value;
}

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });
}

export function purchasesVariantResponse(
  path: string,
  url: string,
  params: URLSearchParams,
  fixtures: Record<string, unknown>,
): Response | null {
  if (path !== '/api/v1/purchases/orders') return null;
  const mode = params.get('query');
  const asked = new URLSearchParams(url.split('?')[1] ?? '');

  if (mode === 'purchases-empty') {
    return json({ success: true, data: [], meta: { total: 0, page: 1, per_page: 100 } });
  }

  const rows = (fixtures[path] as { data: Record<string, unknown>[] }).data;

  if (mode === 'purchases-many') {
    // 101 orders: one full page and one more, so a «حمّل المزيد» that does not load more is caught
    // by the frame rather than by reading the handler.
    const skip = Number(asked.get('skip') ?? 0);
    const many = Array.from({ length: Math.min(100, 101 - skip) }, (_, i) => ({
      ...rows[0],
      id: `po-many-${skip + i}`,
      po_number: `PO-2026-${String(1000 + skip + i).padStart(4, '0')}`,
    }));
    return json({
      success: true,
      data: many,
      meta: { total: 101, page: skip / 100 + 1, per_page: 100 },
    });
  }

  // THE ROUTE FILTERS ON THE SERVER, so the fixture filters too. Redaction applies here as well:
  // this block answers before the generic path, and a fixture that filters without redacting
  // photographs a permitted user for a state named "redacted".
  const sid = asked.get('supplier_id');
  const st = asked.get('status');
  if (sid || st) {
    const filtered = rows.filter(
      (r) => (!sid || r.supplier_id === sid) && (!st || r.status === st),
    );
    return json({
      success: true,
      data: redactPurchasesMoney(filtered, params),
      meta: { total: filtered.length, page: 1, per_page: 100 },
    });
  }

  return null;
}

/**
 * ONE ORDER OPENED. The list gives a row and the dialog asks for the same order with its lines, so
 * every order in the list answers its own detail route - a dialog whose read fails is a dialog of
 * a spinner, and the frame would be evidence of nothing.
 */
const PURCHASE_ITEMS: Record<string, Record<string, unknown>[]> = {
  po1: [
    {
      id: 'i1',
      medication_id: 'm1',
      packaging_id: 'pk1',
      medication_name_ar: 'أموكسيسيلين 500 مجم',
      medication_name: 'Amoxicillin 500mg',
      packaging_name_ar: 'علبة',
      packaging_level: 1,
      qty_ordered: '100',
      qty_received: '0',
      unit_cost: '42.00',
      line_total: '4200.00',
    },
  ],
  po2: [
    {
      id: 'i2',
      medication_id: 'm2',
      packaging_id: 'pk1',
      medication_name_ar: 'باراسيتامول 500 مجم',
      medication_name: 'Paracetamol 500mg',
      packaging_name_ar: 'علبة',
      packaging_level: 1,
      qty_ordered: '50',
      qty_received: '50',
      unit_cost: '37.00',
      line_total: '1850.00',
    },
  ],
  // Partly delivered: 60 of 100 arrived, which is what makes the receive form worth a frame.
  po3: [
    {
      id: 'i3',
      medication_id: 'm1',
      packaging_id: 'pk1',
      medication_name_ar: 'أموكسيسيلين 500 مجم',
      medication_name: 'Amoxicillin 500mg',
      packaging_name_ar: 'علبة',
      packaging_level: 1,
      qty_ordered: '100',
      qty_received: '60',
      unit_cost: '120.00',
      line_total: '12000.00',
    },
  ],
  po4: [
    {
      id: 'i4',
      medication_id: 'm3',
      packaging_id: 'pk1',
      medication_name_ar: 'أوميبرازول 20 مجم',
      medication_name: 'Omeprazole 20mg',
      packaging_name_ar: 'علبة',
      packaging_level: 1,
      qty_ordered: '30',
      qty_received: '0',
      unit_cost: '25.00',
      line_total: '750.00',
    },
  ],
};

const PURCHASE_ORDER_ROWS = (
  purchasesFixtures['/api/v1/purchases/orders'] as unknown as { data: Record<string, unknown>[] }
).data;

Object.assign(
  purchasesFixtures,
  Object.fromEntries(
    PURCHASE_ORDER_ROWS.map((po) => [
      `/api/v1/purchases/orders/${String(po.id)}`,
      { success: true, data: { ...po, items: PURCHASE_ITEMS[String(po.id)] ?? [] } },
    ]),
  ),
);
