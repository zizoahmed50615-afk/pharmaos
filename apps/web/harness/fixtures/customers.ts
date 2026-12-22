/**
 * CUSTOMERS: the list, and one person's profile.
 *
 * They did not exist, and that is why the tab a customer opens had no frame: `harness/entry.tsx` had no
 * page entry for `customers/[id]`, `useParams()` answered only `jobId`, and every customers read fell
 * through to the shim's empty envelope - so the profile rendered its empty state and a capture would
 * have shown a tab over a blank page. These are invented people, never his data.
 *
 * THE ID IS THE ONE FROM THE FRAME THE DEFECT WAS FOUND ON, kept in its tail so the before and the
 * after are about the same record: at `b7d017c` the chip ellipsised this id; on this branch the same
 * chip reads the name.
 */
export const CUSTOMER_ID = '0b6a1f3e-8c2d-4976-4920-b2b069752673';
export const CUSTOMER_NAME = 'منى فتحي عبد الرحمن السيد';

export const customersFixtures: Record<string, unknown> = {
  '/api/v1/customers': {
    success: true,
    data: [
      {
        id: CUSTOMER_ID,
        name: CUSTOMER_NAME,
        phone: '01001234567',
        loyalty_points: 240,
        is_active: true,
        has_national_id: true,
        has_insurance_number: false,
      },
      {
        id: '2f9c1b44-6a7d-4c31-9f80-1a2b3c4d5e6f',
        name: 'أحمد محمود',
        phone: '01112223334',
        loyalty_points: 15,
        is_active: true,
        has_national_id: false,
        has_insurance_number: false,
      },
      {
        id: '3a1d2c55-7b8e-4d42-8a91-2b3c4d5e6f70',
        name: 'سلمى حسن',
        phone: null,
        loyalty_points: 0,
        is_active: false,
        has_national_id: false,
        has_insurance_number: true,
      },
    ],
  },
  [`/api/v1/customers/${CUSTOMER_ID}/profile`]: {
    success: true,
    data: {
      customer: {
        id: CUSTOMER_ID,
        name: CUSTOMER_NAME,
        phone: '01001234567',
        loyalty_points: 240,
        is_active: true,
        has_national_id: true,
        has_insurance_number: false,
        national_id: null,
        insurance_number: null,
        identifiers_withheld: false,
        notes: null,
        created_at: '2026-03-04T09:12:00Z',
      },
      is_anonymised: false,
      erased_at: null,
      account: {
        credit_limit: '500.00',
        balance: '120.00',
        available_credit: '380.00',
        store_credit_balance: '0.00',
        is_active: true,
      },
      clinical: { allergies: [], conditions: [] },
      invoices: [],
      prescriptions: [],
      returns: [],
      loyalty: { balance: 240, transactions: [] },
      ledger: [],
      store_credit: [],
      last_interaction_at: '2026-12-21T17:40:00Z',
    },
  },
};
