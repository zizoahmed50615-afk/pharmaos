/**
 * Fixtures for the audit trail's frames.
 *
 * Invented, never his data — but shaped exactly like the rows the API returns, with
 * the metadata keys the writers actually use (`invoice_number`, `total`,
 * `currency_code`, `reason`, `po_number`, `batch_code`, `eta_uuid`). A fixture that
 * invents a key renders a raw key on the frame and looks like a product defect, which
 * has happened three times in this harness; every value here comes from a writer in
 * `apps/api/src/pharmaos_api`.
 *
 * The twelve rows are the twelve things an owner opens this screen to check: a
 * discount that was approved, a price that was overridden, an invoice that was
 * cancelled, a return, a stock adjustment, a purchase order received, an e-receipt
 * that failed, a licence tamper flag cleared with a reason, a failed sign-in, a cash
 * discrepancy, a role's permissions changed, and a parked sale resumed.
 */

export interface AuditFixtureRow {
  id: string;
  chain_seq: number | null;
  created_at: string;
  action: string;
  family: string;
  actor_username: string | null;
  actor_full_name: string | null;
  branch_id: string | null;
  branch_name: string | null;
  entity_type: string | null;
  entity_id: string | null;
  entity_reference: string | null;
  amount: string | null;
  currency_code: string | null;
  metadata: Record<string, unknown>;
  ip_address: string | null;
}

const BRANCH = { id: 'b1', name: 'صيدلية النور' };

