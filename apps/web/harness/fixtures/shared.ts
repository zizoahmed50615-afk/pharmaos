/**
 * Fixtures for the shared surfaces, split out of `harness/fixtures.ts` on 2026-12-19.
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
import type { BranchSettings, OperationalHealth } from '@/lib/api';

export const sharedFixtures: Record<string, unknown> = {
  '/api/v1/branches': {
    success: true,
    data: [
      { id: 'b1', name: 'صيدلية النور', country_code: 'EG', currency_code: 'EGP', is_active: true },
    ],
  },
  // currency_code is part of the real InventoryBranch and the page prints prices in it.
  '/api/v1/sales/counters/pending': { success: true, data: { count: 4 } },
  // getCounterCount reads {count}, not a bare number. A bare number made every counter read
  // throw, so every badge hid itself and the capture showed a dashboard with no counters at all -
  // a fixture that cannot exercise the thing it stands for, failing CLOSED so it looked empty
  // rather than broken. A guard test asserts this shape.
  '/api/v1/notifications/unread-count': { success: true, data: { branch_id: null, unread: 3 } },
  // The notification list. Three rows: a backup failure whose `detail` is the path
  // and exception a server actually sends, an audit-ledger failure whose
  // `first_problem` is an English sentence, and one clean stock row for contrast.
  // The params are the real shapes from alerts_service.py, not placeholders: a
  // fixture that carried no diagnostic could not show whether one reaches the screen.
  '/api/v1/notifications': {
    success: true,
    data: {
      branch_id: 'b1',
      notifications: [
        {
          id: 'n1',
          channel: 'in_app',
          priority: 'critical',
          title_key: 'alerts.rule_backup_failed',
          body_key: 'alerts.msg.backup_failed',
          params: {
            codes: 'backup_job_failed',
            detail: '/var/backups/pharmaos-2026-12-16.sql: Permission denied (os error 13)',
          },
          read_at: null,
          sent_at: '2026-12-16T03:05:00Z',
          related_alert_id: 'a1',
          created_at: '2026-12-16T03:05:00Z',
        },
        {
          id: 'n2',
          // in_app as well as the desktop channel would be: the list endpoint is
          // asked for one channel at a time, and this is the row whose body carries
          // the English first_problem the audit rule ships.
          channel: 'in_app',
          priority: 'critical',
          title_key: 'alerts.rule_audit_chain_broken',
          body_key: 'alerts.msg.audit_chain_broken',
          params: {
            broken_links: '12',
            failed_anchors: '3',
            anchor_log_problems: '1',
            unsealed_rows: '0',
            first_problem: 'the anchor log /tmp/pharmaos-data/audit-anchors.log is missing',
          },
          read_at: null,
          sent_at: '2026-12-16T03:00:00Z',
          related_alert_id: 'a2',
          created_at: '2026-12-16T03:00:00Z',
        },
        {
          id: 'n3',
          channel: 'in_app',
          priority: 'medium',
          title_key: 'alerts.rule_low_stock',
          body_key: 'alerts.msg.low_stock',
          params: { name: 'باراسيتامول 500', quantity: '4', reorder_point: '10' },
          read_at: null,
          sent_at: '2026-12-16T02:00:00Z',
          related_alert_id: 'a3',
          created_at: '2026-12-16T02:00:00Z',
        },
        // THE READ ROW, and the only one whose rule has no screen of its own: a role
        // change lands on /users, and it is read, so the row that draws no
        // «تعليم كمقروء» button is in every capture. Without it the read composition
        // was a state no frame could reach - the harness could photograph "unread"
        // four times and call it the screen.
        {
          id: 'n4',
          channel: 'in_app',
          priority: 'high',
          title_key: 'alerts.rule_auth_role_changed',
          body_key: 'alerts.msg.auth_role_changed',
          params: { username: 'سارة', from_role: 'كاشير', to_role: 'مدير' },
          read_at: '2026-12-16T01:30:00Z',
          sent_at: '2026-12-16T01:00:00Z',
          related_alert_id: 'a4',
          created_at: '2026-12-16T01:00:00Z',
        },
      ],
      pagination: { skip: 0, limit: 20, total: 4 },
    },
  },
  // GET /branches/{id}/settings returns the WHOLE row: BranchSettings is twenty fields and
  // every nullable one may be null. The screen seeds its form from BLANK and spreads this
  // answer over it, so a fixture carrying three keys photographed a screen no server sends
  // and hid the difference between "the manager cleared this" and "the answer never carried
  // it". Typed against the API's own interface, so a field added later is a compile error
  // here rather than a blank input nobody looked at.
  '/api/v1/system/operational-health': {
    success: true,
    data: {
      generated_at: '2026-12-19T19:45:00Z',
      app: {
        version: '1.1.0',
        environment: 'production',
        is_production: true,
        started_at: '2026-12-19T06:10:00Z',
        uptime_seconds: 48900,
      },
      database: {
        status: 'ready',
        reason: null,
        schema_version: '20261219000400',
        expected_schema: '20261219000400',
        latency_ms: 4,
      },
      backup: {
        state: 'attention',
        issues: [
          {
            code: 'secondary_missing',
            detail: 'secondary_destination_missing',
            severity: 'warning',
          },
        ],
        last_job: {
          status: 'completed',
          completed_at: '2026-12-19T02:00:00Z',
          backup_file: 'pharmaos-2026-12-19.dump',
          secondary_file: null,
          secondary_verified: null,
          error: null,
        },
        primary: {
          path: 'C:/PharmaOS/backups',
          exists: true,
          writable: true,
          backup_count: 14,
          newest_file: 'pharmaos-2026-12-19.dump',
          newest_age_hours: 17.7,
          newest_checksum_ok: true,
          newest_size_bytes: 184549376,
          free_bytes: 214748364800,
          total_bytes: 512110190592,
          free_percent: 41.9,
        },
        secondary: null,
        policy: { retention_days: 30 },
        max_age_hours: 24,
        min_free_bytes: 5368709120,
      },
      disk: {
        data: {
          path: 'C:/PharmaOS/data',
          exists: true,
          free_bytes: 214748364800,
          total_bytes: 512110190592,
          free_percent: 41.9,
        },
        backups: {
          path: 'C:/PharmaOS/backups',
          exists: true,
          free_bytes: 214748364800,
          total_bytes: 512110190592,
          free_percent: 41.9,
        },
        secondary: null,
        min_free_bytes: 5368709120,
      },
      external_operations: {
        ereceipt: {
          pending: 3,
          failed: 0,
          accepted: 812,
          reported: 0,
          needs_attention: 2,
          stalled: false,
          oldest_pending_at: '2026-12-19T19:40:00Z',
          pending_age_seconds: 300,
        },
        tt_events: { pending: 0, failed: 0, needs_attention: 0 },
        total_pending: 3,
        total_failed: 0,
        available: true,
      },
      services: {
        eta: {
          mode: 'simulator',
          state: 'ready',
          fail_closed_active: false,
          detail: 'وضع المحاكاة: لا تُرسل فواتير حقيقية إلى مصلحة الضرائب',
        },
        eda: {
          mode: 'simulator',
          state: 'ready',
          fail_closed_active: false,
          detail: 'وضع المحاكاة',
        },
      },
      printer: {
        configured: true,
        host: '192.168.1.42',
        port: 9100,
        reachable: true,
        detail: null,
      },
      recent_errors: [
        {
          at: '2026-12-19T18:02:00Z',
          action: 'ereceipt.failed',
          entity_type: 'invoice',
          message: 'تعذر الاتصال بالطابعة، وأُعيدت المحاولة',
        },
      ],
      verdicts: [
        {
          code: 'secondary_missing',
          detail: 'secondary_destination_missing',
          severity: 'warning',
        },
      ],
      overall: 'ok',
    } satisfies OperationalHealth,
  },
};
