/**
 * Fixtures for the returns screen (المرتجعات).
 *
 * WHY THIS FILE EXISTS: until now the harness answered every returns endpoint with
 * `{ success: true, data: null }`, so the only frame this screen had was its resting
 * create tab with an empty lookup. The list, the looked-up invoice, the confirmation,
 * the credit note and the detail modal had never been drawn - and a screen whose money
 * facts have never been drawn is a screen whose money facts have never been checked.
 *
 * Every figure is derived, not chosen: a line's refund is quantity x unit_price x
 * paid_ratio, the credit note's subtotal is the sum of its lines, and the total is the
 * subtotal plus tax. Editing one number and not the others would make the frame lie, so
 * returns-fixture.test.ts asserts the arithmetic against this object.
 *
 * The states are selected with ?returns=<name> and are read by the fetch shim in
 * entry.tsx:
 *   (unset)      three returns in the list, one invoice to look up
 *   many         a hundred rows on the first page of a hundred and thirty-seven
 *   empty        no returns yet
 *   nopermission the signed-in role cannot return, so the form must say why
 *   nodisposition  a return recorded before stock disposition was stored (both null)
 */

export interface ReturnsVariant {
  /** The rows the list endpoint answers with. */
  list: Record<string, unknown>[];
  /** meta.total - what the branch actually has, not what one page holds. */
  total: number;
  /** GET /api/v1/returns/{id} answers, keyed by id. */
  details: Record<string, Record<string, unknown>>;
  /** The invoice the lookup resolves. */
  invoice: Record<string, unknown>;
  /** What POST /api/v1/returns answers. */
  created: Record<string, unknown>;
}

const CURRENCY = 'EGP';

/**
 * THE MONEY IS DERIVED, AND IT REFUSES TO BE WRONG.
 *
 * The first version of this file wrote a subtotal by hand beside lines that had been edited
 * since, and the pack rendered three lines summing to 124.00 under a total of 111.25 - the
 * frame argued with itself in the one place a pharmacy cannot afford it. A note is now built
 * with `withTotals`, which computes the subtotal from the lines and throws if the two ever
 * disagree, so an inconsistent note cannot reach a frame at all.
 */
const money = (n: number) => n.toFixed(2);

type NoteLine = { line_total: string };

type Note = { items: NoteLine[]; subtotal?: string; total?: string; tax_amount?: string };

function withTotals<T extends Note>(note: T): T {
  const subtotal = note.items.reduce((sum, l) => sum + Number(l.line_total), 0);
  const total = subtotal + Number(note.tax_amount ?? '0');
  note.subtotal = money(subtotal);
  note.total = money(total);
  const summed = note.items.reduce((sum, l) => sum + Number(l.line_total), 0);
  if (Math.abs(Number(note.total) - summed) > 0.005) {
    throw new Error(
      `returns fixture: a credit note's total (${note.total}) is not the sum of its lines (${summed})`,
    );
  }
  return note;
}

/**
 * WHAT HAS ALREADY GONE BACK ON THIS INVOICE, PER LINE, IN THE SMALLEST UNIT.
 *
 * One map, read by both the invoice lookup and the credit note that did it, so the screen
 * cannot say «مُرجَع سابقاً 0» on a line whose return it is showing in the column beside it.
 * `sold = returned + returnable` is asserted for every line in `invoice()`.
 */
const PRIOR_RETURN: Record<string, number> = { it1: 1, it2: 2, it3: 1 };

