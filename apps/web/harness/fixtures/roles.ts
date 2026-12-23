/**
 * Fixtures for the roles surfaces, split out of `harness/fixtures.ts` on 2026-12-19.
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
import type { ManagedUser, MobileDevice, PendingPairing } from '@/lib/api';

export const rolesFixtures: Record<string, unknown> = {
  '/api/v1/roles': {
    success: true,
    data: [
      {
        id: 'r1',
        code: 'super_admin',
        name_ar: 'مالك النظام',
        is_system: true,
        permissions: ['inventory.add', 'inventory.delete', 'sales.create', 'settings.users'],
        user_count: 1,
        holders: ['مصطفى عبد الرحمن'],
      },
      {
        id: 'r2',
        code: 'branch_manager',
        name_ar: 'مدير الفرع',
        is_system: true,
        permissions: ['inventory.add', 'sales.create', 'settings.users'],
        user_count: 0,
        holders: [],
      },
      {
        id: 'r3',
        code: 'pharmacist',
        name_ar: 'صيدلاني',
        is_system: true,
        permissions: ['inventory.add', 'inventory.adjust', 'sales.create', 'sales.discount'],
        user_count: 1,
        holders: ['سارة إبراهيم'],
      },
      {
        id: 'r4',
        code: 'cashier',
        name_ar: 'كاشير',
        is_system: true,
        permissions: ['inventory.count', 'sales.create'],
        user_count: 1,
        holders: ['حسن محمود'],
      },
      {
        id: 'r5',
        code: 'data_entry',
        name_ar: 'مدخل بيانات',
        is_system: true,
        permissions: ['inventory.add', 'inventory.count'],
        user_count: 1,
        holders: ['منى سعيد'],
      },
      {
        id: 'r6',
        code: 'viewer',
        name_ar: 'مشاهدة فقط',
        is_system: true,
        permissions: [],
        user_count: 0,
        holders: [],
      },
      {
        id: 'r7',
        code: 'stock_clerk',
        name_ar: 'كاتب مخزن',
        is_system: false,
        permissions: ['inventory.count'],
        user_count: 1,
        holders: ['حسن'],
      },
    ],
  },
  '/api/v1/permissions': {
    success: true,
    data: [
      // Real seeded codes with real dictionary strings. The first version of this fixture invented
      // `sales.void` and `inventory.cost_view`, and the frame printed both as raw keys - a fixture
      // defect that looked exactly like a product defect.
      { code: 'inventory.add' },
      { code: 'inventory.adjust' },
      { code: 'inventory.count' },
      { code: 'inventory.delete' },
      { code: 'sales.create' },
      { code: 'sales.cancel' },
      { code: 'sales.discount' },
      { code: 'settings.users' },
    ],
  },
  // GET /branches sends country_code, currency_code and is_active; it has never sent `code`,
  // which a stub carried for months and no screen ever read.
  '/api/v1/auth/me': {
    success: true,
    data: {
      user: {
        id: 'u1',
        username: 'mostafa',
        full_name: 'مصطفى',
        role: 'super_admin',
        branch_ids: ['b1'],
      },
    },
  },
  // Three fields of eight when the route was added to the harness contract, so the
  // guard failed on it before a frame could be captured against a shape the API does
  // not send. Every value here preserves what the screen showed before the fields
  // existed: setup not complete, no step done, the backup notice still unacknowledged,
  // and the device in the pharmacy's own zone so the clock notice stays quiet.
  '/api/v1/users': {
    success: true,
    data: [
      {
        id: 'u1',
        username: 'mostafa',
        full_name: 'مصطفى عبد الرحمن',
        role: 'super_admin',
        phone: '01001234567',
        is_active: true,
        created_at: '2026-10-03T09:12:00Z',
        // `last_login_at` is DISPLAYED by the users screen: null is "never signed in",
        // which the list says in words. Omitting it from this fixture made the harness
        // photograph a dash where the real screen shows a date.
        last_login_at: '2026-12-22T18:41:00Z',
        // `permissions` is declared with `default: []` - an empty list is the API's own value.
        permissions: [],
      },
      {
        id: 'u2',
        username: 'sara',
        full_name: 'سارة إبراهيم',
        role: 'pharmacist',
        phone: '01122334455',
        is_active: true,
        created_at: '2026-11-04T10:30:00Z',
        // `last_login_at` is DISPLAYED by the users screen: null is "never signed in",
        // which the list says in words. Omitting it from this fixture made the harness
        // photograph a dash where the real screen shows a date.
        last_login_at: '2026-12-21T09:05:00Z',
        permissions: [],
      },
      {
        id: 'u3',
        username: 'hassan',
        full_name: 'حسن محمود',
        role: 'cashier',
        phone: null,
        is_active: true,
        created_at: '2026-11-19T17:05:00Z',
        // `last_login_at` is DISPLAYED by the users screen: null is "never signed in",
        // which the list says in words. Omitting it from this fixture made the harness
        // photograph a dash where the real screen shows a date.
        last_login_at: '2026-12-16T07:58:00Z',
        permissions: [],
      },
      {
        id: 'u4',
        username: 'mona',
        full_name: 'منى سعيد',
        role: 'data_entry',
        phone: null,
        is_active: false,
        created_at: '2026-12-01T08:00:00Z',
        // `last_login_at` is DISPLAYED by the users screen: null is "never signed in",
        // which the list says in words. Omitting it from this fixture made the harness
        // photograph a dash where the real screen shows a date.
        last_login_at: null,
        permissions: [],
      },
      // An account with no role attached. The API allows it (`role` is nullable) and the screen used
      // to draw it as whichever role came first in the list - the most privileged-looking name on the
      // screen that hands out privileges.
      {
        id: 'u5',
        username: 'nour',
        full_name: 'نور الدين',
        role: null,
        phone: null,
        is_active: true,
        created_at: '2026-12-18T11:20:00Z',
        // `last_login_at` is DISPLAYED by the users screen: null is "never signed in",
        // which the list says in words. Omitting it from this fixture made the harness
        // photograph a dash where the real screen shows a date.
        last_login_at: null,
        permissions: [],
      },
    ] satisfies ManagedUser[],
  },
  // THE DEVICES SCREEN, in the two states it draws differently: one approved handset and one that
  // needs re-approval, plus one pairing waiting for a decision. A page shot with an empty list can
  // only ever show its two empty states, which is how a control nobody can reach stays unseen.
  '/api/v1/devices': {
    success: true,
    data: {
      items: [
        {
          device_id: 'd1',
          key_thumbprint: 'SHA256:9f2c41ab77de01c3a5e8',
          state: 'approved',
          label: 'موبايل الكاشير',
          platform: 'android',
          model: 'Redmi Note 12',
          approved_at: '2026-12-10T18:20:00Z',
          approved_by: 'مصطفى عبد الرحمن',
          last_seen_at: '2026-12-19T19:40:00Z',
          revoked_at: null,
        },
        {
          device_id: 'd2',
          key_thumbprint: 'SHA256:31ab9e0c4d7f2b88a106',
          state: 'pending_reapproval',
          label: 'تابلت المخزن',
          platform: 'android',
          model: 'Galaxy Tab A9',
          approved_at: '2026-12-02T09:00:00Z',
          approved_by: 'مصطفى عبد الرحمن',
          last_seen_at: '2026-12-18T07:15:00Z',
          revoked_at: null,
        },
      ] satisfies MobileDevice[],
    },
  },
  '/api/v1/devices/pairing/pending': {
    success: true,
    data: {
      items: [
        {
          pairing_id: 'p1',
          key_thumbprint: 'SHA256:77de20b1c9a4f5e3d802',
          platform: 'android',
          model: 'Redmi 13C',
          created_at: '2026-12-19T19:36:00Z',
          expires_at: '2026-12-19T19:41:00Z',
          verification_code: '418203',
        },
      ] satisfies PendingPairing[],
    },
  },
  // OPERATIONAL HEALTH. The attention state is the one worth photographing: a missing secondary
  // backup destination and an e-receipt queue with rows a human has to deal with. A fixture of all
  // greens can only ever prove the page looks calm.

  // THE PERSON'S EXTRAS, WITH THEIR REASONS. `GET /users/{id}/permissions` is the only answer that
  // carries a reason, so a frame of part 3 without this is a frame of an empty section. One live extra
  // and one grant the role already covers - the case where the screen says «ممنوحة بالفعل عبر الدور»
  // and keeps the reason legible, because the grant still exists.
  '/api/v1/users/u1/permissions': {
    success: true,
    data: {
      user_id: 'u1',
      // HER ROLE'S TWO, AND TWO EXTRAS ON TOP. The first version called inventory.add and
      // inventory.adjust role grants for a cashier, whose role in the same fixture grants neither:
      // section 2 said «من الدور» about permissions section 4 said the role did not have.
      permissions: [
        { code: 'sales.create', source: 'role' },
        { code: 'inventory.count', source: 'role' },
        { code: 'inventory.adjust', source: 'grant' },
        { code: 'sales.discount', source: 'grant' },
      ],
      extras: [
        {
          code: 'sales.discount',
          reason: 'خصم للعروض الموسمية',
          expires_at: null,
          granted_at: '2026-12-11T10:04:00Z',
          granted_by: 'u0',
        },
        {
          code: 'inventory.adjust',
          reason: 'تسوية جرد أول الشهر',
          expires_at: '2027-01-31T23:59:59Z',
          granted_at: '2026-12-12T18:40:00Z',
          granted_by: 'u0',
        },
        {
          // A GRANT THE ROLE ALREADY COVERS. It is the case the screen has words for -
          // «ممنوحة بالفعل عبر الدور» - and without one in the fixture that label is unreachable
          // and the frame that claims it is a frame of nothing.
          code: 'sales.create',
          reason: 'كانت ممنوحة قبل ما الدور يتغيّر',
          expires_at: null,
          granted_at: '2026-11-20T09:15:00Z',
          granted_by: 'u0',
        },
      ],
    },
  },
  '/api/v1/users/u2/permissions': {
    success: true,
    data: {
      user_id: 'u2',
      permissions: [{ code: 'inventory.count', source: 'role' }],
      extras: [],
    },
  },
  '/api/v1/users/u3/permissions': {
    success: true,
    data: { user_id: 'u3', permissions: [], extras: [] },
  },
};
