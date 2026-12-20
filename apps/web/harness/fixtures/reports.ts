/**
 * Fixtures for the reports surfaces, split out of `harness/fixtures.ts` on 2026-12-19.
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
import type { DebtorsResult, ExpenseCategory, ExpenseRow } from '@/lib/api';

export const reportsFixtures: Record<string, unknown> = {
  '/api/v1/receivables/debtors': {
    success: true,
    data: {
      total: 4,
      total_outstanding: '2,286.25',
      debtors: [
        {
          customer_id: 'c1',
          name: 'أحمد سمير',
          phone: '01001234567',
          credit_limit: '3000.00',
          balance: '1240.50',
        },
        {
          customer_id: 'c2',
          name: 'منى عبد الرحمن',
          phone: '01112345678',
          credit_limit: '1500.00',
          balance: '640.00',
        },
        {
          customer_id: 'c3',
          name: 'شركة النيل للأدوية',
          phone: '0223456789',
          credit_limit: '5000.00',
          balance: '315.75',
        },
        {
          customer_id: 'c4',
          name: 'سيد إبراهيم',
          phone: null,
          credit_limit: null,
          balance: '90.00',
        },
      ],
    },
  } satisfies { success: true; data: DebtorsResult },
  // ---- Tills: the counters and their printers, another screen that had never been in a frame
  //
  // A working LAN setup with three counters, one inactive, one printer whose row carries a
  // different address from its counter (the renumbering case the screen renders specially),
  // and a recent audited change. counts.total must equal tills.length and counts.active the
  // rows with is_active: tills-fixture.test.ts asserts both, because a count that disagrees
  // with the list under it is one screen telling two stories.
  '/api/v1/finance/expense-categories': {
    success: true,
    data: [
      { id: 'ec1', name_ar: 'إيجار', name_en: 'Rent', is_active: true },
      { id: 'ec2', name_ar: 'كهرباء ومياه', name_en: 'Utilities', is_active: true },
      { id: 'ec3', name_ar: 'رواتب', name_en: 'Salaries', is_active: true },
      { id: 'ec4', name_ar: 'نظافة', name_en: 'Cleaning', is_active: true },
    ],
  } satisfies { success: true; data: ExpenseCategory[] },
  '/api/v1/finance/expenses': {
    success: true,
    data: [
      {
        id: 'x1',
        branch_id: 'b1',
        expense_category_id: 'ec1',
        category_name_ar: 'إيجار',
        category_name_en: 'Rent',
        amount: '3500.00',
        currency_code: 'EGP',
        expense_date: '2026-12-01',
        description: 'إيجار ديسمبر',
        payment_method: 'cash',
        created_at: '2026-12-01 09:10',
      },
      {
        id: 'x2',
        branch_id: 'b1',
        expense_category_id: 'ec2',
        category_name_ar: 'كهرباء ومياه',
        category_name_en: 'Utilities',
        amount: '420.75',
        currency_code: 'EGP',
        expense_date: '2026-12-03',
        description: 'فاتورة كهرباء',
        payment_method: 'bank_transfer',
        created_at: '2026-12-03 11:02',
      },
      {
        id: 'x3',
        branch_id: 'b1',
        expense_category_id: 'ec3',
        category_name_ar: 'رواتب',
        category_name_en: 'Salaries',
        amount: '8200.00',
        currency_code: 'EGP',
        expense_date: '2026-12-05',
        description: 'رواتب الفريق',
        payment_method: 'bank_transfer',
        created_at: '2026-12-05 08:40',
      },
      {
        id: 'x4',
        branch_id: 'b1',
        expense_category_id: 'ec4',
        category_name_ar: 'نظافة',
        category_name_en: 'Cleaning',
        amount: '150.00',
        currency_code: 'EGP',
        expense_date: '2026-12-07',
        description: null,
        payment_method: 'cash',
        created_at: '2026-12-07 17:25',
      },
      {
        id: 'x5',
        branch_id: 'b1',
        expense_category_id: 'ec2',
        category_name_ar: 'كهرباء ومياه',
        category_name_en: 'Utilities',
        amount: '275.25',
        currency_code: 'EGP',
        expense_date: '2026-12-10',
        description: 'فاتورة مياه',
        payment_method: 'cash',
        created_at: '2026-12-10 10:05',
      },
    ],
  } satisfies { success: true; data: ExpenseRow[] },
  // THE CREDIT NOTE'S OWN DATA, which the harness had none of. The returns screen opens on
  // «إنشاء مرتجع» and asks for no list at all, so the history tab rendered an empty table and
  // the row its sheet hangs from did not exist: check:receipt-print could not reach the credit
  // note and said so ("the sheet cannot be reached this way"), which is why the third printed
  // sheet had never been measured anywhere. The figures reconcile (84.00 + 3,000.00 = 3,084.00)
  // and one line crosses a thousand so the separator is on the sheet that gets printed.
  '/api/v1/reports/suppliers/performance': {
    success: true,
    data: {
      date_from: '2026-12-01',
      date_to: '2026-12-16',
      summary: {
        supplier_count: 2,
        po_count: 3,
        total_ordered_value: '24800.00',
        total_received_value: '22150.00',
        fill_rate_percent: 89.31,
        full_supply_rate_percent: 66.67,
        avg_lead_time_days: '4.50',
        received_po_count: 2,
      },
      suppliers: [
        {
          supplier_id: 's1',
          name: 'شركة النيل للأدوية',
          po_count: 2,
          ordered_value: '16000.00',
          received_value: '14900.00',
          fill_rate_percent: 93.13,
          full_supply_rate_percent: 50.0,
          avg_lead_time_days: '3.00',
        },
        {
          supplier_id: 's2',
          name: 'ابن سينا فارما',
          po_count: 1,
          ordered_value: '8800.00',
          received_value: '7250.00',
          fill_rate_percent: 82.39,
          full_supply_rate_percent: 100.0,
          avg_lead_time_days: '6.00',
        },
      ],
    },
  },
  // The profit-and-loss tab: one summary and one category row, so a margin renders as a
  // number through the same formatter.
  '/api/v1/reports/profit-loss': {
    success: true,
    data: {
      date_from: '2026-12-01',
      date_to: '2026-12-16',
      summary: {
        gross_revenue: '18450.00',
        discounts: '620.00',
        refunds: '215.00',
        net_revenue: '17615.00',
        cogs_sold: '13100.00',
        cogs_returned: '140.00',
        net_cogs: '12960.00',
        gross_profit: '4655.00',
        gross_margin_percent: 26.43,
        expenses_total: '1800.00',
        operating_profit: '2855.00',
        invoice_count: 214,
        refund_count: 3,
      },
      basis: 'accrual',
      granularity: 'day',
      by_category: [
        {
          category_id: null,
          name_ar: null,
          name_en: null,
          revenue: '17615.00',
          cogs: '12960.00',
          profit: '4655.00',
          margin_percent: 26.43,
        },
      ],
      top_items: [],
      by_expense_category: [],
      trend: [],
    },
  },
  '/api/v1/reports/sales': {
    success: true,
    data: {
      date_from: '2026-12-01',
      date_to: '2026-12-16',
      granularity: 'day',
      // Which accounting basis the figures were computed on. The screen names it, because a
      // cash-basis total and an accrual one differ and the number alone cannot say which.
      basis: 'accrual',
      summary: {
        gross_sales: '18450.00',
        subtotal: '18450.00',
        discount_total: '620.00',
        tax_total: '0.00',
        tax_rate_status: 'unread',
        refunds_total: '215.00',
        net_sales: '17615.00',
        invoice_count: 214,
        refund_count: 3,
        avg_invoice: '82.31',
      },
      by_payment_method: [
        { method: 'cash', count: 148, total: '11240.00' },
        { method: 'card', count: 52, total: '5985.00' },
        { method: 'store_credit', count: 14, total: '1225.00' },
      ],
      by_refund_method: [{ method: 'cash', count: 3, total: '215.00' }],
      trend: [
        { bucket: '2026-12-14', count: 61, total: '5210.00' },
        { bucket: '2026-12-15', count: 74, total: '6390.00' },
        { bucket: '2026-12-16', count: 79, total: '6850.00' },
      ],
      top_items: [
        {
          medication_id: 'm4',
          name_ar: 'باراسيتامول 500 مجم 20 قرص',
          name: 'Paracetamol 500',
          revenue: '3120.00',
          qty_smallest: '260',
        },
        {
          medication_id: 'm1',
          name_ar: 'أموكسيسيلين 500 مجم',
          name: 'Amoxicillin 500',
          revenue: '2415.00',
          qty_smallest: '69',
        },
        {
          medication_id: 'm2',
          name_ar: 'أوجمنتين 1 جم 14 قرص',
          name: 'Augmentin 1g',
          revenue: '1850.00',
          qty_smallest: '20',
        },
      ],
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
        settlement: {
          paid_total: '2127.50',
          outstanding: '0.00',
          state: 'paid',
        },
        notes: null,
        approved_by: 'mostafa',
        approved_at: '2026-12-09 11:40',
        created_at: '2026-12-09 10:05',
      },
    ],
  },
  '/api/v1/purchases/suppliers/s1/balance': {
    success: true,
    data: { supplier_id: 's1', balance: '4,830.00', payments_recorded: 2 },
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
    ],
  },
};