const ROWS: AuditFixtureRow[] = [
  {
    id: 'a-1204',
    chain_seq: 1204,
    created_at: '2026-12-19T19:42:11+02:00',
    action: 'invoice.discount_applied',
    family: 'sales',
    actor_username: 'sara',
    actor_full_name: 'سارة عبد الرحمن',
    branch_id: BRANCH.id,
    branch_name: BRANCH.name,
    entity_type: 'invoice',
    entity_id: '9f1c2d34-5e6f-4a7b-8c9d-0e1f2a3b4c5d',
    entity_reference: 'INV-2026-009704',
    amount: '37.50',
    currency_code: 'EGP',
    metadata: {
      invoice_number: 'INV-2026-009704',
      discount_amount: '37.50',
      currency_code: 'EGP',
      reason: 'عميل دائم، وخصم مدير معتمد على إجمالي 375 ج.م',
      total: '337.50',
      line_count: 4,
    },
    ip_address: '192.168.1.24',
  },
  {
    id: 'a-1203',
    chain_seq: 1203,
    created_at: '2026-12-19T19:31:52+02:00',
    action: 'invoice.price_overridden',
    family: 'sales',
    actor_username: 'mostafa',
    actor_full_name: 'مصطفى',
    branch_id: BRANCH.id,
    branch_name: BRANCH.name,
    entity_type: 'invoice',
    entity_id: 'c7d8e9f0-1a2b-4c3d-9e8f-7a6b5c4d3e2f',
    entity_reference: 'INV-2026-009703',
    amount: '12.00',
    currency_code: 'EGP',
    metadata: {
      invoice_number: 'INV-2026-009703',
      old_price: '145.00',
      new_price: '133.00',
      currency_code: 'EGP',
      reason: 'السعر على العلبة أقدم من آخر تحديث للكتالوج',
    },
    ip_address: '192.168.1.10',
  },
  {
    id: 'a-1202',
    chain_seq: 1202,
    created_at: '2026-12-19T19:14:03+02:00',
    action: 'ereceipt.failed',
    family: 'compliance',
    actor_username: null,
    actor_full_name: null,
    branch_id: BRANCH.id,
    branch_name: BRANCH.name,
    entity_type: 'ereceipt_queue',
    entity_id: 'b2c3d4e5-f6a7-4b8c-9d0e-1f2a3b4c5d6e',
    entity_reference: 'INV-2026-009098',
    amount: null,
    currency_code: null,
    metadata: {
      invoice_number: 'INV-2026-009098',
      error: 'ETAGS-400: the seller activity code is missing',
      status: 'failed',
      eta_uuid: 'ETA-8f3a-91c2',
    },
    ip_address: null,
  },
  {
    id: 'a-1201',
    chain_seq: 1201,
    created_at: '2026-12-19T18:58:40+02:00',
    action: 'invoice.cancelled',
    family: 'sales',
    actor_username: 'mostafa',
    actor_full_name: 'مصطفى',
    branch_id: BRANCH.id,
    branch_name: BRANCH.name,
    entity_type: 'invoice',
    entity_id: 'd4e5f6a7-b8c9-4d0e-8f1a-2b3c4d5e6f70',
    entity_reference: 'INV-2026-009097',
    amount: '248.00',
    currency_code: 'EGP',
    metadata: {
      invoice_number: 'INV-2026-009097',
      total: '248.00',
      currency_code: 'EGP',
      reason: 'العميل رجع بعد ما الفاتورة اتقفلت بالغلط على صنفين',
    },
    ip_address: '192.168.1.10',
  },
  {
    id: 'a-1200',
    chain_seq: 1200,
    created_at: '2026-12-19T18:41:19+02:00',
    action: 'stock.adjusted',
    family: 'inventory',
    actor_username: 'hassan',
    actor_full_name: 'حسن محمود',
    branch_id: BRANCH.id,
    branch_name: BRANCH.name,
    entity_type: 'batch',
    entity_id: 'e5f6a7b8-c9d0-4e1f-9a2b-3c4d5e6f7081',
    entity_reference: 'B-2026-0912',
    amount: null,
    currency_code: null,
    metadata: {
      batch_code: 'B-2026-0912',
      medication_id: 'm-4471',
      quantity: '-2.000',
      reason: 'كسر في العبوة أثناء الترتيب على الرف',
    },
    ip_address: '192.168.1.31',
  },
  {
    id: 'a-1199',
    chain_seq: 1199,
    created_at: '2026-12-19T18:22:07+02:00',
    action: 'purchase_order.received',
    family: 'purchases',
    actor_username: 'hassan',
    actor_full_name: 'حسن محمود',
    branch_id: BRANCH.id,
    branch_name: BRANCH.name,
    entity_type: 'purchase_order',
    entity_id: 'f6a7b8c9-d0e1-4f2a-8b3c-4d5e6f708192',
    entity_reference: 'PO-2026-000318',
    amount: '18420.75',
    currency_code: 'EGP',
    metadata: {
      po_number: 'PO-2026-000318',
      total: '18420.75',
      currency_code: 'EGP',
      line_count: 42,
      document_type: 'فاتورة مورد',
    },
    ip_address: '192.168.1.31',
  },
  {
    id: 'a-1198',
    chain_seq: 1198,
    created_at: '2026-12-19T17:55:33+02:00',
    action: 'license.tamper_cleared',
    family: 'settings',
    actor_username: 'mostafa',
    actor_full_name: 'مصطفى',
    branch_id: null,
    branch_name: null,
    entity_type: 'license_state',
    entity_id: 'a7b8c9d0-e1f2-4a3b-9c4d-5e6f70819203',
    entity_reference: null,
    amount: null,
    currency_code: null,
    metadata: {
      reason: 'ساعة الجهاز اترجعت بعد انقطاع الكهرباء، والفرق اتأكد من فاتورة الوردية',
      scope: 'clock',
    },
    ip_address: '192.168.1.10',
  },
  {
    id: 'a-1197',
    chain_seq: 1197,
    created_at: '2026-12-19T17:40:02+02:00',
    action: 'auth.login_failed',
    family: 'security',
    actor_username: 'nour',
    actor_full_name: 'نور السيد',
    branch_id: null,
    branch_name: null,
    entity_type: 'user',
    entity_id: null,
    entity_reference: 'mostafa',
    amount: null,
    currency_code: null,
    metadata: {
      username: 'mostafa',
      failed_attempts: 2,
      source: 'till',
      client_address: '192.168.1.44',
    },
    ip_address: '192.168.1.44',
  },
  {
    id: 'a-1196',
    chain_seq: 1196,
    created_at: '2026-12-19T17:12:48+02:00',
    action: 'cash_session.discrepancy',
    family: 'money',
    actor_username: 'sara',
    actor_full_name: 'سارة عبد الرحمن',
    branch_id: BRANCH.id,
    branch_name: BRANCH.name,
    entity_type: 'cash_session',
    entity_id: 'b8c9d0e1-f2a3-4b4c-8d5e-6f70819203a4',
    entity_reference: 'وردية 19/12 — كاشير 1',
    amount: '-15.00',
    currency_code: 'EGP',
    metadata: {
      amount: '-15.00',
      currency_code: 'EGP',
      session_type: 'evening',
      reason: 'فرق 15 ج.م بالنقص، السبب مكتوب في إقفال الوردية',
    },
    ip_address: '192.168.1.24',
  },
  {
    id: 'a-1195',
    chain_seq: 1195,
    created_at: '2026-12-19T16:58:21+02:00',
    action: 'role.permissions_changed',
    family: 'people',
    actor_username: 'mostafa',
    actor_full_name: 'مصطفى',
    branch_id: null,
    branch_name: null,
    entity_type: 'role',
    entity_id: 'c9d0e1f2-a3b4-4c5d-9e6f-70819203a4b5',
    entity_reference: 'كاشير',
    amount: null,
    currency_code: null,
    metadata: {
      name: 'كاشير',
      fields: ['sales.create', 'sales.discount'],
      decision: 'أُضيفت صلاحية الخصم للكاشير بحد أقصى 5٪',
    },
    ip_address: '192.168.1.10',
  },
  {
    id: 'a-1194',
    chain_seq: 1194,
    created_at: '2026-12-19T16:31:09+02:00',
    action: 'parked_sale.resumed',
    family: 'sales',
    actor_username: 'sara',
    actor_full_name: 'سارة عبد الرحمن',
    branch_id: BRANCH.id,
    branch_name: BRANCH.name,
    entity_type: 'parked_sale',
    entity_id: 'd0e1f2a3-b4c5-4d6e-8f70-819203a4b5c6',
    entity_reference: 'معلّقة 14',
    amount: null,
    currency_code: null,
    metadata: {
      line_count: 3,
      note: 'العميل رجع بعد ما نسي الفلوس في العربية',
    },
    ip_address: '192.168.1.24',
  },
  {
    id: 'a-1193',
    chain_seq: 1193,
    created_at: '2026-12-19T16:04:37+02:00',
    action: 'return.created',
    family: 'sales',
    actor_username: 'mostafa',
    actor_full_name: 'مصطفى',
    branch_id: BRANCH.id,
    branch_name: BRANCH.name,
    entity_type: 'return',
    entity_id: 'e1f2a3b4-c5d6-4e7f-9081-9203a4b5c6d7',
    entity_reference: 'RET-2026-000041',
    amount: '86.00',
    currency_code: 'EGP',
    metadata: {
      return_number: 'RET-2026-000041',
      total: '86.00',
      currency_code: 'EGP',
      reason: 'علبة مفتوحة، والصنف اترجع للمخزن بعد الفحص',
      invoice_number: 'INV-2026-009090',
    },
    ip_address: '192.168.1.10',
  },
];

