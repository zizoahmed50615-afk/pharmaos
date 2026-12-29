// The employee page's fixture: ONE staff member, all eight sections, shaped from StaffSummary in
// src/lib/api.ts rather than from what happens to render.
//
// WHY THIS EXISTS. /staff/[id] landed at 52a81c12 and had never been photographed, because the
// harness had no page and no state for it — the page bundle contained zero occurrences of "staff",
// so the render path had nothing to shoot. A page nobody can photograph is a page that cannot be
// reviewed, so the state is here: a real record, real figures, and the two sections the backend
// lane declared empty (the customer-side timeline branches, and credit cancellation) left empty on
// purpose and named in the report rather than cropped out.
//
// The numbers are a coherent day, not random ones: three invoices that add to the window total,
// one return, one cancellation, one drawer still open, one paired phone.

export const STAFF_ID = '3f9a1c22-7d64-4b18-9e30-5c8b2a6d4f71';
export const STAFF_NAME = 'هالة محمود عبد الحميد';

const CURRENCY = 'EGP';

export const staffFixtures: Record<string, unknown> = {
  [`/api/v1/staff/${STAFF_ID}`]: {
    success: true,
    data: {
      profile: {
        id: STAFF_ID,
        username: 'hala.mahmoud',
        full_name: STAFF_NAME,
        phone: '01098765432',
        role: 'pharmacist',
        role_name: 'صيدلي',
        is_active: true,
        created_at: '2025-04-02T08:00:00Z',
        last_login_at: '2026-12-23T07:58:00Z',
        branches: [{ id: 'b1a2c3d4-0000-4000-8000-000000000001', name: 'صيدلية النور - فرع الجيزة' }],
      },
      window: { date_from: '2026-12-01', date_to: '2026-12-23' },
      sales: {
        count: 3,
        total: '1284.50',
        average_invoice: '428.17',
        recent: [
          {
            id: 'inv-0001',
            invoice_number: 'INV-2026-004182',
            business_day: '2026-12-22',
            total: '640.00',
            payment_method: 'cash',
            status: 'completed',
          },
          {
            id: 'inv-0002',
            invoice_number: 'INV-2026-004160',
            business_day: '2026-12-22',
            total: '419.50',
            payment_method: 'card',
            status: 'completed',
          },
          {
            id: 'inv-0003',
            invoice_number: 'INV-2026-004131',
            business_day: '2026-12-21',
            total: '225.00',
            payment_method: 'credit',
            status: 'completed',
          },
        ],
      },
      drawers: {
        count: 2,
        open_now: true,
        total_difference: '-12.50',
        sessions: [
          {
            id: 'drw-0002',
            business_day: '2026-12-22',
            opened_at: '2026-12-22T08:00:00Z',
            closed_at: null,
            opening_float: '500.00',
            expected_cash: '1140.00',
            counted_cash: null,
            difference: null,
            status: 'open',
          },
          {
            id: 'drw-0001',
            business_day: '2026-12-21',
            opened_at: '2026-12-21T08:05:00Z',
            closed_at: '2026-12-21T22:10:00Z',
            opening_float: '500.00',
            expected_cash: '1875.00',
            counted_cash: '1862.50',
            difference: '-12.50',
            status: 'closed',
          },
        ],
      },
      returns: {
        count: 1,
        total: '84.00',
        recent: [
          {
            id: 'ret-0001',
            return_number: 'RET-2026-000214',
            business_day: '2026-12-22',
            total: '84.00',
            reason: 'العميل أحضر علبة خاطئة',
          },
        ],
      },
      permissions: null,
      // can_manage IS TRUE HERE BECAUSE THIS FRAME IS A MANAGER'S VIEW. The real endpoint answers
      // `management.can_manage` from the caller's staff.manage permission, and a fixture that says
      // null renders the page with no role-change control at all - measured 24 Dec 2026: the
      // dialog was declared and its row read "no visible, enabled trigger matched" for a reason
      // that was about this field and not about the dialog. Nothing here is invented: true is what
      // the endpoint returns for an administrator, and the frame is that administrator's screen.
      // The unprivileged reading is still worth a frame of its own, with null, and is not this one.
      management: { can_manage: true },
      iam: false,
      employment: {
        hire_date: '2025-04-02',
        hire_date_recorded: true,
        job_title: 'صيدلي مسؤول وردية',
        employment_status: 'active',
        employment_status_label_ar: 'على رأس العمل',
        status_effective_from: '2025-04-02',
        record_source: 'contract',
        history: [
          {
            at: '2025-04-02T08:00:00Z',
            action: 'hired',
            changes: { employment_status: { from: null, to: 'active' } },
            reason: 'عقد بداية',
            actor: { id: null, username: 'owner', full_name: 'مصطفى عادل' },
          },
        ],
      },
      overview: {
        counters: { invoices: 3, returns: 1, cancellations: 1, drawers: 2 },
        last_activity_at: '2026-12-22T21:44:00Z',
      },
      sales_history: {
        count: 3,
        total: '1284.50',
        discount_total: '35.00',
        rows: [
          {
            id: 'inv-0001',
            invoice_number: 'INV-2026-004182',
            business_day: '2026-12-22',
            created_at: '2026-12-22T19:12:00Z',
            state: 'completed',
            customer: { id: 'cust-1', name: 'أحمد محمد عبد الرحمن' },
            line_count: 4,
            subtotal: '665.00',
            discount_amount: '25.00',
            tax_amount: '0.00',
            net_of_discount: '640.00',
            total: '640.00',
            paid: '640.00',
            due: '0.00',
            returned_total: '0.00',
            payment_method: 'cash',
            currency_code: CURRENCY,
          },
          {
            id: 'inv-0002',
            invoice_number: 'INV-2026-004160',
            business_day: '2026-12-22',
            created_at: '2026-12-22T11:40:00Z',
            state: 'completed',
            customer: null,
            line_count: 2,
            subtotal: '429.50',
            discount_amount: '10.00',
            tax_amount: '0.00',
            net_of_discount: '419.50',
            total: '419.50',
            paid: '419.50',
            due: '0.00',
            returned_total: '84.00',
            payment_method: 'card',
            currency_code: CURRENCY,
          },
          {
            id: 'inv-0003',
            invoice_number: 'INV-2026-004131',
            business_day: '2026-12-21',
            created_at: '2026-12-21T16:05:00Z',
            state: 'completed',
            customer: { id: 'cust-2', name: 'سلمى فتحي عبد الرحمن' },
            line_count: 3,
            subtotal: '225.00',
            discount_amount: '0.00',
            tax_amount: '0.00',
            net_of_discount: '225.00',
            total: '225.00',
            paid: '0.00',
            due: '225.00',
            returned_total: '0.00',
            payment_method: 'credit',
            currency_code: CURRENCY,
          },
        ],
      },
      financial_activity: {
        currency_code: CURRENCY,
        created: {
          by_method: [
            { method: 'cash', amount: '640.00', currency_code: CURRENCY, count: 1 },
            { method: 'card', amount: '419.50', currency_code: CURRENCY, count: 1 },
            { method: 'credit', amount: '225.00', currency_code: CURRENCY, count: 1 },
          ],
        },
        performed: {
          refunds: { amount: '84.00', currency_code: CURRENCY, count: 1 },
          collections: { amount: '0.00', currency_code: CURRENCY, count: 0 },
        },
        received: {
          by_method: [
            { method: 'cash', amount: '640.00', currency_code: CURRENCY, count: 1 },
            { method: 'card', amount: '419.50', currency_code: CURRENCY, count: 1 },
          ],
        },
        approved: {
          cancellations: { amount: '190.00', currency_code: CURRENCY, count: 1 },
          returns: { count: 1 },
          discounts: { count: 2 },
        },
      },
      returns_and_cancellations: {
        returns: {
          rows: [
            {
              id: 'ret-0001',
              return_number: 'RET-2026-000214',
              business_day: '2026-12-22',
              invoice_number: 'INV-2026-004160',
              total: '84.00',
              currency_code: CURRENCY,
              refund_method: 'card',
              reason: 'العميل أحضر علبة خاطئة',
              line_count: 1,
              damaged_lines: 0,
              approved_by: { id: 'usr-owner', username: 'owner' },
            },
          ],
        },
        cancellations: {
          rows: [
            {
              id: 'cxl-0001',
              invoice_id: 'inv-0004',
              invoice_number: 'INV-2026-004121',
              reason: 'خطأ في الصنف',
              total: '190.00',
              currency_code: CURRENCY,
              cancelled_at: '2026-12-21T17:20:00Z',
              cancelled_by: { id: STAFF_ID, username: 'hala.mahmoud' },
              approved_by: { id: 'usr-owner', username: 'owner' },
              their_role: 'performed',
            },
          ],
        },
        exceptional_discounts: {
          rows: [
            {
              invoice_id: 'inv-0001',
              invoice_number: 'INV-2026-004182',
              business_day: '2026-12-22',
              discount_amount: '25.00',
              currency_code: CURRENCY,
              manual_percent: '3.76',
              approved_by: { id: 'usr-owner', username: 'owner' },
            },
          ],
        },
      },
      analytics: {
        window: { date_from: '2026-12-01', date_to: '2026-12-23', period: 'month' },
        currency_code: CURRENCY,
        sales: {
          count: 3,
          total: '1284.50',
          average_invoice: '428.17',
          tax_total: '0.00',
          discount_total: '35.00',
        },
        customers_served: 2,
        returns: { count: 1, total: '84.00' },
        cancellations: { count: 1 },
        collections: { count: 0, total: '0.00' },
        top_products: [
          { name_ar: 'أوجمنتين ١ جم', name: 'Augmentin 1g', revenue: '420.00', quantity: '2' },
          { name_ar: 'بانادول أدفانس', name: 'Panadol Advance', revenue: '260.00', quantity: '4' },
        ],
        trend: [
          { bucket: '2026-12-21', count: 1, total: '225.00' },
          { bucket: '2026-12-22', count: 2, total: '1059.50' },
        ],
        comparison: {
          shifts: 2,
          days_worked: 2,
          branches: [{ id: 'b1a2c3d4-0000-4000-8000-000000000001', name: 'صيدلية النور - فرع الجيزة' }],
        },
        comparison_note:
          'المقارنة بعدد الورديات والأيام لا بعدد الساعات: ساعات العمل غير مسجّلة في هذه النسخة.',
      },
      sessions: {
        mobile: [
          {
            session_id: 'ms-0001',
            platform: 'android',
            app_version: '1.4.2',
            issued_at: '2026-12-22T07:00:00Z',
            last_seen_at: '2026-12-22T21:40:00Z',
            expires_at: '2027-01-21T07:00:00Z',
          },
        ],
        open_drawers: [
          {
            id: 'drw-0002',
            branch_name: 'صيدلية النور - فرع الجيزة',
            business_day: '2026-12-22',
            opened_at: '2026-12-22T08:00:00Z',
            opening_float: '500.00',
            expected_cash: '1140.00',
          },
        ],
        count: 2,
      },
    },
  },

  [`/api/v1/staff/${STAFF_ID}/timeline`]: {
    success: true,
    data: {
      entity: { type: 'user', id: STAFF_ID },
      window: { date_from: '2026-12-01', date_to: '2026-12-23' },
      entries: [
        {
          source: 'invoice',
          id: 'tl-0001',
          sequence: 1,
          at: '2026-12-22T19:12:00Z',
          action: 'invoice.created',
          family: 'sales',
          role: 'actor',
          actor: { id: STAFF_ID, username: 'hala.mahmoud', full_name: STAFF_NAME },
          approver: null,
          reason: null,
          entity: { type: 'invoice', id: 'inv-0001', reference: 'INV-2026-004182' },
          subject_label: 'أحمد محمد عبد الرحمن',
          amount: '640.00',
          currency_code: CURRENCY,
          amount_direction: 'in',
          branch: { id: 'b1a2c3d4-0000-4000-8000-000000000001', name: 'صيدلية النور - فرع الجيزة' },
          links: [{ entity_type: 'invoice', entity_id: 'inv-0001', relation: 'created' }],
        },
        {
          source: 'return',
          id: 'tl-0002',
          sequence: 2,
          at: '2026-12-22T20:05:00Z',
          action: 'return.refunded',
          family: 'returns',
          role: 'actor',
          actor: { id: STAFF_ID, username: 'hala.mahmoud', full_name: STAFF_NAME },
          approver: { id: 'usr-owner', username: 'owner' },
          reason: 'العميل أحضر علبة خاطئة',
          entity: { type: 'return', id: 'ret-0001', reference: 'RET-2026-000214' },
          subject_label: null,
          amount: '84.00',
          currency_code: CURRENCY,
          amount_direction: 'out',
          branch: { id: 'b1a2c3d4-0000-4000-8000-000000000001', name: 'صيدلية النور - فرع الجيزة' },
          links: [{ entity_type: 'return', entity_id: 'ret-0001', relation: 'performed' }],
        },
        {
          source: 'audit',
          id: 'tl-0003',
          sequence: null,
          at: '2026-12-22T08:00:00Z',
          action: 'drawer.opened',
          family: 'drawer',
          role: 'actor',
          actor: { id: STAFF_ID, username: 'hala.mahmoud', full_name: STAFF_NAME },
          approver: null,
          reason: null,
          entity: { type: 'cash_session', id: 'drw-0002', reference: null },
          subject_label: null,
          amount: '500.00',
          currency_code: CURRENCY,
          amount_direction: null,
          branch: { id: 'b1a2c3d4-0000-4000-8000-000000000001', name: 'صيدلية النور - فرع الجيزة' },
          links: [],
        },
        {
          source: 'invoice_cancellation',
          id: 'tl-0004',
          sequence: null,
          at: '2026-12-21T17:20:00Z',
          action: 'invoice.cancelled',
          family: 'sales',
          role: 'actor',
          actor: { id: STAFF_ID, username: 'hala.mahmoud', full_name: STAFF_NAME },
          approver: { id: 'usr-owner', username: 'owner' },
          reason: 'خطأ في الصنف',
          entity: { type: 'invoice', id: 'inv-0004', reference: 'INV-2026-004121' },
          subject_label: null,
          amount: '190.00',
          currency_code: CURRENCY,
          amount_direction: null,
          branch: { id: 'b1a2c3d4-0000-4000-8000-000000000001', name: 'صيدلية النور - فرع الجيزة' },
          links: [{ entity_type: 'invoice', entity_id: 'inv-0004', relation: 'cancelled' }],
        },
      ],
      total: 4,
      next_offset: null,
    },
  },
};
