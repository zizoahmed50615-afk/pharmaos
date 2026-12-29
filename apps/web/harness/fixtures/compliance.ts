/**
 * Fixtures for the compliance surfaces, split out of `harness/fixtures.ts` on 2026-12-19.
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
export const complianceFixtures: Record<string, unknown> = {
  '/api/v1/alerts/summary': {
    success: true,
    data: { branch_id: null, critical: 1, danger: 2, warning: 3, total: 6 },
  },
  // The list endpoint, so the dashboard strip can be captured saying WHAT is
  // wrong rather than only how many: the summary carries counts and the rows
  // carry the words. Two alerts, the critical one second, so a capture proves
  // the strip picks the urgent row rather than the first one.
  '/api/v1/alerts': {
    success: true,
    data: {
      branch_id: 'b1',
      alerts: [
        {
          id: 'a1',
          rule_key: 'low_stock',
          severity: 'warning',
          entity_type: 'batch',
          entity_id: 'b-1',
          message_key: 'alerts.msg.low_stock',
          params: { name: 'أموكسيسيلين 500', quantity: '4.000', threshold: '10' },
          status: 'active',
          first_seen: '2026-12-15T21:00:00Z',
          last_seen: '2026-12-16T03:00:00Z',
          acknowledged_by: null,
          acknowledged_at: null,
        },
        {
          id: 'a2',
          rule_key: 'expired',
          severity: 'critical',
          entity_type: 'batch',
          entity_id: 'b-2',
          message_key: 'alerts.msg.expired',
          params: { name: 'باراسيتامول 500', quantity: '12.000', expiry_date: '2026-11-30' },
          status: 'active',
          first_seen: '2026-12-15T21:00:00Z',
          last_seen: '2026-12-16T03:00:00Z',
          acknowledged_by: null,
          acknowledged_at: null,
        },
      ],
      pagination: { skip: 0, limit: 10, total: 2 },
    },
  },
  '/api/v1/compliance/ereceipts': {
    success: true,
    data: [
      {
        id: 'q8',
        invoice_id: 'inv-0008',
        invoice_number: 'INV-20261217-0008',
        document_type: 'receipt',
        return_id: null,
        original_eta_uuid: null,
        // Shape of the document that was built (1 = sale-only, 2 = with per-line item codes).
        payload_version: 2,
        status: 'pending',
        eta_uuid: null,
        qr_data: null,
        submission_attempts: 0,
        // A row written before the code column existed: stored English, no code, rendered as a
        // labelled legacy reason. Kept on purpose - the fallback is a path the screen has to be
        // able to draw, and a fixture of only new rows would never prove it.
        last_error: 'the original receipt has not been validated by the authority yet',
        last_error_code: null,
        last_error_params: null,
        submitted_at: null,
        validated_at: null,
        next_attempt_at: null,
        invalid_reasons: null,
        created_at: '2026-12-17T09:12:00+02:00',
      },
      {
        // The return that reverses q6: SAME invoice number, different document type. This pair
        // is the whole point of the type column - before it, these two rows were identical to
        // a reader and the screen showed one sale twice.
        id: 'q6-credit',
        invoice_id: 'inv-0006',
        invoice_number: 'INV-20261217-0006',
        document_type: 'credit_note',
        return_id: 'ret-0003',
        original_eta_uuid: null,
        payload_version: 2,
        status: 'validated',
        eta_uuid: 'b2c3d4e5f60718293a4b5c6d7e8f9012a3b4c5d6e7f8091a2b3c4d5e6f708192',
        qr_data: null,
        submission_attempts: 1,
        last_error: null,
        last_error_code: null,
        last_error_params: null,
        submitted_at: '2026-12-17T09:20:00+02:00',
        validated_at: '2026-12-17T09:21:00+02:00',
        next_attempt_at: null,
        invalid_reasons: null,
        created_at: '2026-12-17T09:19:00+02:00',
      },
      {
        id: 'q7',
        invoice_id: 'inv-0007',
        invoice_number: 'INV-20261217-0007',
        document_type: 'receipt',
        return_id: null,
        original_eta_uuid: null,
        payload_version: 2,
        status: 'held',
        eta_uuid: null,
        qr_data: null,
        submission_attempts: 0,
        last_error: null,
        last_error_code: null,
        last_error_params: null,
        submitted_at: null,
        validated_at: null,
        next_attempt_at: null,
        invalid_reasons: null,
        created_at: '2026-12-17T09:05:00+02:00',
      },
      {
        id: 'q6',
        invoice_id: 'inv-0006',
        invoice_number: 'INV-20261217-0006',
        document_type: 'receipt',
        return_id: null,
        original_eta_uuid: null,
        payload_version: 2,
        status: 'failed',
        eta_uuid: null,
        qr_data: null,
        submission_attempts: 4,
        last_error:
          'no installation identity: an e-receipt cannot be issued without the device the chain is per, and the licence reports no hardware fingerprint.',
        // Ours: the sentence comes from the dictionary in the reader's language.
        last_error_code: 'no_device',
        last_error_params: {},
        submitted_at: null,
        validated_at: null,
        next_attempt_at: '2026-12-17T15:58:00+00:00',
        invalid_reasons: null,
        created_at: '2026-12-17T08:58:00+02:00',
      },
      {
        id: 'q5',
        invoice_id: 'inv-0005',
        invoice_number: 'INV-20261217-0005',
        document_type: 'receipt',
        return_id: null,
        original_eta_uuid: null,
        payload_version: 2,
        status: 'rejected',
        eta_uuid: null,
        qr_data: null,
        submission_attempts: 2,
        last_error:
          'ETA refused the document: 400 - issuer RIN does not match the POS registration',
        // The authority's own words: the screen gives them an Arabic lead-in and quotes them.
        last_error_code: 'authority_refused',
        last_error_params: {
          authority_message:
            'ETA refused the document: 400 - issuer RIN does not match the POS registration',
        },
        submitted_at: '2026-12-17T08:41:00+02:00',
        validated_at: null,
        next_attempt_at: null,
        invalid_reasons: null,
        created_at: '2026-12-17T08:40:00+02:00',
      },
      {
        id: 'q4',
        invoice_id: 'inv-0004',
        invoice_number: 'INV-20261217-0004',
        document_type: 'receipt',
        return_id: null,
        original_eta_uuid: null,
        payload_version: 2,
        status: 'invalid',
        eta_uuid: 'b7c1e0a2f4d34c8e9a1b2c3d4e5f6071',
        qr_data: null,
        submission_attempts: 1,
        last_error:
          'the authority marked this receipt Invalid: RIN mismatch; total does not match the sum of lines',
        // The verdict is the authority's: the reasons travel as the quotation, not as a translation.
        last_error_code: 'authority_marked_invalid',
        last_error_params: {
          status: 'Invalid',
          reasons: ['RIN mismatch', 'total does not match the sum of lines'],
        },
        submitted_at: '2026-12-17T08:22:00+02:00',
        validated_at: null,
        next_attempt_at: null,
        invalid_reasons: { reasons: ['RIN mismatch', 'total does not match the sum of lines'] },
        created_at: '2026-12-17T08:20:00+02:00',
      },
      {
        id: 'q3',
        invoice_id: 'inv-0003',
        invoice_number: 'INV-20261217-0003',
        document_type: 'receipt',
        return_id: null,
        original_eta_uuid: null,
        payload_version: 2,
        status: 'unconfirmed',
        eta_uuid: null,
        qr_data: null,
        submission_attempts: 1,
        last_error: 'ETIMEDOUT (gave up after 3 attempts without a confirmation)',
        // Ours, with the technical detail the screen shows on its own line, left in LTR.
        last_error_code: 'unconfirmed_exhausted',
        last_error_params: { detail: 'ETIMEDOUT', attempts: 3 },
        submitted_at: '2026-12-17T08:02:00+02:00',
        validated_at: null,
        next_attempt_at: null,
        invalid_reasons: null,
        created_at: '2026-12-17T08:00:00+02:00',
      },
      {
        id: 'q2',
        invoice_id: 'inv-0002',
        invoice_number: 'INV-20261217-0002',
        document_type: 'receipt',
        return_id: null,
        original_eta_uuid: null,
        payload_version: 2,
        status: 'accepted',
        eta_uuid: 'a1b2c3d4e5f60718293a4b5c6d7e8f90',
        qr_data: 'http://invoicing.eta.gov.eg/receipts/search/a1b2c3d4/share',
        submission_attempts: 1,
        last_error: null,
        last_error_code: null,
        last_error_params: null,
        submitted_at: '2026-12-17T07:44:00+02:00',
        validated_at: null,
        next_attempt_at: null,
        invalid_reasons: null,
        created_at: '2026-12-17T07:40:00+02:00',
      },
      {
        id: 'q1',
        invoice_id: 'inv-0001',
        invoice_number: 'INV-20261217-0001',
        document_type: 'receipt',
        return_id: null,
        original_eta_uuid: null,
        payload_version: 2,
        status: 'validated',
        eta_uuid: 'f0e1d2c3b4a5968778695a4b3c2d1e0f',
        qr_data: 'http://invoicing.eta.gov.eg/receipts/search/f0e1d2c3/share',
        submission_attempts: 1,
        last_error: null,
        last_error_code: null,
        last_error_params: null,
        submitted_at: '2026-12-17T07:11:00+02:00',
        validated_at: '2026-12-17T07:14:00+02:00',
        next_attempt_at: null,
        invalid_reasons: null,
        created_at: '2026-12-17T07:10:00+02:00',
      },
    ],
    meta: { page: 1, total: 8, per_page: 100 },
  },
  '/api/v1/compliance/ereceipts/missing': {
    success: true,
    data: {
      owed_no_row: 1,
      // Deliberately the same three rows the attention badge reports: the banner has to say the
      // two numbers overlap, and a fixture where they did not would prove nothing about that line.
      not_landed: 3,
      total: 4,
      branch_id: 'b1',
      since: null,
      window_from: '2026-12-16',
      window_source: 'first_queue_row',
      // The unenrolled-branch backlog the receipt lane added: null for an enrolled branch, so only one number
      // can ever exist per branch and the two cannot disagree. This fixture is an enrolled branch.
      unenrolled_backlog: null,
      excluded: {
        unenrolled_branch: 'no document is owed until the branch is enrolled on ETA',
        issued_outside_the_product: 'no invoice row exists, so it cannot be counted',
      },
    },
  },
};