const EMPTY_SUMMARY = {
  entries: 0,
  window_entries: 0,
  actors: 0,
  first_at: null,
  last_at: null,
  head_seq: null,
  families: [],
};

export function auditLogPage(mode: string, asked?: URLSearchParams) {
  // One entry by its chain position, exactly as `seq` narrows the route: the row the chain
  // card names, or nothing when that position is outside this window.
  const seq = asked?.get('seq');
  if (seq) {
    const hit = ROWS.filter((r) => r.chain_seq === Number(seq));
    return {
      rows: hit,
      window: { date_from: '2026-12-13', date_to: '2026-12-19' },
      total: hit.length,
      next_cursor: null,
      summary: {
        ...EMPTY_SUMMARY,
        entries: hit.length,
        window_entries: 1204,
        actors: hit.length ? 1 : 0,
        first_at: hit[0]?.created_at ?? null,
        last_at: hit[0]?.created_at ?? null,
        head_seq: hit[0]?.chain_seq ?? null,
      },
    };
  }
  // A filter with no match in a window that has entries: the state the fact table claimed
  // and no frame carried.
  if (mode === 'audit-filtered') {
    return {
      rows: [],
      window: { date_from: '2026-12-13', date_to: '2026-12-19' },
      total: 0,
      next_cursor: null,
      summary: { ...EMPTY_SUMMARY, window_entries: 1204 },
    };
  }
  // A past week with no activity, in a ledger whose entries are all in December. This is the
  // only way a pharmacy holding 1,204 entries has an empty window, and the earlier frame
  // claimed an empty 13-19 December beside a populated 13-19 December.
  if (mode === 'audit-past-window') {
    return {
      rows: [],
      window: { date_from: '2026-11-01', date_to: '2026-11-07' },
      total: 0,
      next_cursor: null,
      summary: EMPTY_SUMMARY,
    };
  }
  // A DAY WITH MORE ENTRIES THAN THE SHEET BOX HOLDS. The sheet scrolls inside its own box, so a
  // reader who scrolls the PAGE loses the header and the tiles above it - a view nobody had shot.
  if (mode === 'audit-longday') {
    const rows = Array.from({ length: 40 }, (_, at) => ({
      ...ROWS[at % ROWS.length],
      id: `a-long-${at}`,
      chain_seq: 1204 - at,
    }));
    return {
      rows,
      window: { date_from: '2026-12-13', date_to: '2026-12-19' },
      total: rows.length,
      next_cursor: null,
      summary: { ...EMPTY_SUMMARY, entries: rows.length, window_entries: 1204 },
    };
  }
  if (mode === 'audit-empty') {
    return {
      rows: [],
      window: { date_from: '2026-12-19', date_to: '2026-12-19' },
      total: 0,
      next_cursor: null,
      summary: {
        entries: 0,
        actors: 0,
        first_at: null,
        last_at: null,
        // The API computes the newest position INSIDE the window (max over the filtered
        // set), so an empty window has none. The fixture said 1192 and put a last-entry
        // number beside a zero, which is the drawer a reader cannot reconcile.
        head_seq: null,
        families: [],
      },
    };
  }
  const rows = ROWS;
  return {
    rows,
    window: { date_from: '2026-12-13', date_to: '2026-12-19' },
    total: 1204,
    next_cursor: rows[rows.length - 1]?.chain_seq ?? null,
    summary: {
      entries: 1204,
      window_entries: 1204,
      actors: 4,
      first_at: '2026-12-13T08:02:00+02:00',
      last_at: '2026-12-19T19:42:11+02:00',
      head_seq: 1204,
      families: [
        { family: 'sales', count: 812 },
        { family: 'money', count: 96 },
        { family: 'inventory', count: 148 },
        { family: 'purchases', count: 51 },
        { family: 'compliance', count: 62 },
        { family: 'people', count: 9 },
        { family: 'settings', count: 14 },
        { family: 'security', count: 12 },
      ],
    },
  };
}