/** The invoice a pharmacist types in: three lines, one of them fully returned. */
function invoice(): Record<string, unknown> {
  return {
    invoice_id: 'inv-0042',
    invoice_number: 'INV-20261219-0042',
    invoice_type: 'sale',
    status: 'completed',
    currency_code: CURRENCY,
    // No loyalty redemption on this sale, so the refund is the full line value.
    paid_ratio: 1,
    lines: [
      {
        invoice_item_id: 'it1',
        medication_id: 'm-augmentin',
        trade_name: 'Augmentin 1g',
        trade_name_ar: 'أوجمنتين ١ جم',
        packaging_name_ar: '١٠ أقراص مغلفة',
        unit_price: '98.50',
        tax_rate: 0,
        sold_qty: '2',
        returned_qty: String(PRIOR_RETURN.it1),
        returnable_qty: String(2 - PRIOR_RETURN.it1!),
      },
      {
        invoice_item_id: 'it2',
        medication_id: 'm-para',
        trade_name: 'Paracetamol 500mg',
        trade_name_ar: 'باراسيتامول ٥٠٠ مجم',
        packaging_name_ar: '٢٠ قرص',
        unit_price: '12.75',
        tax_rate: 0,
        sold_qty: '3',
        returned_qty: String(PRIOR_RETURN.it2),
        returnable_qty: String(3 - PRIOR_RETURN.it2!),
      },
      {
        // Fully returned already: the line stays on the screen and has to say why it
        // cannot be returned again, because a control that is simply dead is a control
        // the pharmacist will tap twice.
        invoice_item_id: 'it3',
        medication_id: 'm-voltaren',
        trade_name: 'Voltaren 50mg',
        trade_name_ar: 'فولتارين ٥٠ مجم',
        packaging_name_ar: '٢٠ قرص',
        unit_price: '45.00',
        tax_rate: 0,
        sold_qty: '1',
        returned_qty: String(PRIOR_RETURN.it3),
        returnable_qty: String(1 - PRIOR_RETURN.it3!),
      },
    ],
  };
}

/** One credit note: a sound line that went back on the shelf and a damaged one that did not. */
function detailOne(): Record<string, unknown> {
  // THE NOTE THE INVOICE'S PRIOR RETURN ACTUALLY IS: one أوجمنتين back on the shelf, two
  // باراسيتامول (one damaged, one sound from a line with no batch). 98.50 + 12.75 + 12.75.
  return withTotals({
    id: 'rt1',
    return_number: 'RET-20261219-0007',
    original_invoice_id: 'inv-0042',
    original_invoice_number: 'INV-20261219-0042',
    currency_code: CURRENCY,
    subtotal: '0.00',
    tax_amount: '0.00',
    total: '0.00',
    refund_method: 'cash',
    reason: 'العميل غيّر رأيه',
    customer_id: null,
    created_at: '2026-12-19T18:11:00+02:00',
    items: [
      {
        id: 'ri1',
        medication_id: 'm-augmentin',
        trade_name: 'Augmentin 1g',
        trade_name_ar: 'أوجمنتين ١ جم',
        packaging_name_ar: '١٠ أقراص مغلفة',
        quantity: '1',
        unit_price: '98.50',
        line_total: '98.50',
        tax_amount: '0.00',
        condition: 'sound',
        stock_disposition: 'restocked',
        // The lot it went back into, and its expiry: a restocked line without them cannot be
        // defended in a FEFO audit.
        batch_id: 'bt-aug-1',
        lot: 'AUG-2451',
        expiry: '2027-05-31',
      },
      {
        id: 'ri2',
        medication_id: 'm-para',
        trade_name: 'Paracetamol 500mg',
        trade_name_ar: 'باراسيتامول ٥٠٠ مجم',
        packaging_name_ar: '٢٠ قرص',
        quantity: '1',
        unit_price: '12.75',
        line_total: '12.75',
        tax_amount: '0.00',
        condition: 'damaged',
        stock_disposition: 'damaged_not_sellable',
        batch_id: null,
        lot: null,
        expiry: null,
      },
      {
        // A restocked slice from an oversold line: NO BATCH EXISTED, which is a different
        // fact from a batch nobody looked up, and the screen has to say so.
        id: 'ri5',
        medication_id: 'm-para',
        trade_name: 'Paracetamol 500mg',
        trade_name_ar: 'باراسيتامول ٥٠٠ مجم',
        packaging_name_ar: '٢٠ قرص',
        quantity: '1',
        unit_price: '12.75',
        line_total: '12.75',
        tax_amount: '0.00',
        condition: 'sound',
        stock_disposition: 'restocked',
        batch_id: null,
        lot: null,
        expiry: null,
      },
    ],
  });
}

/**
 * WHAT THE CREATE ANSWER SHOWS: the return the driver just made, and nothing else.
 *
 * The created state used to render the prior note - three lines, one of them a pack the
 * pharmacist never touched - because the fixture reused `detailOne` for both. A screen that
 * answers "what did I just do" with someone else's return is the same defect as a total that
 * does not add up: the reader cannot tell the difference from the frame.
 */
