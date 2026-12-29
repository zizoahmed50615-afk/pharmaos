/**
 * Fixtures for the setup surfaces, split out of `harness/fixtures.ts` on 2026-12-19.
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
import type { BranchSettings, SetupReadiness, SetupStatus } from '@/lib/api';

export const setupFixtures: Record<string, unknown> = {
  '/api/v1/setup/readiness': {
    success: true,
    data: {
      overall: 'ready_with_warnings',
      ready: true,
      setup_complete: false,
      schema_version: '2026.12.1',
      checks: [
        {
          key: 'database',
          status: 'verified',
          blocking: true,
          action: null,
          facts: { schema_version: '2026.12.1' },
        },
        { key: 'branch', status: 'verified', blocking: true, action: null, facts: { branches: 1 } },
        {
          key: 'catalog',
          status: 'verified',
          blocking: true,
          action: null,
          facts: { medications: 27617 },
        },
        {
          key: 'printer',
          status: 'warning',
          blocking: false,
          action: 'test_print',
          facts: { configured: true, verified: false },
        },
        {
          // THE CHECK THE FIXTURE DID NOT CARRY. The API builds ten checks and this fixture carried six,
          // so the setup screen's tax row never rendered and no frame could show it - a fixture that
          // omits a check makes the screen look complete for the wrong reason. The modes are the ones
          // this file's own /api/v1/compliance/services returns for the same device, so the two fixtures
          // describe one pharmacy rather than two.
          key: 'tax_credentials',
          status: 'warning',
          blocking: false,
          action: 'contact_supplier',
          facts: {
            eta: 'simulator',
            eta_detail: 'local simulator',
            eda: 'unconfigured',
            // THE FIXTURE CARRIES THE CODE THE API NOW RETURNS, not the sentence it used to return.
            // A fixture that kept the sentence would keep the screen English and keep this defect
            // invisible to every gate that reads the rendered page.
            eda_detail: 'eda_transport_not_written',
          },
        },
      ],
      open_blocking: [],
      warnings: ['printer', 'tax_credentials'],
      next_action: 'test_print',
    },
  } satisfies { success: true; data: SetupReadiness },
  '/api/v1/printer': {
    success: true,
    data: {
      target: {
        configured: true,
        host: '192.168.1.41',
        port: 9100,
        source: 'this_till',
        client_address: '192.168.1.31',
      },
      test: {
        verified: false,
        verdict: 'unverified',
        reason: 'never_tested',
        sent_at: null,
        target: null,
        bytes: 0,
        arabic_mode: null,
        unsupported_chars: 0,
        confirmed: null,
        confirmed_at: null,
        last_error: null,
      },
    },
  },
  // THE CASHIER SCREEN'S TILL LIST. It was missing, so `listTills` answered nothing and the Z card
  // on /cashier said «مفيش نقاط بيع مسجّلة على الفرع ده لسه» while /tills listed three - two
  // screens disagreeing about the same branch, with the disagreement coming from the harness.
  // THE DEVICE CODE'S OWN READ. It exists because the status read is the one whose failure produces the
  // about card's "cannot be read" state, so the code cannot come from it. Without this entry the harness
  // answered its empty envelope, the card fell through to «مش متاح» - the "this device has no code"
  // answer - and the AB6 frame would have been a picture of the exact defect the split removes.
  '/api/v1/license/device': {
    success: true,
    data: { hwid: 'HW-4F19-A2C7' },
  },
  '/api/v1/license/status': {
    success: true,
    data: {
      status: 'active',
      hwid: 'HW-4F19-A2C7',
      valid_until: '2027-08-14T00:00:00Z',
      // THE COUNT AGREES WITH THE DATE ON THE DAY THE FRAMES ARE SHOT (19 Dec 2026 to 14 Aug 2027 is
      // 238 days). It said 240 beside this date, and a card that prints both - /about prints both - would
      // have shown a reader a pair that does not add up. A static fixture cannot stay in step with the
      // calendar, so the pair is pinned to the day it was written; the about states assert the two
      // together rather than a moving count, and the comment is here so the next reader knows why.
      days_left: 238,
      needs_activation: false,
      diagnostic: null,
      device_mismatch: false,
      device_mismatch_deadline: null,
      clock_correction_until: null,
      // The API declares it (routers/license.py); the contract re-export named it, and a
      // fixture without it was the fixture being wrong, not the contract.
      grace_until: null,
      // WHICH KEY SIGNED THE LICENCE THAT IS RUNNING, and it was missing here from the moment the
      // API started answering it (25 Dec 2026). The fixture contract caught it in CI and not in the
      // harness, which is the point of the contract: a fixture without a field the server sends
      // renders a screen that looks complete and is not.
      signing_kid: '2b5c2c97',
    },
  },
  // `branch_id: null` is the bell's roll-up across every branch, the same rule as the banner.
  //
  // THREE, NOT TWO, and the number is the list's: three of the four rows below are
  // unread. The fixture used to answer 2 against three unread rows, which photographed
  // a bell and a header that disagreed - the state that made the count's provenance
  // visible in a frame instead of in a query. After the fix the count and the list are
  // one population, so the fixture says what the server says. The state where the two
  // LEGITIMATELY differ (two branches, the bell rolling up both) is its own capture
  // (`?query=branches-many`), not a permanently contradictory fixture.
  '/api/v1/branches/b1/settings': {
    success: true,
    // eta_enrolled is also the fact the compliance screen reads to answer "can this branch
    // issue an e-receipt at all"; this branch is an ordinary enrolled one, and the harness
    // flips it for ?query=not-enrolled so the line that says otherwise has a frame.
    data: {
      id: 'set1',
      branch_id: 'b1',
      pharmacy_name: 'صيدلية النور',
      pharmacy_logo: null,
      license_number: 'PH-114-2024',
      address: 'شارع الجيش، المنصورة',
      phone: '01001234567',
      tax_registration_no: '512-345-678',
      eta_enrolled: true,
      eta_branch_code: '0',
      eta_activity_code: '4620',
      eta_address_country: 'EG',
      eta_address_governate: 'DK',
      eta_address_region_city: 'المنصورة',
      eta_address_street: 'شارع الجيش',
      eta_address_building_number: '14',
      return_policy: 'المرتجع خلال 14 يومًا بشرط إظهار الفاتورة',
      thank_you_message: 'شكرًا لزيارتكم',
      paper_size: '80mm',
      show_pharmacist_signature: true,
      show_qr_code: false,
      max_discount_percent: 10,
      // Nullable with no sentinel: a site that is not registered with EDA has no code, and a value
      // invented here would be a document the authority rejects. The harness shoots the honest
      // default - an unregistered site - and there is no query variant for the registered one yet.
      eda_location_code: null,
    } satisfies BranchSettings,
  },
  // The tamper card's own read (GET /license/tamper, commit 323aab76): what the screen needs
  // BEFORE anyone tries, so the clock condition can be stated rather than discovered by a
  // refusal. The default is a device with no flag, which is the state a pharmacy is in every
  // day; ?query=tamper and ?query=tamper-waiting move it.
  '/api/v1/license/tamper': {
    success: true,
    // Every field TamperStateData declares, in the state a healthy device is in: nothing
    // flagged, so the card can say "no flag" without inventing a cause. The contract
    // re-export named the seven this fixture had never carried.
    data: {
      tampered: false,
      waiting_until: null,
      cleared_at: null,
      reason: null,
      cause: null,
      stores: [],
      first_bad_seq: null,
      failure: null,
      claimed_head_seq: null,
      db_head_seq: null,
      can_accept: null,
    },
  },
  // /auth/me answers {user: ...}, not the user itself: the shell reads .user,
  // and a fixture shaped like the page's own guess showed the boot-error screen.
  // Palette results: the region a person actually uses. Invented rows in the
  // shape each source returns, so a capture shows grouped results rather than
  // an empty listbox.
  // A catalogue with enough rows to read as a list rather than a sample: Arabic
  // and Latin names, manufacturers, and a mix of prescription and controlled
  // items. No stock, price or barcode - GET /catalog/medications does not send
  // them (see apps/api .../services/catalog_service.py _base_query), so a fixture
  // that carried them would let a capture claim a capability the API lacks.
  '/api/v1/system/setup-status': {
    success: true,
    data: {
      users: 2,
      branches: 1,
      setup_complete: false,
      last_completed_step: 'none',
      backup_key_exported: false,
      device_timezone: 'Africa/Cairo',
      market_timezone: 'Africa/Cairo',
      timezone_mismatch: false,
    },
  } satisfies { success: true; data: SetupStatus },
  // ---- Compliance: the e-receipt queue -------------------------------------
  //
  // One row per state the server writes, so a capture shows the column answering "did the
  // authority take this receipt" for every answer at once - including the two that used to
  // render as a neutral badge indistinguishable from nothing being wrong (`validated`, the
  // only state that means accepted, and `invalid`).
  //
  // The reasons are the shapes the server actually records: an Invalid verdict keeps the
  // authority's reasons in invalid_reasons, everything else keeps the attempt's error in
  // last_error. A row with no reason at all is here too, because `unconfirmed` can be that.
  '/api/v1/branches/b1/tax-profile': {
    success: true,
    data: {
      id: 'tp1',
      name: 'ضريبة القيمة المضافة',
      vat_rate: '14',
      medicine_vat_rate: '0',
      einvoice_system: 'eta_ereceipt',
    },
  },
  '/api/v1/compliance/services': {
    success: true,
    data: {
      // The licence block: the panel shows it first, because a device that is not licensed is
      // not reporting to anyone.
      licence: { hwid_source: 'collected', diagnostic: null },
      eta: {
        mode: 'simulator',
        state: 'ready',
        fail_closed_active: false,
        detail: 'local simulator',
      },
      eda: {
        mode: 'unconfigured',
        state: 'degraded',
        fail_closed_active: false,
        detail: 'eda_transport_not_written',
      },
      // The values are chosen to DISCRIMINATE, one per banner claim: 3 rows that stopped and need
      // a human (a screen reading only `failed` would show none of them), a stalled drain with an
      // oldest instant (a dead scheduled drain otherwise looks like a queue with work in it), and
      // EDA not ready with a detail sentence (the only explanation for a channel that no setting
      // finishes).
      queues: {
        ereceipt: {
          pending: 2,
          failed: 1,
          needs_attention: 3,
          stalled: true,
          oldest_pending_at: '2026-12-16T08:05:00+02:00',
          pending_age_seconds: 108000,
        },
        tt_events: { pending: 0, failed: 0, needs_attention: 0 },
        total_pending: 2,
        total_failed: 1,
        available: true,
      },
    },
  },
  // ===== إدارة التطبيق (the app-administration section) =====
  // The section is eleven routes in the owner's own information architecture, and not one of its
  // screens had a fixture or a frame. These entries are what those screens read.
  //
  // THE PEOPLE SCREEN. One row is the harness's own signed-in account (`u1`, the auth store's user),
  // because that is the row the page draws differently: the «current user» badge, a role select it
  // disables and an activate button it disables. A fixture of ordinary rows can only photograph the
  // ordinary case, and the disabled case is where this screen's defects are.
};