// WHO THE FILTER CAN NAME, read the way the API reads it: distinct actor_username over the
// SAME WINDOW as the list, ignoring the other filters. An empty window therefore has no
// actors to offer, and the fixture used to return four anyway - which put a filter listing
// four people beside a tile reading 0, a frame the product cannot produce.
export function auditActors(mode: string) {
  if (mode === 'audit-empty') return [];
  return [
    { username: 'mostafa', full_name: 'مصطفى', count: 402 },
    { username: 'sara', full_name: 'سارة عبد الرحمن', count: 388 },
    { username: 'hassan', full_name: 'حسن محمود', count: 401 },
    { username: 'nour', full_name: 'نور السيد', count: 13 },
  ];
}

export function auditIntegrity(mode: string) {
  if (mode === 'seals-missing') {
    // THE EVERYDAY STATE, copied from the real evidence file rather than invented:
    // `/downloads/audit/integrity-evidence.txt` shows `chain findings: 0`,
    // `sealed_seq: null`, `rows_unsealed: 5`, and an anchor log that does not exist.
    // A pharmacy with no printed Z report is in this state, and it is NOT "the chain is
    // broken" and NOT "zero problems": it is a check that could not run.
    return {
      chain: [],
      anchors: [],
      anchor_log: [
        'the anchor log /tmp/pharma/apps/api/audit-anchors.log is missing: the seals exist only inside the database they are meant to check',
      ],
      gap: { sealed_seq: null, head_seq: 1204, rows_unsealed: 1204, seal_age_minutes: null },
      intact: false,
    };
  }
  if (mode === 'broken') {
    return {
      chain: [
        {
          chain_seq: 1197,
          id: 'f1a2b3c4-d5e6-4f70-8192-03a4b5c6d7e8',
          problem: 'row_hash does not match the row',
        },
      ],
      anchors: [
        {
          anchor_id: 'a2b3c4d5-e6f7-4081-9203-a4b5c6d7e8f9',
          chain_seq: 1201,
          problem: 'the ledger no longer reaches the position sealed on the Z report',
        },
      ],
      anchor_log: [],
      gap: { sealed_seq: 1188, head_seq: 1204, rows_unsealed: 16, seal_age_minutes: 42 },
      intact: false,
    };
  }
  return {
    chain: [],
    anchors: [],
    anchor_log: [],
    gap: { sealed_seq: 1188, head_seq: 1204, rows_unsealed: 16, seal_age_minutes: 42 },
    intact: true,
  };
}