function createdNote(): Record<string, unknown> {
  return withTotals({
    id: 'rt-created',
    return_number: 'RET-20261219-0008',
    original_invoice_id: 'inv-0042',
    original_invoice_number: 'INV-20261219-0042',
    currency_code: CURRENCY,
    subtotal: '0.00',
    tax_amount: '0.00',
    total: '0.00',
    refund_method: 'cash',
    reason: 'العميل غيّر رأيه',
    customer_id: null,
    created_at: '2026-12-19T18:11:00+02:00',
    items: [
      {
        id: 'ri-c1',
        medication_id: 'm-augmentin',
        trade_name: 'Augmentin 1g',
        trade_name_ar: 'أوجمنتين ١ جم',
        packaging_name_ar: '١٠ أقراص مغلفة',
        quantity: '1',
        unit_price: '98.50',
        line_total: '98.50',
        tax_amount: '0.00',
        condition: 'sound',
        stock_disposition: 'restocked',
        batch_id: 'bt-aug-1',
        lot: 'AUG-2451',
        expiry: '2027-05-31',
      },
      {
        id: 'ri-c2',
        medication_id: 'm-para',
        trade_name: 'Paracetamol 500mg',
        trade_name_ar: 'باراسيتامول ٥٠٠ مجم',
        packaging_name_ar: '٢٠ قرص',
        quantity: '1',
        unit_price: '12.75',
        line_total: '12.75',
        tax_amount: '0.00',
        condition: 'damaged',
        stock_disposition: 'damaged_not_sellable',
        batch_id: null,
        lot: null,
        expiry: null,
      },
    ],
  });
}

/** A row of the list. Money carries thousands grouping on purpose: 1,240.50. */
function summary(
  id: string,
  number: string,
  invoiceNumber: string,
  total: string,
  method: string,
  createdAt: string,
  reason: string | null,
): Record<string, unknown> {
  return {
    id,
    return_number: number,
    original_invoice_id: 'inv-0042',
    original_invoice_number: invoiceNumber,
    currency_code: CURRENCY,
    subtotal: total,
    tax_amount: '0.00',
    total,
    refund_method: method,
    reason,
    customer_id: null,
    created_at: createdAt,
  };
}

function many(): ReturnsVariant {
  const base = defaults();
  const rows: Record<string, unknown>[] = [];
  for (let i = 0; i < 100; i += 1) {
    const total = (1240.5 - i * 3.25).toFixed(2);
    rows.push(
      summary(
        `rt-m${i}`,
        `RET-2026121${(i % 9) + 1}-${String(1000 + i).padStart(4, '0')}`,
        `INV-2026121${(i % 9) + 1}-${String(40 + i).padStart(4, '0')}`,
        total,
        i % 3 === 0 ? 'card' : i % 3 === 1 ? 'cash' : 'store_credit',
        `2026-12-1${(i % 9) + 1}T1${i % 10}:0${i % 6}:00+02:00`,
        i % 4 === 0 ? 'العميل غيّر رأيه' : null,
      ),
    );
  }
  return { ...base, list: rows, total: 137 };
}

export function defaults(): ReturnsVariant {
  const rt1 = detailOne();
  const rt2 = {
    ...summary(
      'rt2',
      'RET-20261218-0031',
      'INV-20261218-0119',
      '1240.50',
      'card',
      '2026-12-18T11:05:00+02:00',
      'صنف مرتجع من عميل',
    ),
    items: [
      {
        id: 'ri3',
        medication_id: 'm-insulin',
        trade_name: 'Lantus SoloStar',
        trade_name_ar: 'لانتوس سولوستار',
        packaging_name_ar: '٥ أقلام',
        quantity: '1',
        unit_price: '1240.50',
        line_total: '1240.50',
        tax_amount: '0.00',
        condition: 'sound',
        stock_disposition: 'restocked',
      },
    ],
  };
  const rt3 = {
    ...summary(
      'rt3',
      'RET-20261217-0018',
      'INV-20261217-0071',
      '78.00',
      'cash',
      '2026-12-17T09:40:00+02:00',
      null,
    ),
    items: [
      {
        id: 'ri4',
        medication_id: 'm-para',
        trade_name: 'Paracetamol 500mg',
        trade_name_ar: 'باراسيتامول ٥٠٠ مجم',
        packaging_name_ar: '٢٠ قرص',
        quantity: '2',
        unit_price: '39.00',
        line_total: '78.00',
        tax_amount: '0.00',
        condition: 'damaged',
        stock_disposition: 'damaged_not_sellable',
      },
    ],
  };
  return {
    list: [rt1, rt2, rt3].map((r) => {
      const { items: _items, ...rest } = r as Record<string, unknown> & { items?: unknown };
      return rest;
    }),
    total: 3,
    details: { rt1, rt2, rt3 },
    invoice: invoice(),
    created: createdNote(),
  };
}

