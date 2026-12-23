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

/**
 * A NAME THAT DOES NOT FIT, on purpose. The name above measures 186px in a 186px label box - it fits
 * with nothing to spare, so a frame of it cannot show what the chip does with a name that overruns.
 * This one is a real Arabic name at the length a family clinic's register will hold, and at 768 it is
 * the population where the hard cut becomes visible and measurable.
 */
/**
 * A NAME AT THE CEILING: long enough that the label almost fills its 186px box without going over, so a
 * frame can show that a name which fits paints NO ellipsis. The two fixtures around it bracket it -
 * 121.9px under and 203.5px over - and this one is the case in between, which is where a cut rule that
 * fires too early would show.
 */
/** Two records whose names differ only by case: the collision a reader sees as identical. */
export const CASE_A_ID = 'aa11bb22-cc33-4d44-9e55-ff6677889900';
export const CASE_A_NAME = 'Ahmed Mohamed';
export const CASE_B_ID = 'bb22cc33-dd44-4e55-8f66-001122334455';
export const CASE_B_NAME = 'ahmed mohamed';

/** A Latin name long enough to be cut: the case frame's name fits, so it could not prove the order. */
export const LATIN_CUSTOMER_ID = 'cc33dd44-ee55-4f66-9011-223344556677';
export const LATIN_CUSTOMER_NAME = 'Ahmed Mohamed Abdel Rahman El-Sheshtawy';

/** A SHORT MIDDLE BESIDE A LONG FAMILY NAME: the middle fits and the family name is cut, which is the
 *  population where a cut signal that only watches the middle goes silent. */
export const SHORT_MIDDLE_ID = 'dd44ee55-ff66-4077-8122-334455667788';
export const SHORT_MIDDLE_NAME = 'أحمد علي الأششتاويمحمدي';

/** Two names that differ only in the MIDDLE, which the tab elides: the collapse the hint must catch. */
export const MIDDLE_A_ID = 'ee55ff66-0011-4a22-9333-445566778899';
export const MIDDLE_A_NAME = 'أحمد محمد الششتاوي';
export const MIDDLE_B_ID = 'ff660011-2233-4b44-8444-556677889900';
export const MIDDLE_B_NAME = 'أحمد علي الششتاوي';

export const CEILING_CUSTOMER_ID = '5d2f8a11-77c4-4e39-b1a0-6c9d2e3f4a5b';
export const CEILING_CUSTOMER_NAME = 'أحمد محمد عبد الرحمن عبد الله الششتاوي';

export const LONG_CUSTOMER_ID = '9c1e7a52-3b4d-4f60-8e21-5d6a7b8c9d0e';
export const LONG_CUSTOMER_NAME = 'أحمد محمد عبد الرحمن عبد الله السيد الششتاوي';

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
        // The API declares these two on every row and the fixture omitted them, which the duplicate
        // declaration in fixtures/pos.ts had been hiding: the spread in fixtures.ts puts pos AFTER
        // customers, so pos's one complete row was winning and the list captured one customer with
        // nine fields instead of three with nine. A duplicate that silently wins is why a stale
        // fixture can look healthy for weeks.
        is_anonymised: false,
        subject_id: null,
      },
      {
        id: '2f9c1b44-6a7d-4c31-9f80-1a2b3c4d5e6f',
        name: 'أحمد محمود',
        phone: '01112223334',
        loyalty_points: 15,
        is_active: true,
        has_national_id: false,
        has_insurance_number: false,
        is_anonymised: false,
        subject_id: null,
      },
      {
        id: '3a1d2c55-7b8e-4d42-8a91-2b3c4d5e6f70',
        name: 'سلمى حسن',
        phone: null,
        loyalty_points: 0,
        is_active: false,
        has_national_id: false,
        has_insurance_number: true,
        is_anonymised: false,
        subject_id: null,
      },
    ],
  },
  [`/api/v1/customers/aa11bb22-cc33-4d44-9e55-ff6677889900/profile`]: {
    success: true,
    data: {
      customer: {
        id: 'aa11bb22-cc33-4d44-9e55-ff6677889900',
        name: 'Ahmed Mohamed',
        phone: null,
        loyalty_points: 0,
        is_active: true,
        has_national_id: false,
        has_insurance_number: false,
        national_id: null,
        insurance_number: null,
        identifiers_withheld: false,
        notes: null,
        created_at: '2026-11-01T09:00:00Z',
      },
      is_anonymised: false,
      erased_at: null,
      account: {
        credit_limit: null,
        balance: '0.00',
        available_credit: null,
        store_credit_balance: '0.00',
        is_active: true,
      },
      clinical: { allergies: [], conditions: [] },
      invoices: [],
      prescriptions: [],
      returns: [],
      loyalty: { balance: 0, transactions: [] },
      ledger: [],
      store_credit: [],
      last_interaction_at: null,
    },
  },
  [`/api/v1/customers/bb22cc33-dd44-4e55-8f66-001122334455/profile`]: {
    success: true,
    data: {
      customer: {
        id: 'bb22cc33-dd44-4e55-8f66-001122334455',
        name: 'ahmed mohamed',
        phone: null,
        loyalty_points: 0,
        is_active: true,
        has_national_id: false,
        has_insurance_number: false,
        national_id: null,
        insurance_number: null,
        identifiers_withheld: false,
        notes: null,
        created_at: '2026-11-01T09:00:00Z',
      },
      is_anonymised: false,
      erased_at: null,
      account: {
        credit_limit: null,
        balance: '0.00',
        available_credit: null,
        store_credit_balance: '0.00',
        is_active: true,
      },
      clinical: { allergies: [], conditions: [] },
      invoices: [],
      prescriptions: [],
      returns: [],
      loyalty: { balance: 0, transactions: [] },
      ledger: [],
      store_credit: [],
      last_interaction_at: null,
    },
  },
  [`/api/v1/customers/cc33dd44-ee55-4f66-9011-223344556677/profile`]: {
    success: true,
    data: {
      customer: {
        id: 'cc33dd44-ee55-4f66-9011-223344556677',
        name: 'Ahmed Mohamed Abdel Rahman El-Sheshtawy',
        phone: null,
        loyalty_points: 0,
        is_active: true,
        has_national_id: false,
        has_insurance_number: false,
        national_id: null,
        insurance_number: null,
        identifiers_withheld: false,
        notes: null,
        created_at: '2026-11-01T09:00:00Z',
      },
      is_anonymised: false,
      erased_at: null,
      account: {
        credit_limit: null,
        balance: '0.00',
        available_credit: null,
        store_credit_balance: '0.00',
        is_active: true,
      },
      clinical: { allergies: [], conditions: [] },
      invoices: [],
      prescriptions: [],
      returns: [],
      loyalty: { balance: 0, transactions: [] },
      ledger: [],
      store_credit: [],
      last_interaction_at: null,
    },
  },
  [`/api/v1/customers/dd44ee55-ff66-4077-8122-334455667788/profile`]: {
    success: true,
    data: {
      customer: {
        id: 'dd44ee55-ff66-4077-8122-334455667788',
        name: 'أحمد علي الأششتاويمحمدي',
        phone: null,
        loyalty_points: 0,
        is_active: true,
        has_national_id: false,
        has_insurance_number: false,
        national_id: null,
        insurance_number: null,
        identifiers_withheld: false,
        notes: null,
        created_at: '2026-11-01T09:00:00Z',
      },
      is_anonymised: false,
      erased_at: null,
      account: {
        credit_limit: null,
        balance: '0.00',
        available_credit: null,
        store_credit_balance: '0.00',
        is_active: true,
      },
      clinical: { allergies: [], conditions: [] },
      invoices: [],
      prescriptions: [],
      returns: [],
      loyalty: { balance: 0, transactions: [] },
      ledger: [],
      store_credit: [],
      last_interaction_at: null,
    },
  },
  [`/api/v1/customers/ee55ff66-0011-4a22-9333-445566778899/profile`]: {
    success: true,
    data: {
      customer: {
        id: 'ee55ff66-0011-4a22-9333-445566778899',
        name: 'أحمد محمد الششتاوي',
        phone: null,
        loyalty_points: 0,
        is_active: true,
        has_national_id: false,
        has_insurance_number: false,
        national_id: null,
        insurance_number: null,
        identifiers_withheld: false,
        notes: null,
        created_at: '2026-11-01T09:00:00Z',
      },
      is_anonymised: false,
      erased_at: null,
      account: {
        credit_limit: null,
        balance: '0.00',
        available_credit: null,
        store_credit_balance: '0.00',
        is_active: true,
      },
      clinical: { allergies: [], conditions: [] },
      invoices: [],
      prescriptions: [],
      returns: [],
      loyalty: { balance: 0, transactions: [] },
      ledger: [],
      store_credit: [],
      last_interaction_at: null,
    },
  },
  [`/api/v1/customers/ff660011-2233-4b44-8444-556677889900/profile`]: {
    success: true,
    data: {
      customer: {
        id: 'ff660011-2233-4b44-8444-556677889900',
        name: 'أحمد علي الششتاوي',
        phone: null,
        loyalty_points: 0,
        is_active: true,
        has_national_id: false,
        has_insurance_number: false,
        national_id: null,
        insurance_number: null,
        identifiers_withheld: false,
        notes: null,
        created_at: '2026-11-01T09:00:00Z',
      },
      is_anonymised: false,
      erased_at: null,
      account: {
        credit_limit: null,
        balance: '0.00',
        available_credit: null,
        store_credit_balance: '0.00',
        is_active: true,
      },
      clinical: { allergies: [], conditions: [] },
      invoices: [],
      prescriptions: [],
      returns: [],
      loyalty: { balance: 0, transactions: [] },
      ledger: [],
      store_credit: [],
      last_interaction_at: null,
    },
  },
  [`/api/v1/customers/${CEILING_CUSTOMER_ID}/profile`]: {
    success: true,
    data: {
      customer: {
        id: CEILING_CUSTOMER_ID,
        name: CEILING_CUSTOMER_NAME,
        phone: '01555667788',
        loyalty_points: 0,
        is_active: true,
        has_national_id: false,
        has_insurance_number: false,
        national_id: null,
        insurance_number: null,
        identifiers_withheld: false,
        notes: null,
        created_at: '2026-09-02T08:00:00Z',
      },
      is_anonymised: false,
      erased_at: null,
      account: {
        credit_limit: null,
        balance: '0.00',
        available_credit: null,
        store_credit_balance: '0.00',
        is_active: true,
      },
      clinical: { allergies: [], conditions: [] },
      invoices: [],
      prescriptions: [],
      returns: [],
      loyalty: { balance: 0, transactions: [] },
      ledger: [],
      store_credit: [],
      last_interaction_at: null,
    },
  },
  [`/api/v1/customers/${LONG_CUSTOMER_ID}/profile`]: {
    success: true,
    data: {
      customer: {
        id: LONG_CUSTOMER_ID,
        name: LONG_CUSTOMER_NAME,
        phone: '01223334445',
        loyalty_points: 40,
        is_active: true,
        has_national_id: false,
        has_insurance_number: false,
        national_id: null,
        insurance_number: null,
        identifiers_withheld: false,
        notes: null,
        created_at: '2026-06-11T11:30:00Z',
      },
      is_anonymised: false,
      erased_at: null,
      account: {
        credit_limit: null,
        balance: '0.00',
        available_credit: null,
        store_credit_balance: '0.00',
        is_active: true,
      },
      clinical: { allergies: [], conditions: [] },
      invoices: [],
      prescriptions: [],
      returns: [],
      loyalty: { balance: 40, transactions: [] },
      ledger: [],
      store_credit: [],
      last_interaction_at: '2026-12-20T10:05:00Z',
    },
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

  // A CUSTOMER WITH BOTH IDENTIFIERS ON FILE AND TWO CLINICAL FLAGS, because two fixes could not
  // be photographed without it: the mask that now carries each field's own shape (14 dots for a
  // national ID, shorter for an insurance number) and the health section in its populated state.
  // The one fixture before this had neither identifier and no flags, so both were code and not
  // pixels. The national ID is a real 14-digit Egyptian shape and the reveal below returns it.
  [`/api/v1/customers/4a7c2e19-8b31-4d55-9e21-0f3a6c7d8e9b/profile`]: {
    success: true,
    data: {
      customer: {
        id: '4a7c2e19-8b31-4d55-9e21-0f3a6c7d8e9b',
        name: 'سلمى فتحي عبد الرحمن السيد الششتاوي',
        phone: '01277665544',
        loyalty_points: 95,
        is_active: true,
        has_national_id: true,
        has_insurance_number: true,
        national_id: null,
        insurance_number: null,
        identifiers_withheld: false,
        notes: 'تفضل الاستلام من الفرع بعد الخامسة.',
        created_at: '2026-02-11T10:20:00Z',
      },
      is_anonymised: false,
      erased_at: null,
      account: {
        credit_limit: '1000.00',
        balance: '275.50',
        available_credit: '724.50',
        store_credit_balance: '50.00',
        is_active: true,
      },
      clinical: {
        allergies: [
          {
            id: 'f1a2b3c4-0001-4d5e-8f90-a1b2c3d4e5f6',
            kind: 'allergy',
            label: 'بنسلين',
            severity: 'severe',
            note: 'طفح جلدي معمم آخر مرة',
            created_at: '2026-05-02T09:00:00Z',
          },
        ],
        conditions: [
          {
            id: 'f1a2b3c4-0002-4d5e-8f90-a1b2c3d4e5f6',
            kind: 'condition',
            label: 'سكري النوع الثاني',
            severity: null,
            note: null,
            created_at: '2026-02-11T10:25:00Z',
          },
        ],
      },
      invoices: [],
      prescriptions: [],
      returns: [],
      loyalty: { balance: 95, transactions: [] },
      ledger: [],
      store_credit: [],
      last_interaction_at: '2026-12-20T18:05:00Z',
    },
  },
  [`/api/v1/customers/4a7c2e19-8b31-4d55-9e21-0f3a6c7d8e9b/identifiers/reveal`]: {
    success: true,
    data: { national_id: '29803120101234', insurance_number: 'EG-7712345' },
  },
};