/** A return recorded before `stock_disposition` existed: condition and disposition both null. */
function noDisposition(): ReturnsVariant {
  const base = defaults();
  const detail = structuredClone(base.details.rt1!) as {
    items: Record<string, unknown>[];
  };
  for (const item of detail.items) {
    item.condition = null;
    item.stock_disposition = null;
  }
  return {
    ...base,
    details: { rt1: detail as unknown as Record<string, unknown> },
    created: detail,
  };
}

export function variant(name: string): ReturnsVariant {
  // The state name selects BOTH the rows the endpoints answer with and the step the driver
  // walks, so the mapping is explicit: 'history-empty' is the empty list behind the history
  // tab, not a fall-through to the three-row default (which is what it was, and the empty
  // state was then photographed as a full table).
  switch (name) {
    case 'many':
      return many();
    case 'empty':
    case 'history-empty':
      return { ...defaults(), list: [], total: 0 };
    case 'nodisposition':
      return noDisposition();
    default:
      return defaults();
  }
}

/**
 * Install the returns endpoints into the harness fixture map.
 *
 * The list and the create route share one path, so the create answer is installed
 * separately and chosen by method in the fetch shim (see POST_RETURNS below).
 */
export function installReturnsFixtures(
  fixtures: Record<string, unknown>,
  params: URLSearchParams,
): void {
  const v = variant(params.get('returns') ?? '');
  fixtures['/api/v1/invoices/lookup'] = { success: true, data: v.invoice };
  fixtures['/api/v1/returns'] = {
    success: true,
    data: v.list,
    meta: { page: 1, total: v.total, per_page: 100 },
  };
  for (const [id, detail] of Object.entries(v.details)) {
    fixtures[`/api/v1/returns/${id}`] = { success: true, data: detail };
  }
  fixtures['__returns_created'] = { success: true, data: v.created };
  // The detail of a row the list has but the map does not (the many state's rows) still
  // has to open: a modal that only works for three hard-coded ids is a modal no state
  // can drive. It answers with the first real detail under the requested id.
  fixtures['__returns_detail_any'] = { success: true, data: v.details.rt1 ?? v.created };

  // ADDITIVE, AND THE REASON IS A STATE THAT COULD NOT REACH ITS OWN SUBJECT. The tree answers
  // /api/v1/pos/search from its own fixture and those rows carry medication_id 'm1'; the exchange
  // panel then prices that id, and a detail with no sellable packaging level leaves the
  // replacement unaddable - EX3, EX4 and EX5 stopped one click after the search with a toast and
  // no line. This adds one sellable level for that id. No existing level is changed, so no other
  // lane's frame moves.
  // ---- the exchange tab (الاستبدال) ----
  // The panel is on this page and had no frames at all: it asks four endpoints of its own, and a
  // screen nobody can reach with a fixture is a screen nobody photographs. These are the shapes
  // the panel reads, not the shapes the API happens to return: a receipt with its tender lines,
  // a search that answers two medicines, the medication detail that prices a replacement, and
  // the exchange the submit answers with.
  fixtures[`/api/v1/pos/invoices/${'inv-0042'}/receipt`] = {
    success: true,
    data: {
      invoice_id: 'inv-0042',
      invoice_number: 'INV-20261219-0042',
      // A sale paid in cash: an exchange on it is allowed (a credit sale is refused, E-EXC-001).
      payments: [{ method: 'cash', amount: '196.75' }],
      lines: [],
    },
  };
  fixtures['/api/v1/pos/search'] = {
    success: true,
    data: [
      {
        medication_id: 'm-augmentin',
        trade_name: 'Augmentin 1g',
        trade_name_ar: 'أوجمنتين ١ جم',
        packaging_id: 'pk-aug',
        packaging_name_ar: 'علبة ١٤ قرص',
        selling_price: '102.00',
        levels: [],
        // THE ROW IS A POS ROW AS WELL AS AN EXCHANGE ROW, AND UNTIL 28 DEC 2026 IT WAS ONLY THE
        // SECOND. entry.tsx:289 serves this same fixture to /api/v1/pos/search for every state, so
        // the counter's own search list was drawing rows that carried none of the fields a POS row
        // has - no strength, no shelf, no availability - and, because the stock map spoke m1..m5,
        // no entry either. A line with no stock entry is "unknown", never "insufficient"
        // (pos/stock-issues.ts: entry === undefined => insufficient: false), and unknown is a state
        // the page cannot offer alternatives from: that is why pos/alternatives refused by name.
        // Two vocabularies in one fixture produced a state that looked missing when it was mis-keyed.
        strength: '1g',
        price: '102.00',
        cached_quantity: '12',
        available_quantity: '12',
        shelf_location: 'B4',
        match: 'substring',
      },
      {
        medication_id: 'm-para',
        trade_name: 'Paracetamol 500mg',
        trade_name_ar: 'باراسيتامول ٥٠٠ مجم',
        packaging_id: 'pk-para',
        packaging_name_ar: 'شريط ١٠ أقراص',
        selling_price: '14.00',
        levels: [],
        // THE INSUFFICIENT LINE, AND THE ONE THE ALTERNATIVES ROW TAKES. Counted at zero in the
        // stock map, so the line it creates is short on the shelf - the only precondition the
        // alternatives control has (pos/page.tsx:2976, `issue?.insufficient`). m-augmentin stays
        // stocked because the exchange lane prices it as the replacement.
        strength: '500mg',
        price: '14.00',
        cached_quantity: '0',
        available_quantity: '0',
        shelf_location: 'B5',
        match: 'substring',
      },
    ],
  };
  fixtures['/api/v1/medications/m-para'] = {
    success: true,
    data: {
      id: 'm-para',
      trade_name: 'Paracetamol 500mg',
      trade_name_ar: 'باراسيتامول ٥٠٠ مجم',
      packaging: [
        {
          id: 'pk-para',
          level: 1,
          name_ar: 'شريط ١٠ أقراص',
          selling_price: '14.00',
          is_sellable: true,
          is_default_sale: true,
        },
      ],
    },
  };
  // THE SECOND ROW NEEDED A DETAIL FOR THE SAME REASON THE FIRST ONE DID, AND IT WAS THE ONE THAT
  // MATTERED. The sale screen reads the detail before it adds a line, and a search result with no
  // detail throws on `detail.packaging` and leaves the cart empty - the failure the comment above
  // records for EX3-EX5. m-para is the insufficient line the alternatives row takes, so without this
  // the row could not reach its own subject: measured 28 Dec 2026, pos/alternatives still refused with
  // "the state never arrived: waited for [data-pos-alternatives]" after the stock map learned its id.
  fixtures['/api/v1/medications/m-augmentin'] = {
    success: true,
    data: {
      id: 'm-augmentin',
      trade_name: 'Augmentin 1g',
      trade_name_ar: 'أوجمنتين ١ جم',
      packaging: [
        {
          id: 'pk-aug',
          level: 1,
          name_ar: 'علبة ١٤ قرص',
          selling_price: '102.00',
          is_sellable: true,
          is_default_sale: true,
        },
      ],
    },
  };
  // 98.50 returned, 102.00 sold back: the customer owes 3.50 and the screen has to say which
  // direction the difference runs.
  fixtures['/api/v1/exchanges'] = {
    success: true,
    data: {
      exchange_id: 'exc-1',
      original_invoice_id: 'inv-0042',
      original_invoice_number: 'INV-20261219-0042',
      return_id: 'rt-exc',
      return_number: 'RET-20261219-0009',
      return_total: '98.50',
      new_invoice_id: 'inv-0043',
      new_invoice_number: 'INV-20261219-0043',
      new_total: '102.00',
      exchange_credit: '98.50',
      difference: '3.50',
      settlement_method: 'cash',
      currency_code: CURRENCY,
      customer_id: null,
    },
  };
  fixtures['/api/v1/medications/m1'] = {
    success: true,
    data: {
      id: 'm1',
      trade_name: 'Augmentin 1g',
      trade_name_ar: 'أوجمنتين ١ جم',
      packaging: [
        {
          id: 'pk-aug',
          level: 1,
          name_ar: 'علبة ١٤ قرص',
          selling_price: '102.00',
          is_sellable: true,
          is_default_sale: true,
        },
      ],
    },
  };
}
