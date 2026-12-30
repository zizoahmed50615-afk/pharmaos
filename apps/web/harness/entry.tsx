import { PERMISSIONS } from '@pharmaos/shared';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type * as React from 'react';
import { createRoot } from 'react-dom/client';

// The stylesheet is NOT imported here. render.mjs compiles the app's real
// globals.css with the app's own postcss config and links it as app.css; an
// import here made vite emit a PARTIAL compile from the wrong source root, which
// the bundler injects at runtime - after app.css - so its base utilities
// silently overrode the full sheet (the hero mark read display:none at 1440
// because .hidden beat md:block).

// WHAT THE PAGE SAID, KEPT IN THE PAGE'S OWN REALM. The console hook render.mjs injects never
// installed: a probe written through it was never recorded, so a page that died with a logged reason
// looked exactly like a page with no reason at all. This runs in the bundle, before React mounts, so
// there is no question about which realm or which document it belongs to.
(() => {
  const w = window as unknown as {
    __consoleLog?: Array<{ level: string; at: number; text: string }>;
  };
  w.__consoleLog = [];
  const fmt = (a: unknown) => {
    if (typeof a === 'string') return a;
    if (a instanceof Error) {
      const frame = (a.stack || '').split('\n')[1] || '';
      return `${a.name}: ${a.message}${frame ? ' @' + frame.trim().slice(0, 120) : ''}`;
    }
    try {
      return JSON.stringify(a);
    } catch {
      return String(a);
    }
  };
  for (const level of ['error', 'warn', 'log'] as const) {
    const original = console[level].bind(console);
    console[level] = (...args: unknown[]) => {
      try {
        w.__consoleLog?.push({
          level,
          at: Date.now(),
          text: args.map(fmt).join(' ').slice(0, 400),
        });
      } catch {
        /* the log is evidence, never a reason to break the screen it is recording */
      }
      original(...args);
    };
  }
})();

import AppLayout, { LicenseRecoveryCard } from '@/app/(app)/layout';
import Home from '@/app/(app)/page';
import Inventory from '@/app/(app)/inventory/page';
import Reports from '@/app/(app)/reports/page';
import Catalog from '@/app/(app)/catalog/page';
import Design, { WidthGrid } from '@/app/(app)/design/page';
import { DesignStageView } from '@/app/(app)/design/stage-view';
import { PrintableReceipt } from '@/app/(app)/pos/page';
import Pos from '@/app/(app)/pos/page';
import Returns from '@/app/(app)/returns/page';
import OpeningBalancesPage from '@/app/(app)/inventory/opening/page';
import { installReturnsFixtures } from './returns-fixtures';
import { textForKey } from '@/lib/i18n';
import Cashier from '@/app/(app)/cashier/page';
import Prescriptions from '@/app/(app)/prescriptions/page';
import { PrescriptionPrintSheet } from '@/components/prescription-print-sheet';
import Compliance from '@/app/(app)/compliance/page';
import FinancePage from '@/app/(app)/finance/page';
import PeriodsPage from '@/app/(app)/finance/periods/page';
import TillsPage from '@/app/(app)/tills/page';
import ReceivablesPage from '@/app/(app)/receivables/page';
import SetupPage from '@/app/(app)/setup/page';
import { ExchangePanel } from '@/components/exchange-panel';
import { TillZReport } from '@/components/till-z-report';
import { AppSettingsCard } from '@/components/app-settings-card';
import Settings from '@/app/(app)/settings/page';
import RolesPage from '@/app/(app)/roles/page';
// إدارة التطبيق: the section's own screens. None of them was in this map, which is why none of them
// had a frame - a capture asked for one and silently got the home page.
import UsersPage from '@/app/(app)/users/page';
import DevicesPage from '@/app/(app)/devices/page';
import SystemHealthPage from '@/app/(app)/system-health/page';
import AlertsPage from '@/app/(app)/alerts/page';
import AboutPage from '@/app/(app)/about/page';
import NotificationsPage from '@/app/(app)/notifications/page';
import CustomersPage from '@/app/(app)/customers/page';
import PrivacyPage from '@/app/(app)/privacy/page';
import CustomerProfilePage from '@/app/(app)/customers/[id]/page';
import StaffPersonPage from '@/app/(app)/staff/[id]/page';
import PurchasesPage from '@/app/(app)/purchases/page';
import ShortagesPage from '@/app/(app)/shortages/page';
import StocktakePage from '@/app/(app)/stocktake/page';
import AuditLogPage from '@/app/(app)/audit/page';
import LoginPage from '@/app/login/page';
import { usePathname } from 'next/navigation';

import { useAuth } from '@/lib/auth-store';
import { drawerDiscrepancy } from '@/lib/cashier-drawer';
import { useTabs } from '@/lib/tabs-store';
import { DEFAULT_CART_KEY, usePosCarts } from '@/lib/pos-cart-store';

import { auditActors, auditIntegrity, auditLogPage } from './audit-data';
import { fixtures } from './fixtures';
import type { ShortageItem } from '@/lib/api';
import { marketRows, pharmacyRows, substituteRows } from './shortages-fixtures';
import {
  customerAnalyticsReport,
  emptyCustomerAnalyticsReport,
  emptySalesReport,
  expiryWasteReport,
  movementReport,
  profitLossReport,
  refundOnlySalesReport,
  salesReport,
  stockLevelReport,
  supplierPerformanceReport,
  valuationReport,
  zeroTaxSalesReport,
  type Gran,
} from './reports-data';

import { renderedNode } from './rendered-node.mjs';

import {
  params,
  markOpenMissing,
  waitForRendered,
  ROUTER_MODE,
  BASELINE_FIXTURE,
  OLD_ARITH,
  ROLE_FOR_FIXTURES,
} from './entry/params';

// Every request answers from a fixture; an unknown path answers an empty
// envelope so a page shows its empty state instead of hanging.
// The role reaches the app through the fixture that answers /auth/me as well as
// through the store seed below: a capture that seeded only the store would show
// the fully-licensed screen while claiming to be a cashier.
// THE TYPE IS THE CHECKLIST. A fixture written field-by-field from memory drifts from the type the
// page compiles against, and the drift shows up as a screen that dies on a healthy answer.
import {
  DdiCheckResultFixture,
  OVERSELL_ROWS,
  oversellPayload,
  LICENCE_VARIANT,
  LICENCE_VARIANTS,
  RX_DETAIL,
  RX_CONTROLLED_ROWS,
} from './entry/variants';

// THE RETURNS SCREEN'S OWN ENDPOINTS. Installed before the shim so a state can select
// its rows with ?returns=; without them every returns read answered `data: null` and the
// screen's list, its looked-up invoice, its credit note and its detail modal had no frame.
installReturnsFixtures(fixtures as Record<string, unknown>, params);
// ANY THROW, ANYWHERE, RECORDED. A driver that dies on an exception sets no marker and reports nothing, which
// is how a state ends up asserting against a dialog nobody submitted. These two listeners sit above every
// driver in this file and catch the message wherever it is thrown or rejected - no knowledge of where a block
// starts or ends required.
window.addEventListener('error', (e) => {
  (window as unknown as { __thrown: string[] }).__thrown ??= [];
  (window as unknown as { __thrown: string[] }).__thrown.push(String((e as ErrorEvent).message));
});
window.addEventListener('unhandledrejection', (e) => {
  (window as unknown as { __thrown: string[] }).__thrown ??= [];
  (window as unknown as { __thrown: string[] }).__thrown.push(
    String((e as PromiseRejectionEvent).reason),
  );
});

// THE PRODUCT'S OWN WORDS, FOR THE STATES' ASSERTS. A harness state that pins a sentence goes red when
// the sentence improves, and the fix is to read the wording at run time - but only if it reads the REAL
// dictionary, and only if a missing key is impossible to mistake for a pass. `say` resolves through
// textForKey, which reads the same dictionaries the screens render from (the current locale, falling back
// to the default), and returns a sentinel that cannot appear on any screen when the key does not exist.
// An empty string would satisfy an "appears in the page" assert on almost any page, which would replace
// a pin with an assertion that cannot fail.
(window as unknown as { say: (key: string) => string }).say = (key: string) => {
  const text = textForKey(key);
  return text === null ? `<<MISSING DICTIONARY KEY: ${key}>>` : text;
};

// THE DESKTOP BRIDGE, AS A FIXTURE. /settings ends with a support scope whose card renders nothing
// unless window.pharmaos.exportDiagnostics exists - and only the Electron preload installs it. So in
// every capture that scope was a heading and a hint with no control under them, and the card's own
// states (idle, busy, saved, the two refusals) had no frame at all: a screen nobody has seen is a
// screen nobody has reviewed. `?bridge=diagnostics` installs the same shape the preload installs:
//   &result=saved|failed|owner_session_required   what the export answers
//   &hold=1                                       never answers, so the busy state stays on screen
if (params.get('bridge') === 'diagnostics') {
  const answer = params.get('result') ?? 'saved';
  const hold = params.get('hold') === '1';
  (window as unknown as { pharmaos?: { exportDiagnostics: () => Promise<string> } }).pharmaos = {
    exportDiagnostics: async () => {
      if (hold) await new Promise((r) => setTimeout(r, 120_000));
      return answer;
    },
  };
}

window.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
  // The stub's own response helper: the same three lines the file writes at every call site, defined
  // once here because a lane's branches reach it from two scopes. Behaviour is unchanged - it is
  // `new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })`.
  const json = (body: unknown, status = 200) =>
    new Response(JSON.stringify(body), {
      status,
      headers: { 'Content-Type': 'application/json' },
    });
  const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
  const path = url.split('?')[0] ?? url;
  // EVERY PATH, IN ORDER, INCLUDING THE ONES A SPECIFIC FIXTURE ANSWERS. `__requests` below only
  // records what reached the generic fallback, so a route with its own branch was invisible in it -
  // which is how a page that died on one response looked like a page whose requests all answered.
  (window as unknown as { __allPaths: string[] }).__allPaths ??= [];
  (window as unknown as { __allPaths: string[] }).__allPaths.push(path);
  // ?fail=/api/v1/... makes that one endpoint answer 500 with the API's error envelope, so a screen's
  // failure state can be measured instead of asserted. The request is recorded with the status it really
  // got, because a gate that reads the request list to decide whether it measured anything has to see the
  // failures as well as the successes.
  // A CASHIER CANNOT READ THIS SCREEN, AND THE FIXTURE SAID THEY COULD. Measured 30 Dec 2026: both
  // finance/periods reads carry `require_permission("finance.expenses")` (routers/finance.py:29 and
  // :424/:475), and a cashier does not hold it - that is the permission the month-close test proves
  // cannot sign a month. The fixture answered 200 for every role, so a frame of "the periods screen as
  // a cashier meets it" was a frame of a screen a cashier never sees. Here the answer follows the role
  // the URL asked for, in the API's own error envelope, so a state can photograph the refusal instead
  // of inventing it.
  if (path.startsWith('/api/v1/finance/periods')) {
    const held = new Set(
      Object.entries(PERMISSIONS)
        .filter(([, roles]) => (roles as readonly string[]).includes(ROLE_FOR_FIXTURES))
        .map(([code]) => code),
    );
    if (!held.has('finance.expenses')) {
      (window as unknown as { __requests: unknown[] }).__requests ??= [];
      (window as unknown as { __requests: unknown[] }).__requests.push({ path, status: 403 });
      return new Response(
        JSON.stringify({
          success: false,
          error: {
            code: 'E-AUTH-002',
            message: 'Permission denied: finance.expenses.',
            details: { required_permissions: ['finance.expenses'] },
          },
        }),
        { status: 403, headers: { 'Content-Type': 'application/json' } },
      );
    }
  }
  const FAIL_PATH = params.get('fail');
  const HANG_PATH = params.get('hang');
  // ONE SELECTOR FOR A STATE'S VARIANT, under either name: `?notifications=` is this
  // screen's own axis, and `?query=` is the one a state declared in states.mjs can name
  // (render.mjs maps a state's `query` to HARNESS_QUERY). Both reach the same table, so a
  // state declared in states.mjs and a probe run by hand select the same fixture.
  const VARIANT = params.get('notifications') ?? params.get('query') ?? '';
  // TWO BRANCHES, AND A SHELF THAT DIFFERS BETWEEN THEM. The POS live-search list carries the
  // branch's shelf slot and on-hand figure, so a list fetched for one branch and left on screen
  // after a switch is a screen showing another branch's stock. That could not be shot: the shared
  // branch fixture has one branch, so there was nothing to switch to and the defect had no frame.
  // `branch-keep` types the term and stops (the "before"); `branch-switch` types it and then
  // changes the branch (the "after"). The search fixture answers b2 with different numbers, so the
  // pair proves a re-fetch rather than a re-render.
  // THE BRANCH READ CAN BE MADE TO FAIL, FOR ANY PAGE, WITH ONE SWITCH. Ten pages answer a failed branch
  // read with their own branch, and there was no way to photograph any of them: a state can plant a
  // response, but every screen asks a different path and nothing turned "the branch read fails" into a
  // capture. The `branches-error` plant does that once - a plant, not a variant, because the harness
  // appends `plant` to every request the page makes and a query parameter would only reach the page's own
  // URL, which is how the first attempt at this switch silently did nothing.
  if (params.get('plant') === 'branches-error') {
    if (path === '/api/v1/branches' || path === '/api/v1/inventory/branches') {
      // THE PLANT RECORDS ITSELF, or the harness reads the interception as never having fired: it counts a
      // request as a hit when the response carried `planted`, `failed` or `hung`, and a 500 returned without
      // that record looks exactly like a state that was never exercised.
      (window as unknown as { __requests: unknown[] }).__requests ??= [];
      (window as unknown as { __requests: unknown[] }).__requests.push({
        path,
        status: 500,
        planted: true,
      });
      return new Response(
        JSON.stringify({
          success: false,
          error: { code: 'E-BR-500', message: 'branch read failed' },
        }),
        { status: 500, headers: { 'Content-Type': 'application/json' } },
      );
    }
  }
  const BRANCH_AXIS = VARIANT === 'branch-keep' || VARIANT === 'branch-switch';
  if (BRANCH_AXIS) {
    const jsonBody = (body: unknown) =>
      new Response(JSON.stringify(body), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    // THE POS BRANCH PICKER READS `/api/v1/inventory/branches`, not `/api/v1/branches` - the
    // first attempt overrode the wrong path and the select still had one option, which is exactly
    // how a fixture can look wired and prove nothing. Both paths answer here.
    if (path === '/api/v1/branches' || path === '/api/v1/inventory/branches') {
      return jsonBody({
        success: true,
        data: [
          {
            id: 'b1',
            name: 'صيدلية النور',
            country_code: 'EG',
            currency_code: 'EGP',
            is_active: true,
          },
          {
            id: 'b2',
            name: 'فرع وسط البلد',
            country_code: 'EG',
            currency_code: 'EGP',
            is_active: true,
          },
        ],
      });
    }
    if (path === '/api/v1/pos/search') {
      const askedBranch = new URL(url, 'http://harness.local/').searchParams.get('branch_id');
      const base = (fixtures['/api/v1/pos/search'] as { data: Record<string, unknown>[] }).data;
      const rows =
        askedBranch === 'b2'
          ? base.map((row) => ({
              ...row,
              available_quantity: '3',
              cached_quantity: '3',
              shelf_location: 'C9',
            }))
          : base;
      // WHAT THE LIST WAS TOLD, KEPT WHERE A STATE CAN READ IT. A row that draws the no-location chip
      // while the answer carried a shelf is either the product dropping it or the fixture never sending
      // it, and no frame can tell those apart. The answered rows are recorded here so the assertion can
      // report both sides in one measured block.
      (window as unknown as { __posSearchAnswered?: unknown[] }).__posSearchAnswered = rows.map(
        (row) => ({
          id: (row as Record<string, unknown>).medication_id,
          name: (row as Record<string, unknown>).trade_name_ar,
          shelf: (row as Record<string, unknown>).shelf_location,
          available: (row as Record<string, unknown>).available_quantity,
        }),
      );
      return jsonBody({ success: true, data: rows });
    }
  }
  // ?plant=empty is the gate's own plant: the failed endpoint answers 200 with an empty list, which is exactly
  // the defect the gate exists for - a failed request rendering as "there is nothing". With it set the gate
  // must report a finding; that is how the gate's measurement is proved, rather than only its verdict logic.
  // EXACT, NOT PREFIX. `startsWith` failed /api/v1/inventory AND /api/v1/inventory/branches together,
  // so a state that meant to fail the list also emptied the branch picker - and on 2026-12-19 that
  // produced a measurement table that said the write controls survive a failed list when what had
  // actually failed was the branch list. The inventory lane's proxy matches exactly; this now does too.
  // ?hang=<path> answers that endpoint with a promise that never settles - the one failure mode no gate
  // covered, and the one a pharmacist meets on a bad link: not an error, a silence. The request is recorded
  // BEFORE it hangs, so a row can still prove the page asked for it. The only way out is the caller's abort,
  // which is exactly what the shell's boot deadline has to survive.
  if (HANG_PATH && path === HANG_PATH) {
    (window as unknown as { __requests: unknown[] }).__requests ??= [];
    (window as unknown as { __requests: unknown[] }).__requests.push({
      path,
      status: 0,
      hung: true,
    });
    return new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener(
        'abort',
        () => reject(new DOMException('aborted', 'AbortError')),
        {
          once: true,
        },
      );
    });
  }
  // ONE SEEDED SESSION, AND EVERY SESSION-SHAPED FIGURE DERIVED FROM IT. The branch's day fixture
  // carried `sessions: []` beside `cash_in_session.count: 4`, so «ورديات اليوم» said the day held no
  // sessions while the Z card above it counted one - and the till's fixture beside it carried
  // `'2,845.50'`, a grouped string in a money field, which is the one thing the API never sends. A
  // payload whose halves are written independently drifts apart the first time anyone edits one of
  // them. The rows are written once here and the totals are sums of them, so `sessions`,
  // `session_count` and every money total cannot disagree.
  // A FIXTURE THAT PLANTS MONEY WHICH CANNOT BE TRUE MUST NOT PRODUCE A FRAME. On 2026-12-22 one screen
  // showed three cards quoting two different expected figures for the same drawer on the same day: the
  // till report carried its own typed day, the session summary carried another, and the branch card read
  // the rows. A reader cannot tell that from a product defect, and a judge scoring the frame is scoring a
  // screen that could not exist. So the fixtures record any disagreement they can see in themselves here,
  // and the capture refuses to write a frame while the list is not empty (render.mjs reads it before the
  // shutter). A contradiction is a fixture bug to fix, never a state to photograph.
  const contradictions: string[] = ((
    window as unknown as { __fixtureContradictions?: string[] }
  ).__fixtureContradictions ??= []);
  const sameMoney = (a: string, b: string) =>
    Math.round(Number(a) * 100) === Math.round(Number(b) * 100);
  /**
   * ANY TWO SURFACES THAT STATE THE SAME QUANTITY FOR THE SAME SCOPE MUST AGREE. This is the rule, not a
   * list of pairs: on one screen, for one day and one till, a quantity is one number however many cards
   * print it. It was written after the third instance in one day of two surfaces disagreeing - a
   * substituted total, a live figure under a frozen label, and a branch card whose cash-in-sessions was
   * another card's card sales - and the first two were found by people reading frames, not by a check.
   */
  const sameQuantity = (what: string, a: string, b: string) => {
    if (!sameMoney(a, b)) contradictions.push(`${what}: ${a} on one surface, ${b} on another`);
  };

  // ONE SESSION ROW, SERVED BY BOTH ENDPOINTS.
  //
  // This row and the `sessions/current` fixture describe the same shift, and they used to describe it
  // differently: current said `open` with a null close while this row said closed at 4:05 م with
  // 1,600.00 counted - so the header showed «مفتوحة» beside a seal for a drawer that had closed, and a
  // seat chased it for an hour. Agreement between two fixtures is not a property anyone can keep; one
  // row read by both is. The session fields below come from the current-session fixture, and a fixture
  // that changes the shift changes it once.
  const CURRENT_SESSION_FIXTURE = (
    fixtures['/api/v1/cashier/sessions/current'] as {
      data: {
        session: {
          id: string;
          status: string;
          opening_float: string;
          opened_at: string;
          closed_at: string | null;
          expected_cash: string;
          counted_cash: string | null;
          discrepancy: string | null;
        };
        summary: Record<string, string | number>;
      };
    }
  ).data;
  // ONE DRAWER, ONE STATE, EVERY SURFACE. `?query=shift-open` opened the session on the shift card and
  // left the day report serving the CLOSED row: the point card then printed a seal at 4:05 م, a counted
  // 1,600.00 and a -10.00 difference on a drawer that opened at 8:00 ص the same day, and the branch card
  // counted a shift that was still running as closed (seats 2 and 3, round 12). The row every report
  // derives from is the same row the shift card reads, so the switch moves it once.
  const OPEN_DRAWER = params.get('query') === 'shift-open';
  const SESSION_ROW = OPEN_DRAWER
    ? {
        ...CURRENT_SESSION_FIXTURE.session,
        status: 'open',
        closed_at: null,
        counted_cash: null,
        discrepancy: null,
      }
    : CURRENT_SESSION_FIXTURE.session;
  const SESSION_SUMMARY = CURRENT_SESSION_FIXTURE.summary;
  const DAY_SESSION_ROWS = [
    {
      session_id: SESSION_ROW.id,
      cashier_id: 'u1',
      status: SESSION_ROW.status,
      opened_at: SESSION_ROW.opened_at,
      closed_at: SESSION_ROW.closed_at,
      cash_total: String(SESSION_SUMMARY.cash_total),
      card_total: String(SESSION_SUMMARY.card_total),
      opening_float: SESSION_ROW.opening_float,
      cash_in: String(SESSION_SUMMARY.cash_in_total),
      cash_out: String(SESSION_SUMMARY.cash_out_total),
      cash_expenses: String(SESSION_SUMMARY.cash_expenses),
      counted_cash: String(SESSION_ROW.counted_cash),
    },
  ].map((row) => {
    // expected = opening float + net cash - cash expenses + paid in - paid out. The same identity the
    // shift card prints and the server computes (cashier_service.py:335), applied here so the fixture's
    // row cannot carry a total its own terms do not reach.
    const expected = (
      Number(row.opening_float) +
      Number(row.cash_total) -
      Number(row.cash_expenses) +
      Number(row.cash_in) -
      Number(row.cash_out)
    ).toFixed(2);
    return {
      ...row,
      expected_cash: expected,
      // THE DIFFERENCE IS THE ROW'S OWN ARITHMETIC. `close_session` freezes
      // `counted - expected` on the row in the close's own transaction
      // (cashier_service.py:645, written at :670), so a fixture that TYPES the difference can
      // drift from the two halves printed beside it - and this one had: it said '-10.50' against
      // expected 4,145.50 and counted 3,600.00, which is a drawer short 545.50. 3,610.50 -
      // 3,600.00 is exactly 10.50: the expected this row carried before the drawer identity moved
      // that figure. A cash difference is the last number on a screen that may be typed rather
      // than derived, so it is derived here, and `check:fixture-money` fails on any typed triple
      // that disagrees with its own terms.
      discrepancy: drawerDiscrepancy(expected, row.counted_cash),
    };
  });
  // The open session's expected cash, named once: the shift card prints it, and the counter's day checks
  // itself against it. Two literals here is how the two figures drifted apart in the first place.
  const SESSION_SUMMARY_EXPECTED = '1610.00';
  // THE DAY'S REFUNDS ARE THE SESSION'S REFUNDS on a single-shift day, so both come from one set of
  // buckets. They used to be 84.50 on the day cards and 60.00 on the shift card: three surfaces, two
  // numbers, one quantity - and the day's gross chain then subtracted the day's figure a second time
  // from cash that had already been netted.
  // 60.00 cash and 40.00 card, because that is what `sessions/current` says and the two cards on this
  // screen read the same session. The 100.00 a seat read on the shift summary line was real: it is
  // these two buckets, and the day's 84.50 was a third figure for the same quantity.
  const REFUNDS_CASH = '60.00';
  const REFUNDS_CARD = '40.00';
  const REFUNDS_STORE_CREDIT = '0.00';
  const BRANCH_REFUNDS = (
    Number(REFUNDS_CASH) +
    Number(REFUNDS_CARD) +
    Number(REFUNDS_STORE_CREDIT)
  ).toFixed(2);
  const sumMoney = (
    key:
      | 'cash_total'
      | 'card_total'
      | 'opening_float'
      | 'cash_in'
      | 'cash_out'
      | 'cash_expenses'
      | 'expected_cash'
      | 'counted_cash',
  ): string => DAY_SESSION_ROWS.reduce((total, row) => total + Number(row[key]), 0).toFixed(2);

  // A CLOSED DRAWER THAT KEEPS TAKING MONEY, AND ONE THAT DOES NOT. The session report's fixture
  // carries no post_close, so the Z screen's post-close line renders nothing - correct, and
  // unphotographable. `plant=postclose` seeds two movements read at 23:04 and `plant=postclose-zero`
  // seeds the same response with count 0, so the two sentences that replaced silence can be seen
  // rather than only tested. A fixture switch, not a new selector: it changes one response body.
  // The branch's day has no closed session, so the Z sheet never asks for one and the post-close
  // line has nothing to read. The plant seeds a closed session into the day as well as the report.
  if (
    path === '/api/v1/cashier/z-report' &&
    !new URLSearchParams(url.split('?')[1] ?? '').get('till_id') &&
    params.get('plant')?.startsWith('postclose')
  ) {
    const zero = { count: 0, total: '0.00' };
    (window as unknown as { __requests: unknown[] }).__requests ??= [];
    (window as unknown as { __requests: unknown[] }).__requests.push({
      path,
      status: 200,
      planted: true,
    });
    const branchDay = {
      date: '2026-12-16',
      sessions: [
        {
          session_id: 's1',
          cashier_id: 'u1',
          status: 'closed',
          opened_at: '2026-12-16T08:00:00+02:00',
          closed_at: '2026-12-16T16:05:00+02:00',
          cash_total: '1240.00',
          card_total: '3860.00',
          expected_cash: '1610.00',
          counted_cash: '1600.00',
          discrepancy: '-10.00',
        },
      ],
      // THE BRANCH'S OWN CARD STATES THE SAME QUANTITIES AS THE COUNTER'S CARD ON THE SAME SCREEN.
      // This payload typed 3,120.00 cash and 1,290.00 card in sessions beside a row that says
      // 1,240.00 and 3,860.00 - one till, one session, one day, and the two cards had swapped which
      // figure was larger. Every aggregate here is now the row's, so the two cards cannot disagree.
      // GROSS, NOT NET. `dayReportChain` is the server's own identity - gross = cash in sessions +
      // card in sessions + …, net = gross - refunds - and `cash_total` is the counter's NET cash.
      // Feeding the net figure in as a gross bucket and then subtracting refunds again is how the
      // branch card came to show 5,100.00 gross and 5,015.50 net over a counter that had already
      // taken the refunds out. Each bucket is its net plus the refunds taken out of it.
      cash_in_session: {
        count: 1,
        total: (Number(sumMoney('cash_total')) + Number(REFUNDS_CASH)).toFixed(2),
      },
      card_in_session: {
        count: 1,
        total: (Number(sumMoney('card_total')) + Number(REFUNDS_CARD)).toFixed(2),
      },
      cash_outside_sessions: zero,
      card_outside_sessions: zero,
      invoice_count: 6,
      total_sales: (
        Number(sumMoney('cash_total')) +
        Number(REFUNDS_CASH) +
        Number(sumMoney('card_total')) +
        Number(REFUNDS_CARD)
      ).toFixed(2),
      // The announced figure and the settlement line exist on every day, not only on a cancelled
      // one: a field the resting state omits is a field the screen renders as undefined.
      total_sales_as_announced: (
        Number(sumMoney('cash_total')) +
        Number(REFUNDS_CASH) +
        Number(sumMoney('card_total')) +
        Number(REFUNDS_CARD)
      ).toFixed(2),
      settlements: { count: 0, total: '0.00' },
      refunds_cash: { count: 1, total: BRANCH_REFUNDS },
      refunds_card: { count: 1, total: REFUNDS_CARD },
      refunds_store_credit: zero,
      refunds_debt_relief: zero,
      credit_sales: zero,
      store_credit_sales: zero,
      // The bucket the client's type was missing: a trade-in is tendered value and the server
      // counts it as sales. Zero on the resting day, so the chain and the payload agree; a
      // planted trade-in day is the fixture that would make this bucket load-bearing.
      exchange_sales: zero,
      collections_cash: zero,
      collections_card: zero,
      total_refunds: BRANCH_REFUNDS,
      // net = gross - refunds, and gross already carries the refunds, so this lands exactly on the
      // counter's net tiles. Both sides of the identity come from one expression.
      net_total_sales: (Number(sumMoney('cash_total')) + Number(sumMoney('card_total'))).toFixed(2),
      expenses_cash: { count: 1, total: sumMoney('cash_expenses') },
      expenses_card: zero,
      expenses_bank_transfer: zero,
      total_expenses: sumMoney('cash_expenses'),
      drawer_cash_in: { count: 1, total: sumMoney('cash_in') },
      drawer_cash_out: { count: 1, total: sumMoney('cash_out') },
    };
    // THE RULE, APPLIED WHERE THE BRANCH CARD IS BUILT. Each of these is a quantity the counter's
    // card also prints for the same day, so each is checked against the rows both cards read.
    // A session bucket is GROSS: the counter's net total plus the refunds taken out of it, so each
    // pair below is checked on that basis rather than against the net tile it is derived from.
    sameQuantity(
      'cash sales in sessions',
      branchDay.cash_in_session.total,
      (Number(sumMoney('cash_total')) + Number(REFUNDS_CASH)).toFixed(2),
    );
    sameQuantity(
      'card sales in sessions',
      branchDay.card_in_session.total,
      (Number(sumMoney('card_total')) + Number(REFUNDS_CARD)).toFixed(2),
    );
    sameQuantity(
      'gross sales',
      branchDay.total_sales,
      (
        Number(sumMoney('cash_total')) +
        Number(sumMoney('card_total')) +
        Number(BRANCH_REFUNDS)
      ).toFixed(2),
    );
    // THE ONE THE SEATS FOUND: the day's refunds against the session's own buckets. On a
    // single-shift day these are one quantity stated on two cards.
    sameQuantity('refunds', branchDay.total_refunds, BRANCH_REFUNDS);
    sameQuantity('cash deposited', branchDay.drawer_cash_in.total, sumMoney('cash_in'));
    sameQuantity('cash withdrawn', branchDay.drawer_cash_out.total, sumMoney('cash_out'));
    sameQuantity('expenses', branchDay.total_expenses, sumMoney('cash_expenses'));
    return new Response(JSON.stringify({ success: true, data: branchDay }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }
  if (
    path === '/api/v1/cashier/sessions/s1/report' &&
    params.get('plant')?.startsWith('postclose')
  ) {
    const zero = params.get('plant') === 'postclose-zero';
    (window as unknown as { __requests: unknown[] }).__requests ??= [];
    (window as unknown as { __requests: unknown[] }).__requests.push({
      path,
      status: 200,
      planted: true,
    });
    return new Response(
      JSON.stringify({
        success: true,
        data: {
          session: { id: 's1', status: 'closed' },
          summary: {},
          audit_seal: {
            chain_seq: 41,
            row_hash: '9f2c4a71b3d8e6f0a1c5b7d9e2f4a6c8',
            sealed_at: '2026-12-16T16:05:00+02:00',
          },
          post_close: {
            count: zero ? 0 : 2,
            cash_total: zero ? '0.00' : '150.00',
            as_of: '2026-12-16T23:04:00+02:00',
            closed_at: '2026-12-16T16:05:00+02:00',
            applies: true,
          },
        },
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }
  if (FAIL_PATH && path === FAIL_PATH && params.get('plant') === 'empty') {
    (window as unknown as { __requests: unknown[] }).__requests ??= [];
    (window as unknown as { __requests: unknown[] }).__requests.push({
      path,
      status: 200,
      planted: true,
    });
    return new Response(JSON.stringify({ success: true, data: [] }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }
  if (FAIL_PATH && path === FAIL_PATH) {
    (window as unknown as { __requests: unknown[] }).__requests ??= [];
    (window as unknown as { __requests: unknown[] }).__requests.push({
      path,
      status: 500,
      failed: true,
    });
    return new Response(
      JSON.stringify({
        success: false,
        error: { code: 'E-HARNESS-500', message: 'fixture failure' },
      }),
      { status: 500, headers: { 'Content-Type': 'application/json' } },
    );
  }
  // ?busy=/api/v1/pos/sale&busy_after=2 makes that one endpoint answer the maintenance gate's own
  // refusal - 503 with a Retry-After - so the sale's busy state can be photographed instead of
  // asserted. Same shape and same reason as `?fail=`: a screen state that only exists after a
  // server refuses cannot be reached by any fixture table, and a sentence nobody has looked at in
  // a frame is the sentence that ships broken. The delay is the header's own value, in seconds.
  const BUSY_PATH = params.get('busy');
  if (BUSY_PATH && path === BUSY_PATH) {
    (window as unknown as { __requests: unknown[] }).__requests ??= [];
    (window as unknown as { __requests: unknown[] }).__requests.push({
      path,
      status: 503,
      busy: true,
    });
    return new Response(
      JSON.stringify({
        success: false,
        error: {
          code: 'E-BKP-005',
          message: 'The system is temporarily unavailable for maintenance.',
        },
      }),
      {
        status: 503,
        headers: {
          'Content-Type': 'application/json',
          'Retry-After': params.get('busy_after') ?? '2',
        },
      },
    );
  }
  // THE ROLES SCREEN'S TWO STATES A STATIC FIXTURE CANNOT EXPRESS. A role nobody holds is the only
  // one whose delete control exists, and a create the server refuses is the only way to reach the
  // form's error branch. Both were unreachable by any capture, so the screen's confirmation dialog
  // and its failure text had never been photographed - and a screen nobody has looked at is the
  // screen that carried 32 controls under the target-size floor until tonight.
  // TWO PEOPLE ON ONE ROLE. The case a naive implementation gets wrong twice over: the role drawn
  // once per holder, or the second assignment overwriting the first. The screen has one card per
  // role and a count of who holds it, and this variant is what proves the card is keyed on the role.
  if (
    path === '/api/v1/roles' &&
    params.get('query') === 'two-holders' &&
    (!init?.method || init.method === 'GET')
  ) {
    const base = fixtures['/api/v1/roles'] as { success: boolean; data: Record<string, unknown>[] };
    const data = base.data.map((role) =>
      role.code === 'cashier'
        ? { ...role, user_count: 2, holders: ['سارة محمد', 'حسن محمود'] }
        : role,
    );
    return new Response(JSON.stringify({ success: true, data }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }
  if (
    path === '/api/v1/roles' &&
    params.get('query') === 'deletable' &&
    (!init?.method || init.method === 'GET')
  ) {
    const base = fixtures['/api/v1/roles'] as { success: boolean; data: Record<string, unknown>[] };
    const data = base.data.map((role) =>
      role.code === 'stock_clerk' ? { ...role, user_count: 0, holders: [] } : role,
    );
    return new Response(JSON.stringify({ success: true, data }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }
  // THE REAL PERMISSION LIST, NOT THE FIXTURE'S EIGHT. The default fixture carries eight codes because
  // that is what the screen's states needed; the product ships 54, and a frame of eight rows is a frame of
  // a sample reported as the population - the exact defect the design-guards gate found in its own page
  // list tonight. `?query=all-permissions` answers with every code the shared matrix declares.
  if (path === '/api/v1/permissions' && params.get('query') === 'all-permissions') {
    return new Response(
      JSON.stringify({
        success: true,
        data: Object.keys(PERMISSIONS)
          .sort()
          .map((code) => ({ code })),
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }
  // AN EMPTY PHARMACY, ON THE ROLES PAGE. The roles lane's own variant, because the screen's empty branch
  // is only reachable with an empty answer and the shared plant no longer expresses one: its value is
  // now written into `&fail=` as well as `&plant=`, and a path there is a 500. An empty list is an answer,
  // not a failure, and the failure branch already has a state of its own.
  if (
    path === '/api/v1/users' &&
    params.get('page') === 'roles' &&
    params.get('query') === 'no-people'
  ) {
    return new Response(JSON.stringify({ success: true, data: [] }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }
  // THE ROLES SCREEN'S PEOPLE, SERVED FOR THE ROLES PAGE. `/api/v1/users` is a shared fixture key and
  // the queue owns it for the users screen; this lane's three people live here, keyed by the page that
  // needs them, so the two screens cannot fight over one entry and neither lane has to edit the
  // other's. Two people with roles the dictionary resolves and one who holds nothing - the state a
  // manager meets on the day a cashier starts.
  if (path === '/api/v1/users' && params.get('page') === 'roles') {
    return new Response(
      JSON.stringify({
        success: true,
        data: [
          {
            id: 'u1',
            username: 'sara',
            full_name: 'سارة محمد',
            role: 'cashier',
            phone: null,
            is_active: true,
            created_at: '2026-11-02T09:00:00Z',
            // The union, with its source: one live extra, and one grant the role already covers -
            // the case where the screen says «ممنوحة بالفعل عبر الدور» and keeps the reason.
            // HER ROLE IS THE SAME ROLE THE TABLE BELOW DRAWS. She is a cashier, and the cashier row
            // in this fixture grants sales.create and inventory.count; the first version of this
            // object gave her inventory.add and inventory.adjust as role grants, so section 2 said
            // «من الدور» about a permission section 4 said the role does not have. One screen, two
            // answers to one question, and the frame showed both halves at once.
            permissions: [
              { code: 'sales.create', source: 'role' },
              { code: 'inventory.count', source: 'role' },
              { code: 'inventory.adjust', source: 'grant' },
              { code: 'sales.discount', source: 'grant' },
            ],
          },
          {
            id: 'u2',
            username: 'hassan',
            full_name: 'حسن علي',
            role: 'data_entry',
            phone: null,
            is_active: true,
            created_at: '2026-11-14T11:30:00Z',
            permissions: [{ code: 'inventory.count', source: 'role' }],
          },
          {
            id: 'u3',
            username: 'mona',
            full_name: 'منى إبراهيم',
            role: 'viewer',
            phone: null,
            is_active: false,
            created_at: '2026-12-01T08:15:00Z',
            permissions: [],
          },
        ],
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }
  // THE PERSON AT FULL DENSITY. The roles screen is person-first now, and the density question moved
  // with it: a person who holds every code the matrix declares, which is the state the owner is in and
  // the one a frame of three rows cannot answer. The sources are mixed on purpose - most from the role,
  // two granted - so the frame shows how the badges read at length rather than only in a short list.
  if (path === '/api/v1/users' && params.get('query') === 'all-permissions') {
    const all = Object.keys(PERMISSIONS).sort();
    const granted = new Set(['sales.discount', 'inventory.adjust']);
    return new Response(
      JSON.stringify({
        success: true,
        data: [
          {
            id: 'u1',
            username: 'sara',
            full_name: 'سارة محمد',
            role: 'branch_manager',
            phone: null,
            is_active: true,
            created_at: '2026-11-02T09:00:00Z',
            permissions: all.map((code) => ({
              code,
              source: granted.has(code) ? 'grant' : 'role',
            })),
          },
        ],
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }
  if (path === '/api/v1/users/u1/permissions' && params.get('query') === 'all-permissions') {
    const all = Object.keys(PERMISSIONS).sort();
    const granted = new Set(['sales.discount', 'inventory.adjust']);
    return new Response(
      JSON.stringify({
        success: true,
        data: {
          user_id: 'u1',
          permissions: all.map((code) => ({
            code,
            source: granted.has(code) ? 'grant' : 'role',
          })),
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
          ],
        },
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }
  // THE GRANT THE SERVER REFUSES. A reason that is only whitespace is the request a manager actually
  // sends by accident, and the form has to be able to show the refusal rather than swallow it.
  if (
    path === '/api/v1/users/u1/permissions' &&
    init?.method === 'POST' &&
    params.get('query') === 'grant-fails'
  ) {
    return new Response(
      JSON.stringify({
        success: false,
        error: { code: 'E-GRANT-422', message: 'السبب مطلوب' },
      }),
      { status: 422, headers: { 'Content-Type': 'application/json' } },
    );
  }
  if (
    path === '/api/v1/roles' &&
    init?.method === 'POST' &&
    params.get('query') === 'create-fails'
  ) {
    return new Response(
      JSON.stringify({
        success: false,
        error: { code: 'E-ROLE-409', message: 'الرمز مستخدم بالفعل' },
      }),
      { status: 409, headers: { 'Content-Type': 'application/json' } },
    );
  }
  if (path === '/api/v1/inventory/branches' && VARIANT === 'branches-many') {
    return new Response(
      JSON.stringify({
        success: true,
        data: [
          { id: 'b1', name: 'صيدلية النور', currency_code: 'EGP' },
          { id: 'b2', name: 'فرع وسط البلد', currency_code: 'EGP' },
        ],
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }
  // A WRITE THAT IS STILL OUT, AND THE SECOND PRESS THAT MUST NOT BECOME A SECOND WRITE.
  // `?query=pending-write` holds the mark-read answer back for six seconds and records when the
  // request arrived, how many arrived, and when one was answered - so a frame taken with a start and
  // no end is a frame of a control pressed and not yet answered. The state presses twice, which is
  // the question a disabled button exists to answer: one press is one write.
  if (
    VARIANT === 'pending-write' &&
    (init?.method ?? 'GET').toUpperCase() === 'POST' &&
    (path === '/api/v1/notifications/read-all' ||
      /^\/api\/v1\/notifications\/[^/]+\/read$/.test(path))
  ) {
    const b = document.body;
    b.setAttribute('data-notif-write-start', String(Date.now()));
    b.setAttribute(
      'data-notif-write-posts',
      String(Number(b.getAttribute('data-notif-write-posts') || '0') + 1),
    );
    await new Promise((resolve) => setTimeout(resolve, 6000));
    b.setAttribute('data-notif-write-end', String(Date.now()));
    return new Response(
      JSON.stringify({ success: true, data: { marked: 1, id: 'n1', already_read: false } }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }
  if (path === '/api/v1/notifications/unread-count' && VARIANT === 'empty') {
    return new Response(JSON.stringify({ success: true, data: { unread: 0 } }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }
  if (path === '/api/v1/notifications' && VARIANT === 'empty') {
    return new Response(
      JSON.stringify({
        success: true,
        data: {
          branch_id: 'b1',
          notifications: [],
          pagination: { skip: 0, limit: 20, total: 0 },
        },
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }
  // THE BELL AND THE HEADER COUNT TWO POPULATIONS, and the fixture has to be able to
  // say so. The rail asks for the roll-up (no branch_id); the centre asks for the
  // branch it is showing. One number for both photographs the one-branch case where
  // they cannot disagree - which is the ordinary case, and also the case that hid the
  // defect. With ?query=branches-many (two branches) the branch answers 3 and the
  // roll-up 5, so the screen's account of the difference is a frame, not a claim.
  if (path === '/api/v1/notifications/unread-count' && VARIANT !== 'empty') {
    const asked = new URL(url, 'http://harness.local/').searchParams.get('branch_id');
    const twoBranches = VARIANT === 'branches-many';
    const unread = twoBranches ? (asked ? 3 : 5) : 3;
    return new Response(JSON.stringify({ success: true, data: { branch_id: asked, unread } }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }
  // ?notifications=truncated answers the same rows with a total of 240: the API caps a
  // page at 100, so a centre with more history than a page is the ordinary state of a
  // pharmacy open a month, and the screen has to say what it is not showing rather than
  // present the newest page as the whole list.
  if (path === '/api/v1/notifications' && VARIANT === 'truncated') {
    // THE ROWS ECHO THE SKIP THEY WERE ASKED FOR. Without that, a pager that never sends
    // skip and a pager that sends it look the same in a frame: the fixture would answer the
    // same four rows either way. With it, the row ids say which page the request was for,
    // so an assertion can prove the page turn reached the server rather than the cache.
    const full = fixtures['/api/v1/notifications'] as { data: Record<string, unknown> };
    const asked = new URL(url, 'http://harness.local/').searchParams;
    const skip = Number(asked.get('skip') ?? '0');
    const rows = (full.data.notifications as Record<string, unknown>[]).map((row) => ({
      ...row,
      id: `skip${skip}-${String(row.id)}`,
    }));
    return new Response(
      JSON.stringify({
        success: true,
        data: { ...full.data, notifications: rows, pagination: { skip, limit: 20, total: 240 } },
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }
  // The POS draft, for the two states the cart-persistence work is proved in: a
  // restore whose price moved while the cart sat, and a restore whose line the
  // shelf cannot cover any more. The page runs its REAL restore path against this
  // answer (fetch -> re-price -> banner), so the frame shows the product deciding,
  // not a component handed a finished sentence.
  // THE DRUG-INTERACTION CHECK, ANSWERED WITH ONE ALERT. The POS page calls this when the cart changes and
  // opens its confirm dialog itself when alerts come back (`result.alerts.length > 0`), so the dialog in the
  // frame is the product deciding rather than a component handed an open flag. This route did not exist
  // before 2026-12-19: the most consequential dialog in the product - a pharmacist overriding an interaction
  // warning - had no harness state at all and had never been captured by anything.
  if (path === '/api/v1/pos/ddi-check') {
    // `?ddi=alert` is the state's own selector, like `query`, `range` and `role`: a state that needs the
    // check to come back with an interaction says so here rather than being handed an open dialog.
    const withAlert = params.get('ddi') === 'alert';
    // THE WHOLE ANSWER SHAPE, because a partial one reads as a FAILED check: `check_completed` is what the
    // page tests first, and a fixture without it made the screen say «لم يكتمل فحص التداخلات» while the route
    // answered 200 with one alert. That is the fixture being wrong in a way that produced a plausible screen.
    const alerts = withAlert
      ? [
          {
            interaction_id: 'ix-1',
            severity: 'major',
            medication_a: 'باراسيتامول 500 مجم 20 قرص',
            medication_b: 'وارفارين 5 مجم 30 قرص',
            ingredient_a: 'paracetamol',
            ingredient_b: 'warfarin',
            management: 'راقب زمن البروثرومبين، أو اختر مسكّناً آخر.',
            // THE TYPE IS THE CHECKLIST: these two were missing and the fixture still type-checked
            // only because nothing had asserted the alert's shape.
            clinical_effect: 'زيادة خطر النزيف عند الاستخدام المتزامن.',
            mechanism: 'كلاهما يؤثر على تخثر الدم عبر مسار مختلف.',
            evidence_type: 'label',
            source_section: '4.5',
            source_document_id: 'BNF-2026',
          },
        ]
      : [];
    // THE WHOLE `DdiCheckResult`, FIELD FOR FIELD. A partial answer is not a smaller answer: the page
    // reads `test_warnings`, `source_warnings` and `review_required` as arrays on every render of the
    // verdict row, so a fixture without them threw `Cannot read properties of undefined (reading
    // 'length')` inside PosPage the moment the payment dialog opened, and the whole screen was
    // replaced by the page-boundary card. That is the second time a missing field in this one fixture
    // presented as a product failure; the type is the checklist now, not the fields I happened to
    // remember.
    const body: DdiCheckResultFixture = {
      check_completed: true,
      status: withAlert ? 'interaction_warning' : 'completed_no_approved_interactions',
      has_interactions: withAlert,
      has_warnings: withAlert,
      all_ingredients_identified: true,
      medication_ids: ['m1'],
      mapped_medication_ids: ['m1'],
      ingredient_ids: ['paracetamol', 'warfarin'],
      unidentified: [],
      identified_no_pairs_in_dataset: !withAlert,
      alerts,
      test_warnings: [],
      source_warnings: [],
      review_required: [],
      dataset_id: 'harness-dataset',
      dataset_version: 'harness-2026.12',
      review_basis: 'human_attested',
      review_verified: true,
      dataset_scope: 'basket_only',
      check_hash: 'harness-check',
    };
    // A MARK ON THE PAGE, because a route that answers and a route that is never reached look identical from
    // outside: the screen said "the check did not complete" while nothing recorded whether this fixture ran.
    document.body.setAttribute('data-ddi-check', withAlert ? 'alert' : 'empty');
    // A CHECK THAT IS STILL OUT, WHICH IS A STATE A FRAME CANNOT OTHERWISE PROVE. `?ddiDelay=ms` holds the
    // answer back and records when it was asked for and when it came back, so a state can assert that the
    // frame was taken WHILE the check was outstanding - `data-ddi-end` unset at capture is that proof.
    // Without it a `checking` frame is indistinguishable from a `checked` one that already returned.
    const delayMs = Number(params.get('ddiDelay') || 0);
    if (delayMs > 0) {
      document.body.setAttribute('data-ddi-start', String(Date.now()));
      await new Promise((resolve) => setTimeout(resolve, delayMs));
      document.body.setAttribute('data-ddi-end', String(Date.now()));
    }
    // THE ENVELOPE IS PART OF THE ANSWER. `apiFetch` reads `{ success, data }` and throws E-SYS-001 on
    // anything else, so this route answering its bare result read as a check that FAILED: the screen
    // opened the manager-override dialog on a healthy `completed_no_approved_interactions` answer, and
    // every POS dialog behind Pay (discount approval, returns confirm, payment) closed with it. The
    // route answered 200 and `data-ddi-check` proved it ran - the shape was the defect, not the check.
    return new Response(JSON.stringify({ success: true, data: body }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }
  // THE CUSTOMER SEARCH, ANSWERED IN THE SHAPE THE TILL READS. `searchPosCustomers` unwraps the standard
  // envelope and throws when `success` is false or `data` is undefined (src/lib/api.ts:159), so a bare array
  // here is not a customer list - it is a failed request the panel draws as "no match". That is what the first
  // attempt at this fixture did, and the row stayed NOT MEASURED with the fixture in place: the state could not
  // reach the answer. Two rules came out of it, and they are the same rule twice: the route belongs in this
  // chain rather than inside a variant block (a fixture inside BRANCH_AXIS answers only branch states), and the
  // body belongs in the envelope the client unwraps.
  // ------------------------------- /privacy (plan 4.1) -------------------------------
  //
  // THE PERSON IN THIS FIXTURE HAS A RECORDED ALLERGY, and that is the whole reason it exists: 4.2's
  // decision is that the marker survives an erasure, so a fixture person without one renders a
  // preview that proves nothing about the sentence the screen has to say. The invoice count and the
  // end date are real numbers from the same rules the API reads (5 years from today), so the frame
  // shows a date a reader can check against the retention table on the other tab.
  // THE PERSON THE PRIVACY SCREENS ARE ABOUT, addressed by id the way the customer list opens a
  // record. The name is the long one on purpose: the tab strip has to hold it at 390 without the
  // chip growing a second line, and a short fixture name would never show that.
  if (path === '/api/v1/customers/cus-harness-0007') {
    return new Response(
      JSON.stringify({
        success: true,
        data: {
          id: 'cus-harness-0007',
          name: 'هدى شعبان عبد الرحمن السيد',
          phone: '01001234567',
          loyalty_points: 0,
          is_active: true,
          has_national_id: true,
          has_insurance_number: false,
        },
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }
  // THE SAME PERSON, AFTER THE PRESS. The erasure state has to render a person whose identity is
  // gone - no name, no phone - because that is what the record looks like once erase_subject has
  // run, and a fixture that still carried a name would photograph a preview of a screen that
  // cannot exist.
  if (path === '/api/v1/customers/cus-harness-erased') {
    return new Response(
      JSON.stringify({
        success: true,
        data: {
          id: 'cus-harness-erased',
          name: null,
          phone: null,
          loyalty_points: 0,
          is_active: false,
          has_national_id: false,
          has_insurance_number: false,
        },
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }
  // THE PERSON SEARCH ON THE PRIVACY SCREEN. Until now there was no fixture behind it, so every
  // term answered the generic empty envelope and the results list - the one interaction on the page
  // nobody had photographed - could not be reached at all. The term is read from the request, not
  // from the page's URL, because a fixture that ignores its request answers every search the same
  // and proves nothing about what the screen sent. Below two characters the answer is empty, the
  // same guard the screen applies, and a term that matches nothing returns nothing so the
  // "no such person" line stays reachable.
  if (path === '/api/v1/customers') {
    const term = (new URL(url, window.location.href).searchParams.get('search') ?? '').trim();
    const rows =
      term.length >= 2 && term.includes('هدى')
        ? [
            {
              id: 'cus-harness-0001',
              name: 'هدى شعبان عبد الرحمن السيد',
              phone: '01001234567',
              loyalty_points: 0,
              is_active: true,
            },
          ]
        : [];
    return new Response(JSON.stringify({ success: true, data: rows }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }
  // A PERSON WITH NOTHING ON FILE. The screen has to answer "we hold nothing about you" without
  // reading as a failed load, and no frame had ever shown it.
  if (path === '/api/v1/customers/cus-harness-empty') {
    return new Response(
      JSON.stringify({
        success: true,
        data: {
          id: 'cus-harness-empty',
          name: 'سالم بلا سجلات',
          phone: '01009998888',
          loyalty_points: 0,
          is_active: true,
          has_national_id: false,
          has_insurance_number: false,
        },
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }
  if (path === '/api/v1/privacy/notices') {
    return new Response(
      JSON.stringify({
        success: true,
        data: [
          {
            code: 'pharmacy_privacy_notice',
            version: 1,
            summary: 'إشعار الخصوصية',
            body_ar: 'إشعار الخصوصية',
            body_en: 'Privacy notice',
            effective_from: '2026-12-20',
          },
        ],
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }
  if (path === '/api/v1/privacy/retention') {
    return new Response(
      JSON.stringify({
        success: true,
        data: {
          as_of: '2026-12-30',
          rules: [
            {
              code: 'dispensing_record',
              data_class: 'فواتير ومرتجعات تخص المريض',
              retention_days: 1826,
              basis: 'tax_law_record_keeping',
              legal_question: null,
            },
            {
              code: 'prescription_record',
              data_class: 'الوصفات الطبية',
              retention_days: 731,
              basis: 'pharmacy_recall_and_repeat_check',
              legal_question: null,
            },
            {
              code: 'controlled_substance_record',
              data_class: 'سجل المواد المراقبة',
              retention_days: 3653,
              basis: 'controlled_substance_accountability',
              legal_question: null,
            },
            {
              code: 'subject_identity',
              data_class: 'بيانات الشخص نفسه',
              retention_days: 731,
              basis: 'account_lifetime_then_two_years',
              legal_question: null,
            },
          ],
        },
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }
  if (path.startsWith('/api/v1/subjects/') && path.endsWith('/consents')) {
    return new Response(
      JSON.stringify({
        success: true,
        data: [
          {
            id: 'consent-1',
            purpose: 'processing',
            notice_code: 'pharmacy_privacy_notice',
            notice_version: 1,
            granted_at: '2026-12-20T09:15:00+00:00',
            granted_via: 'counter',
            recorded_by: null,
            evidence_ref: 'توقيع على الإشعار الورقي',
            withdrawn_at: null,
            withdrawal_reason: null,
            live: true,
          },
        ],
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }
  if (path.startsWith('/api/v1/subjects/') && path.endsWith('/erasure/preview')) {
    // The erased person answers the same preview with `already_erased`, which is what the API does:
    // the counts stay, the identity does not.
    const erased = path.includes('cus-harness-erased');
    const empty = path.includes('cus-harness-empty');
    return new Response(
      JSON.stringify({
        success: true,
        data: {
          subject_token: 'a1b2c3d4e5f60718293a4b5c6d7e8f90',
          already_erased: erased,
          anonymised_at: erased ? '2026-12-30T02:10:00+00:00' : null,
          will_scrub: [
            { field: 'full_name', present: true },
            { field: 'phone', present: true },
            { field: 'address_line', present: true },
            { field: 'national_id', present: true },
            { field: 'insurance_number', present: false },
            { field: 'notes', present: false },
          ],
          will_keep: empty
            ? []
            : [
                {
                  code: 'dispensing_record',
                  data_class: 'فواتير ومرتجعات تخص المريض',
                  rows: 7,
                  basis: 'tax_law_record_keeping',
                  retention_until: '2031-12-30',
                  legal_question: null,
                },
                {
                  code: 'prescription_record',
                  data_class: 'الوصفات الطبية',
                  rows: 2,
                  basis: 'pharmacy_recall_and_repeat_check',
                  retention_until: '2028-12-29',
                  legal_question: null,
                },
              ],
          accounts_closed: empty ? 0 : 1,
          clinical_flags: empty
            ? { kept_as_warning: 0, detail_cleared: 0, marker: {} }
            : {
                kept_as_warning: 1,
                detail_cleared: 1,
                marker: { allergy: 'حساسية مسجَّلة — هوية مسحوبة' },
              },
          legal_basis: 'tax_law_record_keeping',
          legal_question: null,
          retention_until: '2031-12-30',
          as_of: '2026-12-30',
        },
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }
  if (path.startsWith('/api/v1/subjects/') && path.endsWith('/erasure')) {
    // THE ERASED PERSON HAS ONE ROW, and it is completed - the only state the API writes. A fixture
    // with an empty log would make the erased frame claim an erasure nothing recorded.
    const erasedLog = path.includes('cus-harness-erased')
      ? [
          {
            id: 'er-1',
            received_at: '2026-12-30T02:10:00+00:00',
            channel: 'in_person',
            reference: null,
            note: null,
            status: 'completed',
            completed_at: '2026-12-30T02:10:00+00:00',
          },
        ]
      : [];
    return new Response(
      JSON.stringify({ success: true, data: { requests: erasedLog, events: [] } }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }

  if (path === '/api/v1/pos/customers') {
    // THE TERM COMES FROM THE REQUEST, NOT FROM THE PAGE. `params` is the harness page's own URL - the selector
    // a state is opened with - and reading it here made every search answer the same: the first version of this
    // route answered `{"success":true,"data":[]}` to every term, because `search` was never in the page's URL.
    // A fixture that ignores its request looks wired and proves nothing about what the screen sent.
    // Below two characters the answer is empty, because the till itself does not ask before then and a fixture
    // that answers anyway hides the day that guard breaks.
    const term = (new URL(url, window.location.href).searchParams.get('search') ?? '').trim();
    // A SEARCH THAT MATCHES NOTHING RETURNS NOTHING. The first version answered every term with the same
    // customer, which made the sheet's "no such customer" line unreachable and hid the day a real search
    // stops filtering.
    const rows =
      term.length >= 2 && term.includes('أحمد')
        ? [
            {
              id: 'cus-harness-0001',
              name: 'أحمد فتحي',
              phone: '01001234567',
              loyalty_points: 240,
              // Two different balances on purpose: the panel leads with what this branch can collect and shows
              // the cross-branch figure beside it, and equal numbers make that second line never draw.
              balance: '0.00',
              owed_all_branches: '128.50',
              // Credit terms present, so the on-account control the panel gates on `credit_limit` is on screen.
              credit_limit: '500.00',
            },
          ]
        : [];
    return new Response(JSON.stringify({ success: true, data: rows }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }
  if (path === '/api/v1/pos/draft') {
    const mode = params.get('cart');
    if (mode === 'draft-price' || mode === 'draft-stock') {
      const nowMs = Date.now();
      const savedAt = new Date(nowMs - 40 * 60 * 1000).toISOString();
      const draftLine = (id: string, name: string, price: string, qty: string) => ({
        medicationId: id,
        packagingId: 'p1',
        quantity: qty,
        name,
        shelfLocation: 'A-3',
        levels: [
          {
            id: 'p1',
            level: 1,
            name_ar: 'علبة',
            selling_price: price,
            is_default_sale: true,
            smallest_unit_factor: '1',
          },
        ],
        unitName: 'علبة',
        unitPrice: price,
        requiresPrescription: false,
        controlled: false,
        prescriptionItemId: null,
        prescriptionRemainingHint: null,
      });
      const lines = [
        draftLine('m1', 'باراسيتامول 500 مجم 20 قرص', '12.00', '1'),
        draftLine('m2', 'أموكسيسيلين 500 مجم', '35.00', '2'),
      ];
      const priceDiff = [
        {
          index: 0,
          medication_id: 'm1',
          packaging_id: 'p1',
          name: 'باراسيتامول 500 مجم 20 قرص',
          old_price: '12.00',
          new_price: '14.50',
          price_changed: true,
          available_units: '12',
          requested_qty: '1',
          out_of_stock: false,
          unavailable: false,
          reason: null,
        },
        {
          index: 1,
          medication_id: 'm2',
          packaging_id: 'p1',
          name: 'أموكسيسيلين 500 مجم',
          old_price: '35.00',
          new_price: '35.00',
          price_changed: false,
          available_units: '0',
          requested_qty: '2',
          out_of_stock: mode === 'draft-stock',
          unavailable: false,
          reason: mode === 'draft-stock' ? 'insufficient_stock' : null,
        },
      ];
      return new Response(
        JSON.stringify({
          success: true,
          data: {
            draft: {
              id: 'draft-1',
              branch_id: 'b1',
              till_id: 't1',
              cashier_id: 'u1',
              cashier_name: 'مصطفى',
              cart: { lines },
              line_count: lines.length,
              currency_code: 'EGP',
              last_modified_at: savedAt,
              expires_at: new Date(nowMs + 11 * 60 * 60 * 1000).toISOString(),
            },
            lines,
            diff: priceDiff,
            expired: false,
            till_id: 't1',
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    }
    if (mode === 'draft-expired') {
      return new Response(
        JSON.stringify({
          success: true,
          data: { draft: null, lines: [], diff: [], expired: true, till_id: 't1' },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    }
  }

  // THE VARIANCE SCREEN'S THREE UNSEEN STATES (rounds 5-8 of the review): the list
  // loading, the list failing, and the pagination boundary. They are answered here rather
  // than in the fixture table because each one depends on the REQUEST - a delay, a status,
  // or the skip/limit the pager asked for - and a fixed table can only ever show one page.
  // A settings read that has not come back: the page's own loading state, which no other
  // variant can show because every fixture answers at once.
  // THE COMPLIANCE BANNER'S THREE UNREADABLE CASES, which the component used to answer with one
  // `return null` and which therefore could not be photographed: a state that renders nothing
  // photographs as a broken capture, not as a defect. Each mode answers its own way and everything
  // else falls through to the fixture table below.
  // THE HEALTH PAGE'S TWO FAILURE OUTPUTS, which the page does have and which no state had ever
  // photographed: a spinner while the read is out, and the error line with its refresh button.
  if (path === '/api/v1/system/operational-health') {
    const mode = params.get('query');
    if (mode === 'health-loading') {
      await new Promise((r) => setTimeout(r, 120_000));
    }
    if (mode === 'health-error') {
      return new Response(
        JSON.stringify({ success: false, error: { code: 'E-SYS-001', message: 'boom' } }),
        { status: 500, headers: { 'Content-Type': 'application/json' } },
      );
    }
  }
  if (path === '/api/v1/compliance/services') {
    const mode = params.get('query');
    if (mode === 'compliance-services-loading') {
      await new Promise((r) => setTimeout(r, 120_000));
    }
    if (mode === 'compliance-services-error') {
      return new Response(
        JSON.stringify({ success: false, error: { code: 'E-SYS-001', message: 'boom' } }),
        { status: 500, headers: { 'Content-Type': 'application/json' } },
      );
    }
    if (mode === 'compliance-services-absent') {
      return new Response(JSON.stringify({ success: true, data: null }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
  }
  // THE HEALTH PAGE'S ATTENTION LIST, WHICH NO STATE HAD EVER SHOT WITH A VERDICT IN IT. That list is
  // the only place a verdict's code, its context and its sentence render, so the one screen that says
  // why the device is not well had never been photographed saying it. This variant answers four
  // verdicts - two carrying numbers in `context`, one carrying a code in `detail`, one carrying
  // neither - and leaves every other section as the fixture has it.
  if (path === '/api/v1/system/operational-health' && params.get('query') === 'health-verdicts') {
    const health = fixtures['/api/v1/system/operational-health'] as {
      success: boolean;
      data: Record<string, unknown>;
    };
    fixtures['/api/v1/system/operational-health'] = {
      success: true,
      data: {
        ...health.data,
        overall: 'critical',
        verdicts: [
          {
            code: 'ereceipt_stalled',
            severity: 'critical',
            detail: null,
            context: { pending: 5, oldest_minutes: 120 },
          },
          {
            code: 'external_operations_failed',
            severity: 'warning',
            detail: null,
            context: { failed: 3 },
          },
          { code: 'printer_unreachable', severity: 'warning', detail: 'printer_connect_failed' },
          { code: 'backup_never_run', severity: 'critical', detail: null },
        ],
      },
    };
  }
  // THE CODES THE HEALTH PAGE USED TO PRINT RAW, and the English sentence it printed on an Arabic
  // screen. This answers production's own shapes: a `database_ahead_of_code` reason, a dotted audit
  // action, three failed external operations with none pending, and the two service details exactly as
  // `operational_health.py` builds them - English prose - so the frame shows what a pharmacist would
  // have met rather than the Arabic the fixture had been substituting.
  if (path === '/api/v1/system/operational-health' && params.get('query') === 'health-codes') {
    const health = fixtures['/api/v1/system/operational-health'] as {
      success: boolean;
      data: Record<string, unknown>;
    };
    const data = health.data;
    const external = data.external_operations as Record<string, unknown>;
    const ereceipt = external.ereceipt as Record<string, unknown>;
    fixtures['/api/v1/system/operational-health'] = {
      success: true,
      data: {
        ...data,
        database: {
          ...(data.database as Record<string, unknown>),
          status: 'unavailable',
          reason: 'database_ahead_of_code',
        },
        services: {
          eta: {
            mode: 'simulator',
            state: 'ready',
            fail_closed_active: false,
            detail: 'Real ETA credentials are configured.',
          },
          eda: {
            mode: 'simulator',
            state: 'ready',
            fail_closed_active: false,
            detail: 'The EDA reporting channel is configured.',
          },
        },
        external_operations: {
          ...external,
          total_pending: 0,
          total_failed: 3,
          ereceipt: { ...ereceipt, pending: 0, failed: 3 },
        },
        recent_errors: [
          {
            at: '2026-12-19T18:02:00Z',
            action: 'ereceipt.failed',
            entity_type: 'invoice',
            message: 'تعذّر إرسال الإيصال إلى مصلحة الضرائب',
          },
        ],
      },
    };
  }
  if (path === '/api/v1/branches/b1/settings' && params.get('query') === 'settings-loading') {
    await new Promise((r) => setTimeout(r, 120_000));
  }
  if (path === '/api/v1/reports/inventory/oversell/lines') {
    const mode = params.get('query');
    if (mode === 'oversell-loading') {
      await new Promise((r) => setTimeout(r, 120_000));
    }
    if (mode === 'oversell-error') {
      return new Response(
        JSON.stringify({ success: false, error: { code: 'E-SYS-001', message: 'boom' } }),
        { status: 500, headers: { 'Content-Type': 'application/json' } },
      );
    }
    if (
      (mode as string) !== 'oversell-many' &&
      (mode as string) !== 'oversell-nomoney-many' &&
      (mode as string) !== 'oversell-all' &&
      (mode as string) !== 'oversell-rounding' &&
      mode !== 'oversell-loading' &&
      mode !== 'oversell-error'
    ) {
      return new Response(JSON.stringify(oversellPayload(mode !== 'oversell-nomoney')), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (
      (mode as string) === 'oversell-many' ||
      (mode as string) === 'oversell-nomoney-many' ||
      (mode as string) === 'oversell-all'
    ) {
      // 26 rows so the pager is reviewed at its own boundary: page one holds 25 and the
      // second page holds the rest. A fixture that answered the whole set to one page would
      // photograph a screen that cannot exist.
      const asked = new URLSearchParams(url.split('?')[1] ?? '');
      const skip = Number(asked.get('skip') ?? 0);
      // THE WHOLE SET ON ONE PAGE, so the summary-equals-its-cells half of the assertion can run at all:
      // every other money state pages 26 rows 25 at a time, so `coversAll` has always been false and the
      // total half has never executed.
      const limit = (mode as string) === 'oversell-all' ? 26 : Number(asked.get('limit') ?? 25);
      // THE MONEY IS RECOMPUTED WITH THE QUANTITIES, because a row whose shortfall changes and whose
      // value does not is a row the API cannot produce and a column that lies. The first version of this
      // fixture cycled three template rows and overwrote the counts only, so nine rows printed 708.00
      // against remainders of 6, 2, 5, 1, 4, 0 and 3, and a seat read the column as broken - it was, in
      // the evidence. `outstanding_value = outstanding x unit_cost` is the product's own rule (the item
      // builder in inventory_service.py), so the fixture computes it the same way.
      // THE FIXTURE MULTIPLIES THE WAY THE PRODUCT DOES, OR IT PROVES NOTHING ABOUT THE PRODUCT.
      // `(outstanding * unit_cost).toFixed(2)` is a third rounding convention: toFixed rounds a binary
      // float, and 4.165 is stored as 4.16499999..., so the fixture printed 4.16 while the API's rule
      // (and the reader's own multiplication) is half up at 4.17. A fixture that rounds differently
      // from the product photographs a screen the product cannot produce - and it would have hidden
      // the very row this fixture now carries. The product is taken as an exact integer product and
      // rounded once, half up, which is the rule inventory_service._piasters applies.
      const moneyProduct = (qty: string, unitCost: string): string => {
        const parts = (v: string) => {
          const [i, f = ''] = v.split('.');
          return { v: BigInt(i + f), e: f.length };
        };
        const a = parts(qty);
        const b = parts(unitCost);
        const negative = a.v < 0n !== b.v < 0n;
        const abs = (n: bigint) => (n < 0n ? -n : n);
        let v = abs(a.v) * abs(b.v);
        const scale = a.e + b.e;
        if (scale > 2) {
          const f = 10n ** BigInt(scale - 2);
          const q = v / f;
          const r = v % f;
          v = r * 2n >= f ? q + 1n : q;
        } else {
          v = v * 10n ** BigInt(2 - scale);
        }
        const sign = negative ? '-' : '';
        return sign + (v / 100n).toString() + '.' + (v % 100n).toString().padStart(2, '0');
      };
      // TEN ROWS AT 4.1650 - the one price the two conventions disagree on, ten times, so the
      // difference is a visible column and a visible total rather than a piaster nobody can see.
      // 10 x 4.165 is 41.65: rounded per row half away from zero it is 41.70, rounded by toFixed it
      // is 4.16 a row and 41.60 under a 41.70 total - which is the defect, photographed.
      if ((mode as string) === 'oversell-rounding') {
        const cellNew = moneyProduct('1.000', '4.1650');
        const cellOld = (1 * Number('4.1650')).toFixed(2);
        const cell = OLD_ARITH ? cellOld : cellNew;
        const rows10 = Array.from({ length: 10 }, (_, i) => ({
          ...OVERSELL_ROWS[0]!,
          variance_id: `ov-round-${i}`,
          invoice_number: `INV-20261218-${String(5000 + i)}`,
          shortfall: '1.000',
          shortfall_returned: '0.000',
          outstanding: '1.000',
          unit_cost: '4.1650',
          unit_cost_source: 'branch_last_batch',
          shortfall_value: cell,
          outstanding_value: cell,
        }));
        const totalOld = (10 * Number((1 * 4.165).toFixed(2))).toFixed(2);
        const totalNew = rows10.reduce((n, r) => n + Number(r.outstanding_value), 0).toFixed(2);
        return new Response(
          JSON.stringify({
            success: true,
            data: {
              branch_id: 'b1',
              date_from: '2026-11-20',
              date_to: '2026-12-18',
              q: null,
              skip: 0,
              limit: 25,
              line_count: 10,
              shortfall_quantity: '10.000',
              returned_quantity: '0.000',
              outstanding_quantity: '10.000',
              value: (10 * Number(cell)).toFixed(2),
              outstanding_value: OLD_ARITH ? totalOld : totalNew,
              items: rows10,
            },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      const many = Array.from({ length: 26 }, (_, i) => {
        const base = BASELINE_FIXTURE
          ? OVERSELL_ROWS.filter((r) => r.variance_id !== 'ov4')
          : OVERSELL_ROWS;
        const template = base[i % base.length]!;
        const shortfall = (i % 7) + 1;
        const returned = i % 3 === 0 ? 1 : 0;
        const outstanding = shortfall - returned;
        return {
          ...template,
          variance_id: `ov-many-${i}`,
          invoice_number: `INV-20261218-${String(4000 + i)}`,
          shortfall: `${shortfall}.000`,
          shortfall_returned: `${returned}.000`,
          outstanding: `${outstanding}.000`,
          shortfall_value: moneyProduct(`${shortfall}.000`, template.unit_cost),
          outstanding_value: moneyProduct(`${outstanding}.000`, template.unit_cost),
        };
      });
      const nomoney = (mode as string) === 'oversell-nomoney-many';
      const strip = (r: Record<string, unknown>) => {
        if (!nomoney) return r;
        const { unit_cost, shortfall_value, outstanding_value, ...rest } = r;
        void unit_cost;
        void shortfall_value;
        void outstanding_value;
        return rest;
      };
      const page = many.slice(skip, skip + limit).map(strip);
      return new Response(
        JSON.stringify({
          success: true,
          data: {
            branch_id: 'b1',
            date_from: '2026-11-20',
            date_to: '2026-12-18',
            q: null,
            skip,
            limit,
            line_count: many.length,
            shortfall_quantity: many.reduce((n, r) => n + Number(r.shortfall), 0).toFixed(3),
            returned_quantity: many
              .reduce((n, r) => n + Number(r.shortfall_returned), 0)
              .toFixed(3),
            outstanding_quantity: many.reduce((n, r) => n + Number(r.outstanding), 0).toFixed(3),
            // THE TOTALS ARE THE SUM OF THE CELLS ABOVE THEM. These two were typed in - 3000.00 and
            // 2800.00 - against rows whose own values came from a different template, so the summary
            // was a number nobody could reproduce from the screen. A total that cannot be re-added is
            // worse than no total: it looks like evidence.
            ...(nomoney
              ? {}
              : {
                  value: many.reduce((n, r) => n + Number(r.shortfall_value), 0).toFixed(2),
                  outstanding_value: many
                    .reduce((n, r) => n + Number(r.outstanding_value), 0)
                    .toFixed(2),
                  // THE SAME SET THE TOTAL COVERS. A page-scoped count under a set-wide total is how
                  // page two printed a total with no caveat: the uncosted rows were not on it.
                  uncosted_units: many
                    .filter((r) => r.unit_cost_source === 'none')
                    .reduce((n, r) => n + Number(r.outstanding), 0)
                    .toFixed(3),
                }),
            items: page,
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    }
  }

  // TWO SHAPES ON ONE PATH, AND THE PATH ANSWERS THE ONE THAT WAS ASKED FOR.
  // getZReport(branchId) asks for the branch's day (DayZReport: cash_in_session.total, …) and
  // getTillZReport(branchId, tillId) asks for one counter's (TillZReport: till, day, sessions).
  // A fixture keyed by path answered one of them to both callers, and the page that got the
  // other shape threw during render - measured on the licence lane: CashierPage read `.total`
  // off `cash_in_session` and the whole page rendered zero text nodes. The server sends the
  // counter's shape only when a till_id is asked for, so this does the same: a request with no
  // till_id falls through to the fixtures (null), which is what the page's own empty state is
  // written for, and a request with one gets the counter's report below.
  if (
    path === '/api/v1/cashier/z-report' &&
    new URLSearchParams(url.split('?')[1] ?? '').get('till_id')
  ) {
    (window as unknown as { __requests: unknown[] }).__requests ??= [];
    (window as unknown as { __requests: unknown[] }).__requests.push({ path, status: 200 });
    // ONE DAY, ONE DRAWER, ONE EXPECTED FIGURE. The counter's day and the open session describe the same
    // drawer on a single-shift day, so their expected figures must be the same number. This is the check
    // that would have caught the fixture that showed 4,145.50 beside 1,610.00.
    if (!sameMoney(sumMoney('expected_cash'), SESSION_SUMMARY_EXPECTED)) {
      contradictions.push(
        `till day expected ${sumMoney('expected_cash')} against session summary expected ${SESSION_SUMMARY_EXPECTED}`,
      );
    }
    return new Response(
      JSON.stringify({
        success: true,
        data: {
          till: { id: 't1', code: 'T1', label: 'كاشير 1' },
          day: '2026-12-16',
          sessions: DAY_SESSION_ROWS,
          session_count: DAY_SESSION_ROWS.length,
          cash_total: sumMoney('cash_total'),
          card_total: sumMoney('card_total'),
          // EVERY TOTAL IS A SUM OF THE ROWS ABOVE, never a second set of typed figures. This block
          // used to carry its own day (cash in 1,100, cash out 150, expected 4,145.50) beside rows
          // that said something else, and the screen printed both as if they were one day.
          cash_in_total: sumMoney('cash_in'),
          cash_out_total: sumMoney('cash_out'),
          // THE PART OF cash_out_total THAT WENT TO A SUPPLIER, AND THE FIELD THE Z CARD READS FIRST.
          // The API sends it (cashier_service.py:1453) and the type declares it required (api.ts:2670),
          // and this stub did not - so the Z card threw on `report.supplier_payments.total`, the page
          // rendered its error boundary, and check:receipt-print reported ".till-z-print is not in the
          // document". Measured 24 Dec: the page's own console said "Cannot read properties of
          // undefined (reading 'total')". A stub missing a required field is not a smaller fixture, it
          // is a fixture that measures the error boundary instead of the screen.
          supplier_payments: {
            count: 1,
            total: sumMoney('cash_out'),
            suppliers: [
              { supplier_id: 'sup1', name: 'شركة النيل', count: 1, total: sumMoney('cash_out') },
            ],
          },
          opening_float_total: sumMoney('opening_float'),
          cash_expenses_total: sumMoney('cash_expenses'),
          // THE IDENTITY'S OWN RESULT, not a typed total: 500.00 + 2,845.50 - 150.00 + 1,100.00
          // - 150.00 = 4,145.50. It carried 3,610.50 beside terms that reach 4,145.50, and a
          // fixture that asserts a total its own components do not produce is a fixture a card
          // cannot be checked against. `drawerIdentity` prints the computed figure now, so the two
          // agree by construction; this value is what the server would send for these terms.
          // The row's own expected figure, summed. 500.00 + 1,240.00 - 180.00 + 100.00 - 50.00.
          expected_cash: sumMoney('expected_cash'),
          counted_cash: sumMoney('counted_cash'),
          unattributed_sessions: 0,
        },
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }

  // THE REPORTS ENDPOINTS ANSWER THE QUERY THEY WERE ASKED (18 Dec 2026). The fixed
  // payloads these replace made a one-day filter stand beside a sixteen-day chart, and a
  // review read that as a product defect. Every figure now comes from the requested
  // date_from/date_to/granularity, from the same generator the arithmetic test reads, so
  // a frame and a test cannot disagree about what the numbers are.
  //
  // ?query= selects the state: empty (a branch with no trade in the window), heavy (20 top
  // items, one name over 60 characters), error (a 500, which is the page's own error
  // treatment), loading (a request that never answers).
  // TWO SHAPES ON ONE PATH, AND THE BRANCH SHAPE IS THE ONE THE CASHIER PAGE READS.
  // `getZReport` asks for the branch's day (DayZReport: cash_in_session.total, …) and `getTillZReport`
  // asks for one counter's (TillZReport: till, day, sessions). A single fixture keyed by path answered
  // the counter's shape to the cashier page, which read `.total` off it and threw - the whole page
  // rendered 0 text nodes, measured, exception "Cannot read properties of undefined (reading 'total')"
  // in CashierPage. The counter's shape is served only when a till_id is asked for, which is the only
  // time the server sends it; without one the answer is null, which is what it was before the fixture
  // existed and what the page's own empty state is written for.
  // TWO SHAPES ON ONE PATH, AND THE HARNESS WAS ANSWERING BOTH WITH ONE OF THEM.
  // `getZReport(branchId)` asks for the branch's day and reads DayZReport (cash_in_session.total, …);
  // `getTillZReport(branchId, tillId)` asks for one counter's and reads TillZReport (till, day,
  // sessions). The harness fixture is keyed by path, so it answered the counter's shape to the cashier
  // page, which read `.total` off `cash_in_session` and threw - measured: the page rendered 0 text
  // nodes, exception "Cannot read properties of undefined (reading 'total')" in CashierPage. Before
  // that fixture existed the branch query got null and the page rendered its own empty state (54 text
  // nodes at 1440), so a fixture that answered the wrong shape took content away rather than adding it.
  //
  // The server sends the counter's shape only when a till_id is asked for. So: no till_id -> the
  // branch's day, with figures that add up; till_id -> the fixture, which is the counter's shape.
  if (
    path === '/api/v1/cashier/z-report' &&
    !new URLSearchParams(url.split('?')[1] ?? '').get('till_id')
  ) {
    const zero = { count: 0, total: '0.00' };
    // THE MORNING AFTER THE CLOSE (part 3's exit condition). `query=announced` is the same day with
    // one invoice cancelled after its drawer closed: a 30.00 cash sale stops being a COMPLETED sale,
    // so the completed figure and the cash bucket fall by 30.00, the invoice count falls by one, and
    // the two figures the API carries to explain that - `total_sales_as_announced` and `settlements`
    // - are the ones this state exists to make visible. Without this state the screen that shows
    // them has no frame, and a field nobody can photograph is a field nobody has read.
    const announced = params.get('query') === 'announced';
    const cancelled = 30;
    const drop = (value: string) => (Number(value) - cancelled).toFixed(2);
    return new Response(
      JSON.stringify({
        success: true,
        data: {
          date: '2026-12-16',
          sessions: DAY_SESSION_ROWS,
          session_count: DAY_SESSION_ROWS.length,
          // GROSS, on the same basis as the planted day above: the counter's tile is NET cash and the
          // chain subtracts the day's refunds from the sum of the buckets, so each bucket is its net
          // plus the refunds taken out of it. Read the other way this payload printed a gross of
          // 5,100.00 over a net of 5,000.00 and the screen said so in its own warning.
          cash_in_session: {
            count: announced ? 3 : 4,
            total: announced
              ? drop((Number(sumMoney('cash_total')) + Number(REFUNDS_CASH)).toFixed(2))
              : (Number(sumMoney('cash_total')) + Number(REFUNDS_CASH)).toFixed(2),
          },
          card_in_session: {
            count: 2,
            total: (Number(sumMoney('card_total')) + Number(REFUNDS_CARD)).toFixed(2),
          },
          cash_outside_sessions: zero,
          card_outside_sessions: zero,
          invoice_count: announced ? 5 : 6,
          // gross = the buckets above; net = gross - refunds, which is the counter's net tiles exactly.
          total_sales: (() => {
            const gross = (
              Number(sumMoney('cash_total')) +
              Number(sumMoney('card_total')) +
              Number(BRANCH_REFUNDS)
            ).toFixed(2);
            return announced ? drop(gross) : gross;
          })(),
          // THE TWO FIGURES THAT EXPLAIN A CANCELLATION, and the reason this state exists: the
          // announced total does NOT move when an invoice is cancelled after the close, and the
          // settlement is the document that names the change.
          total_sales_as_announced: (
            Number(sumMoney('cash_total')) +
            Number(sumMoney('card_total')) +
            Number(BRANCH_REFUNDS)
          ).toFixed(2),
          settlements: announced ? { count: 1, total: '-30.00' } : zero,
          refunds_cash: { count: 1, total: REFUNDS_CASH },
          refunds_card: { count: 1, total: REFUNDS_CARD },
          refunds_store_credit: zero,
          refunds_debt_relief: zero,
          credit_sales: zero,
          store_credit_sales: zero,
          collections_cash: zero,
          collections_card: zero,
          total_refunds: BRANCH_REFUNDS,
          net_total_sales: (() => {
            const net = (Number(sumMoney('cash_total')) + Number(sumMoney('card_total'))).toFixed(
              2,
            );
            return announced ? drop(net) : net;
          })(),
          // THE SAME DERIVATION AS THE PLANTED DAY. This was a typed 150.00 beside session rows whose
          // cash expenses sum to 180.00, so the branch card printed 150.00 over the point card's 180.00
          // for the same day - a seat read it as the guard failing, and the guard was simply absent from
          // this payload while the planted one carried it.
          expenses_cash: { count: 1, total: sumMoney('cash_expenses') },
          expenses_card: zero,
          expenses_bank_transfer: zero,
          total_expenses: sumMoney('cash_expenses'),
          // DERIVED FROM THE ROWS, LIKE EVERY OTHER AGGREGATE HERE. 1,100.00 was a leftover from the
          // pre-derivation payload: the session's own cash-in is 100.00, and the shift card and the
          // point card both printed that, so the branch card said an order of magnitude more about the
          // same day. Two tiles survived the derivation - this and the expenses - and a payload that is
          // derived in most places is more dangerous than one derived nowhere, because the derived part
          // makes the rest look checked.
          // THE COUNT COMES FROM THE SAME ROWS AS THE AMOUNT. These carried a typed count of 0 beside a
          // total of 50.00, so the branch card said fifty pounds left the drawer and nothing moved, on
          // the same screen where the shift card said one movement. A count beside an amount is an
          // assertion about that amount.
          drawer_cash_in: {
            count: Number(SESSION_SUMMARY.cash_in_count),
            total: sumMoney('cash_in'),
          },
          drawer_cash_out: {
            count: Number(SESSION_SUMMARY.cash_out_count),
            total: sumMoney('cash_out'),
          },
        },
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }

  // ------------------------------- النواقص (shortages) -------------------------------
  // The list answers with the kind and the status the page asked for, so one fixture set draws both
  // tabs and the status filter instead of the screen photographing the pharmacy tab under the market
  // tab's name. `?query=` selects the state, the same way the reports pages select theirs. Matched
  // EXACTLY and placed before the generic fixture lookup, so emptying the list cannot also empty the
  // branch picker, and a fixture registered for this path is the one that answers.
  if (path === '/api/v1/shortages') {
    const asked = new URLSearchParams(url.split('?')[1] ?? '');
    const state = params.get('query') ?? 'rows';
    const json = (body: unknown) =>
      new Response(JSON.stringify(body), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    if ((init?.method ?? 'GET').toUpperCase() === 'GET') {
      if (state === 'loading') await new Promise((r) => setTimeout(r, 120_000));
      if (state === 'error') {
        return new Response(
          JSON.stringify({ success: false, error: { code: 'E-SYS-001', message: 'boom' } }),
          { status: 500, headers: { 'Content-Type': 'application/json' } },
        );
      }
      const kind = asked.get('kind') === 'market' ? 'market' : 'pharmacy';
      const status = asked.get('status') ?? '';
      let items: ShortageItem[] = kind === 'market' ? marketRows : pharmacyRows;
      if (status) items = items.filter((r) => r.status === status);
      // The API blanks the customer's name and phone for a caller without inventory.edit
      // (shortages.py list_shortages redact_pii). A fixture that always carries them would let a
      // capture of the cashier's screen claim the till shows phone numbers it never receives.
      const role = params.get('role') ?? 'super_admin';
      const canSeePii = ['super_admin', 'branch_manager', 'pharmacist'].includes(role);
      if (!canSeePii) {
        items = items.map((r) => ({ ...r, customer_name: null, customer_phone: null }));
      }
      // 'filtered' is the same empty answer as 'empty'; what separates them is the page's own
      // status filter, which the driver below sets. A state that only changed the fixture would
      // photograph the unfiltered empty state under the filtered state's name.
      if (state === 'empty' || state === 'filtered') items = [];
      // THE WINDOW STATE. The page asks for 100 and the API answers with the whole count; a list of 100
      // with 240 behind it is the shape that says nothing unless the screen says it. The rows are
      // generated from one template so the count is the only thing this fixture is about.
      let total = items.length;
      if (state === 'many') {
        items = Array.from({ length: 100 }, (_, i) => ({
          ...(kind === 'market'
            ? marketRows[i % marketRows.length]!
            : pharmacyRows[i % pharmacyRows.length]!),
          id: `many-${i}`,
          name_text: `${pharmacyRows[i % pharmacyRows.length]!.name_text} ${i + 1}`,
        }));
        total = 240;
      }
      return json({ success: true, data: { items, total } });
    }
    // THE WRITE PATHS FAIL TOO. A screen that can add and can order has two writes whose refusal
    // nobody has photographed; `?query=create-fails` answers the add with the API's envelope.
    if (state === 'create-fails') {
      return new Response(
        JSON.stringify({
          success: false,
          error: { code: 'E-SH-409', message: 'هذا الصنف مسجّل في النواقص بالفعل.' },
        }),
        { status: 409, headers: { 'Content-Type': 'application/json' } },
      );
    }
    return json({ success: true, data: { id: 'sh-new' } });
  }
  if (path === '/api/v1/shortages/bulk') {
    const state = params.get('query') ?? '';
    if (state === 'bulk-fails') {
      return new Response(
        JSON.stringify({
          success: false,
          error: { code: 'E-SH-410', message: 'تعذّر تثبيت الطلب: المورّد غير متاح.' },
        }),
        { status: 409, headers: { 'Content-Type': 'application/json' } },
      );
    }
    return new Response(JSON.stringify({ success: true, data: { updated: 1 } }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }
  // ------------------------------- the catalogue sheet (20 Dec 2026) -------------------------------
  // THE OWNER ASKED FOR THE CATALOGUE AS A SHEET. This fixture is the sheet's own data, not the POS's
  // five products: a grid needs rows enough to fill a screen, a shelf slot to fill its shelf column, the
  // packaging level its price cell writes against, and the awkward rows (no Arabic name, no price, no
  // ingredient, an inactive product, a name long enough to wrap) that a dense grid is judged on.
  //
  // THE WRITES ARE REMEMBERED. A save that answers success and then re-fetches the original row would
  // photograph a cell reverting, which reads as a failed save; so the PATCH/POST handlers keep their
  // value and the GET applies it. That makes the saved state a frame of the real round trip.
  if (params.get('page') === 'catalog') {
    const method = (init?.method ?? 'GET').toUpperCase();
    const store = window as unknown as { __catalogPatched?: Map<string, string> };
    const patched: Map<string, string> =
      store.__catalogPatched ?? (store.__catalogPatched = new Map());
    const medPatch = /^\/api\/v1\/medications\/([^/]+)$/.exec(path);
    const pricePost = /^\/api\/v1\/catalog\/packaging\/([^/]+)\/prices$/.exec(path);
    if (method === 'PATCH' && medPatch) {
      const body = JSON.parse(String(init?.body ?? '{}')) as Record<string, string>;
      if (params.get('open') === 'grid-edit-refused') {
        return json(
          {
            success: false,
            error: { code: 'E-CAT-002', message: 'الاسم العربي مستخدم لصنف آخر.' },
          },
          422,
        );
      }
      for (const [field, value] of Object.entries(body))
        patched.set(`${medPatch[1]}:${field}`, value);
      return json({ success: true, data: { id: medPatch[1] } });
    }
    if (method === 'POST' && pricePost) {
      const body = JSON.parse(String(init?.body ?? '{}')) as Record<string, string>;
      if (params.get('open') === 'grid-edit-server-refused') {
        // A REAL ENVELOPE FROM THE SERVER, WITH A SENTENCE ONLY THE SERVER COULD WRITE. The client's own
        // price rule cannot know the purchase price, so «سعر الشراء المسجّل» in the frame is proof the
        // sentence came from the response and not from the code-to-sentence table.
        return json(
          {
            success: false,
            error: {
              code: 'E-VAL-001',
              message: 'السعر 41.00 مرفوض: أقل من سعر الشراء المسجّل 42.50 لهذا المستوى.',
            },
          },
          422,
        );
      }
      if (params.get('open') === 'grid-edit-refused') {
        return json(
          {
            success: false,
            error: {
              code: 'E-VAL-001',
              // A REFUSAL A PERSON CAN ACT ON: it names the price and the rule it broke. The old message
              // was «السعر ليس عدداً صحيحاً من القروش» while the cell held 40.00 - a value that IS whole
              // piastres - so the screen refused a good number for a reason that did not apply to it.
              message: 'السعر 40.00 أقل من سعر الشراء المسجّل لهذا المستوى (41.00).',
            },
          },
          422,
        );
      }
      patched.set(`pkg:${pricePost[1]}:selling_price`, String(body.selling_price ?? ''));
      return json({
        success: true,
        data: { id: 'v1', version_no: 2, selling_price: body.selling_price },
      });
    }
    if (method === 'PATCH' && path === '/api/v1/inventory/settings') {
      const body = JSON.parse(String(init?.body ?? '{}')) as Record<string, string | null>;
      patched.set(
        `${String(body.medication_id)}:shelf_location`,
        String(body.shelf_location ?? ''),
      );
      return json({ success: true, data: { ok: true } });
    }
    if (path === '/api/v1/medications' && method === 'GET') {
      const state = params.get('query') ?? '';
      const rows = [
        {
          id: 'm1',
          trade_name: 'Amoxicillin 500 mg 20 caps',
          trade_name_ar: 'أموكسيسيلين 500 مجم',
          scientific_name: 'Amoxicillin',
          manufacturer: 'مصر للمستحضرات الطبية',
          primary_barcode: '6221034100112',
          on_hand: '12',
          selling_price: '35.00',
          selling_packaging_id: 'pk1',
          shelf_location: 'A3',
          provenance: 'imported',
          requires_prescription: true,
          controlled_substance: false,
          is_active: true,
        },
        {
          id: 'm2',
          trade_name: 'Augmentin 1 g 14 tabs',
          trade_name_ar: 'أوجمنتين 1 جم',
          scientific_name: 'Amoxicillin + Clavulanic acid',
          manufacturer: 'جلاكسو سميث كلاين',
          primary_barcode: '6221034100228',
          on_hand: '5',
          selling_price: '98.50',
          selling_packaging_id: 'pk2',
          shelf_location: 'B7',
          provenance: 'imported',
          requires_prescription: true,
          controlled_substance: false,
          is_active: true,
        },
        {
          id: 'm4',
          trade_name: 'Ventolin inhaler 100 mcg',
          trade_name_ar:
            'فنتولين بخاخ 100 ميكروجرام للاستنشاق عن طريق الفم مع غطاء واقٍ للاستخدام اليومي',
          scientific_name: 'Salbutamol',
          manufacturer: 'جلاكسو سميث كلاين',
          primary_barcode: '6221034100441',
          on_hand: '9',
          selling_price: '184.00',
          selling_packaging_id: 'pk4',
          shelf_location: 'C12',
          provenance: 'imported',
          requires_prescription: true,
          controlled_substance: false,
          is_active: true,
        },
        {
          id: 'm3',
          trade_name: 'Paracetamol 500 mg 20 tabs',
          trade_name_ar: 'باراسيتامول 500 مجم',
          scientific_name: 'Paracetamol',
          manufacturer: 'الإسكندرية للصناعات الدوائية',
          primary_barcode: '6221034100334',
          on_hand: '0',
          selling_price: '12.75',
          selling_packaging_id: 'pk3',
          shelf_location: 'A1',
          provenance: 'imported',
          requires_prescription: false,
          controlled_substance: false,
          is_active: true,
        },
        {
          id: 'm5',
          trade_name: 'Congestal 20 caps',
          trade_name_ar: 'كونجستال',
          scientific_name: 'Paracetamol + Pseudoephedrine',
          manufacturer: 'سيجما للصناعات الدوائية',
          primary_barcode: '6221034100556',
          on_hand: '7',
          selling_price: '24.00',
          selling_packaging_id: 'pk5',
          shelf_location: 'A2',
          provenance: 'manual',
          requires_prescription: false,
          controlled_substance: false,
          is_active: true,
        },
        {
          id: 'm6',
          trade_name: 'Tramal 50 mg 20 caps',
          trade_name_ar: 'ترامادول 50 مجم',
          scientific_name: 'Tramadol',
          manufacturer: 'أكتوبر فارما',
          primary_barcode: '6221034100663',
          on_hand: '3',
          selling_price: '45.50',
          selling_packaging_id: 'pk6',
          shelf_location: 'D4',
          provenance: 'manual',
          requires_prescription: true,
          controlled_substance: true,
          is_active: true,
        },
        {
          id: 'm7',
          trade_name: 'Vidrop 5000 IU 30 caps',
          trade_name_ar: 'فيتامين د 5000 وحدة',
          scientific_name: 'Cholecalciferol',
          manufacturer: 'إيفا فارما',
          primary_barcode: '6221034100770',
          on_hand: '18',
          selling_price: '62.00',
          selling_packaging_id: 'pk7',
          shelf_location: 'E1',
          provenance: 'imported',
          requires_prescription: false,
          controlled_substance: false,
          is_active: true,
        },
        {
          id: 'm8',
          trade_name: 'Glucophage 850 mg 30 tabs',
          trade_name_ar: 'ميتفورمين 850 مجم',
          scientific_name: 'Metformin',
          manufacturer: 'مينا فارم للأدوية',
          primary_barcode: '6221034100887',
          on_hand: '26',
          selling_price: '18.25',
          selling_packaging_id: 'pk8',
          shelf_location: 'B2',
          provenance: 'imported',
          requires_prescription: true,
          controlled_substance: false,
          is_active: true,
        },
        {
          id: 'm9',
          trade_name: 'Lantus SoloStar 100 IU/mL',
          trade_name_ar: 'إنسولين لانتوس',
          scientific_name: 'Insulin glargine',
          manufacturer: 'سانوفي',
          primary_barcode: '6221034100994',
          on_hand: '2',
          selling_price: '185.00',
          selling_packaging_id: 'pk9',
          shelf_location: 'F3',
          provenance: 'imported',
          requires_prescription: true,
          controlled_substance: false,
          is_active: true,
        },
        {
          id: 'm10',
          trade_name: 'Zantac 150 mg 20 tabs',
          trade_name_ar: 'زنتاك 150 مجم',
          scientific_name: 'Ranitidine',
          manufacturer: 'جلاكسو سميث كلاين',
          primary_barcode: '6221034101100',
          on_hand: '0',
          selling_price: '30.00',
          selling_packaging_id: 'pk10',
          shelf_location: 'A4',
          provenance: 'imported',
          requires_prescription: false,
          controlled_substance: false,
          is_active: true,
        },
        {
          id: 'm11',
          trade_name: 'Ketofan 50 mg 20 tabs',
          trade_name_ar: 'كيتوفان 50 مجم',
          scientific_name: 'Ketoprofen',
          manufacturer: 'أمون للصناعات الدوائية',
          primary_barcode: '6221034101216',
          on_hand: '40',
          selling_price: '21.50',
          selling_packaging_id: 'pk11',
          shelf_location: 'C1',
          provenance: 'imported',
          requires_prescription: false,
          controlled_substance: false,
          is_active: true,
        },
        {
          id: 'm12',
          trade_name: 'Augmentin 642 mg 14 tabs',
          trade_name_ar: 'أوجمنتين 642 مجم',
          scientific_name: 'Amoxicillin + Clavulanic acid',
          manufacturer: 'جلاكسو سميث كلاين',
          primary_barcode: '6221034101322',
          on_hand: '14',
          selling_price: '87.00',
          selling_packaging_id: 'pk12',
          shelf_location: 'B8',
          provenance: 'imported',
          requires_prescription: true,
          controlled_substance: false,
          is_active: true,
        },
        {
          id: 'm13',
          trade_name: 'Panadol Extra 24 tabs',
          trade_name_ar: null,
          scientific_name: 'Paracetamol + Caffeine',
          manufacturer: 'جلاكسو سميث كلاين',
          primary_barcode: '6221034101439',
          on_hand: '9',
          selling_price: '33.00',
          selling_packaging_id: 'pk13',
          shelf_location: 'A5',
          provenance: 'manual',
          requires_prescription: false,
          controlled_substance: false,
          is_active: true,
        },
        {
          id: 'm14',
          trade_name: 'Revo 20 mg 10 tabs',
          trade_name_ar: 'ريفو 20 مجم',
          scientific_name: 'Tenoxicam',
          manufacturer: 'أكتوبر فارما',
          primary_barcode: '6221034101545',
          on_hand: '0',
          selling_price: '27.50',
          selling_packaging_id: 'pk14',
          shelf_location: 'D2',
          provenance: 'imported',
          requires_prescription: false,
          controlled_substance: false,
          is_active: true,
        },
        {
          id: 'm15',
          trade_name: 'Salbutamol syrup 120 mL',
          trade_name_ar: 'سالبوتامول شراب 120 مل',
          scientific_name: 'Salbutamol',
          manufacturer: 'الإسكندرية للصناعات الدوائية',
          primary_barcode: '6221034101651',
          on_hand: '11',
          selling_price: '19.75',
          selling_packaging_id: 'pk15',
          shelf_location: 'C2',
          provenance: 'imported',
          requires_prescription: true,
          controlled_substance: false,
          is_active: true,
        },
        {
          id: 'm16',
          trade_name: 'Omez 20 mg 14 caps',
          trade_name_ar: 'أوميبرازول 20 مجم',
          scientific_name: 'Omeprazole',
          manufacturer: 'إيفا فارما',
          primary_barcode: '6221034101768',
          on_hand: '6',
          selling_price: '41.00',
          selling_packaging_id: 'pk16',
          shelf_location: 'E2',
          provenance: 'imported',
          requires_prescription: false,
          controlled_substance: false,
          is_active: true,
        },
        {
          id: 'm17',
          trade_name: 'Sterile water for injection 10 mL',
          trade_name_ar: 'ماء معقم للحقن 10 مل',
          scientific_name: null,
          manufacturer: 'النصر للكيماويات',
          primary_barcode: '6221034101874',
          on_hand: '60',
          selling_price: null,
          selling_packaging_id: null,
          shelf_location: 'G1',
          provenance: 'manual',
          requires_prescription: false,
          controlled_substance: false,
          is_active: true,
        },
        {
          id: 'm18',
          trade_name: 'Voltaren Emulgel 100 g',
          trade_name_ar: 'فولتارين جل 100 جم',
          scientific_name: 'Diclofenac sodium',
          manufacturer: 'نوفارتس',
          primary_barcode: '6221034101980',
          on_hand: '22',
          selling_price: '52.25',
          selling_packaging_id: 'pk18',
          shelf_location: '',
          provenance: 'imported',
          requires_prescription: false,
          controlled_substance: false,
          is_active: true,
        },
        {
          id: 'm20',
          trade_name: 'Insulin glargine pen 3 mL',
          trade_name_ar: 'إنسولين لانتوس أقلام 3 مل',
          scientific_name: 'Insulin glargine',
          manufacturer: 'سانوفي',
          primary_barcode: '6221034102202',
          on_hand: '6',
          selling_price: '1250.00',
          selling_packaging_id: 'pk20',
          shelf_location: 'F4',
          provenance: 'imported',
          requires_prescription: true,
          controlled_substance: false,
          is_active: true,
        },
        {
          id: 'm19',
          trade_name: 'Old Ampicillin 250 mg',
          trade_name_ar: 'أمبيسيلين 250 مجم (موقوف)',
          scientific_name: 'Ampicillin',
          manufacturer: 'مصر للمستحضرات الطبية',
          primary_barcode: '6221034102096',
          on_hand: '4',
          selling_price: '16.00',
          selling_packaging_id: 'pk19',
          shelf_location: 'H1',
          provenance: 'imported',
          requires_prescription: true,
          controlled_substance: false,
          is_active: false,
        },
      ].map((row) => {
        const arabic = patched.get(`${row.id}:trade_name_ar`);
        const maker = patched.get(`${row.id}:manufacturer`);
        const shelf = patched.get(`${row.id}:shelf_location`);
        const price = row.selling_packaging_id
          ? patched.get(`pkg:${row.selling_packaging_id}:selling_price`)
          : undefined;
        return {
          ...row,
          trade_name_ar: arabic ?? row.trade_name_ar,
          manufacturer: maker ?? row.manufacturer,
          shelf_location: shelf ?? row.shelf_location,
          selling_price: price ?? row.selling_price,
        };
      });
      // THE SEARCH STATES ANSWER THE PAGE'S OWN SEARCH, not a filtered copy of the sheet: the page
      // sends `search=` and the API ranks the hits, so a fixture that ignored it would photograph the
      // whole catalogue under the search state's name.
      const term = new URLSearchParams(url.split('?')[1] ?? '').get('search') ?? '';
      if (state === 'error') {
        return json({ success: false, error: { code: 'E-SYS-001', message: 'boom' } }, 500);
      }
      let data = rows;
      if (term) {
        const needle = term.trim();
        data =
          needle === 'zzzz'
            ? []
            : rows.filter((row) => `${row.trade_name_ar ?? ''} ${row.trade_name}`.includes(needle));
      }
      return json({
        success: true,
        data,
        meta: {
          page: 1,
          total: state === 'many' ? 28797 : rows.length,
          per_page: 50,
          arabic: {
            with_name: rows.filter((row) => (row.trade_name_ar ?? '').trim() !== '').length,
            without_name: rows.filter((row) => (row.trade_name_ar ?? '').trim() === '').length,
          },
          sort: 'name',
          direction: 'asc',
          sort_applied: !term,
        },
      });
    }
  }

  // THE MISMATCH STATE. A customer says «حقنة تيتانوس» and the catalogue has «تيتانوس توكسويد»: close
  // enough for a person, not for a string comparison. These two branches exist only under ?open=link so
  // no other state's search or write is answered differently.
  if (params.get('open') === 'link' && path === '/api/v1/medications') {
    return new Response(
      JSON.stringify({
        success: true,
        data: [
          { id: 'm9', trade_name: 'Tetanus Toxoid Vaccine', trade_name_ar: 'تيتانوس توكسويد' },
          { id: 'm10', trade_name: 'Tetanus immunoglobulin', trade_name_ar: 'جلوبيولين التيتانوس' },
        ],
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }
  // THE EMPTY RESULT IS THE COMMON CASE: a shortage written from a free-text name is a customer asking
  // for something the catalogue does not stock. This branch answers the search with nothing and the
  // create-item route with a created item, so the frame shows the action that turns "no match" into a
  // countable row rather than a dead end with a close button.
  if (params.get('open') === 'link-empty' && path === '/api/v1/medications') {
    return new Response(JSON.stringify({ success: true, data: [] }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }
  if (
    params.get('open') === 'link-empty' &&
    /^\/api\/v1\/shortages\/[^/]+\/create-item$/.test(path)
  ) {
    const rows = (
      fixtures['/api/v1/shortages?branch_id=b1&limit=100'] as { data?: unknown } | undefined
    )?.data as unknown[] | undefined;
    const first = (Array.isArray(rows) ? rows[0] : {}) as Record<string, unknown>;
    return new Response(
      JSON.stringify({
        success: true,
        data: {
          row: { ...first, medication_id: 'm11' },
          created: true,
          linked_existing: false,
          medication_id: 'm11',
          medication_name: String(first.name_text ?? ''),
        },
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }
  if (
    params.get('open') === 'link' &&
    path.startsWith('/api/v1/shortages/') &&
    (init?.method ?? 'GET').toUpperCase() === 'PATCH'
  ) {
    const sent = JSON.parse(String(init?.body ?? '{}')) as {
      medication_id?: string;
      override_name_mismatch?: boolean;
    };
    if (sent.medication_id && !sent.override_name_mismatch) {
      return new Response(
        JSON.stringify({
          success: false,
          error: {
            code: 'E-VAL-001',
            message:
              "The chosen item's name does not match what was asked for. Link it anyway only if you are sure it is the same medicine.",
            details: {
              reason: 'medication_name_mismatch',
              score: 0.31,
              catalogue_names: ['تيتانوس توكسويد'],
              name_text: 'حقنة تيتانوس',
            },
          },
        }),
        { status: 422, headers: { 'Content-Type': 'application/json' } },
      );
    }
    return new Response(JSON.stringify({ success: true, data: { id: 'sh3' } }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }
  if (path.startsWith('/api/v1/shortages/') && path.endsWith('/substitutes')) {
    return new Response(
      JSON.stringify({
        success: true,
        data: { warning_key: 'shortages.substitute_warning', items: substituteRows },
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }
  if (path === '/api/v1/shortages/sync') {
    return new Response(JSON.stringify({ success: true, data: { rows_affected: 0 } }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }
  if (path === '/api/v1/inventory/suppliers') {
    return new Response(
      JSON.stringify({
        success: true,
        data: [
          { id: 's1', name: 'ابن سينا فارما' },
          { id: 's2', name: 'فارما أوفرسيز' },
        ],
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }

  if (path.startsWith('/api/v1/reports/')) {
    const mode = params.get('query');
    const asked = new URLSearchParams(url.split('?')[1] ?? '');
    // The page's own default when a request carries no dates, computed the way it does.
    const today = new Date().toISOString().slice(0, 10);
    const dateFrom = asked.get('date_from') ?? today;
    const dateTo = asked.get('date_to') ?? today;
    const granularity = (asked.get('granularity') ?? 'day') as Gran;
    if (mode === 'loading') await new Promise((r) => setTimeout(r, 120_000));
    if (mode === 'error') {
      return new Response(
        JSON.stringify({ success: false, error: { code: 'E-SYS-001', message: 'boom' } }),
        { status: 500, headers: { 'Content-Type': 'application/json' } },
      );
    }
    const period = { dateFrom, dateTo, granularity };
    let data: unknown;
    if (path === '/api/v1/reports/sales') {
      const base =
        mode === 'empty'
          ? emptySalesReport(period)
          : mode === 'tax-exempt' || mode === 'tax-unread' || mode === 'tax-configured-zero'
            ? zeroTaxSalesReport(
                period,
                mode === 'tax-exempt' ? 'exempt' : mode === 'tax-unread' ? 'unread' : 'configured',
              )
            : mode === 'refund-only'
              ? refundOnlySalesReport(period)
              : salesReport(period);
      // L8.4's seven-figure case. A layout fixture, not a product state: every money figure in the
      // summary is multiplied by a hundred so the tiles carry seven digits, and the identities the
      // fixture tests assert (net = gross - refunds, avg = gross / count) still hold because each
      // side of them is scaled by the same factor. Nothing here touches the product's database.
      const x100 = (v: string) => (Number(v) * 100).toFixed(2);
      const seven = (r: ReturnType<typeof salesReport>): ReturnType<typeof salesReport> => ({
        ...r,
        summary: {
          ...r.summary,
          gross_sales: x100(r.summary.gross_sales),
          subtotal: x100(r.summary.subtotal),
          discount_total: x100(r.summary.discount_total),
          tax_total: x100(r.summary.tax_total),
          refunds_total: x100(r.summary.refunds_total),
          net_sales: x100(r.summary.net_sales),
          // THE AVERAGE IS A DIVISION, SO IT IS COMPUTED AFTER THE SCALE, not scaled after it was
          // rounded: money(gross / count) rounded to 107.00 and then multiplied by a hundred printed
          // 10,700.00 against a true 10,699.63, and a reader dividing the highlighted gross by the
          // invoice count found the difference.
          avg_invoice: (
            (Number(r.summary.gross_sales) * 100) /
            Number(r.summary.invoice_count || 1)
          ).toFixed(2),
        },
        by_payment_method: r.by_payment_method.map(
          (m: { method: string; count: number; total: string }) => ({ ...m, total: x100(m.total) }),
        ),
        // THE BREAKDOWNS SCALE WITH THE TOTALS THEY BREAK DOWN. `by_refund_method` was left out of
        // this and it was the whole of a defect three seats reported across two rounds: the refunds
        // KPI read 2,027.00 while the table under it read 20.27 over 6 movements - the same money, a
        // hundred apart, on one screen. A fixture that plants a scale must plant it everywhere the
        // same quantity appears, or the frame argues with itself and the argument is the fixture's.
        by_refund_method: r.by_refund_method.map(
          (m: { method: string; count: number; total: string }) => ({ ...m, total: x100(m.total) }),
        ),
        trend: r.trend.map((t2: { bucket: string; count: number; total: string }) => ({
          ...t2,
          total: x100(t2.total),
        })),
      });
      data =
        mode === 'heavy'
          ? {
              ...base,
              top_items: Array.from({ length: 20 }, (_, i) => ({
                medication_id: `h${i}`,
                name_ar:
                  i === 0
                    ? 'أموكسيسيلين ٥٠٠ مجم كبسولات مضاد حيوي واسع المجال للاستخدام في التهابات الجهاز التنفسي'
                    : `باراسيتامول 500 مجم ${i + 1} قرص`,
                name: `Paracetamol ${i + 1}`,
                revenue: (Number(base.summary.gross_sales) * (0.04 - i * 0.001)).toFixed(2),
                qty_smallest: `${(60 - i * 2).toFixed(3)}`,
              })),
            }
          : mode === 'seven'
            ? seven(base)
            : base;
    } else if (path === '/api/v1/reports/profit-loss') {
      data = profitLossReport(period);
    } else if (path === '/api/v1/reports/suppliers/performance') {
      data = supplierPerformanceReport(period);
    } else if (path === '/api/v1/reports/customers/analytics') {
      data =
        mode === 'customers-empty'
          ? emptyCustomerAnalyticsReport(period)
          : customerAnalyticsReport(period);
    } else if (path === '/api/v1/reports/inventory/stock-level') {
      data = stockLevelReport({ lowStockOnly: asked.get('low_stock_only') === 'true' });
    } else if (path === '/api/v1/reports/inventory/valuation') {
      data = valuationReport();
    } else if (path === '/api/v1/reports/inventory/movement') {
      data = movementReport(period);
    } else if (path === '/api/v1/reports/inventory/expiry-waste') {
      data = expiryWasteReport(period);
    } else {
      data = null;
    }
    (window as unknown as { __requests: unknown[] }).__requests ??= [];
    (window as unknown as { __requests: unknown[] }).__requests.push({ path, status: 200 });
    return new Response(JSON.stringify({ success: true, data }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }

  // ANY MEDICATION'S ALTERNATIVES, NOT ONLY THE ONE SOMEONE WROTE A FIXTURE FOR. The heavy cart has
  // twenty lines and the sheet was clicked on m4, which had no answer, so the panel sat pending and
  // rendered 560px of white that a seat read as "names four alternatives, lists none". A fallback
  // built from the clicked id answers every line in the cart, which is what a real catalogue does.
  // THE CLOSE DIALOG'S OWN READ (plan ٥.٣). `/finance/periods/<year>/<month>/reading` carries the
  // month in the PATH, so it cannot be a fixture key - and a page whose one read answers the default
  // `{data:null}` renders a dialog that says nothing about the month it is about to sign. It answers
  // from the same list the screen prints, which is the property the dialog rests on: the figure the
  // person signs is the figure the row showed.
  //   ?periods=drawers-open  is the REFUSAL state: the sign button is disabled while a drawer in
  // that month is still open, and a frame of that refusal is the only way to see the rule.
  const readingMatch = /^\/api\/v1\/finance\/periods\/(\d{4})\/(\d{1,2})\/reading$/.exec(path);
  if (readingMatch) {
    const list = (
      fixtures['/api/v1/finance/periods'] as {
        data: { periods: Record<string, unknown>[] };
      }
    ).data;
    const wanted = `${readingMatch[1]}-${String(Number(readingMatch[2])).padStart(2, '0')}-01`;
    const row = list.periods.find((m) => m.period_start === wanted) ?? list.periods[0];
    const data = {
      period_start: row?.period_start ?? wanted,
      period_end: row?.period_end ?? wanted,
      status: row?.status ?? 'open',
      expenses_total: row?.expenses_total ?? '0.00',
      expenses_count: row?.expenses_count ?? 0,
      open_drawers:
        params.get('query') === 'drawers-open'
          ? [{ session_id: 's1', business_day: '2026-12-29' }]
          : [],
    };
    (window as unknown as { __requests: unknown[] }).__requests ??= [];
    (window as unknown as { __requests: unknown[] }).__requests.push({ path, status: 200 });
    return new Response(JSON.stringify({ success: true, data }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }
  const altMatch = /^\/api\/v1\/catalog\/medications\/([^/]+)\/alternatives$/.exec(path);
  if (altMatch && !fixtures[path]) {
    const id = altMatch[1];
    const base = (
      fixtures['/api/v1/catalog/medications/m1/alternatives'] as { data?: unknown } | undefined
    )?.data;
    const shape = base && typeof base === 'object' ? (base as Record<string, unknown>) : null;
    const items =
      shape && Array.isArray(shape.items) ? (shape.items as Record<string, unknown>[]) : [];
    const data = {
      ...(shape ?? { basis: 'scientific_name' }),
      source: { ...((shape?.source as Record<string, unknown>) ?? {}), medication_id: id },
      items: items.map((item, at) => ({ ...item, medication_id: `${id}-alt${at + 1}` })),
    };
    (window as unknown as { __requests: unknown[] }).__requests ??= [];
    (window as unknown as { __requests: unknown[] }).__requests.push({ path, status: 200 });
    return new Response(JSON.stringify({ success: true, data }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }
  // The audit trail: three endpoints, one screen. `?audit=empty` is the window with no
  // entries and `?audit=broken` is a ledger whose chain no longer holds, because both are
  // states the screen must be able to say and neither is reachable from a default fixture.
  if (
    path === '/api/v1/audit/log' ||
    path === '/api/v1/audit/actors' ||
    path === '/api/v1/audit/integrity'
  ) {
    const auditMode = params.get('query') ?? 'audit-week';
    const asked = new URLSearchParams(url.split('?')[1] ?? '');
    const data =
      path === '/api/v1/audit/log'
        ? auditLogPage(auditMode, asked)
        : path === '/api/v1/audit/actors'
          ? auditActors(auditMode)
          : auditIntegrity(
              auditMode === 'audit-broken'
                ? 'broken'
                : auditMode === 'audit-seals'
                  ? 'seals-missing'
                  : 'ok',
            );
    (window as unknown as { __requests: unknown[] }).__requests ??= [];
    (window as unknown as { __requests: unknown[] }).__requests.push({ path, status: 200 });
    return new Response(JSON.stringify({ success: true, data }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }

  // THE REGISTER ANSWERS THE QUERY IT WAS ASKED. `?unlinked=1` is the compliance question - what
  // was dispensed with no prescription - and a fixture that ignored it would photograph a filter
  // applied to rows it did not filter, which is the state-that-did-not-apply failure in a new
  // place.
  if (
    path === '/api/v1/controlled-substances/log' &&
    new URLSearchParams(url.split('?')[1] ?? '').get('unlinked') === '1'
  ) {
    const unlinked = RX_CONTROLLED_ROWS.filter((r) => !r.prescription_id);
    return new Response(
      JSON.stringify({
        success: true,
        data: unlinked,
        meta: { page: 1, total: unlinked.length, per_page: 100 },
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    );
  }
  // THE ABOUT SCREEN'S FOUR LICENCE ANSWERS. /about is the one screen whose whole job is identity, and its
  // licence states cannot be expressed by one fixture. The shapes are `runtime.public_view`'s own fields,
  // the ones `LicenseStatusData` sends and the settings card already reads, so a frame shot here is a
  // frame of a body the API really produces. Page-guarded by LICENCE_VARIANT.
  // THE CODE'S OWN READ ANSWERS FOR THE SAME DEVICE. /about reads the hwid from this route now, and the
  // harness must not answer a code the variant says this device has not got: `about-no-hwid` is the
  // 'this device has no code' state, and a blanket fixture would print a code inside it - a frame that
  // contradicts the state it is named after, and the exact conflation the split exists to remove.
  if (path === '/api/v1/license/device' && LICENCE_VARIANT) {
    const deviceVariant = LICENCE_VARIANTS[LICENCE_VARIANT];
    if (deviceVariant) {
      return new Response(JSON.stringify({ success: true, data: { hwid: deviceVariant.hwid } }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
  }
  if (path === '/api/v1/license/status' && LICENCE_VARIANT) {
    const licenceVariant = LICENCE_VARIANTS[LICENCE_VARIANT];
    if (licenceVariant) {
      (window as unknown as { __requests: unknown[] }).__requests ??= [];
      (window as unknown as { __requests: unknown[] }).__requests.push({ path, status: 200 });
      return new Response(JSON.stringify({ success: true, data: licenceVariant }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
  }
  // ONE PATH, TWO ANSWERS: /api/v1/returns is the list on GET and the created credit note
  // on POST, and a fixture map keyed by path alone would answer the create with a list.
  // The create answer is the detail the service returns, which is what the screen renders.
  // THE SERVER DECIDES WHO MAY DISCOUNT ALONE, AND THE FIXTURE HAS TO DECIDE TOO. `POST /api/v1/pos/sale`
  // answered success for every discount, so the approval dialog could never be reached and the state that
  // exists to photograph it was reported "never reached" against a screen that was behaving correctly for a
  // cashier under the limit. Above 15% with no manager token, the answer is the one the real service gives.
  // THE METHOD AND THE BODY CAN LIVE ON THE REQUEST, NOT ON `init`. A client that calls `fetch(new
  // Request(...))` leaves both undefined here, and a refusal written against `init` alone never fires - which
  // is exactly what happened: the sale reached the generic fallback and answered 200 while this block looked
  // at an empty body and a GET. Both are read from either shape now.
  const saleRequest = input instanceof Request ? input : null;
  const saleMethod = (init?.method ?? saleRequest?.method ?? 'GET').toUpperCase();
  if (path === '/api/v1/pos/sale' && saleMethod === 'POST') {
    let body: { discount_percent?: string; discount_approval_token?: string } = {};
    try {
      const raw =
        typeof init?.body === 'string'
          ? init.body
          : saleRequest
            ? await saleRequest.clone().text()
            : '{}';
      body = JSON.parse(raw);
    } catch {
      /* a body that will not parse carries no discount fields, which is the same as absent */
    }
    const percent = Number(body.discount_percent ?? 0);
    if (Number.isFinite(percent) && percent >= 15 && !body.discount_approval_token) {
      // THE REFUSAL IS RECORDED, SO A FRAME CAN PROVE IT CAME FROM THE SERVER. A dialog on screen is
      // indistinguishable from a dialog opened by a disabled control or by the client's own arithmetic; the
      // request that got a 409 is the evidence that the SALE was rejected.
      (window as unknown as { __requests: unknown[] }).__requests ??= [];
      (window as unknown as { __requests: unknown[] }).__requests.push({
        path,
        status: 409,
        code: 'E-DSC-001',
        discount_percent: body.discount_percent,
      });
      return new Response(
        JSON.stringify({
          success: false,
          error: {
            code: 'E-DSC-001',
            message: 'خصم بهذه النسبة يحتاج موافقة مدير',
          },
        }),
        { status: 409, headers: { 'Content-Type': 'application/json' } },
      );
    }
    // THE THREE REFUSALS THE TILL HAS A DIALOG FOR, ANSWERED THE WAY THE SERVICE ANSWERS THEM.
    //
    // Each of these dialogs exists because the server can refuse a sale in a way the cashier has to act on,
    // and none of them could be reached from a frame: the screen only draws the panel after a refusal, so a
    // row that looked for the panel found nothing and reported NOT RUN. These are refusals, not states - the
    // same request, the same status, the same body the service sends - and each one is selected by a query
    // parameter so a frame can ask for it.
    if (params.get('below_cost') === '1') {
      // E-POS-002 (sales_service._refuse_below_cost): the line is under the cost it landed at and nobody has
      // said so. `details` carries the price always and the cost only for a caller holding reports.financial,
      // so the fixture sends both and the screen's redaction path stays untested here on purpose.
      (window as unknown as { __requests: unknown[] }).__requests ??= [];
      (window as unknown as { __requests: unknown[] }).__requests.push({
        path,
        status: 409,
        code: 'E-POS-002',
      });
      return new Response(
        JSON.stringify({
          success: false,
          error: {
            code: 'E-POS-002',
            message: 'سعر البيع أقل من تكلفة التشغيلة',
            details: [
              {
                medication_id: 'm1',
                trade_name: 'باراسيتامول 500 مجم',
                price: '12.00',
                quantity_smallest: '2',
                unit_cost: '14.50',
                loss: '5.00',
              },
            ],
          },
        }),
        { status: 409, headers: { 'Content-Type': 'application/json' } },
      );
    }
    if (params.get('price_changed') === '1') {
      // THE TOTAL MOVED BETWEEN THE CART AND THE PRICE: the server refuses the sale rather than charging a
      // figure the customer was never told. The client reads server_total and expected_total out of
      // details[0] - there is no code to switch on - and re-prices the cart from these numbers, not from a
      // second catalogue read.
      (window as unknown as { __requests: unknown[] }).__requests ??= [];
      (window as unknown as { __requests: unknown[] }).__requests.push({
        path,
        status: 409,
        code: 'E-POS-001',
      });
      return new Response(
        JSON.stringify({
          success: false,
          error: {
            code: 'E-POS-001',
            message: 'تغيّر سعر صنف في السلة',
            details: [
              {
                server_total: '197.00',
                expected_total: '184.50',
                lines: [
                  {
                    medication_id: 'm1',
                    packaging_id: 'pk1',
                    quantity: '2',
                    unit_price: '98.50',
                    line_total: '197.00',
                  },
                ],
              },
            ],
          },
        }),
        { status: 409, headers: { 'Content-Type': 'application/json' } },
      );
    }
    if (params.get('sale_unresolved') === '1') {
      // THE ANSWER NEVER CAME BACK. A 5xx is not a definite refusal, so the till keeps the attempt, says the
      // sale is unresolved, and blocks the next pay press until it is checked - the state a tab that died
      // mid-sale leaves behind, produced here without killing a tab.
      (window as unknown as { __requests: unknown[] }).__requests ??= [];
      (window as unknown as { __requests: unknown[] }).__requests.push({ path, status: 503 });
      return new Response(
        JSON.stringify({
          success: false,
          error: { code: 'E-SYS-001', message: 'الخدمة غير متاحة الآن' },
        }),
        { status: 503, headers: { 'Content-Type': 'application/json' } },
      );
    }
  }
  if (path === '/api/v1/returns' && (init?.method ?? 'GET').toUpperCase() === 'POST') {
    // ?returns=tender-blocked: the first submit is refused the way the API refuses a refund in
    // a tender the sale did not take (E-RET-001), and a submit that CARRIES a manager's reason
    // is accepted. The state exists because the refusal is the interesting half of the rule:
    // the screen has to turn the reason field on rather than leave the pharmacist at a wall.
    if (params.get('returns') === 'tender-blocked') {
      const sent = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : {};
      if (!sent['tender_override_reason']) {
        (window as unknown as { __requests: unknown[] }).__requests ??= [];
        (window as unknown as { __requests: unknown[] }).__requests.push({ path, status: 422 });
        return new Response(
          JSON.stringify({
            success: false,
            error: {
              code: 'E-RET-001',
              message:
                'This sale was paid by card; a refund cannot leave as cash without a manager’s override.',
            },
          }),
          { status: 422, headers: { 'Content-Type': 'application/json' } },
        );
      }
    }
    (window as unknown as { __requests: unknown[] }).__requests ??= [];
    (window as unknown as { __requests: unknown[] }).__requests.push({ path, status: 201 });
    const created = fixtures['__returns_created'] as Record<string, unknown>;
    return new Response(JSON.stringify(created), {
      status: 201,
      headers: { 'Content-Type': 'application/json' },
    });
  }
  if (path === '/api/v1/pos/sale') {
    // WHAT WAS ACTUALLY SENT, RECORDED WHERE THE ANSWER IS GIVEN. The refusal above looks at the body; if it
    // did not fire, this is the evidence of what the body was - and the difference between "the discount never
    // reached the payload" and "the fixture answered anyway" is the whole question.
    (window as unknown as { __saleBody: unknown[] }).__saleBody ??= [];
    (window as unknown as { __saleBody: unknown[] }).__saleBody.push({
      method: (init?.method ?? saleRequest?.method ?? 'GET').toUpperCase(),
      initBody: typeof init?.body === 'string' ? init.body.slice(0, 400) : null,
      isRequest: Boolean(saleRequest),
    });
  }
  // AN ANSWER NOBODY WROTE IS NOT A FIXTURE. The default below answers `{success:true,data:null}` for every path
  // without a handler, which means a request the harness never modelled looks exactly like one that succeeded -
  // and a fixture that can only succeed makes every refusal state unreachable by construction. Every unhandled
  // path is recorded here so the pack can name what it answered blind.
  if (!fixtures[path]) {
    (window as unknown as { __unhandled: unknown[] }).__unhandled ??= [];
    (window as unknown as { __unhandled: unknown[] }).__unhandled.push(path);
  }
  // ?drawer=closed IS THE CASHIER WITH NO OPEN SHIFT, and it is the only state in which the drawer gate
  // renders at all: `drawerClosed` is `isSuccess && session == null`, so a FAILED request cannot reach it
  // and the shared fixture always answers an open session. Without this axis the screen that blocks a
  // cashier from selling - and the sentence that says why the open attempt was refused - has no frame.
  // It answers through the table rather than returning early, so ?fail= on the same path still wins.
  const DRAWER_CLOSED =
    path === '/api/v1/cashier/sessions/current' && params.get('drawer') === 'closed';
  // ?session=closed IS A DIFFERENT STATE FROM ?drawer=closed, AND THE TWO ARE NOT INTERCHANGEABLE.
  // `drawer=closed` means "this cashier has no open shift" and answers session: null - the state
  // the drawer gate renders. This one answers a session that exists and is CLOSED, which is the
  // state the shift card could not describe: it printed «مفتوحة» as a constant and gated its
  // deposit, withdrawal and close on permissions, so a closed drawer would have offered all three.
  // The numbers are the branch's own: 500 + 1,240 - 180 + 100 - 50 = 1,610, so the card's identity
  // check has nothing to complain about.
  // AN OPEN DRAWER, FOR THE CONTROLS THE CLOSED FRAME CANNOT SHOW. Deposit, withdraw and close are gated
  // on the drawer being open, so a set of frames where every session is closed has no capture of them -
  // a seat could not score context against action. This answers the same session as open, with the same
  // figures, so the controls appear over the drawer they act on.
  const SESSION_OPEN =
    path === '/api/v1/cashier/sessions/current' && params.get('query') === 'shift-open';
  const SESSION_CLOSED =
    path === '/api/v1/cashier/sessions/current' && params.get('query') === 'shift-closed';
  const entry = (
    SESSION_OPEN
      ? (() => {
          const current = fixtures['/api/v1/cashier/sessions/current'] as {
            data: { session: Record<string, unknown>; summary: Record<string, unknown> };
          };
          return {
            success: true,
            data: {
              session: {
                ...current.data.session,
                status: 'open',
                closed_at: null,
                counted_cash: null,
                discrepancy: null,
              },
              summary: current.data.summary,
            },
          };
        })()
      : DRAWER_CLOSED
        ? { success: true, data: { session: null, summary: null } }
        : SESSION_CLOSED
          ? {
              success: true,
              data: {
                session: {
                  id: 's1',
                  branch_id: 'b1',
                  cashier_id: 'u1',
                  till_id: 'till-1',
                  status: 'closed',
                  opening_float: '500.00',
                  opened_at: '2026-12-16T08:00:00+02:00',
                  closed_at: '2026-12-16T16:05:00+02:00',
                  expected_cash: SESSION_SUMMARY_EXPECTED,
                  counted_cash: '1600.00',
                  discrepancy: '-10.00',
                  closing_notes: null,
                },
                summary: {
                  // THE PARTS OF THE CASH MOVEMENT COUNT. 15 sale payments + 1 refund + 1 deposit +
                  // 1 withdrawal is the 18 the tile prints, so the composition the screen shows is the
                  // arithmetic the fixture holds rather than a sentence typed beside a number.
                  cash_payment_count: 15,
                  cash_count: 18,
                  cash_total: '1240.00',
                  cash_refund_count: 1,
                  cash_refunded: REFUNDS_CASH,
                  // ONE SESSION, ONE SET OF FIGURES. This summary described a drawer with 1,290.00 on
                  // card beside a current-session summary with 3,860.00 and a day row with 3,860.00 -
                  // three surfaces, two sessions, one screen. It is the same session as the counter's.
                  card_count: 11,
                  card_total: '3860.00',
                  card_refund_count: 1,
                  card_refunded: REFUNDS_CARD,
                  cash_collections: '120.00',
                  card_collections: '0.00',
                  store_credit_refunded: REFUNDS_STORE_CREDIT,
                  cash_expense_count: 2,
                  cash_expenses: '180.00',
                  cash_in_count: 1,
                  cash_in_total: '100.00',
                  cash_out_count: 1,
                  cash_out_total: '50.00',
                  tendered_total: '5340.00',
                  change_total: '240.00',
                  expected_cash: '1610.00',
                },
              },
            }
          : (fixtures[path] ?? { success: true, data: null })
  ) as Record<string, unknown>;
  // THE PARTS MUST SUM TO THE MOVEMENT COUNT. The shift card prints «18 حركة نقدية = 15 دفعة بيع + 1
  // مرتجع + 1 إيداع + 1 سحب» from these fields, and a composition that does not add up is a sentence
  // arguing with its own total. If the fixture is edited, this refuses the frame rather than
  // photographing the disagreement.
  if (path === '/api/v1/cashier/sessions/current') {
    const summary = (entry as { data?: { summary?: Record<string, number> } }).data?.summary;
    // THE FOUR CLASSES THE CARD PRINTS A BADGE FOR: payments, cash expenses, deposits, withdrawals. The
    // refund left this identity on 22 Dec - a refund's method decides whether it touched the drawer, so it is
    // carried in money on the card and not in this count. Until this assertion followed the ruling it refused
    // every frame with "cash movement parts 18 against cash_count 19", which is the gate doing its job on a
    // fixture that had not been re-cut.
    if (summary && typeof summary.cash_payment_count === 'number') {
      const parts =
        summary.cash_payment_count +
        Number(summary.cash_expense_count) +
        Number(summary.cash_in_count) +
        Number(summary.cash_out_count);
      if (parts !== Number(summary.cash_count)) {
        contradictions.push(
          `cash movement parts ${parts} against cash_count ${summary.cash_count} - the composition the screen prints would not add up`,
        );
      }
    }
  }
  // THE GATE'S OWN PLANT, AND IT CHANGES THE PAYLOAD RATHER THAN THE DOM. check:cash-movements asserts that
  // the rendered sentence's four terms add up to its rendered total; a gate that has never seen the
  // disagreement is a comment. One more payment than the parts can explain is exactly the disagreement, and
  // it enters where the screen reads it, so the check is proved against the path the page uses. It is
  // planted AFTER the fixture's own sum assertion, so the plant tests the rendered-string gate and not the
  // fixture check that already existed.
  if (params.get('plant') === 'cash-payments-off') {
    const planted = (entry as { data?: { summary?: Record<string, number> } }).data?.summary;
    if (planted && typeof planted.cash_payment_count === 'number') {
      planted.cash_payment_count += 1;
    }
  }
  // THE PAYLOAD THE SCREEN READ, FOR THE GATE'S SECOND ASSERTION. The refund term has no owning tile on the
  // shift card, so check:cash-movements holds it to the payload instead: the printed count against
  // cash_refund_count and the printed refund money against the three refunded figures added up. A term with
  // no badge is still a term that must be supported by what the response carried.
  if (path === '/api/v1/cashier/sessions/current') {
    (window as unknown as { __cashSummary?: unknown }).__cashSummary =
      (entry as { data?: { summary?: unknown } }).data?.summary ?? null;
  }
  const status = typeof entry.__status === 'number' ? entry.__status : 200;
  let body = entry;
  if (status !== 200) {
    const { __status: _ignored, ...rest } = entry;
    body = rest;
  }
  if (path === '/api/v1/auth/me') {
    const me = structuredClone(body) as {
      data?: { user?: { role?: string; permissions?: string[] } };
    };
    if (me.data?.user) {
      me.data.user.role = ROLE_FOR_FIXTURES;
      // THE SERVER SENDS THE EFFECTIVE PERMISSION SET, SO THE FIXTURE HAS TO AS WELL. The client gates on that
      // set now and fails closed without it, so a fixture that set only the role rendered every page with
      // everything gated and the tab strip disappeared from the harness.
      me.data.user.permissions = Object.entries(PERMISSIONS)
        .filter(([, roles]) => (roles as readonly string[]).includes(ROLE_FOR_FIXTURES))
        .map(([code]) => code);
    }
    body = me;
  }
  // Every request the page makes, in order, with the status it got. A probe that cannot
  // see this cannot tell "the keystroke never reached the handler" from "the search ran
  // and the page painted nothing", and those are a harness problem and a product finding
  // respectively.
  //
  // THE DECLARED FAILURE IS CHECKED BEFORE ANY FIXTURE ANSWERS. It used to sit below the fixture chain,
  // and every path with a fixture of its own returned before reaching it: ?fail=/api/v1/cashier/z-report
  // answered 200 from the day-report fixture, and check:failure-states then reported a FINDING about a
  // page that was never failed. A state that asks for a failure and silently gets data is a state that
  // measures nothing while claiming to measure the failure. Hoisted to the top of the handler.
  (window as unknown as { __requests: unknown[] }).__requests ??= [];
  (window as unknown as { __requests: unknown[] }).__requests.push({ path, status });
  // The stock map resolves AFTER the cart has drawn in production, so a state that
  // serves it instantly can never show what a late cue does to a screen someone is
  // already working on. ?stock=delayed holds this one response back.
  const stockMode = params.get('stock');
  const delay =
    path === '/api/v1/pos/stock'
      ? stockMode === 'slow'
        ? 6_000
        : stockMode === 'delayed'
          ? 1_400
          : 0
      : 0;
  if (delay > 0) await new Promise((r) => setTimeout(r, delay));
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}) as typeof window.fetch;

// The role is a fixture input, not a constant. A screen whose content depends on
// a permission has to be captured in the state a real pharmacy can reach, and a
// fixture that grants everything can only ever show the fully-licensed case -
// which is how a whole class of "the tile is missing" defect stays invisible.
const ROLE = ROLE_FOR_FIXTURES;
useAuth.setState({
  user: {
    id: 'u1',
    username: 'mostafa',
    full_name: 'مصطفى',
    role: ROLE,
    branch_ids: ['b1'],
  } as never,
});

// THE SETUP WIZARD'S FOUR STEP COMPOSITIONS. The readiness fixture is one state - every step done,
// one warning left - so the wizard could only ever be photographed on its last step, and the other
// four had no frame at all. ?query= names which check is the outstanding one, which is exactly how
// the screen picks its step (lib/setup-steps.ts: the report names the one missing action). A variant
// that changes nothing writes no frame, so the value is checked against this table rather than
// passed through.
const SETUP_STEP_VARIANT =
  (params.get('page') ?? 'home') === 'setup' ? (params.get('query') ?? '') : '';

// THE WARNING THAT SURVIVES "DONE" HAD NO FRAME. The fixture's standing warning is the printer; the
// tax-credentials warning - the one whose API action is `contact_supplier`
// (first_run_readiness.py:226) and whose fix is half the owner's and half the vendor's - was not in
// the report at all, so the sentence written for it could not be photographed. ?query=tax puts the
// report in the state a real pharmacy reaches it in: every blocking step done, this one warning left.
if (SETUP_STEP_VARIANT === 'tax') {
  const base = fixtures['/api/v1/setup/readiness'] as {
    success: true;
    data: { checks: Array<Record<string, unknown>>; warnings?: string[] } & Record<string, unknown>;
  };
  fixtures['/api/v1/setup/readiness'] = {
    success: true,
    data: {
      ...base.data,
      overall: 'ready_with_warnings',
      ready: true,
      // THE STATE IS THE VERDICT STEP, and the report has to say so. The base fixture's next action
      // is the printer's test sheet, so a variant that only appended the warning landed on step 3 and
      // the tax row - which is drawn on the verdict card - was not in the frame at all. The frame was
      // named for the state it did not show. `contact_supplier` maps to the verdict step
      // (lib/setup-steps.ts), which is where a pharmacy actually meets this warning.
      next_action: 'contact_supplier',
      checks: [
        // The fixture already carries the tax check since the queue made it a required field, so
        // the variant replaces it rather than appending a second row - two rows with the same
        // label is a screen claiming two checks where the API has one.
        ...base.data.checks.filter((c) => c.key !== 'tax_credentials'),
        {
          key: 'tax_credentials',
          status: 'warning',
          blocking: false,
          action: 'contact_supplier',
          facts: { eta: 'credentials_missing', eda: 'channel_configured' },
        },
      ],
      warnings: [...new Set([...(base.data.warnings ?? []), 'tax_credentials'])],
    },
  };
}

// THE STATE AFTER «أنهيت التجهيز» IS PRESSED. Every owner ends here and no frame showed it: the
// wizard's own success state, where the finish button has become the sentence that it is done.
if (SETUP_STEP_VARIANT === 'done') {
  const base = fixtures['/api/v1/setup/readiness'] as {
    success: true;
    data: { checks: Array<Record<string, unknown>> } & Record<string, unknown>;
  };
  fixtures['/api/v1/setup/readiness'] = {
    success: true,
    data: {
      ...base.data,
      overall: 'ready',
      ready: true,
      setup_complete: true,
      next_action: null,
      open_blocking: [],
      warnings: [],
      checks: base.data.checks.map((c) => ({
        ...c,
        status: 'verified',
        blocking: false,
        action: null,
      })),
    },
  };
}

// THE STATE THE SCREEN DECLARES AND THIS FIXTURE COULD NOT RENDER. `states/setup.mjs` has carried
// `S9backupKeyBlocking` (`query: 'backup-key'`) since the night the backup link was measured, and the
// variant table below had no such row - so the fixture threw «?query=backup-key is not a setup step»
// and the frame was a blank card. A DECLARED STATE THAT CANNOT RENDER IS WORSE THAN AN UNDECLARED ONE:
// the pack claims coverage it does not have. This is the state a first install is in when the recovery
// key was never exported - every blocking step done, `backup_key` still open - and the report's next
// action is `export_backup_key`, which `lib/setup-steps.ts` maps to the verdict step, where the screen
// draws the hint and the link to /settings.
if (SETUP_STEP_VARIANT === 'backup-key') {
  const base = fixtures['/api/v1/setup/readiness'] as {
    success: true;
    data: { checks: Array<Record<string, unknown>> } & Record<string, unknown>;
  };
  fixtures['/api/v1/setup/readiness'] = {
    success: true,
    data: {
      ...base.data,
      // `backup_key` blocks a fresh install, so the report is not ready while it is open. Saying
      // `ready: true` here would be the fixture inventing a combination the API cannot produce.
      overall: 'not_ready',
      ready: false,
      setup_complete: false,
      // THE CHECK IS APPENDED, NOT MAPPED. The base fixture carries six of the API's ten checks and
      // `backup_key` is not one of them, so the `.map`-over-existing-rows shape the step variants use
      // would write no row at all and the screen would draw a verdict card with no backup line in it.
      checks: [
        ...base.data.checks.filter((c) => c.key !== 'tax_credentials'),
        {
          key: 'backup_key',
          status: 'pending',
          blocking: true,
          action: 'export_backup_key',
          facts: { exported: false },
        },
      ],
      open_blocking: ['backup_key'],
      warnings: [],
      next_action: 'export_backup_key',
    },
  };
}

if (
  SETUP_STEP_VARIANT &&
  SETUP_STEP_VARIANT !== 'tax' &&
  SETUP_STEP_VARIANT !== 'done' &&
  SETUP_STEP_VARIANT !== 'backup-key'
) {
  const STEP_CHECKS: Record<string, { key: string; action: string; status: string }> = {
    license: { key: 'license', action: 'activate_license', status: 'pending' },
    till: { key: 'till', action: 'create_till', status: 'pending' },
    printer: { key: 'printer', action: 'set_printer', status: 'pending' },
    catalog: { key: 'catalog', action: 'import_catalog', status: 'pending' },
    // THE TWO FAILURES NOBODY HAD LOOKED AT. `send_failed` is the state a printer actually fails
    // in - a sheet was sent and did not arrive - and a failed workbook import is what a first-run
    // owner hits with a bad file. Both are reachable in the product and neither had a frame, so
    // neither had been seen. They are step variants plus one fixture each, below.
    // THE CHECK NOBODY HAD PHOTOGRAPHED. It renders only when the database itself fails, and every
    // frame of this screen was taken on a healthy one - which is how «setup.action.repair_database»
    // sat on the screen as Latin text in an Arabic sentence. The action is the API's own constant
    // (first_run_readiness.py: ACTION_REPAIR_DATABASE).
    'database-failed': { key: 'database', action: 'repair_database', status: 'failed' },
    'printer-failed': { key: 'printer', action: 'test_print', status: 'failed' },
    'catalog-failed': { key: 'catalog', action: 'import_catalog', status: 'failed' },
    // A code this build has no words for. The step must fall back to its own sentence and print the
    // code as a detail line; `t()` would have printed the literal key instead, which is the defect
    // the errorTextForCode change fixed and this state is the picture of.
    'catalog-failed-unknown': { key: 'catalog', action: 'import_catalog', status: 'failed' },
  };
  const chosen = STEP_CHECKS[SETUP_STEP_VARIANT];
  if (!chosen) throw new Error(`?query=${SETUP_STEP_VARIANT} is not a setup step`);
  const base = fixtures['/api/v1/setup/readiness'] as {
    success: true;
    data: { checks: Array<Record<string, unknown>> } & Record<string, unknown>;
  };
  const checks = base.data.checks
    // The Tax Authority credentials are the fixture's standing warning; a variant that is about an
    // earlier step must not carry a later step's warning, or the frame shows two states at once.
    .filter((c) => c.key !== 'tax_credentials')
    .map((c) =>
      c.key === chosen.key
        ? { ...c, status: chosen.status, action: chosen.action, blocking: true }
        : c,
    );
  fixtures['/api/v1/setup/readiness'] = {
    success: true,
    data: {
      ...base.data,
      overall: 'not_ready',
      ready: false,
      checks,
      open_blocking: [chosen.key],
      warnings: [],
      next_action: chosen.action,
    },
  };
  // THE COUNTER STEP COULD NOT BE PHOTOGRAPHED, and the reason was this fixture, not the screen.
  // /api/v1/tills/current answered with a till, so the page drew its "already registered" branch
  // (page.tsx:417, `tillQuery.data?.till ? ... : the form`) while readiness said create_till - a
  // combination the product cannot be in. A fresh install answers with no till, so the variant that
  // is about the counter answers the way a fresh install does, and the form gets a frame.
  if (chosen.key === 'till') {
    (fixtures as Record<string, unknown>)['/api/v1/tills/current'] = {
      success: true,
      data: { till: null, client_address: null },
    };
  }
  if (SETUP_STEP_VARIANT === 'printer-failed') {
    (fixtures as Record<string, unknown>)['/api/v1/printer'] = {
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
          verdict: 'failed',
          reason: 'send_failed',
          sent_at: '2026-12-19T21:00:00Z',
          target: '192.168.1.41',
          bytes: 0,
          arabic_mode: null,
          unsupported_chars: 0,
          confirmed: null,
          confirmed_at: null,
          last_error: 'connection refused',
        },
      },
    };
  }
  if (SETUP_STEP_VARIANT === 'catalog-failed' || SETUP_STEP_VARIANT === 'catalog-failed-unknown') {
    (fixtures as Record<string, unknown>)['/api/v1/catalog/workbook-imports'] = {
      success: true,
      data: [
        {
          id: 'job-2',
          file_name: 'PharmaOS_catalog_Inventory_Import_bad.xlsx',
          status: 'failed',
          stage: 'items',
          counts: { rows_read: 10, accepted: 0 },
          batch_code: null,
          // A CODE THAT NAMES A CAUSE, not the generic 'stopped before completing': the
          // state's whole job is to tell a pharmacist what was wrong with the file.
          error_code: SETUP_STEP_VARIANT === 'catalog-failed-unknown' ? 'E-CAT-999' : 'E-CAT-012',
          started_at: '2026-12-19T20:50:00Z',
          finished_at: '2026-12-19T20:51:00Z',
          created_at: '2026-12-19T20:50:00Z',
          retryable: true,
          interrupted: false,
          recoverable: true,
        },
      ],
    };
  }
}

const client = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
});

// One entry, several pages: ?page=settings renders the settings screen inside
// the real shell, so a capture shows the shell and the screen together.
const PAGES: Record<string, () => React.ReactElement> = {
  // LOGIN IS THE ONE PAGE WITH NO AUTH IN FRONT OF IT and the one a pharmacy meets every morning on the till,
  // with a thumb. It had no harness arm, so the one button this lane changed there could not be measured - a
  // change nobody measured is not a fix. It is a client component with no server data of its own; the licence
  // status it asks for answers through the harness's fetch shim like every other page's query.
  login: () => <LoginPage />,
  // THE LICENCE RECOVERY SCREEN, in its three states. It is the screen a paying customer meets at their
  // worst moment - the till will not open - and until this page existed it had no frame and nobody had
  // looked at it: a rewrite that compiles and passes the suite is not a screen somebody has seen.
  //   ?page=license&state=never|lost|tamper
  license: () => {
    const state = (new URLSearchParams(window.location.search).get('state') ?? 'never') as
      | 'never'
      | 'lost'
      | 'tamper';
    return (
      <LicenseRecoveryCard
        state={state}
        hwid="A1B2-C3D4-E5F6-7890"
        licenseMessage=""
        tamperWithSession={state === 'tamper'}
        canClearTamper={state === 'tamper'}
        onRetry={() => undefined}
        onSignIn={() => undefined}
        onActivated={() => undefined}
        onCleared={() => undefined}
      />
    );
  },
  home: () => <Home />,
  // The notification list: the second surface that renders an alert body, and the
  // one where a diagnostic param used to reach the screen verbatim.
  notifications: () => <NotificationsPage />,
  // النواقص: the shortage list. ?query= rows|market|empty|filtered|error|loading|nobranch
  // selects the state, ?open=add|subs|picker opens a dialog.
  shortages: () => <ShortagesPage />,
  // THE STOCKTAKE SCREEN HAD NO ARM, so the one thing it does when the branch read answers empty - return
  // the no-branch state - had never been photographed. It is the same first read as every other screen, so
  // ?query=nobranch reaches it the same way.
  stocktake: () => <StocktakePage />,
  // The records section's own screen: the audit trail. It had no page and no frame
  // until tonight, which is why every audited operation in the product was write-only.
  //   ?page=audit&audit=week|empty  and the chain check is a click, so a state that
  //   shows its verdict presses the button and asserts the result.
  audit: () => <AuditLogPage />,
  inventory: () => <Inventory />,
  reports: () => <Reports />,
  settings: () => <Settings />,
  // The roles screen, where a role's code is the one field the whole product keys on.
  roles: () => <RolesPage />,
  // The section's people screen: the one place a pharmacy decides who may do what, and the only
  // screen where a control is disabled for the reader's own row.
  users: () => <UsersPage />,
  // The handsets a pharmacy trusts. A pairing code is read aloud and compared with the phone, so the
  // code has to be legible at both widths.
  devices: () => <DevicesPage />,
  // Operational health: the screen the owner reads instead of calling support.
  health: () => <SystemHealthPage />,
  alerts: () => <AlertsPage />,
  about: () => <AboutPage />,
  // The two privacy screens (plan 4.1). `?person=` preselects the person the state is about.
  privacy: () => <PrivacyPage />,
  pos: () => <Pos />,
  returns: () => <Returns />,
  catalog: () => <Catalog />,
  design: () => <Design />,
  // The design grid, with its frames pointed at this harness's own page: an iframe's viewport is the width in
  // its attribute, so four frames of 390 and 1440 are four real viewports even though there is no server here.
  designGrid: () => <WidthGrid frameSrc={(theme) => `page.html?theme=${theme}&page=designStage`} />,
  // The isolated stage: one theme per document, which is what an overlay can be judged on. The
  // gallery keeps both themes side by side for a person to look at; the instrument gets one.
  designStage: () => (
    <DesignStageView
      theme={new URLSearchParams(window.location.search).get('theme') === 'dark' ? 'dark' : 'light'}
    />
  ),
  // The cashier's shift screen. It was not in this map, so a capture asked for it and got
  // the home page instead - which is the failure the comment at the top of the fallback
  // warns about. The money captions here sit above the figures that decide whether a drawer
  // balances, and they were the smallest text on the page.
  cashier: () => <Cashier />,
  // الأرصدة الافتتاحية: approving an opening balance moves stock into the pharmacy and reversing it
  // moves stock back out, so this screen carries two of the stock-moving confirmations. It had no page
  // key, so a capture asked for it and got the home page - the fallback the map's own comment warns about.
  opening: () => <OpeningBalancesPage />,
  // THE PRESCRIPTION REGISTER (الوصفات). It had no entry in this map and no fixture anywhere,
  // so every capture asked for it and got the home page - a legal-record screen with no frame
  // in the evidence set at all. Its states are declared in states.mjs with assertions.
  prescriptions: () => <Prescriptions />,
  // THE PRESCRIPTION AS PAPER. `.receipt-print` is display:none on a display, so this page is
  // loaded under print media emulation (print-only.mjs) and is the only way to see what a
  // pharmacist hands the patient. ?query=80mm | a5 picks the roll or the sheet.
  rxprint: () => (
    <PrescriptionPrintSheet
      detail={RX_DETAIL as never}
      pharmacy="صيدلية النور"
      patient="سعاد إبراهيم"
      paper={params.get('query') === 'a5' ? 'a5' : params.get('query') === '58mm' ? '58mm' : '80mm'}
    />
  ),
  // ONE COUNTER'S 80mm Z REPORT, ON ITS OWN PAGE. The sheet lives inside the cashier screen
  // behind a counter picker and a request for that counter's day, so no gate could reach it:
  // check:receipt-print asked for `.till-z-print` on a page that never rendered it and said so
  // ("the sheet did not render"), which is a failure rather than a pass. This page is the
  // sheet's own subject, rendered with the fixture the fetch stub answers for a till_id.
  zreport: () => (
    <TillZReport
      branchId="b1"
      tills={[{ id: 't1', code: 'T1', label: 'كاشير 1' }]}
      sessionTillId="t1"
      currency="EGP"
    />
  ),
  // The e-receipt queue. The state column and the "not accepted" filter had no frame at
  // all, which is how a state nobody could see stayed that way.
  compliance: () => <Compliance />,
  // The exchange screen (الاستبدال). It lived only inside the returns page's third tab,
  // so no capture could reach it: a money screen with no frame in the evidence set.
  exchange: () => <ExchangePanel branchId="b1" currency="EGP" />,
  // Wave 1 coverage: money routes that had no frame. Finance first.
  finance: () => <FinancePage />,
  // THE PERIOD SCREEN (plan ٥.٣), which was declared unreachable and therefore had never been
  // looked at. A month close is a signature on a figure, and the two dialogs that take it - the
  // close, which re-reads the month before signing it, and the reopen, which demands a reason and
  // records a name - are decisions about money. A screen whose dialogs nothing can open is a screen
  // whose decisions have never been measured.
  periods: () => <PeriodsPage />,
  tills: () => <TillsPage />,
  receivables: () => <ReceivablesPage />,
  // THREE SCREENS THAT HAD NO PAGE, so no render gate could see them: the pages holding most of the raw
  // <input> elements in the product. A page with no harness page is a page no gate measures, and a page no
  // gate measures keeps its raw controls - that is why these three are here.
  customers: () => <CustomersPage />,
  // ONE PERSON, on the route that owns a tab. The strip has to name this tab before the profile read
  // lands, and that name is the whole subject of the tab-title round: without this arm there was no
  // frame of it at all. `?id=` is read by the navigation shim; `?route=/customers/<id>` seeds the strip.
  'customers-detail': () => <CustomerProfilePage />,
  // ONE EMPLOYEE, all eight sections. The page landed at 52a81c12 and had never been photographed
  // because the harness had no arm for it at all: a page no gate measures is a page nobody looks at.
  'staff-detail': () => <StaffPersonPage />,
  purchases: () => <PurchasesPage />,
  setup: () => <SetupPage />,
  // The printed receipt, with the numbers a pharmacy actually prints: a national
  // id, a tax registration number, an invoice number, a date, money with a
  // currency symbol. Captured under print emulation, which is what a printer
  // sees, rather than asserted as an attribute.
  receipt: () => (
    <PrintableReceipt
      receipt={
        {
          pharmacy_name: 'صيدلية النور',
          branch_name: 'فرع المهندسين',
          address: '١٢ شارع جامعة الدول العربية، المهندسين',
          phone: '0223456789',
          license_number: 'LIC-2026-004417',
          tax_registration_no: '512-345-678',
          invoice_number: 'INV-2026-000123',
          // Day-first, because that is what the server composes now (receipt_datetime_display).
          // The old ISO string here was hand-written and made every frame look right while
          // the real product printed ISO on paper. TRANSITIONAL: the POS lane is replacing this
          // whole object with a captured payload, which supersedes this line - keep that one and
          // drop this, rather than keeping both.
          created_at_display: '16/12/2026 03:41',
          paper_size: '80mm',
          currency_symbol: 'ج.م',
          // the fixture reconciles: 84.00 + 36.00 + 3,000.00 = 3,120.00,
          // less 4.50 = 3,115.50, tendered 3,200.00, change 84.50. A capture
          // whose own numbers do not add up cannot catch a totals defect.
          subtotal: '3,120.00',
          discount: '4.50',
          tax: '0.00',
          total: '3,115.50',
          // the two rows a pharmacist actually checks at the counter
          tendered_amount: '3200.00',
          change_amount: '84.50',
          payment_method: 'cash',
          payment_method_display: 'نقدي',
          currency_code: 'EGP',
          lines: [
            {
              name: 'أموكسيسيلين 500',
              quantity: '2',
              unit_name: 'عبوة',
              unit_price: '42.00',
              line_total: '84.00',
            },
            {
              name: 'باراسيتامول 500',
              quantity: '1',
              unit_name: 'شريط',
              unit_price: '36.00',
              line_total: '36.00',
            },
            // a line big enough to cross a thousands separator: the comma is a
            // neutral, so this is where a group can reorder if isolation is wrong
            {
              name: 'سيفترياكسون 1 جم',
              quantity: '12',
              unit_name: 'فيال',
              unit_price: '250.00',
              line_total: '3000.00',
            },
          ],
        } as never
      }
    />
  ),
  // The card on its own, so a capture shows it rather than the page it sits
  // below the fold in.
  card: () => (
    <div className="mx-auto max-w-3xl p-6">
      <AppSettingsCard />
    </div>
  ),
};
// Packaging levels for a seeded line. One level by default, because that is what the
// import actually produces: the release pipeline creates exactly one sellable level per
// medication (services/catalog_pipeline/release.py, level 1 from the workbook's unit
// code), so a two-level line is a state a real pharmacy does not have unless someone
// built it by hand through the catalog API. The one-level line is therefore the honest
// default for round evidence, and `cart=multiunit` exists to render the other case for
// the fix that turns a one-option select into a static label.
const lineLevels = (price: string) => [
  {
    id: 'p1',
    level: 1,
    name_ar: 'علبة',
    selling_price: price,
    is_default_sale: true,
    smallest_unit_factor: '1',
  },
];
const twoLevels = (price: string) => [
  ...lineLevels(price),
  {
    id: 'p2',
    level: 2,
    name_ar: 'شريط',
    selling_price: (Number(price) / 10).toFixed(2),
    is_default_sale: false,
    smallest_unit_factor: '10',
  },
];

// A sale in the cart, on request. The sale screen had only ever been captured
// empty, so every review of it - the totals, the line columns, the discount row -
// was a review of a screen with nothing on it.
if (params.get('cart') === '1') {
  const line = (id: string, name: string, price: string, qty: string) => ({
    medicationId: id,
    name,
    shelfLocation: 'A-3',
    levels: lineLevels(price),
    packagingId: 'p1',
    unitName: 'علبة',
    unitPrice: price,
    qty,
    requiresPrescription: false,
    controlled: false,
    prescriptionItemId: null,
    prescriptionRemainingHint: null,
    expiryWarning: null,
  });
  usePosCarts.setState({
    carts: {
      [DEFAULT_CART_KEY]: [
        line('m1', 'باراسيتامول 500 مجم', '12.50', '2'),
        line('m2', 'أموكسيسيلين 500 مجم', '34.00', '1'),
        line('m3', 'فيتامين د 5000 وحدة', '85.75', '3'),
      ],
    },
  });
}

// S4 heavy: the state the matrix calls for and round 1 had never seen - twenty
// lines, one of them carrying a real trade name of sixty characters or more. It is
// the state that decides whether the name column is big enough rather than merely
// not clipping.
if (params.get('cart') === 'heavy') {
  const LONG = 'أموكسيسيلين 500 مجم + كلافولانيك أسيد 125 مجم أقراص مغلفة 14 قرص';
  const line = (id: string, name: string, price: string, qty: string) => ({
    medicationId: id,
    name,
    shelfLocation: id === 'm1' ? 'A-3' : null,
    levels: lineLevels(price),
    packagingId: 'p1',
    unitName: 'علبة',
    unitPrice: price,
    qty,
    requiresPrescription: false,
    controlled: false,
    prescriptionItemId: null,
    prescriptionRemainingHint: null,
    expiryWarning: null,
  });
  // THE NAME CARRIED THE ROW ORDINAL, IN THE SLOT WHERE A STRENGTH GOES. «باراسيتامول 500 مجم 2»
  // through «… 20» made one medicine read as nineteen strengths, and a seat at 5x read «4 مجم» on a
  // 500 mg product - twice, in two rounds, before anyone proved the number was the line's index.
  // The proof was that the strings do not renumber when a row is deleted: the ordinal is in the
  // name, not beside it. Twenty real products, no ordinals, and the form stays in the name where a
  // pharmacist reads it.
  const NAMES = [
    LONG,
    'باراسيتامول 500 مجم 20 قرص',
    'باراسيتامول 250 مجم 20 قرص',
    'أموكسيسيلين 500 مجم 16 كبسولة',
    'سيفيكسيم 400 مجم 10 كبسولات',
    'إيبوبروفين 400 مجم 20 قرص',
    'أوميبرازول 20 مجم 14 كبسولة',
    'ميتفورمين 500 مجم 30 قرص',
    'أملوديبين 5 مجم 30 قرص',
    'أتورفاستاتين 20 مجم 30 قرص',
    'لوراتادين 10 مجم 20 قرص',
    'سيتريزين 10 مجم 20 قرص',
    'ديكلوفيناك 50 مجم 20 قرص',
    'رانيتيدين 150 مجم 20 قرص',
    'دومبيريدون 10 مجم 30 قرص',
    'سالبيوتامول 2 مجم 20 قرص',
    'بريدنيزولون 5 مجم 20 قرص',
    'كلاريثروميسين 500 مجم 14 قرص',
    'ميترونيدازول 500 مجم 20 قرص',
    'فوروسيميد 40 مجم 20 قرص',
  ];
  // THE INDEX IS GUARDED, AND THE GUARD CANNOT FIRE. `NAMES` has twenty entries and the loop reads
  // indices 0..19, so this is not an off-by-one - it is `noUncheckedIndexedAccess` refusing to let an
  // index expression be a string, and the branch head would not build because of it. The fallback names
  // the line rather than the product, so a future edit that shortens the list shows up as `صنف 7` in a
  // frame instead of a type error nobody runs.
  const nameAt = (index: number): string => NAMES[index] ?? `صنف ${index + 1}`;
  const lines = [line('m1', nameAt(0), '34.00', '1')];
  for (let i = 2; i <= 20; i += 1) lines.push(line(`m${i}`, nameAt(i - 1), '12.50', '1'));
  usePosCarts.setState({ carts: { [DEFAULT_CART_KEY]: lines } });
}

// A payable cart: the state L2.7 needs and the one no seeded cart has produced yet.
// The two states above both come back with pay disabled, because the stock the cart
// store is checked against is the fixture catalogue and those lines ask for more than
// it holds. This one seeds lines whose fixture stock is well above the quantity, so the
// enabled side of the comparison exists.
if (params.get('cart') === 'payable') {
  const line = (id: string, name: string, price: string, qty: string, shelf: string | null) => ({
    medicationId: id,
    name,
    shelfLocation: shelf,
    levels: lineLevels(price),
    packagingId: 'p1',
    unitName: 'علبة',
    unitPrice: price,
    qty,
    requiresPrescription: false,
    controlled: false,
    prescriptionItemId: null,
    prescriptionRemainingHint: null,
    expiryWarning: null,
  });
  usePosCarts.setState({
    carts: {
      [DEFAULT_CART_KEY]: [
        line('m4', 'باراسيتامول 500 مجم 20 قرص', '12.00', '1', 'A-3'),
        line('m1', 'أموكسيسيلين 500 مجم', '35.00', '1', 'A1'),
      ],
    },
  });
}

// ONE clean line, for the frame that has to show the sale-ending control at rest: the payable
// cart above is two lines, and a reach frame should not leave the reader wondering which line a
// blocked control belonged to. Same shape, one line, stock well above the quantity.
//
// THE LINE HAS TO BE ONE THE STOCK FIXTURE CAN SELL, and this is the reason no frame ever showed
// an enabled «دفع»: fixtures/pos.ts gives m4 the expired batch (`unsellable` / reason expired) and
// m5 a quarantined one, by design, because those two rows are what the shelf sentence is for. A
// cart seeded from m4 therefore reads `expired` at the pay gate and the control is drawn disabled -
// correctly. m1 is the fixture's counted, sellable medicine, so a cart built from m1 is the only
// one this catalogue can actually pay for.
if (params.get('cart') === 'payable1') {
  usePosCarts.setState({
    carts: {
      [DEFAULT_CART_KEY]: [
        {
          medicationId: 'm1',
          name: 'أموكسيسيلين 500 مجم',
          shelfLocation: 'A1',
          levels: lineLevels('35.00'),
          packagingId: 'p1',
          unitName: 'علبة',
          unitPrice: '35.00',
          qty: '1',
          requiresPrescription: false,
          controlled: false,
          prescriptionItemId: null,
          prescriptionRemainingHint: null,
          expiryWarning: null,
        },
      ],
    },
  });
}

// TWO LINES THAT CAN ACTUALLY BE PAID FOR. `payable` seeds m4, which the fixture gives an expired
// batch (deliberately - it is the row the shelf sentence is for), so «دفع» is drawn disabled there
// and no capture of a busy SERVER can be taken from behind a blocked control: the press never
// happens. m1 and m2 are the fixture's counted, sellable medicines, so a cart built from them is
// payable and the sale request is the one that meets the 503.
if (params.get('cart') === 'payable2') {
  const line = (id: string, name: string, price: string, shelf: string) => ({
    medicationId: id,
    name,
    shelfLocation: shelf,
    levels: lineLevels(price),
    packagingId: 'p1',
    unitName: 'علبة',
    unitPrice: price,
    qty: '1',
    requiresPrescription: false,
    controlled: false,
    prescriptionItemId: null,
    prescriptionRemainingHint: null,
    expiryWarning: null,
  });
  usePosCarts.setState({
    carts: {
      [DEFAULT_CART_KEY]: [
        line('m1', 'أموكسيسيلين 500 مجم', '35.00', 'A1'),
        line('m2', 'أوجمنتين 1 جم 14 قرص', '48.00', 'B4'),
      ],
    },
  });
}

// S13 the stock transition: one line ordered ABOVE its stock, so the page is blocked
// at first paint and a single decrement clears it. Every other cart state is either
// blocked from the start with no way down (its short lines have no stock at all) or
// clear with the stepper refusing to go past the limit, so no state in the set has
// ever changed the blocking sentence while the page was open - which is the only
// moment a live region matters.
if (params.get('cart') === 'tight') {
  const line = (id: string, name: string, price: string, qty: string) => ({
    medicationId: id,
    name,
    shelfLocation: 'A-3',
    levels: lineLevels(price),
    packagingId: 'p1',
    unitName: 'علبة',
    unitPrice: price,
    qty,
    requiresPrescription: false,
    controlled: false,
    prescriptionItemId: null,
    prescriptionRemainingHint: null,
    expiryWarning: null,
  });
  usePosCarts.setState({
    carts: {
      [DEFAULT_CART_KEY]: [
        line('m1', 'باراسيتامول 500 مجم', '12.50', '2'),
        line('m3', 'فيتامين د 5000 وحدة', '85.75', '1'),
      ],
    },
  });
}

// The two-level case, for the fix that must render a static label when a line has one
// level and a select when it has more. Not round evidence: it is the state the fix is
// proved in, and production imported data does not reach it.
if (params.get('cart') === 'multiunit') {
  usePosCarts.setState({
    carts: {
      [DEFAULT_CART_KEY]: [
        {
          medicationId: 'm4',
          name: 'باراسيتامول 500 مجم 20 قرص',
          shelfLocation: 'A-3',
          levels: twoLevels('12.00'),
          packagingId: 'p1',
          unitName: 'علبة',
          unitPrice: '12.00',
          qty: '1',
          requiresPrescription: false,
          controlled: false,
          prescriptionItemId: null,
          prescriptionRemainingHint: null,
          expiryWarning: null,
        },
      ],
    },
  });
}

// A held sale: one cart waiting in the parked list, with a customer attached. The lens
// names the state and no fixture could produce it, because the list is read from the API
// rather than seeded into a store. The row is the shape parked_json returns; the cart
// lines are the POS's own serialisation (camelCase, see lib/parked-cart.ts), and the
// customer is the link, which is what the resume path reads.
fixtures['/api/v1/pos/parked'] = {
  success: true,
  data: [
    {
      id: 'pk1',
      branch_id: 'b1',
      status: 'parked',
      label: 'انتظار العميل',
      customer_id: 'c1',
      cart: {
        lines: [
          {
            medicationId: 'm4',
            packagingId: 'p1',
            quantity: '1',
            name: 'باراسيتامول 500 مجم 20 قرص',
            shelfLocation: 'A-3',
            levels: [
              {
                id: 'p1',
                level: 1,
                name_ar: 'علبة',
                selling_price: '12.00',
                is_default_sale: true,
                smallest_unit_factor: '1',
              },
            ],
            unitName: 'علبة',
            unitPrice: '12.00',
            requiresPrescription: false,
            controlled: false,
            prescriptionItemId: null,
            prescriptionRemainingHint: null,
          },
        ],
        customer: { id: 'c1', name: 'سارة أحمد', phone: '01000000000' },
      },
      line_count: 1,
      expected_total: '12.00',
      currency_code: 'EGP',
      parked_at: '2026-12-16T11:00:00+02:00',
      resumed_at: null,
      resumed_by: null,
      cancelled_at: null,
      resumed_invoice_id: null,
      created_by: 'u1',
    },
    // A second held sale, because a stacked list with one row cannot show whether
    // rows separate - which is most of what that layout has to get right.
    {
      id: 'pk2',
      branch_id: 'b1',
      status: 'parked',
      label: 'طلب تليفون',
      customer_id: 'c2',
      cart: {
        lines: [
          {
            medicationId: 'm5',
            packagingId: 'p2',
            quantity: '2',
            name: 'أموكسيسيلين 500 مجم 12 كبسولة',
            shelfLocation: 'B-1',
            levels: [
              {
                id: 'p2',
                level: 1,
                name_ar: 'علبة',
                selling_price: '34.00',
                is_default_sale: true,
                smallest_unit_factor: '1',
              },
            ],
            unitName: 'علبة',
            unitPrice: '34.00',
            requiresPrescription: false,
            controlled: false,
            prescriptionItemId: null,
            prescriptionRemainingHint: null,
          },
        ],
        customer: { id: 'c2', name: 'محمود علي', phone: '01111111111' },
      },
      line_count: 2,
      expected_total: '68.00',
      currency_code: 'EGP',
      parked_at: '2026-12-16T09:15:00+02:00',
      resumed_at: null,
      resumed_by: null,
      cancelled_at: null,
      resumed_invoice_id: null,
      created_by: 'u2',
    },
  ],
};

// ============================ PARKED-SALES VARIANTS ============================
// The resting fixture above is two open carts and nothing else, so the states that decide whether a
// held sale survives the night - a cart this till is holding, a cart ANOTHER till is holding, a cart
// with no description and no customer, a list long enough to scroll - had no picture at all. ?parked=
// selects them. The rows are built from the two declared above so the shape stays parked_json's, and
// every variant is listed here rather than in a second fixture file: a variant that is not on this
// list is the default, so a typo in the URL photographs the default and says so in its own frame.
//
// `hold` carries a cart resumed by ANOTHER cashier (u2) and a cancelled one as well as the two live
// states. Those two are the rows the screen has to be measured on, not the rows it chooses to draw:
// with status=all the API returns them, and the client filter is the only thing standing between the
// reader and a cart somebody else is working. A variant that left them out could not measure that.
type ParkedFixtureRow = {
  id: string;
  branch_id: string;
  status: string;
  label: string | null;
  customer_id: string | null;
  cart: { lines: Array<Record<string, unknown>>; customer?: Record<string, unknown> | null };
  line_count: number;
  expected_total: string | null;
  currency_code: string | null;
  parked_at: string;
  resumed_at: string | null;
  resumed_by: string | null;
  cancelled_at: string | null;
  resumed_invoice_id: string | null;
  created_by: string | null;
  created_by_name?: string | null;
  resumed_by_name?: string | null;
};

{
  const base = (fixtures['/api/v1/pos/parked'] as { data: ParkedFixtureRow[] }).data;
  const parkedRow = base[0]!;
  const row = (over: Partial<ParkedFixtureRow>): ParkedFixtureRow => ({
    ...parkedRow,
    ...over,
  });
  // n copies of one line, so a line count and the "و{n} غيرها" tail are arithmetic rather than typed.
  const lines = (n: number) =>
    Array.from({ length: n }, (_, i) => ({
      ...(parkedRow.cart.lines[0] as Record<string, unknown>),
      medicationId: `m${i + 10}`,
      name: [
        'باراسيتامول 500 مجم 20 قرص',
        'أموكسيسيلين 500 مجم 12 كبسولة',
        'أوميبرازول 20 مجم 14 كبسولة',
        'ميتفورمين 500 مجم 30 قرص',
        'لوراتادين 10 مجم 10 أقراص',
        'سالبيوتامول بخاخ 100 ميكروجرام',
      ][i % 6],
    }));
  const variant = params.get('parked') ?? 'default';
  const rows: ParkedFixtureRow[] =
    variant === 'empty'
      ? []
      : variant === 'hold'
        ? [
            // An open cart somebody else parked.
            { ...base[1]!, id: 'pk2' },
            // THIS till's claim: resumed by u1, which is the harness's own cashier.
            row({
              id: 'pk3',
              status: 'resumed',
              label: 'سلة أم أحمد',
              customer_id: 'c3',
              cart: {
                ...parkedRow.cart,
                lines: lines(3),
                customer: { id: 'c3', name: 'هدى سيد', phone: '01222222222' },
              },
              line_count: 3,
              expected_total: '96.50',
              parked_at: '2026-12-19T18:40:00+02:00',
              resumed_at: '2026-12-19T18:52:00+02:00',
              resumed_by: 'u1',
              created_by: 'u1',
            }),
            // ANOTHER till's claim: resumed by u2. Nothing on this screen is supposed to be able to
            // release it, and whether it is drawn at all is the question this row exists to answer.
            row({
              id: 'pk4',
              status: 'resumed',
              label: 'فاتورة شركة النور',
              customer_id: 'c4',
              cart: {
                ...parkedRow.cart,
                lines: lines(2),
                customer: { id: 'c4', name: 'شركة النور', phone: '0223333333' },
              },
              line_count: 2,
              expected_total: '210.00',
              parked_at: '2026-12-19T16:05:00+02:00',
              resumed_at: '2026-12-19T17:30:00+02:00',
              resumed_by: 'u2',
              created_by: 'u2',
            }),
            // Abandoned before this screen was opened: must not be listed.
            row({
              id: 'pk5',
              status: 'cancelled',
              label: 'سلة ملغاة',
              cancelled_at: '2026-12-19T15:00:00+02:00',
              created_by: 'u2',
            }),
          ]
        : variant === 'edge'
          ? [
              // Everything the row can be missing, missing at once.
              row({
                id: 'pk6',
                label: null,
                customer_id: null,
                cart: { lines: lines(1), customer: null },
                line_count: 1,
                expected_total: null,
                currency_code: null,
                parked_at: '2026-12-19T20:58:00+02:00',
                created_by: 'u1',
              }),
              // Six lines: three names and "و3 غيرها". Four is the boundary the tail starts after.
              row({
                id: 'pk7',
                label: 'طلب الوصفة الشهرية لأم محمد عبد الرحمن السيد إبراهيم',
                customer_id: 'c7',
                cart: {
                  ...parkedRow.cart,
                  lines: lines(6),
                  customer: {
                    id: 'c7',
                    name: 'محمد عبد الرحمن السيد إبراهيم',
                    phone: '01033333333',
                  },
                },
                line_count: 6,
                expected_total: '1240.75',
                parked_at: '2026-12-18T09:05:00+02:00',
                created_by: 'u2',
              }),
              // Exactly four: one more than the three the row shows.
              row({
                id: 'pk8',
                label: 'طلب تليفون',
                customer_id: 'c8',
                cart: {
                  ...parkedRow.cart,
                  lines: lines(4),
                  customer: { id: 'c8', name: 'سيد رجب', phone: '01044444444' },
                },
                line_count: 4,
                expected_total: '310.00',
                parked_at: '2026-12-19T19:10:00+02:00',
                created_by: 'u1',
              }),
            ]
          : variant === 'nototal'
            ? [
                // A CART PARKED WITHOUT A TOTAL, under the label the delete driver already knows. This is
                // the state the confirmation got wrong: the money slot fell back to «بدون عميل», so the
                // dialog said the cart had no customer where the amount goes.
                row({
                  id: 'pk9',
                  label: 'انتظار العميل',
                  expected_total: null,
                  currency_code: null,
                  cart: { ...parkedRow.cart, lines: lines(2) },
                  line_count: 2,
                }),
              ]
            : variant === 'many'
              ? Array.from({ length: 12 }, (_, i) =>
                  row({
                    id: `pkm${i + 1}`,
                    label: `طلب رقم ${i + 1}`,
                    cart: {
                      ...parkedRow.cart,
                      lines: lines(1 + (i % 4)),
                      customer: { id: `cm${i}`, name: `عميل ${i + 1}`, phone: '0100000000' },
                    },
                    line_count: 1 + (i % 4),
                    expected_total: String(12 + i * 7),
                    parked_at: `2026-12-19T${String(8 + i).padStart(2, '0')}:20:00+02:00`,
                  }),
                )
              : base;
  // THE SERVER SENDS THE NAMES BESIDE THE IDS (parked_sale_service.display_names), because a till
  // cannot read the users table. The fixture has to carry them too or the row's «علقها» line is
  // measured against a payload the product never receives.
  const NAMES: Record<string, string> = { u1: 'مصطفى', u2: 'أحمد سمير' };
  for (const r of rows) {
    r.created_by_name = r.created_by ? (NAMES[r.created_by] ?? null) : null;
    r.resumed_by_name = r.resumed_by ? (NAMES[r.resumed_by] ?? null) : null;
  }
  fixtures['/api/v1/pos/parked'] = { success: true, data: rows };
}

// ?open=parked opens the held-sale list, which is a state a resting capture cannot show
// and the lens asks for.
// THE «المزيد» MENU OPEN, AS ITS OWN STATE. It has been on screen all along and was never declared, so the only
// time the gate measured it was by accident - while the parked handler opened the menu and had not yet opened
// the list. A state that is measured by accident is a state that stops being measured the moment the accident
// is fixed, which is exactly what happened: the F7 hint inside this menu measured 4.23:1 once and then went
// unmeasured again. Declared here so the gate holds it, and hooked on [data-pos-menu-parked], which only
// exists while the menu is open.
if (params.get('open') === 'menu') {
  setTimeout(() => {
    const item = document.querySelector('[data-pos-menu-parked]') as HTMLElement | null;
    if (item) return;
    const more = Array.from(document.querySelectorAll('button')).find((b) =>
      (b.textContent || '').trim().startsWith('المزيد'),
    ) as HTMLElement | undefined;
    if (!more) {
      markOpenMissing('open=menu: no «المزيد» menu trigger on the page');
      return;
    }
    more.click();
    setTimeout(() => {
      if (!document.querySelector('[data-pos-menu-parked]')) {
        markOpenMissing(
          'open=menu: the menu trigger was clicked and [data-pos-menu-parked] still is not there',
        );
      }
    }, 500);
  }, 1600);
}

const posOpen = params.get('open');
if (posOpen === 'parked' || posOpen === 'parked-delete-confirm') {
  setTimeout(async () => {
    // BY PREFIX, NOT BY EXACT NAME. The trigger's accessible name now carries the count and its noun -
    // «المزيد - المبيعات المعلّقة (2)» - because a bare «المزيد (2)» named a menu and then a number with
    // nothing saying what it counted. An exact match on «المزيد» stopped finding the control, and the state
    // reported "never reached" against a screen that was drawing it.
    const more = renderedNode('button[aria-haspopup="menu"][aria-label^="المزيد"]');
    if (!more) return markOpenMissing('parked driver: no visible More menu trigger');
    (more as HTMLButtonElement).click();
    const item = await waitForRendered('[data-pos-menu-parked]');
    if (!item) return markOpenMissing('parked driver: no visible Parked Sales menu item');
    (item as HTMLButtonElement).click();
    if (posOpen === 'parked') {
      // THE LIST IS THE STATE. Clicking the menu item is what opens it, and the branch used to return here
      // without a handshake - so a parked list that opened perfectly was refused as "never arrived".
      markOpenDone('open=parked');
      return;
    }
    const remove = await waitForRendered('[role="dialog"] button', (el) => {
      const row = el.closest('tr, li') as HTMLElement | null;
      return (
        (el as HTMLButtonElement).innerText.trim() === 'حذف البيع المعلّق' &&
        row?.innerText.includes('انتظار العميل') === true
      );
    });
    if (!remove)
      return markOpenMissing(
        'parked-delete-confirm driver: no visible Delete action for the waiting-customer sale',
      );
    (remove as HTMLButtonElement).click();
  }, 1600);
}

// THE PARK DIALOG, WHICH IS REACHED DIFFERENTLY AT EACH WIDTH. At 1440 the park control is its own
// button; at 390 the whole toolbar is hidden (max-sm:hidden on the wrapper) and the same action lives
// inside «المزيد». The driver takes whichever one is RENDERED rather than assuming a width, because a
// driver that clicks a hidden node reports a state it never reached.
if (posOpen === 'park') {
  setTimeout(async () => {
    let park = renderedNode(
      'button',
      (el) => (el as HTMLElement).innerText.trim() === 'تعليق البيع',
    );
    if (!park) {
      const more = renderedNode('button[aria-haspopup="menu"][aria-label="المزيد"]');
      if (!more)
        return markOpenMissing('park driver: no visible park button and no visible More trigger');
      (more as HTMLButtonElement).click();
      park = await waitForRendered(
        'button',
        (el) => (el as HTMLElement).innerText.trim() === 'تعليق البيع',
      );
    }
    if (!park) return markOpenMissing('park driver: no rendered «تعليق البيع» control');
    (park as HTMLButtonElement).click();
  }, 1600);
}

// THE DISCOUNT APPROVAL, WHICH IS FOUR INTERACTIONS AND NOT ONE. Open the panel, type a percent, close it, press
// Pay - and the approval is raised by the pay path because the discount is above what a cashier may give. The form
// fill is asserted before the click that follows it: a form that rejected the value would otherwise produce the same
// NOT RUN as a form nobody filled, and the next person would debug the dialog instead of the form.
if (posOpen === 'discount-approval') {
  const setValue = (el: HTMLInputElement, value: string) => {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    setter?.call(el, value);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  };
  setTimeout(async () => {
    // TWO SHAPES, ONE FACT. Below lg the discount field lives in a panel behind a control; at lg and
    // above the field is inline on the card and there is no control to click - the control is
    // `lg:hidden` and the panel's own button is `sm:hidden`, so a driver that insists on the control
    // reports "no discount control" against a screen that draws the field itself. The state is about
    // whether approval is DEMANDED, and the field is where the percent is set at every width.
    const trigger = renderedNode('[data-pos-discount-open]');
    if (trigger) {
      (trigger as HTMLButtonElement).click();
      const panel = await waitForRendered('[role="dialog"]');
      const field = panel?.querySelector('input[inputmode="decimal"]') as HTMLInputElement | null;
      if (!field)
        return markOpenMissing('discount-approval: the panel opened without its percent field');
      setValue(field, '25');
      if (field.value !== '25')
        return markOpenMissing(
          `discount-approval: the percent field holds "${field.value}" after typing 25`,
        );
      // ESCAPE, NOT "THE FIRST BUTTON". The panel's first button is not its close control, so the panel stayed
      // open and every later step in this driver targeted the panel while calling it the tender dialog - which
      // is how the assertion ended up reading a discount panel and reporting "no approval" about a sale that
      // was never attempted. Escape is the panel's own dismissal and cannot be the wrong button.
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      panel?.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      await new Promise((r) => setTimeout(r, 500));
    } else {
      const inline = await waitForRendered('[data-pos-discount-input]');
      if (!inline) return markOpenMissing('discount-approval: no discount field inline either');
      setValue(inline as HTMLInputElement, '25');
      if ((inline as HTMLInputElement).value !== '25')
        return markOpenMissing('discount-approval: the inline percent field did not take 25');
      await new Promise((r) => setTimeout(r, 300));
    }
    const pay = await waitForRendered('[data-pos-pay]');
    if (!pay) return markOpenMissing('discount-approval: no pay control');
    (pay as HTMLButtonElement).click();
    // THE PAY CONTROL OPENS THE TENDER DIALOG; THE SALE IS SENT BY ITS SUBMIT. The first version stopped at
    // the click, so the frame showed a payment dialog and the assertion reported "no approval" against a
    // sale that had never been attempted - the state was photographing the wrong moment.
    // THE TENDER DIALOG IS THE ONE WITH THE COMPLETE-SALE CONTROL, NOT MERELY THE NEXT DIALOG ON SCREEN.
    let tender: Element | undefined;
    for (let attempt = 0; attempt < 40; attempt += 1) {
      tender = [...document.querySelectorAll('[role="dialog"]')].find((d) =>
        [...d.querySelectorAll('button')].some((b) =>
          (b.textContent || '').includes('إتمام البيع'),
        ),
      );
      if (tender) break;
      await new Promise((r) => setTimeout(r, 100));
    }
    if (!tender) return markOpenMissing('discount-approval: the tender dialog did not open');
    // THE TENDER NEEDS AN AMOUNT BEFORE IT WILL SEND. The submit is disabled while the cash amount is
    // empty, so a driver that clicks it without filling the field records "no approval" about a sale
    // that was never attempted. The dialog's own total is on screen; the field gets exactly that.
    // THE FILL-EXACT CONTROL, NOT A TYPED AMOUNT. A driver-set value does not fire the field's own change
    // handler, so the submit stays disabled and the state photographs a dialog nobody can send. The dialog
    // carries a control that fills the amount exactly - it is the one a cashier presses when the customer
    // hands over the total - and pressing it goes through the same path a person does.
    const exact = tender.querySelector('[data-pos-pay-exact]') as HTMLButtonElement | null;
    if (exact) {
      exact.click();
      await new Promise((r) => setTimeout(r, 250));
    }
    const submit = [...(tender.querySelectorAll('button') ?? [])].find(
      (b) => (b as HTMLButtonElement).type === 'submit' && !(b as HTMLButtonElement).disabled,
    ) as HTMLButtonElement | undefined;
    if (!submit)
      return markOpenMissing('discount-approval: the tender dialog has no enabled submit');
    // A SYNTHETIC CLICK ON A SUBMIT BUTTON IS NOT A SUBMIT. React attaches the handler to the form, and a
    // `.click()` on the button can be swallowed before the form ever sees it - so the sale was never sent and
    // the state photographed a tender dialog that nothing had been submitted from. `requestSubmit` goes
    // through the browser's real submit path, and a listener on the form records whether it fired at all: a
    // submit that fires with no request means the handler bailed, a submit that never fires means the control
    // was never pressed.
    const form = submit.closest('form');
    (window as unknown as { __submitFired: string[] }).__submitFired ??= [];
    form?.addEventListener('submit', () => {
      (window as unknown as { __submitFired: string[] }).__submitFired.push('submit');
    });
    if (form) form.requestSubmit(submit);
    else submit.click();
    // POLL ON THE OBSERVABLE. A fixed wait lost this race at every width: the sale has to be sent, refused,
    // and the modal rendered, and the shutter does not wait for any of it. Waiting for the refusal itself is
    // the only version that cannot be early - and the recorded 409 is what the assertion reads.
    // A REAL POLL. `waitForRendered` gives up after one second, which is shorter than a POST plus a
    // re-render, and the shutter does not wait for either. This waits for the refusal to become a dialog,
    // and gives up loudly rather than photographing the tender dialog under the state's name.
    for (let attempt = 0; attempt < 60; attempt += 1) {
      if (renderedNode('[data-discount-approval]')) return;
      await new Promise((r) => setTimeout(r, 100));
    }
    markOpenMissing('discount-approval: the sale was sent and no approval dialog appeared');
  }, 1600);
}

if (posOpen === 'invalid-qty') {
  setTimeout(async () => {
    const pay = await waitForRendered(
      '[data-pos-pay]',
      (el) =>
        !(el as HTMLButtonElement).disabled &&
        (el as HTMLButtonElement).innerText.trim().startsWith('دفع'),
    );
    if (!pay) return markOpenMissing('invalid-qty driver: cart was not payable before the edit');
    const qty = renderedNode('[data-pos-qty="0"]') as HTMLInputElement | undefined;
    if (!qty) return markOpenMissing('invalid-qty driver: no visible first quantity input');
    qty.focus();
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(qty, '0');
    qty.dispatchEvent(new Event('input', { bubbles: true }));
  }, 1600);
}

// S8, the validation state the screen already has and persists: a line that requires a
// prescription with none linked. It renders an inline danger hint under the sale and
// disables pay, so it is a real error state rather than a toast that self-dismisses.
if (params.get('cart') === 'rxmissing') {
  usePosCarts.setState({
    carts: {
      [DEFAULT_CART_KEY]: [
        {
          medicationId: 'm4',
          name: 'باراسيتامول 500 مجم 20 قرص',
          shelfLocation: 'A-3',
          levels: lineLevels('12.00'),
          packagingId: 'p1',
          unitName: 'علبة',
          unitPrice: '12.00',
          qty: '1',
          requiresPrescription: true,
          controlled: false,
          prescriptionItemId: null,
          prescriptionRemainingHint: null,
          expiryWarning: null,
        },
      ],
    },
  });
}

// A failed scan, for the S8 state the screen really has: the scan endpoint answers 500
// and the only surface the page touches is a toast that self-dismisses after 3,000 ms.
if (params.get('error') === 'scan') {
  fixtures['/api/v1/pos/scan'] = {
    __status: 500,
    success: false,
    error: { code: 'E-SYS-500', message: 'تعذّر قراءة الباركود' },
  };
}

// P1.3's own state: a barcode that is not in the catalogue. The page turns E-VAL-001 into
// its unknown-code message, and the criterion is that the message names what was scanned -
// so the state has to exist to be asserted rather than assumed.
if (params.get('error') === 'scan-unknown') {
  fixtures['/api/v1/pos/scan'] = {
    __status: 400,
    success: false,
    error: { code: 'E-VAL-001', message: 'الكود غير معروف' },
  };
}

// S6, a customer attached, produced by driving the picker the way a cashier does rather
// than by seeding component state: type into the customer search and take the first
// result. The picked customer lives in the page's own state, which is why no fixture can
// produce this state.
if (params.get('open') === 'customer') {
  const type = (el: HTMLInputElement, value: string) => {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    setter?.call(el, value);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  };
  // THE SEARCH FIELD LIVES IN A DRAWER NOW, AND THE DRAWER IS CLOSED AT SALE START. This used to
  // find the first input whose placeholder names the search, which at 390 was a copy inside a
  // `hidden lg:block` card: the state typed into an input nobody could see, attached nobody, and
  // the row measured the cart twice under the customer's name. So the driver opens the surface the
  // way a cashier does - the one button that opens it - and then works inside the dialog.
  // A STEP THAT RUNS OUT OF TIME MUST SAY SO. This poller used to clear its interval and return, so a search
  // that found no result left the driver silent: the row then waited twelve seconds for a handshake the driver
  // had already decided not to send, and reported "the state never arrived" instead of naming the step that
  // failed. giveUp is the harness's own ending for that, and it names the step.
  const waitFor = (
    test: () => Element | null,
    run: (el: Element) => void,
    budget = 4000,
    name = 'customer driver',
  ) => {
    const started = Date.now();
    const tick = window.setInterval(() => {
      const el = test();
      if (!el) {
        if (Date.now() - started > budget) {
          window.clearInterval(tick);
          giveUp(`${name}: nothing to act on within ${budget}ms`);
        }
        return;
      }
      window.clearInterval(tick);
      run(el);
    }, 50);
  };
  setTimeout(() => {
    waitFor(
      () => document.querySelector('[data-pos-customer-open]'),
      (opener) => {
        opener.dispatchEvent(new MouseEvent('click', { bubbles: true }));
        waitFor(
          () => document.querySelector('[data-pos-customer-search]'),
          (field) => {
            const box = field as HTMLInputElement;
            box.focus();
            // THE TERM IS THE STATE'S OWN AXIS. `&customer=nomatch` types something nothing can match, so the
            // sheet's empty-state line is a screen with a state of its own instead of a fact the found-result
            // state has to carry and cannot: measured 28 Dec 2026, one state was declaring both "a result came
            // back" and "there is no such customer", and whichever happened the other fact counted as gone.
            type(box, params.get('customer') === 'nomatch' ? 'زززز' : 'أحمد');
            waitFor(
              () => document.querySelector('[data-pos-customer-result]'),
              // THE STATE ENDS WITH THE SHEET OPEN ON A REAL RESULT, AND THAT IS THE SUBJECT IT DECLARES.
              // Clicking the row would attach the customer - and close the sheet, which is the screen this
              // state exists to measure: measured 28 Dec 2026, the click made pos/customer capture the cart
              // with the drawer shut, and check:bidi then reported all six of the sheet's declared facts gone
              // ("0 runs measured against a floor of 6"). The attach is a different subject and belongs to a
              // state of its own; this one proves the search reached the server and a result came back.
              () => {
                markOpenDone('open=customer');
              },
              4000,
              'customer driver: the search field opened but no result came back for the search',
            );
          },
        );
      },
    );
  }, 1200);
}

// THE BRANCH SWITCH, AS A PERSON DOES IT. `&type=` and `&click=` cannot change a select, and this
// state exists to prove that a list on screen follows the branch rather than outliving it. Types
// the term, waits for the list, then changes the branch when the state asks for the switch.
if (params.get('query') === 'branch-keep' || params.get('query') === 'branch-switch') {
  // POLLED, NOT TIMED. Fixed delays lost this race at two widths in a row: at 120ms the scan box was
  // not mounted yet at one width, and at another the capture landed between the switch and the
  // re-fetch, so the frame showed a list that was legitimately empty. Each step waits for the thing
  // the previous step produces - the input, then the list - and the switch fires the moment the list
  // is on screen, which is the moment the defect needs.
  const waitFor = (test: () => Element | null, run: (el: Element) => void) => {
    const tick = window.setInterval(() => {
      const el = test();
      if (!el) return;
      window.clearInterval(tick);
      run(el);
    }, 50);
  };
  waitFor(
    () => document.querySelector('[data-pos-scan]'),
    (el) => {
      const setter = Object.getOwnPropertyDescriptor(
        window.HTMLInputElement.prototype,
        'value',
      )?.set;
      setter?.call(el, 'باراسيتامول');
      el.dispatchEvent(new Event('input', { bubbles: true }));
      if (params.get('query') !== 'branch-switch') return;
      waitFor(
        () => document.querySelector('[data-pos-results]'),
        () => {
          const select = document.querySelector('select') as HTMLSelectElement | null;
          const selectSetter = Object.getOwnPropertyDescriptor(
            window.HTMLSelectElement.prototype,
            'value',
          )?.set;
          if (!select || !selectSetter) {
            giveUp('branch-switch-select');
            return;
          }
          selectSetter.call(select, 'b2');
          select.dispatchEvent(new Event('change', { bubbles: true }));
        },
      );
    },
  );
}

// A general way into any interactive state, so a new one is a selector rather than a new
// harness file: `&click=<css selector>` clicks the first match, `&type=<selector>|<text>`
// types into it the way a person does (native setter + input event, because React owns the
// value). Every guard that needs a dropdown, dialog, drawer or expanded row in its sample
// uses these two instead of growing a named state per screen.
// The clearance dialog, filled and submitted, so the refusal it produces is on screen. Four
// interactions cannot be expressed as one click and one type, so this state is declared here the
// way the POS results panel is, and states.mjs asserts what came out of it.
if (params.get('query') === 'tamper-cause' || params.get('query') === 'tamper-corrupt') {
  const setValue = (el: HTMLInputElement, value: string) => {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    setter?.call(el, value);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  };
  setTimeout(() => {
    const open = Array.from(document.querySelectorAll('button')).find(
      (b) => (b.textContent || '').trim() === 'مسح العلامة',
    );
    (open as HTMLButtonElement | undefined)?.click();
    setTimeout(() => {
      const pw = document.querySelector('#tamper-password') as HTMLInputElement | null;
      const rs = document.querySelector('#tamper-reason') as HTMLInputElement | null;
      if (pw) setValue(pw, 'Rehearsal-2026-strong');
      if (rs) setValue(rs, 'فحص شاشة الاستعادة بعد تلف السجل');
      setTimeout(() => {
        const submit = Array.from(document.querySelectorAll('[role=dialog] button')).find((b) =>
          (b.textContent || '').includes('امسح'),
        );
        (submit as HTMLButtonElement | undefined)?.click();
      }, 350);
    }, 400);
  }, 400);
}

if (params.get('click')) {
  setTimeout(() => {
    // THE FIRST MATCH IS NOT ALWAYS THE VISIBLE ONE. The POS More control is drawn twice - once in
    // the 390 header, once in the row above the cart at sm and up - and querySelector returned the
    // header's at 1440, a button with a 0x0 box. The press landed on an element with no box, the
    // popover never opened, and the frame was the cart. Measured 25 Dec 2026: "the click landed on
    // button rect=0,0 0x0". The gate's own click helper has always filtered by box; this now does.
    const candidates = Array.from(document.querySelectorAll(params.get('click') as string));
    const target =
      candidates.find((el) => {
        const b = el.getBoundingClientRect();
        return b.width > 0 && b.height > 0 && !(el as HTMLButtonElement).disabled;
      }) ?? null;
    if (!target) {
      // Say so rather than shooting a frame that looks like the state and is not.
      document.body.setAttribute('data-open-missing', params.get('click') as string);
      // The step HAS run; it found nothing. Marking it done is what lets the runner report the true
      // reason - the selector matched nothing - instead of "the page never finished".
      document.body.setAttribute('data-open-done', `${params.get('click') as string}|0`);
      return;
    }
    // WHICH ELEMENT THE CLICK ACTUALLY LANDED ON, and whether a press reached it. A row whose state
    // never appears is two different facts - "the click hit the wrong element" and "the click hit the
    // right one and nothing happened" - and the frame cannot tell them apart. Recorded, not asserted.
    const r0 = target.getBoundingClientRect();
    const hookAttrs = Array.from(target.attributes)
      .map((a) => a.name)
      .filter((n) => n.startsWith('data-') || n === 'aria-label' || n === 'aria-expanded');
    document.body.setAttribute(
      'data-open-target',
      `${target.tagName.toLowerCase()} rect=${Math.round(r0.x)},${Math.round(r0.y)} ${Math.round(r0.width)}x${Math.round(r0.height)} attrs=${hookAttrs.join(',')}`,
    );
    // A PERSON PRESSES A CONTROL; A SCRIPT DISPATCHES A CLICK. Radix popovers open on pointerdown, so
    // a bare MouseEvent('click') opened nothing and the row measured the resting page.
    if (typeof PointerEvent === 'function') {
      target.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, cancelable: true }));
    }
    target.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true }));
    if (typeof PointerEvent === 'function') {
      target.dispatchEvent(new PointerEvent('pointerup', { bubbles: true, cancelable: true }));
    }
    target.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, cancelable: true }));
    target.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    // THE HANDSHAKE. The runner used to assert the state before this timer fired, so every
    // click-driven assertion judged the pre-click page and the click then happened - or silently
    // did not - after the verdict. This attribute is the page saying the step has run, and the
    // runner waits for it before it asserts anything.
    document.body.setAttribute('data-open-done', `${params.get('click') as string}|1`);
  }, 1600);
}

// A DIALOG, OPENED BY A PERSON'S OWN ACTION. `dialog=<css>` or `dialog=text:<label>` clicks the trigger and
// then WAITS for [role="dialog"], and fails loudly in three different ways instead of photographing the resting
// page with a state name on it:
//   - the trigger matched nothing                      -> data-open-missing
//   - the trigger is disabled or aria-disabled         -> data-open-missing, and this one matters: the receive
//     dialog's own submit is a disabled primary, and a step that clicks through disabled controls would report a
//     dialog as opened when it had clicked a button that does nothing
//   - the click happened and no dialog appeared        -> data-open-missing, because a click that opens nothing
//     is the defect the roles lane found in the scroll driver, in a different place
// The handshake is the harness's existing one: data-open-done is the page saying the step ran, and the runner
// waits for it before it asserts anything.
if (params.get('dialog')) {
  const raw = params.get('dialog') as string;
  // AN ORDERED LIST OF STEPS, OR ONE STEP. A dialog that only appears after a person presses a control
  // INSIDE a dialog the first press opened cannot be reached with one click: the POS refusals are two steps
  // (press «دفع», then commit the sale in the sheet) and a one-step row scored the sheet and reported the
  // refusal dialog as unreachable. The list form is the general capability; the string form is unchanged.
  const steps: string[] = (() => {
    if (raw.trim().startsWith('[')) {
      try {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed) && parsed.length > 0) return parsed.map(String);
      } catch {
        /* not JSON: it is a selector that happens to start with a bracket */
      }
    }
    return [raw];
  })();
  const spec = steps.join(' -> ');
  setTimeout(async () => {
    const visible = (el: Element) => {
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0;
    };
    const usable = (el: HTMLElement) =>
      !(el as HTMLButtonElement).disabled && el.getAttribute('aria-disabled') !== 'true';
    // `dialog=auto` IS FOR A DIALOG THE PRODUCT OPENS ITSELF. A state whose own path produces the dialog - the
    // POS page opens its interaction confirm when the check returns alerts - has no trigger to click, and a
    // step that demanded one would report NOT RUN on a dialog that is on screen. It waits, and nothing else.
    if (spec === 'auto') {
      // A DIALOG THE PRODUCT OPENS CAN TAKE SEVERAL STEPS TO ARRIVE. `waitForRendered` answers once, and a state
      // whose driver types a value and presses a control needs longer than the first paint - the first version
      // reported NOT RUN for a dialog that opened four seconds later. This polls, and says how long it waited.
      const started = Date.now();
      const poll = async () => {
        for (;;) {
          const panel = document.querySelector('[role="dialog"]');
          if (panel) {
            document.body.setAttribute('data-open-done', `dialog:auto|1`);
            return;
          }
          if (Date.now() - started > 15_000) {
            document.body.setAttribute('data-open-done', `dialog:auto|0`);
            markOpenMissing(
              `dialog=auto: no dialog appeared within 15s (waited ${Date.now() - started}ms)`,
            );
            return;
          }
          await new Promise((r) => setTimeout(r, 250));
        }
      };
      void poll();
      return;
    }
    // THE TRIGGER IS WAITED FOR, NOT ASSUMED TO BE THERE AT 1600ms. A fixed sleep is a guess about when a
    // page is done, and it guesses wrong on the slowest page: the POS cart renders its pay button after its
    // fixtures answer, so the three POS refusal rows reported "no visible, enabled trigger matched" on a
    // screen where the button was there and enabled 400ms later. The row must fail because the control is
    // absent, not because the clock was short.
    // A LATER STEP LIVES INSIDE THE PANEL THE EARLIER STEP OPENED, AND THE PANEL IS SEARCHED FIRST.
    // `document.querySelector` returns the first match in document order, which on the POS page is the cart
    // footer's bar - so the step meant for the payment sheet's commit resolved to the footer, found no submit
    // there, and reported the control missing while the sheet was on screen. Measured 2026-12-28.
    const topPanel = () => {
      const panels = document.querySelectorAll('[role="dialog"]');
      return panels.length ? panels[panels.length - 1] : null;
    };
    const findTrigger = async (one: string) => {
      const match = (root: Element | Document) =>
        one.startsWith('text:')
          ? Array.from(root.querySelectorAll('button, a[href], [role="button"]'))
              .filter((el) => visible(el) && (el.textContent ?? '').trim() === one.slice(5))
              .find((el) => usable(el as HTMLElement))
          : root.querySelector(one);
      // A TRIGGER THAT IS THERE BUT DISABLED IS NOT A TRIGGER YET. The previous step may be what
      // enables it - the privacy erasure dialog's button stays disabled until the pharmacist ticks
      // that they read what survives - and returning it on the first poll reported "the trigger is
      // disabled" for a two-step row that only needed the second step to wait. The disabled match is
      // remembered, not returned: if nothing usable appears within the same window, the caller still
      // reports the honest "disabled" verdict, which is the case this must not paper over.
      let sawDisabled: Element | null = null;
      for (let attempt = 0; attempt < 40; attempt += 1) {
        const found = match(topPanel() ?? document) ?? match(document);
        if (found) {
          if (usable(found as HTMLElement)) return found;
          sawDisabled = found;
        }
        await new Promise((r) => setTimeout(r, 250));
      }
      return sawDisabled;
    };
    // EVERY STEP IS WALKED, AND A STEP THAT CANNOT FIND ITS CONTROL NAMES ITSELF. No silent skip and no
    // falling through: a row that needed two steps and scored a one-step panel is the failure this shape
    // exists to prevent.
    for (let i = 0; i < steps.length; i += 1) {
      const stepSpec = steps[i] ?? '';
      const where = steps.length > 1 ? `step ${i + 1}/${steps.length} (${stepSpec})` : stepSpec;
      const trigger = await findTrigger(stepSpec);
      if (!trigger) {
        markOpenMissing(`dialog=${spec}: ${where}: no visible, enabled trigger matched`);
        document.body.setAttribute('data-open-done', `dialog:${spec}|0`);
        return;
      }
      if (!usable(trigger as HTMLElement)) {
        markOpenMissing(
          `dialog=${spec}: ${where}: the trigger is disabled, so clicking it would prove nothing`,
        );
        document.body.setAttribute('data-open-done', `dialog:${spec}|0`);
        return;
      }
      trigger.dispatchEvent(new MouseEvent('click', { bubbles: true }));
      // NO SLEEP BETWEEN STEPS. The next step's control has to appear before it is looked for, and findTrigger
      // already polls for it for up to 10s - a fixed pause here would be a second, shorter guess about the same
      // thing, and the slowest page would fail on the guess rather than on the control. The wait between steps
      // is that poll, and nothing else.
    }
    const started = Date.now();
    // THE PANEL THE LAST STEP PRODUCED IS THE PANEL TO SCORE, AND IT IS MARKED AS SUCH. Document order is not
    // stacking order: the below-cost confirm is mounted BEFORE the payment sheet it answers, so "the last
    // [role="dialog"]" scored the sheet and the row reported the wrong panel (measured 2026-12-28, with the
    // confirm's own frame on screen). The panels that existed before the last click are not the answer; the one
    // that appeared because of it is.
    const before = new Set<Element>(Array.from(document.querySelectorAll('[role="dialog"]')));
    const wait = () => {
      const panel = Array.from(document.querySelectorAll('[role="dialog"]')).find(
        (el) => !before.has(el) && visible(el),
      );
      if (panel) {
        panel.setAttribute('data-open-panel', '');
        document.body.setAttribute('data-open-done', `dialog:${spec}|1|${steps.length}step`);
        return;
      }
      if (Date.now() - started > 2500) {
        markOpenMissing(`dialog=${spec}: clicked, and no [role="dialog"] appeared within 2.5s`);
        document.body.setAttribute('data-open-done', `dialog:${spec}|0`);
        return;
      }
      window.requestAnimationFrame(wait);
    };
    wait();
  }, 1600);
}

if (params.get('type')) {
  const [selector = '', text = ''] = (params.get('type') as string).split('|');
  setTimeout(() => {
    const field = document.querySelector(selector) as HTMLInputElement | null;
    if (!field) {
      giveUp(selector);
      return;
    }
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    setter?.call(field, text ?? '');
    field.dispatchEvent(new Event('input', { bubbles: true }));
    field.focus();
    // THE HANDSHAKE THE GATE WAITS ON. This fired at exactly 1600ms, which is the moment check-bidi used to
    // take its measurement, so the typed state and the state before it were photographed in the same instant:
    // pos/results measured the cart's text and was reported as "identical to its neighbour". The step now says
    // when it is done, and the gate waits for that instead of for a duration.
    document.body.setAttribute('data-open-done', `type:${selector}|1`);
  }, 1600);
}

// THE FROZEN COLUMN IS A CLAIM, AND A STILL CANNOT PROVE IT. A frame at the sheet's right edge
// shows the time column in place; it does not show that scrolling moves the other seven while
// the time stays put. So the state scrolls the sheet and records the x of the pinned cell and of
// an ordinary cell BEFORE it moves; the assertion compares those with the rects after, and fails
// if the sheet did not actually scroll. Reading the class `sticky` would be the same mistake as
// tonight's scroll probe that read the wrong element.
if (params.get('query') === 'audit-scrolled') {
  setTimeout(() => {
    const grid = document.querySelector('[data-audit-grid]');
    const box = grid?.parentElement as HTMLElement | null;
    const time = document.querySelector('[data-audit-time]');
    const amount = document.querySelector('[data-audit-amount]');
    if (!grid || !box || !time || !amount) {
      markOpenMissing('audit-grid');
      return;
    }
    // THE FRAME HAS TO SHOW THE SHEET. A full-page screenshot of a scrolled container shows the
    // page, and the page does not move when the container scrolls - so the sheet is brought into
    // the viewport FIRST, and the sideways scroll is measured from there.
    box.scrollIntoView({ block: 'center' });
    const rect = (el: Element) => Math.round(el.getBoundingClientRect().left);
    document.body.setAttribute(
      'data-scroll-before',
      JSON.stringify({ time: rect(time), amount: rect(amount) }),
    );
    // RTL: the sheet's start is its right edge, and Chrome reports scrollLeft as 0 there and
    // negative towards the end. Both signs are tried so the drive works in either engine.
    box.scrollLeft = -box.scrollWidth;
    if (box.scrollLeft === 0) box.scrollLeft = box.scrollWidth;
    document.body.setAttribute(
      'data-scroll-after',
      JSON.stringify({ left: Math.round(box.scrollLeft), max: box.scrollWidth - box.clientWidth }),
    );
  }, 1600);
}

// S2, the results panel open: type a name into the scan box and press Enter, which is the
// keystroke path a cashier takes for a name rather than a barcode.
if (params.get('open') === 'results') {
  const type = (el: HTMLInputElement, value: string) => {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    setter?.call(el, value);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  };
  setTimeout(() => {
    const box = document.querySelector('[data-pos-scan]') as HTMLInputElement | null;
    if (!box) {
      giveUp('pos-scan');
      return;
    }
    box.focus();
    // Type and stop. Pressing Enter here picks the first result and adds it to the cart,
    // because the page's own Enter handler takes the highlighted row when a result list is
    // open - so Enter would produce a sale, not a search panel. The panel is open as soon
    // as the debounced search returns, which is the state S2 means.
    type(box, params.get('query') || 'باراسيتامول');
  }, 1600);
}

// S10, after one delete: the undo bar only exists once a line has gone, so no resting
// capture can carry it. The hook presses the first row's delete the way a pointer does.
if (params.get('open') === 'deleted') {
  // WAIT FOR THE CONDITION, DO NOT GUESS THE DURATION. This was a 1,600ms timer,
  // and it failed on a slow run: the click landed before the cart had settled, no
  // line was deleted, and the state's assertion reported "no undo bar" - a picture
  // of the wrong state, blamed on the product. A fixed delay is a guess about how
  // long something takes; it passes on a fast machine and fails on a slow one
  // forever. The poll gives up loudly instead, so a state that cannot be reached
  // says so rather than being captured empty.
  const started = Date.now();
  const tryDelete = () => {
    const label = (b: Element) => (b.textContent || '').trim();
    const row = Array.from(document.querySelectorAll('tbody tr')).find((tr) =>
      Array.from(tr.querySelectorAll('button')).some((b) => label(b) === '✕'),
    );
    const del = row && Array.from(row.querySelectorAll('button')).find((b) => label(b) === '✕');
    if (del) {
      del.click();
      return;
    }
    if (Date.now() - started > 10_000) {
      // Nothing to click: leave the page as it is and let the state's assertion fail
      // with its own words, which name what is missing instead of blaming the shutter.
      (window as unknown as { __harnessDeleted?: string }).__harnessDeleted =
        'no row with a delete control appeared within 10s';
      return;
    }
    setTimeout(tryDelete, 100);
  };
  setTimeout(tryDelete, 100);
}

// The failed-scan toast, which lives for 3,000 ms. The hook fires late enough that the
// toast is still on screen when the shutter opens, and the state's assertion fails the run
// if it is not: a picture of a toast that has already gone would be a picture of nothing.
if (params.get('open') === 'scanfail') {
  const type = (el: HTMLInputElement, value: string) => {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    setter?.call(el, value);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  };
  setTimeout(() => {
    const box = document.querySelector('[data-pos-scan]') as HTMLInputElement | null;
    if (!box) {
      giveUp('pos-scan');
      return;
    }
    box.focus();
    type(box, '1234567890123');
    box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', bubbles: true }));
  }, 2300);
}

// ?tabs=1 seeds the tab strip with the screen being captured, so the strip's own
// behaviour - does an unfinished sale survive a switch, does a dirty tab refuse to
// close - can be exercised in a browser instead of only in a DOM test.
if (
  params.get('tabs') === '1' ||
  [
    'tabs=1',
    'tabs=record',
    'tabs=three',
    'tabs=four',
    'tabs=pair',
    'tabs=case',
    'tabs=middle',
  ].includes(params.get('query') ?? '')
) {
  // After the layout has mounted and opened its own tab for the route it thinks it
  // is on, add the sale tab beside it and mark it as holding work, which is the
  // state the tab bar's close-confirm exists for.
  setTimeout(() => {
    const store = useTabs.getState();
    const id = store.openTab({ href: '/pos', titleKey: 'nav.pos' });
    useTabs.setState({
      tabs: useTabs.getState().tabs.map((tab) => (tab.id === id ? { ...tab, dirty: true } : tab)),
    } as never);
    // `tabs=record` keeps the RECORD's tab active and leaves the sale tab beside it inactive: a frame
    // for judging the strip with an inactive tab in it has to have the page and the active tab agree,
    // or the frame shows a strip whose selected tab is not the screen behind it.
    // THREE TABS, and a same-named pair: the populations a strip is judged on and the ones a
    // single settled tab cannot show.
    if (params.get('query') === 'tabs=four') {
      const store = useTabs.getState();
      store.openTab({ href: '/catalog', titleKey: 'nav.catalog' });
      store.openTab({ href: '/reports', titleKey: 'nav.reports' });
      const record = store.tabs.find((tab) => tab.href.startsWith('/customers/'));
      if (record) store.activateTab(record.id);
    }
    if (params.get('query') === 'tabs=middle') {
      // Two records whose names differ only in the part the tab elides: the collapse the hint must catch.
      const store = useTabs.getState();
      const second = '/customers/ff660011-2233-4b44-8444-556677889900';
      store.setTabName(second, 'أحمد علي الششتاوي', '889900');
      store.openTab({ href: second, titleKey: 'nav.customers' });
      const first = store.tabs.find(
        (tab) => tab.href === '/customers/ee55ff66-0011-4a22-9333-445566778899',
      );
      if (first) store.activateTab(first.id);
    }
    if (params.get('query') === 'tabs=case') {
      // Two records whose names differ only by case: the collision a reader cannot tell apart, and the
      // one a case-sensitive comparison would miss.
      const store = useTabs.getState();
      const second = '/customers/bb22cc33-dd44-4e55-8f66-001122334455';
      store.setTabName(second, 'ahmed mohamed', '4455');
      store.openTab({ href: second, titleKey: 'nav.customers' });
      const first = store.tabs.find(
        (tab) => tab.href === '/customers/aa11bb22-cc33-4d44-9e55-ff6677889900',
      );
      if (first) store.activateTab(first.id);
    }
    if (params.get('query') === 'tabs=three') {
      const store = useTabs.getState();
      store.openTab({ href: '/catalog', titleKey: 'nav.catalog' });
      const record = store.tabs.find((tab) => tab.href.startsWith('/customers/'));
      if (record) store.activateTab(record.id);
    }
    if (params.get('query') === 'tabs=pair') {
      const store = useTabs.getState();
      const second = '/customers/9c1e7a52-3b4d-4f60-8e21-5d6a7b8c9d0e';
      store.setTabName(second, 'منى فتحي عبد الرحمن السيد', '4445');
      store.openTab({ href: second, titleKey: 'nav.customers' });
      const first = store.tabs.find(
        (tab) => tab.href === '/customers/0b6a1f3e-8c2d-4976-4920-b2b069752673',
      );
      if (first) store.activateTab(first.id);
    }
    if (
      ['tabs=record', 'tabs=three', 'tabs=four', 'tabs=pair', 'tabs=case', 'tabs=middle'].includes(
        params.get('query') ?? '',
      )
    ) {
      const record = useTabs.getState().tabs.find((tab) => tab.href !== '/pos');
      if (record) useTabs.getState().activateTab(record.id);
    } else {
      useTabs.getState().activateTab(id);
    }
  }, 400);
}

/**
 * The routes the router harness can reach. A pathname the table does not know
 * renders the home screen, the way the shell's own fallback does.
 */
const ROUTES: Record<string, () => React.ReactElement> = {
  '/': PAGES.home!,
  '/pos': PAGES.pos!,
  '/catalog': PAGES.catalog!,
  '/settings': PAGES.settings!,
  // The privacy screens at the address that owns a tab: two privacy tabs with no name is the
  // confusion this screen exists to prevent, so the route has to be reachable in router mode for the
  // composition gate to have a subject at all.
  '/privacy': PAGES.privacy!,
  // ONE PERSON'S RECORD, at the address that owns a tab. A static table cannot hold a route with an id
  // in it, and the customer profile is the screen the tab-title round is about: without it the strip
  // was drawn over the home screen, which is a frame that would have "shown" a named tab over a page
  // that is not the record.
  '/customers/:id': PAGES['customers-detail']!,
  // The employee page at the address that owns a tab, for the same reason as the customer record.
  '/staff/:id': PAGES['staff-detail']!,
  // A ROUTE WITH NO REGISTRATION AND NO NAVIGATION ENTRY, which is the only state that shows the
  // «شاشة» fallback: the tab has nothing to name it with and must not fall back to its path.
  '/design/:theme': PAGES.design!,
};

/** A route with one segment replaced by a record id: `/customers/:id` matches `/customers/<anything>`. */
function routeFor(pathname: string): (() => React.ReactElement) | null {
  const segments = pathname.split('/').filter(Boolean);
  for (const [pattern, page] of Object.entries(ROUTES)) {
    const parts = pattern.split('/').filter(Boolean);
    if (parts.length !== segments.length) continue;
    const matches = parts.every((part, i) => part.startsWith(':') || part === segments[i]);
    if (matches) return page;
  }
  return null;
}

function RoutedPage() {
  const pathname = usePathname();
  const Route = routeFor(pathname) ?? ROUTES['/']!;
  return <Route />;
}

// The exchange screen has no resting state that shows money: an invoice has to be looked up,
// a line returned and a replacement added. The driver does what a cashier does, in order, and
// every step waits for the step before it rather than for a fixed total. ?open=exchange stops
// with the figures on screen; ?open=exchange-result also submits, so the result card is
// captured as its own state.
// A DRIVER THAT CANNOT DO ITS JOB SAYS SO, IN ONE PLACE. Every driver below starts an interaction and can
// discover halfway through that the control it needs is absent or disabled. Returning silently there is how
// the exchange rows photographed the RETURNS tab for as long as they existed: the row measures whatever was
// on screen, and the gate can only report a symptom ("identical text to a sibling"). The handshake the
// dialog and returns drivers already use is two attributes: data-open-missing names what was not there, and
// data-open-done tells the runner the step is over either way.
function giveUp(name: string): void {
  document.body.setAttribute('data-open-missing', name);
  document.body.setAttribute('data-open-done', `${name}|0`);
}

// THE OTHER HALF OF giveUp, AND THE HALF THREE DRIVERS WERE MISSING. Measured 28 Dec 2026: pos/customer,
// pos/parked and pos/alternatives each ran their whole driver and never said so, so every gate that waits for
// the handshake refused them as "the state never arrived" after twelve seconds - 195.2s of one sweep spent
// waiting for a sentence the harness was never going to print. giveUp was the only way to end a driver, which
// meant a driver that WORKED was indistinguishable from one that never ran.
//
// SET AT THE POINT THE WORK IS DONE, not at the end of a chain of timers: each caller puts this immediately
// after the action that produces the state, so a step that did not happen cannot be reported as finished.
function markOpenDone(name: string): void {
  document.body.setAttribute('data-open-done', `${name}|1`);
}

if (params.get('open') === 'exchange' || params.get('open') === 'exchange-result') {
  const type = (el: HTMLInputElement, value: string) => {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    setter?.call(el, value);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  };
  const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
  void (async () => {
    await wait(900);
    // THE EXCHANGE TAB HAS TO BE OPENED, AND THE WAIT IS A CONDITION. This driver waited a fixed 900ms and
    // then looked for the invoice box, which is on the EXCHANGE tab - a tab that is not selected when the
    // page loads. So the box was never there, the driver returned, and both exchange rows photographed the
    // RETURNS tab: identical measurements at both widths (4/7/925 at 1440, 4/7/886 at 390), and the credit
    // missing because the exchange panel that draws it was never on screen. Measured 28 Dec 2026 with a
    // probe: box:false before the tab click, box:true after it. The tab is clicked by its label and the box
    // is waited for, so a slow render is waited for rather than photographed mid-flight.
    {
      const tab = Array.from(document.querySelectorAll('button,[role=tab]')).find((b) =>
        (b.textContent || '').includes('استبدال'),
      ) as HTMLElement | undefined;
      tab?.click();
    }
    for (let i = 0; i < 40 && !document.querySelector('[data-exchange-invoice]'); i += 1) {
      await wait(50);
    }
    const invoice = document.querySelector('[data-exchange-invoice]') as HTMLInputElement | null;
    if (!invoice) {
      document.body.setAttribute('data-open-missing', 'exchange-invoice');
      document.body.setAttribute('data-open-done', 'exchange|0');
      return;
    }
    // THE INVOICE THE FIXTURE SERVES, NOT ONE FROM ANOTHER FIXTURE FAMILY. This typed
    // 'INV-20260713-0001', which lives in the POS and cashier fixtures; the returns fixture serves
    // 'INV-20261219-0042' (/api/v1/pos/invoices/inv-0042/receipt), and the harness's own assertion for
    // this state checks for exactly that number.
    type(invoice, 'INV-20261219-0042');
    await wait(80);
    invoice.closest('form')?.requestSubmit();
    await wait(700);
    const qty = document.querySelector('[data-exchange-return-qty]') as HTMLInputElement | null;
    if (qty) type(qty, '2');
    await wait(120);
    const search = document.querySelector('[data-exchange-search]') as HTMLInputElement | null;
    if (search) {
      search.focus();
      type(search, 'أوجمنتين');
    }
    await wait(900);
    const results = document.querySelector('[data-exchange-results]');
    const pick = results
      ? Array.from(results.querySelectorAll('button')).find((b) =>
          (b.textContent || '').includes('أوجمنتين'),
        )
      : undefined;
    pick?.click();
    await wait(600);
    const tendered = document.querySelector('[data-exchange-tendered]') as HTMLInputElement | null;
    if (tendered) type(tendered, '100');
    if (params.get('open') === 'exchange-result') {
      // THE SUBMIT IS NAMED, AND THE WAIT IS A CONDITION. This used to click "the first enabled button
      // whose class contains h-", which describes the design system rather than a control: on 26 Dec the
      // result state rendered the same 82 nodes and the same text as the figures state, because that
      // heuristic picked some other button and nothing submitted. The product now carries
      // `data-exchange-submit`, and the driver waits for the result card itself rather than for 300ms,
      // so a slow submit is waited for instead of photographed mid-flight.
      const submit = document.querySelector('[data-exchange-submit]') as HTMLButtonElement | null;
      // A DRIVER THAT CANNOT DO ITS JOB SAYS SO. This returned silently, so the row measured its
      // neighbour and the gate could only report "identical text to a sibling" - a symptom. The
      // harness already has the mechanism (data-open-missing, used by the dialog, the returns confirm
      // and the exchange steps below); this driver was the one place that did not use it.
      if (!submit || submit.disabled) {
        document.body.setAttribute('data-open-missing', 'exchange-submit-disabled');
        document.body.setAttribute('data-open-done', 'exchange|0');
        return;
      }
      submit.click();
      for (let i = 0; i < 60 && !document.querySelector('[data-exchange-result]'); i += 1) {
        await wait(50);
      }
    }
    // THE PAGE SAYS THE STEP RAN. The gate used to wait a fixed 1600ms after navigation, which is less
    // than this driver takes (tab, lookup, quantity, search, pick, tender, submit), so the row was
    // photographed mid-drive and both exchange rows measured the RETURNS tab. data-open-done is the
    // harness's own handshake and it was the one thing this driver never sent.
    document.body.setAttribute(
      'data-open-done',
      `exchange${params.get('open') === 'exchange-result' ? '-result' : ''}|1`,
    );
  })();
}

// EXPIRY ALERTS, THE READ THE AUTO-QUARANTINE CONTROL HANGS OFF. `ExpiryAlertsTab` returns null while
// `alertsQuery.data` is falsy (`inventory/page.tsx:2301-2303`), and the shim answers an unrouted path with
// `data: null` - so the confirm trigger was not on the page at all and check:dialog-reach reported NOT RUN
// for `inventory/expiry-sweep`. That NOT RUN was correct: it was reading a screen where the control does
// not exist. The shape is api.ts's `ExpiryAlerts` (as_of, windows, four buckets of ExpiryBucket, totals),
// not what the expiry card appears to need, because a fixture that invents a field photographs a state the
// product cannot be in. One batch per bucket so the window counts are the buckets' own.
const expiryBatch = (n: number, days: number) => ({
  batch_id: `b-exp-${n}`,
  medication_id: `m${n}`,
  trade_name: `PANADOL TEST 500MG 20 TABS ${n}`,
  trade_name_ar: `باندول تجريبي 500 مجم 20 قرص ${n}`,
  batch_number: `B-240${n}`,
  expiry_date: '2026-11-30',
  days_left: days,
  quantity: '12.000',
  purchase_price: '20.00',
  value: '240.00',
});
fixtures['/api/v1/inventory/expiry-alerts'] = {
  success: true,
  data: {
    as_of: '2026-12-19',
    windows: { critical_days: 30, mid_days: 60, warning_days: 90 },
    buckets: {
      expired: {
        severity: 'danger',
        count: 1,
        total_quantity: '12.000',
        total_value: '240.00',
        batches: [expiryBatch(1, -19)],
      },
      within_30: {
        severity: 'critical',
        count: 1,
        total_quantity: '12.000',
        total_value: '240.00',
        batches: [expiryBatch(2, 12)],
      },
      within_60: {
        severity: 'warning',
        count: 1,
        total_quantity: '12.000',
        total_value: '240.00',
        batches: [expiryBatch(3, 45)],
      },
      within_90: {
        severity: 'warning',
        count: 1,
        total_quantity: '12.000',
        total_value: '240.00',
        batches: [expiryBatch(4, 80)],
      },
    },
    totals: { count: 4, total_quantity: '48.000', total_value: '960.00' },
  },
};

// THE RETURNS SCREEN'S STATES, DRIVEN THE WAY A PHARMACIST DRIVES THEM.
//
// ?returns= selects a step of the same sequence: type the printed invoice number, submit,
// then either stop (lookup), open the confirmation (confirm), confirm it (created), or go
// to the history tab and open one credit note (history, detail). Every step waits for the
// element the next step needs rather than for a fixed total, because a driver that sleeps
// and hopes is a driver that photographs a half-drawn screen and calls it a state.
if (params.get('returns')) {
  const step = params.get('returns');
  const typeInto = (el: HTMLInputElement, value: string) => {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    setter?.call(el, value);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  };
  const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
  const byLabel = (label: string) =>
    Array.from(document.querySelectorAll('button,[role="tab"]')).find(
      (b) => (b.textContent || '').replace(/\s+/g, ' ').trim() === label,
    ) as HTMLElement | undefined;
  void (async () => {
    await wait(900);
    if (
      step === 'history' ||
      step === 'detail' ||
      step === 'history-empty' ||
      step === 'history-error' ||
      step === 'many'
    ) {
      byLabel('سجل المرتجعات')?.click();
      await wait(1200);
      if (step === 'detail') {
        const view = Array.from(document.querySelectorAll('button')).find(
          (b) => (b.textContent || '').trim() === 'عرض',
        ) as HTMLButtonElement | undefined;
        view?.click();
        await wait(1200);
      }
      return;
    }
    const box = document.querySelector('[data-returns-invoice]') as HTMLInputElement | null;
    if (!box) {
      giveUp('returns-invoice');
      return;
    }
    typeInto(box, 'INV-20261219-0042');
    await wait(120);
    box.closest('form')?.requestSubmit();
    // The looked-up table has to be there before the next step touches it.
    for (let i = 0; i < 30 && !document.querySelector('[data-returns-line]'); i += 1)
      await wait(100);
    if (step === 'lookup') return;
    const qty = document.querySelector('[data-returns-qty="it1"]') as HTMLInputElement | null;
    if (qty) typeInto(qty, '1');
    await wait(150);
    // TWO LINES, so the estimate is a sum of two refunds and not one line's own figure
    // printed twice: 98.50 + 12.75 = 111.25.
    const qty2 = document.querySelector('[data-returns-qty="it2"]') as HTMLInputElement | null;
    if (qty2) typeInto(qty2, '1');
    await wait(150);
    // The second line goes back damaged: the two conditions have to be in one frame,
    // because the whole point of the screen is that they refund the same and restock
    // differently.
    (
      document.querySelector('[data-returns-condition="it2:damaged"]') as HTMLButtonElement | null
    )?.click();
    await wait(200);
    const create = Array.from(document.querySelectorAll('button')).find(
      (b) => (b.textContent || '').trim() === 'إنشاء إشعار دائن' && !b.disabled,
    ) as HTMLButtonElement | undefined;
    create?.click();
    await wait(800);
    if (step === 'confirm' || step === 'tender-blocked') {
      if (step === 'tender-blocked') {
        // The confirm dialog's action, then the refusal, then the panel it turns on.
        const dialog = document.querySelector('[role="dialog"]');
        const go = dialog
          ? (Array.from(dialog.querySelectorAll('button')).find(
              (b) => (b.textContent || '').trim() === 'تأكيد الإنشاء',
            ) as HTMLButtonElement | undefined)
          : undefined;
        go?.click();
        for (let i = 0; i < 30 && !document.querySelector('[data-returns-tender-override]'); i += 1)
          await wait(100);
      }
      return;
    }
    const dialog = document.querySelector('[role="dialog"]');
    // The dialog's confirm action has its own label («تأكيد الإنشاء») - the same words on
    // the page button, the dialog title and the confirm button were three copies of one
    // label for two different actions.
    const ok = dialog
      ? (Array.from(dialog.querySelectorAll('button')).find(
          (b) => (b.textContent || '').trim() === 'تأكيد الإنشاء',
        ) as HTMLButtonElement | undefined)
      : undefined;
    if (!ok) {
      // A STEP THAT MATCHES NOTHING MUST FAIL. This is the harness's own data-open-missing
      // rule, applied to a driver written here: a click that finds nothing leaves the page
      // in the previous state and the shutter then photographs it as if it were this one.
      document.body.setAttribute('data-open-missing', 'returns-confirm');
      return;
    }
    ok.click();
    for (let i = 0; i < 30 && !document.querySelector('[data-returns-credit-note]'); i += 1) {
      await wait(100);
    }
  })();
}

// THE OPENING BALANCES, ONE SIDE IN EACH STATE THAT CARRIES A CONTROL. The page renders its approve
// button only for a `draft` side and its reverse button only for an `approved` one
// (lib/opening-balance.ts:76-97, both gated on `inventory.opening_approve`), so a fixture with two
// drafts would leave the reverse dialog unopenable and a fixture with none would leave both. Shape is
// api.ts's `OpeningStateResponse`; the customer side is the draft, the supplier side the approved one.
// FIVE SIDES, FOUR STATES (plan 5.14, migration 20261230000900). Two sides was the fixture that let
// the screen label cash, stock and capital "supplier account" without a frame disagreeing: a frame
// of a two-side answer cannot show a side the answer never carried. One state per shape a card has:
// a draft that carries the approve button (customer), an approved party balance that carries the
// reverse button (supplier), a side with nothing recorded at all (cash), an approved operational
// figure with a comparison that does NOT match (stock: recorded 45,000.00, shelves at cost
// 44,650.00, difference 350.00, so the mismatch sentence is on the frame), and an approved
// operational figure whose comparison cannot be settled yet (capital: cash has no approved row, so the
// sum of the four is partial and the card says so instead of calling the recorded figure wrong). The
// figures are the arithmetic the card prints, not decoration: 45000.00 - 44650.00 = 350.00 for the
// stock, and 45000.00 - 800.00 = 44200.00 for the partial capital sum (cash unrecorded, customer draft).
fixtures['/api/v1/inventory/opening'] = {
  success: true,
  data: {
    branch_id: 'b1',
    sides: [
      {
        side: 'customer',
        state: 'draft',
        id: 'ob-customer-1',
        version: 1,
        currency_code: 'EGP',
        total_amount: '1200.00',
        note: null,
        posted_total: '0.00',
        posted_rows: 0,
        approved_by: null,
        approved_by_name: null,
        approved_at: null,
        self_approved: false,
        locked: false,
        switch_date: '2026-12-01',
        reversal_reason: null,
        reversed_at: null,
        operational_total: null,
        difference: null,
      },
      {
        side: 'supplier',
        state: 'approved',
        id: 'ob-supplier-1',
        version: 1,
        currency_code: 'EGP',
        total_amount: '800.00',
        note: null,
        posted_total: '800.00',
        posted_rows: 3,
        approved_by: 'u1',
        approved_by_name: 'مصطفى',
        approved_at: '2026-12-02T09:15:00+02:00',
        self_approved: false,
        locked: false,
        switch_date: '2026-12-01',
        reversal_reason: null,
        reversed_at: null,
        operational_total: null,
        difference: null,
      },
      {
        side: 'cash',
        state: 'none',
        id: null,
        version: null,
        currency_code: null,
        total_amount: null,
        note: null,
        posted_total: '0.00',
        posted_rows: 0,
        approved_by: null,
        approved_by_name: null,
        approved_at: null,
        self_approved: false,
        locked: false,
        switch_date: null,
        reversal_reason: null,
        reversed_at: null,
        operational_total: null,
        difference: null,
      },
      {
        side: 'stock',
        state: 'approved',
        id: 'ob-stock-1',
        version: 1,
        currency_code: 'EGP',
        total_amount: '45000.00',
        note: null,
        posted_total: '45000.00',
        posted_rows: 1,
        approved_by: 'u1',
        approved_by_name: 'مصطفى',
        approved_at: '2026-12-02T09:20:00+02:00',
        self_approved: false,
        locked: false,
        switch_date: '2026-12-01',
        reversal_reason: null,
        reversed_at: null,
        operational_total: '44650.00',
        difference: '350.00',
      },
      {
        side: 'capital',
        state: 'approved',
        id: 'ob-capital-1',
        version: 1,
        currency_code: 'EGP',
        total_amount: '50200.00',
        note: null,
        posted_total: '50200.00',
        posted_rows: 1,
        approved_by: 'u1',
        approved_by_name: 'مصطفى',
        approved_at: '2026-12-02T09:25:00+02:00',
        self_approved: false,
        locked: false,
        switch_date: '2026-12-01',
        reversal_reason: null,
        reversed_at: null,
        operational_total: '44200.00',
        difference: null,
      },
    ],
  },
};

// THE FRAME WHERE THE FOUR ADD UP. The resting fixture above leaves cash unrecorded, which is the
// frame that shows the entry form - and it is also the reason that frame cannot print the capital
// identity: a total built from an unapproved side is a partial sum, and the screen says so instead of
// writing the arithmetic. `?query=counted` (the variant axis a state in states.mjs can name) approves
// all four sides with the owner's own figures, so the summary's identity line, the capital total row
// and the match sentence all appear on one frame:
//
//   cash 18,250.00 + stock 142,900.00 + customer 24,850.00 - supplier 61,400.00 = capital 124,600.00
//
// The recorded capital equals the sum and the stock equals the shelves on the switch date, so nothing
// on this frame is a mismatch: it is the state a branch is in when the opening balances are done.
if (params.get('query') === 'counted') {
  const opening = fixtures['/api/v1/inventory/opening'] as {
    data: { sides: Record<string, unknown>[] };
  };
  const counted: Record<string, { total: string; posted_rows: number }> = {
    cash: { total: '18250.00', posted_rows: 1 },
    stock: { total: '142900.00', posted_rows: 1 },
    customer: { total: '24850.00', posted_rows: 1 },
    supplier: { total: '61400.00', posted_rows: 1 },
    capital: { total: '124600.00', posted_rows: 1 },
  };
  opening.data.sides = opening.data.sides.map((side) => {
    const row = counted[String(side.side)];
    if (row === undefined) return side;
    return {
      ...side,
      state: 'approved',
      id: `ob-counted-${String(side.side)}`,
      version: 1,
      currency_code: 'EGP',
      total_amount: row.total,
      note: null,
      posted_total: row.total,
      posted_rows: row.posted_rows,
      approved_by: 'u1',
      approved_by_name: 'مصطفى',
      approved_at: '2026-12-02T09:20:00+02:00',
      self_approved: false,
      locked: false,
      switch_date: '2026-12-01',
      reversal_reason: null,
      reversed_at: null,
      operational_total:
        side.side === 'stock' ? '142900.00' : side.side === 'capital' ? '124600.00' : null,
      difference: side.side === 'stock' || side.side === 'capital' ? '0.00' : null,
    };
  });
}
// ============================ the exchange tab (الاستبدال) ============================
//
// THE TAB THAT HAD NO FRAME. Every other state on this page was photographed and this one was
// not, and it is the flow where a returned unit either goes back on the shelf or does not, and
// where the customer either pays a difference or is owed one. `?exchange=` walks it: look the
// invoice up, take one line back, sell one replacement, read the three figures, complete it.
// The selector travels on `returns=`, the key the registry already carries, so a new state
// selector does not need another entry in the shared allowlist: `?returns=exchange-lookup`.
const EXCHANGE_STEP =
  params.get('exchange') ??
  (params.get('returns')?.startsWith('exchange-')
    ? params.get('returns')!.slice('exchange-'.length)
    : null);
if (EXCHANGE_STEP) {
  const step = EXCHANGE_STEP;
  const typeInto = (el: HTMLInputElement, value: string) => {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    setter?.call(el, value);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  };
  const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
  const byText = (sel: string, text: string) =>
    Array.from(document.querySelectorAll(sel)).find(
      (b) => (b.textContent || '').replace(/\s+/g, ' ').trim() === text,
    ) as HTMLElement | undefined;
  void (async () => {
    await wait(900);
    byText('[role="tab"]', 'استبدال')?.click();
    await wait(600);
    const box = document.querySelector('[data-exchange-invoice]') as HTMLInputElement | null;
    if (!box) {
      document.body.setAttribute('data-open-missing', 'exchange-invoice');
      return;
    }
    typeInto(box, 'INV-20261219-0042');
    await wait(120);
    box.closest('form')?.requestSubmit();
    for (let i = 0; i < 40 && !document.querySelector('[data-exchange-return-qty]'); i += 1)
      await wait(100);
    if (step === 'lookup') return;
    const qty = document.querySelector('[data-exchange-return-qty]') as HTMLInputElement | null;
    if (qty) typeInto(qty, '1');
    await wait(200);
    if (step === 'picked') return;
    const search = document.querySelector('[data-exchange-search]') as HTMLInputElement | null;
    if (!search) {
      document.body.setAttribute('data-open-missing', 'exchange-search');
      return;
    }
    typeInto(search, 'أوجمنتين');
    // The box searches as you type, on a 250ms debounce: wait for the list, not for a sleep.
    for (let i = 0; i < 40 && !document.querySelector('[data-exchange-results] button'); i += 1)
      await wait(100);
    const first = document.querySelector(
      '[data-exchange-results] button',
    ) as HTMLButtonElement | null;
    if (!first) {
      document.body.setAttribute('data-open-missing', 'exchange-results');
      return;
    }
    first.click();
    for (let i = 0; i < 40 && !document.querySelector('[data-exchange-credit]'); i += 1)
      await wait(100);
    await wait(300);
    if (step === 'replacement') return;
    if (step === 'settled') return;
    const go = byText('button', 'تنفيذ الاستبدال');
    if (!go) {
      document.body.setAttribute('data-open-missing', 'exchange-submit');
      return;
    }
    go.click();
    for (let i = 0; i < 40 && !/تم الاستبدال/.test(document.body.innerText); i += 1)
      await wait(100);
  })();
}

const REQUESTED_PAGE = params.get('page') ?? 'home';
// THE PAGE A GATE ASKED FOR AND THE PAGE IT GOT ARE TWO DIFFERENT FACTS, AND THE FALLBACK HID THE SECOND ONE.
// `PAGES[requested] ?? PAGES.home` meant ?page=prescriptions rendered the HOME page and said nothing, so
// check:target-size measured home four times under four names and reported four clean rows. The fallback stays -
// a capture of an unknown page is better than a blank one - but it now says so on the document, and a gate that
// asked for one page and got another can refuse the row instead of certifying it.
const Page = ROUTER_MODE ? RoutedPage : (PAGES[REQUESTED_PAGE] ?? PAGES.home!);
if (!ROUTER_MODE) {
  if (PAGES[REQUESTED_PAGE]) document.documentElement.dataset.harnessPage = REQUESTED_PAGE;
  else document.documentElement.dataset.harnessPageMissing = REQUESTED_PAGE;
}
// ------------------------------- النواقص (shortages) drivers -------------------------------
// Every state below is a press, because a modal or a bulk bar is not reachable from a resting page.
// A driver that cannot find its control sets data-open-missing rather than leaving the resting screen
// carrying the state's name - a frame with a state name and no state on it is worse than no frame.
if (params.get('query') === 'nobranch') {
  fixtures['/api/v1/inventory/branches'] = { success: true, data: [] };
}

// open=link: the pharmacist links a free-text row to the catalogue, picks an item whose name does not
// match, and meets the question the API asks instead of a silent link.
if (params.get('open') === 'link') {
  setTimeout(async () => {
    const open = Array.from(document.querySelectorAll('button')).find(
      (b) => (b.textContent || '').trim() === 'ربط بصنف',
    ) as HTMLButtonElement | undefined;
    if (!open) return markOpenMissing('open=link: no «ربط بصنف» button in any row');
    open.click();
    const dialog = await waitForRendered('[role="dialog"]');
    if (!dialog) return markOpenMissing('open=link: the button was pressed and no dialog opened');
    const field = dialog.querySelector('input') as HTMLInputElement | null;
    if (!field) return markOpenMissing('open=link: the dialog has no search field');
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    setter?.call(field, 'تيتانوس');
    field.dispatchEvent(new Event('input', { bubbles: true }));
    const result = await waitForRendered('[role="dialog"] button', (el) =>
      (el.textContent || '').includes('تيتانوس توكسويد'),
    );
    if (!result) return markOpenMissing('open=link: the search returned no catalogue item');
    (result as HTMLButtonElement).click();
    const panel = await waitForRendered(
      'button',
      (el) => (el.textContent || '').trim() === 'ربط على أي حال',
    );
    if (!panel) markOpenMissing('open=link: the refusal was not followed by the override control');
  }, 1600);
}

// open=link-empty: the pharmacist searches for the name the customer said, the catalogue has nothing
// under it, and the dialog must offer the act that makes the row countable rather than a close button.
if (params.get('open') === 'link-empty') {
  setTimeout(async () => {
    const open = Array.from(document.querySelectorAll('button')).find(
      (b) => (b.textContent || '').trim() === 'ربط بصنف',
    ) as HTMLButtonElement | undefined;
    if (!open) return markOpenMissing('open=link-empty: no «ربط بصنف» button in any row');
    open.click();
    const dialog = await waitForRendered('[role="dialog"]');
    if (!dialog)
      return markOpenMissing('open=link-empty: the button was pressed and no dialog opened');
    const field = dialog.querySelector('input') as HTMLInputElement | null;
    if (!field) return markOpenMissing('open=link-empty: the dialog has no search field');
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    setter?.call(field, 'تيتانوس');
    field.dispatchEvent(new Event('input', { bubbles: true }));
    const action = await waitForRendered('[role="dialog"] button', (el) =>
      (el.textContent || '').includes('إلى الدليل واربطه'),
    );
    if (!action) {
      return markOpenMissing(
        'open=link-empty: the catalogue returned no match and the dialog offered no way to add the requested name - the row stays uncountable',
      );
    }
  }, 1600);
}

// The status filter is the one control that changes the EMPTY sentence, so the filtered empty state
// has to be reached by operating it rather than by a fixture that answers empty either way.
if (params.get('query') === 'filtered') {
  setTimeout(() => {
    const select = Array.from(document.querySelectorAll('select')).find((s) =>
      Array.from(s.options).some((o) => o.value === 'ordered'),
    ) as HTMLSelectElement | undefined;
    if (!select)
      return markOpenMissing('query=filtered: no status select with an «ordered» option');
    select.value = 'ordered';
    select.dispatchEvent(new Event('change', { bubbles: true }));
  }, 1600);
}

// ?range=<days> sets the reports page's own two date inputs, so a capture can show the
// window a person would actually choose. The page defaults to today..today - correct, and a
// single day of a pharmacy's trade - but a page designed around one day looks different
// from a page designed around a month, and a review that only ever sees the default judges
// the wrong thing. Nothing is seeded into the report: the inputs are driven the way a
// person drives them, through the element's own value setter, and the page then asks its
// API for that window like any other request.
if (params.get('range')) {
  const days = Number(params.get('range'));
  setTimeout(() => {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    const inputs = Array.from(
      document.querySelectorAll('input[type="date"]'),
    ) as HTMLInputElement[];
    if (inputs.length < 2 || !Number.isFinite(days) || days <= 0) return;
    const to = new Date();
    const from = new Date(to.getTime() - (days - 1) * 86_400_000);
    const isoOf = (date: Date) => date.toISOString().slice(0, 10);
    setter?.call(inputs[0], isoOf(from));
    inputs[0]!.dispatchEvent(new Event('input', { bubbles: true }));
    setter?.call(inputs[1], isoOf(to));
    inputs[1]!.dispatchEvent(new Event('input', { bubbles: true }));
  }, 900);
}

// ?open=palette fires the palette's own shortcut after the shell has mounted, so
// a capture can show it open without a person in the loop.
// ?open=alternatives drives the real counter path: type the name, press Enter,
// take the result with no stock, then open the alternatives sheet on that line.
// Nothing is seeded into the cart store - the capture shows what the screen does,
// not what a fixture made it look like.
if (params.get('open') === 'alternatives') {
  const type = (el: HTMLInputElement, value: string) => {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    setter?.call(el, value);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  };
  // POLLED, LIKE THE CUSTOMER DRIVER'S: the handshake at the end of this branch waits for the sheet, and the
  // sheet is what the row measures.
  const waitFor = (test: () => Element | null, run: (el: Element) => void, budget = 4000) => {
    const started = Date.now();
    const tick = window.setInterval(() => {
      const el = test();
      if (!el) {
        if (Date.now() - started > budget) window.clearInterval(tick);
        return;
      }
      window.clearInterval(tick);
      run(el);
    }, 50);
  };
  setTimeout(() => {
    const box = document.querySelector('[data-pos-scan]') as HTMLInputElement | null;
    if (!box) {
      giveUp('pos-scan');
      return;
    }
    type(box, 'أوجمنتين');
    setTimeout(() => {
      // One click, no synthetic Enter: the Enter key both took the highlighted
      // result and left the debounced search running, so the line was added
      // several times and the capture read a quantity no person typed. The
      // quantity is then set to 1 the way a person sets it, through the input's
      // own setter, so the picture is a normal one-unit line.
      setTimeout(() => {
        // THE RESULT THE SEARCH ACTUALLY RETURNS, AND THE ONE THAT IS SHORT ON THE SHELF. This clicked
        // [data-pos-result="m2"] (an id from the pos.ts stock family), then m-augmentin (the id the
        // page does render) - and neither could work: m2 is not rendered at all, and m-augmentin is
        // STOCKED, so its line is never insufficient and the alternatives control never appears. The
        // fixture now speaks one vocabulary (m-augmentin and m-para in both the search rows and the
        // stock map) and m-para is the counted-at-zero line, so this click creates the short line the
        // row needs. Measured 28 Dec 2026: results on screen are ["m-augmentin","m-para"].
        (document.querySelector('[data-pos-result="m-para"]') as HTMLButtonElement | null)?.click();
        setTimeout(() => {
          const qty = document.querySelector('[data-pos-qty="0"]') as HTMLInputElement | null;
          if (qty) type(qty, '1');
          setTimeout(() => {
            // THE FIRST CONTROL, NOT THE FIRST LINE. This asked for [data-pos-alternatives-open="0"],
            // which assumes the short line is cart line zero - and with cart=1 the state opens holding
            // eight lines, so the control that renders is at index 3. Measured 28 Dec 2026 with a probe
            // on the rendered page: altOpen was ["3","3"], the sheet never opened, and the row refused
            // as "the state never arrived". The control renders ONLY on a line the page calls
            // insufficient (pos/page.tsx:2976), so the first one on the screen is by definition the
            // line this state is about; asking for it by position was the driver inventing an index.
            const altOpen = document.querySelector(
              '[data-pos-alternatives-open]',
            ) as HTMLButtonElement | null;
            if (!altOpen) {
              giveUp('alternatives driver: no alternatives control on a short line');
              return;
            }
            altOpen.click();
            // THE SHEET IS THE STATE, AND IT ARRIVES AFTER THE CLICK. Waiting for the sheet rather than
            // announcing the click is the difference between "the control was pressed" and "the screen is
            // there" - and the second one is what every gate downstream measures.
            waitFor(
              () => document.querySelector('[data-pos-alternatives]'),
              () => markOpenDone('open=alternatives'),
              4000,
            );
          }, 500);
        }, 800);
      }, 900);
    }, 500);
  }, 1200);
}

// ?open=fullscreen - THE STATE THE HARNESS COULD NOT ENTER AT ALL. The till's fullscreen mode is the browser's
// own (src/lib/use-fullscreen.ts reads document.fullscreenElement), not a URL parameter, so no param could put
// the page in it: check:bidi opened "pos/fullscreen", got the cart, and reported it identical to pos/default,
// while check:target-size refused the row as "the state never arrived". The product already names the control -
// data-pos-fullscreen-toggle on the button, data-pos-fullscreen on the root when the mode is on - so the driver
// clicks the real control and reports WHICH of three things happened, because they have three different owners:
//
//   the control is not on the till            -> a harness defect, fixable here
//   the click happened, the browser refused    -> an environment fact (fullscreen needs a user gesture; a
//                                                 synthetic click may not carry one), not a product defect
//   fullscreen entered, the page did not follow -> a product defect
//
// One sentence for all three is the silence this gate has spent the night removing.
if (posOpen === 'fullscreen') {
  const waitFor = (test: () => Element | null, run: (el: Element) => void, budget = 4000) => {
    const started = Date.now();
    const tick = window.setInterval(() => {
      const el = test();
      if (!el) {
        if (Date.now() - started > budget) window.clearInterval(tick);
        return;
      }
      window.clearInterval(tick);
      run(el);
    }, 50);
  };
  waitFor(
    () => document.querySelector('[data-pos-fullscreen-toggle]'),
    (control) => {
      (control as HTMLButtonElement).click();
      // THE BROWSER'S OWN STATE IS THE CONDITION, not a duration. requestFullscreen is asynchronous and a
      // refused request leaves the document exactly where it was, which is the point.
      waitFor(
        () => document.fullscreenElement,
        () => {
          waitFor(
            () => document.querySelector('[data-pos-fullscreen]'),
            () => markOpenDone('open=fullscreen'),
            2000,
          );
          setTimeout(() => {
            if (document.fullscreenElement && !document.querySelector('[data-pos-fullscreen]')) {
              giveUp(
                'fullscreen driver: the browser entered fullscreen and the till did not reflect it',
              );
            }
          }, 2200);
        },
        4000,
      );
      setTimeout(() => {
        if (!document.fullscreenElement) {
          giveUp(
            'fullscreen driver: the toggle was clicked and the browser refused the fullscreen request',
          );
        }
      }, 4500);
    },
    6000,
  );
}

// ?open=sale drives the same real counter path to a populated basket: type the
// name, press Enter, take the result, and wait until the basket holds a line.
// Nothing is seeded into the cart store - the line is added by the screen's own
// handler against the fixture's real response shape, so the capture is a picture
// of a sale rather than of a fixture dressed as one.
if (params.get('open') === 'sale') {
  const type = (el: HTMLInputElement, value: string) => {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    setter?.call(el, value);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  };
  setTimeout(() => {
    const box = document.querySelector('[data-pos-scan]') as HTMLInputElement | null;
    if (!box) {
      giveUp('pos-scan');
      return;
    }
    type(box, 'باراسيتامول');
    setTimeout(() => {
      // Enter on the input itself, the way a cashier's keyboard sends it.
      box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
      setTimeout(() => {
        // The alternatives block records that Enter can both take the highlighted
        // result and leave the debounced search running, which adds the line more
        // than once. So the click is only sent when no line has landed: a capture
        // must never show a quantity no person typed.
        if (!document.querySelector('[data-pos-qty="0"]')) {
          (document.querySelector('[data-pos-result]') as HTMLButtonElement | null)?.click();
        }
      }, 700);
    }, 500);
  }, 1200);
}

// ?open=drawer-gate-error IS THE CASHIER WHOSE OPEN ATTEMPT WAS REFUSED. Two async events stand between the
// load and the sentence: the dialog has to mount from the bar's control, and the form's submit has to come
// back refused. Both are polled on the observable - a fixed delay photographed a closed dialog the first
// time this state was attempted, which is the same race that lost twice on the branch-switch pair.
if (params.get('open') === 'drawer-gate-error') {
  const poll = async (find: () => Element | null, ms = 8000) => {
    const started = Date.now();
    for (;;) {
      const found = find();
      if (found) return found;
      if (Date.now() - started > ms) return null;
      await new Promise((r) => setTimeout(r, 60));
    }
  };
  void (async () => {
    // WAIT FOR THE BLOCKED STATE, NOT FOR THE CONTROL. The bar's control exists while the session read is still
    // in flight, and at that moment it is the pay button: clicking it starts a sale path, not the dialog. The gate
    // card renders only when `drawerClosed` is true, so it is the observable that says this click will land on
    // the control that opens the drawer.
    await poll(() => document.querySelector('[data-pos-drawer-gate]'));
    const opener = (await poll(() =>
      document.querySelector('[data-pos-pay]'),
    )) as HTMLButtonElement | null;
    opener?.click();
    const input = (await poll(() =>
      document.querySelector('[data-drawer-opening-float]'),
    )) as HTMLInputElement | null;
    if (!input) return;
    // REACT LISTENS TO THE EVENT, NOT TO THE PROPERTY. Assigning .value leaves the component's own state at
    // '0' and the form submits a float nobody typed.
    const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
    setValue?.call(input, '100');
    input.dispatchEvent(new Event('input', { bubbles: true }));
    const submit = (await poll(
      () => input.closest('form')?.querySelector('button[type="submit"]') ?? null,
    )) as HTMLButtonElement | null;
    submit?.click();
  })();
}

// ?open=drawer opens the narrow screen's drawer, so a 390px capture shows the
// navigation he drew rather than a closed hamburger.
if (params.get('open') === 'drawer') {
  setTimeout(() => {
    (document.querySelector('[data-top-menus-toggle]') as HTMLButtonElement | null)?.click();
  }, 1200);
}

// ?open=drawer-hr is the same drawer scrolled to the شئون عاملين section. The
// drawer is taller than a 390px window (1524px at 861a00a0), so the section a
// review is about is below the fold of a plain drawer capture - and a frame that
// does not contain the thing under review is not evidence about it.
if (params.get('open') === 'drawer-hr') {
  setTimeout(() => {
    (document.querySelector('[data-top-menus-toggle]') as HTMLButtonElement | null)?.click();
    setTimeout(() => {
      const section =
        document.querySelector('[data-mobile-group="hr"]') ??
        document.querySelector('[data-mobile-group-inert="hr"]');
      section?.scrollIntoView({ block: 'center' });
    }, 400);
  }, 1200);
}

// ?open=more opens the top bar's overflow menu, which only exists between 768
// and about 1280px: at 1440 all ten menus fit inline and the button is not drawn.
// A section that is inert is drawn there too, and it used to be a heading over an
// empty list.
if (params.get('open') === 'more') {
  setTimeout(() => {
    (document.querySelector('[data-menu-overflow-button]') as HTMLButtonElement | null)?.click();
  }, 1200);
}

// ?open=topmenu opens the first real dropdown in the bar (الأصناف), which is what a
// menu panel is supposed to look like when it paints. It is here so a capture can
// tell "this panel is clipped" from "this panel was never opened". Named topmenu
// because `menu` is already taken by the POS «المزيد» state above.
if (params.get('open') === 'topmenu') {
  setTimeout(() => {
    (document.querySelector('[data-menu-button]') as HTMLButtonElement | null)?.click();
  }, 1200);
}

if (params.get('open') === 'palette') {
  setTimeout(() => {
    document.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'k', ctrlKey: true, bubbles: true }),
    );
    const term = params.get('query');
    if (term) {
      // React reads a controlled input's value from its own tracker, so the
      // native setter is used and an input event dispatched - the same path a
      // person's keystrokes take.
      setTimeout(() => {
        const input = document.querySelector('[data-palette-input]') as HTMLInputElement | null;
        if (!input) return;
        const setter = Object.getOwnPropertyDescriptor(
          window.HTMLInputElement.prototype,
          'value',
        )?.set;
        setter?.call(input, term);
        input.dispatchEvent(new Event('input', { bubbles: true }));
      }, 300);
    }
  }, 1200);
}

// ------------------------------- the catalogue sheet's own states -------------------------------
// The sheet's states are DRIVEN, not declared: a filter row that is open, a cell in edit, a paste
// preview and a scroller parked at its end are all things a person does, and a state that could not
// reach them would photograph the resting sheet under another state's name. Each driver waits on the
// observable it needs (the input, the preview, the live region's text) rather than on a timeout, and a
// driver that cannot reach its state paints a red bar so the frame cannot pass as the state it is not.
{
  const SHEET_OPEN = params.get('open') ?? '';
  const SHEET_STATES = [
    'grid-filter',
    'grid-edit',
    'grid-edit-refused',
    'grid-edit-saved',
    'grid-edit-server-refused',
    'grid-saved',
    'grid-paste',
    'grid-scroll',
    'grid-pinned',
    'grid-search',
  ];
  if (SHEET_STATES.includes(SHEET_OPEN)) {
    const fail = (why: string) => {
      const note = document.createElement('div');
      note.id = 'harness-state-error';
      note.setAttribute('data-harness-state', SHEET_OPEN);
      note.textContent = `?open=${SHEET_OPEN}: ${why}`;
      note.style.cssText =
        'position:fixed;inset:auto 0 0 0;z-index:2147483647;background:#b91c1c;color:#fff;padding:10px;font:14px system-ui';
      document.body.appendChild(note);
    };
    const waitFor = async <T extends Element>(
      selector: string,
      timeout = 8000,
    ): Promise<T | null> => {
      const started = Date.now();
      while (Date.now() - started < timeout) {
        const found = document.querySelector<T>(selector);
        if (found) return found;
        await new Promise((resolve) => setTimeout(resolve, 60));
      }
      return null;
    };
    const typeInto = (input: HTMLInputElement, value: string) => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
      setter?.call(input, value);
      input.dispatchEvent(new Event('input', { bubbles: true }));
    };
    const press = (target: Element, key: string) => {
      target.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
    };
    void (async () => {
      const table = await waitFor<HTMLTableElement>('[role="grid"]');
      if (!table) return fail('the sheet never rendered');
      if (SHEET_OPEN === 'grid-filter') {
        const button = document.querySelector<HTMLButtonElement>(
          '[aria-label="تصفية عمود الشركة"]',
        );
        if (!button) return fail('the maker column has no filter control');
        button.click();
        const input = await waitFor<HTMLInputElement>('#catalog-filter-manufacturer');
        if (!input) return fail('the filter input did not open under the header');
        typeInto(input, 'جلاكسو');
        await new Promise((resolve) => setTimeout(resolve, 120));
        return;
      }
      if (SHEET_OPEN === 'grid-search') {
        // THE SEARCH IS THE PAGE'S OWN: the term comes from the state's `query`, is typed into the field the
        // pharmacist types into, and is submitted the way Enter submits it. A fixture that filtered its own
        // rows would photograph a list the page never asked for.
        const field = document.querySelector<HTMLInputElement>(
          'input[placeholder="اسم أو باركود"]',
        );
        if (!field) return fail('the search field is not on the page');
        const term = params.get('query') ?? '';
        typeInto(field, term);
        // THE CONTROL IS A SearchField IN SUBMIT MODE NOW, NOT A BARE INPUT IN A FORM. requestSubmit() was
        // the way in and the form no longer exists, so Enter is what submits - and the state that was
        // photographed as "a search that matches" was the unfiltered sheet until the assertion caught it.
        field.focus();
        // THE VALUE HAS TO REACH THE PAGE'S STATE BEFORE THE SUBMIT READS IT. Both calls in one tick and
        // the form submits with the empty string it was rendered with - the search state photographed the
        // whole catalogue until the assertion caught it.
        await new Promise((resolve) => setTimeout(resolve, 120));
        field.form?.requestSubmit();
        await new Promise((resolve) => setTimeout(resolve, 600));
        return;
      }
      if (SHEET_OPEN === 'grid-pinned') {
        // THE HEADER ROW IS A CLAIM UNTIL SOMEBODY SCROLLS. Drive the sheet's own pane down and leave it
        // there, so the frame shows rows moving under a heading that stayed.
        const scroller = document.querySelector<HTMLElement>('[data-catalog-scroller]');
        if (!scroller) return fail('the sheet has no scroller');
        scroller.scrollTop = 320;
        await new Promise((resolve) => setTimeout(resolve, 160));
        return;
      }
      if (SHEET_OPEN === 'grid-scroll') {
        const scroller = document.querySelector<HTMLElement>('[data-catalog-scroller]');
        if (!scroller) return fail('the sheet has no scroller');
        scroller.scrollLeft =
          scroller.scrollWidth * (document.documentElement.dir === 'rtl' ? -1 : 1);
        await new Promise((resolve) => setTimeout(resolve, 120));
        return;
      }
      const priceCell = document.querySelector<HTMLElement>('[data-cell="0-5"]');
      if (!priceCell) return fail('the first row has no price cell');
      if (SHEET_OPEN === 'grid-paste') {
        priceCell.focus();
        await new Promise((resolve) => setTimeout(resolve, 120));
        const data = new DataTransfer();
        data.setData('text/plain', '41.00\tD5\n42.50\tD6\n43.00\tD7');
        const event = new Event('paste', { bubbles: true, cancelable: true });
        Object.defineProperty(event, 'clipboardData', { value: data });
        priceCell.dispatchEvent(event);
        const preview = await waitFor('[data-catalog-paste-preview]');
        if (!preview) return fail('the paste produced no preview');
        return;
      }
      // THE STATE HAS TO BE VISIBLE AT EVERY ARM, AND THE WAY THERE IS THE PERSON'S WAY. At 390 the sheet
      // opens on one whole column, so the price cell exists and is off-screen: the assertion found the input
      // while the frame showed nothing of it. The driver walks there with the grid's own arrows - which is
      // what a keyboard user does and what scrolls the cell into view - then opens the editor.
      const startCell = document.querySelector<HTMLElement>('[data-cell="0-0"]');
      if (!startCell) return fail('the first cell is not on the page');
      startCell.focus();
      await new Promise((resolve) => setTimeout(resolve, 120));
      for (let step = 0; step < 5; step += 1) {
        const here = document.activeElement as HTMLElement | null;
        if (!here) break;
        press(here, 'ArrowLeft');
        await new Promise((resolve) => setTimeout(resolve, 90));
      }
      press(document.activeElement ?? startCell, 'Enter');
      await new Promise((resolve) => setTimeout(resolve, 120));
      {
        // REACHABLE IS A PAINT CLAIM, NOT A GEOMETRY CLAIM. The price cell's box sitting inside the
        // scroller's rect says nothing about whether a finger would land on it: on 20 December the cell was
        // inside the rect and painted over by the frozen column, and a rect test called that reachable. The
        // test is `hitLanded` at the cell's centre, and when it fails it names the element that won.
        const cell = document.querySelector<HTMLElement>('[data-cell="0-5"]');
        const scroller = document.querySelector<HTMLElement>('[data-catalog-scroller]');
        if (cell && scroller) {
          const reach = (el: Element) => {
            const r = el.getBoundingClientRect();
            const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
            return {
              landed: Boolean(hit && (hit === el || el.contains(hit) || hit.contains(el))),
              winner: hit
                ? `${hit.tagName.toLowerCase()}${hit.getAttribute('data-catalog-cell') ? `[${hit.getAttribute('data-catalog-cell')}]` : ''}` +
                  `${hit.getAttribute('aria-label') ? `{${hit.getAttribute('aria-label')}}` : ''}` +
                  `${(hit.textContent ?? '').replace(/\s+/g, ' ').trim() ? `"${(hit.textContent ?? '').replace(/\s+/g, ' ').trim().slice(0, 24)}"` : ''}` +
                  `@${Math.round(hit.getBoundingClientRect().top)}`
                : 'nothing',
            };
          };
          // THE PLANT, BOTH WAYS. A control placed under the frozen column must read OCCLUDED, or
          // "reachable" is a word that only forgives. The first reading is taken with the sheet at its
          // start, where the price cell is behind the frozen column by construction.
          // THE PLANT: a marker pinned under the frozen column must read OCCLUDED. Without it, reachable is
          // a word that only forgives. The marker sits in the frozen column own pixels and behind it in z,
          // so a working hit test sees the frozen cell and a broken one sees the marker.
          const frozen = document.querySelector<HTMLElement>('[data-cell="0-0"]');
          if (frozen) {
            const f = frozen.getBoundingClientRect();
            const marker = document.createElement('button');
            marker.setAttribute('data-harness-plant', 'under-frozen-column');
            marker.style.cssText =
              'position:fixed;z-index:0;width:44px;height:44px;left:' +
              Math.round(f.left + 8) +
              'px;top:' +
              Math.round(f.top + 8) +
              'px;';
            document.body.appendChild(marker);
            const planted = reach(marker);
            marker.remove();
            if (planted.landed) {
              return fail(
                'plant not caught: a control under the frozen column read as reachable, hit landed on ' +
                  planted.winner,
              );
            }
          }
          const reached = reach(cell);
          if (!reached.landed) {
            return fail('the price cell is still occluded after the walk, by ' + reached.winner);
          }
        }
      }
      const input = await waitFor<HTMLInputElement>('[data-cell="0-5"] input');
      if (!input) return fail('Enter did not open an editor in the price cell');
      // THE REFUSED STATE TYPES A PRICE A PERSON CAN SEE IS WRONG. It used to type 40.00 - a good number -
      // and the server refused it, so the frame showed a screen rejecting a valid price for a reason the
      // cell could not hold. 40.005 has three decimals: the rule is whole piastres, and the refusal names
      // that rule and the field.
      typeInto(
        input,
        SHEET_OPEN === 'grid-edit-refused'
          ? '40.005'
          : SHEET_OPEN === 'grid-edit-server-refused'
            ? '41.00'
            : '40.00',
      );
      // THE TYPED NODE IS MARKED, so an assertion that reads 35.00 can say whether the value was refused or
      // the node it typed into was replaced under it. A flake with no name costs a whole round.
      input.setAttribute('data-harness-typed', '1');
      input.setAttribute('data-harness-typed-value', input.value);
      // The diagnostic probe that lived here found the occlusion bug and then stayed behind, printing the
      // previous state's `inputsInCell` into every later frame's bodyText. A instrument that outlives its
      // question is a fact somebody will read wrong.

      if (SHEET_OPEN === 'grid-edit') return;
      press(input, 'Enter');
      if (SHEET_OPEN === 'grid-edit-saved') {
        // THE FRAME HAS TO CATCH THE WRITE LANDING. The marker lives for four seconds, so this waits for
        // the marker rather than for a timeout that might photograph the cell either side of it.
        const started = Date.now();
        while (Date.now() - started < 6000) {
          if (document.querySelector('[data-catalog-saved]')) return;
          await new Promise((resolve) => setTimeout(resolve, 60));
        }
        return fail('the saved marker never appeared after Enter');
      }
      if (SHEET_OPEN === 'grid-edit-server-refused') {
        const started = Date.now();
        while (Date.now() - started < 6000) {
          const banner = document.querySelector('[data-catalog-refusal]');
          if (banner && (banner.textContent || '').includes('سعر الشراء')) return;
          await new Promise((resolve) => setTimeout(resolve, 60));
        }
        return fail('the server refusal never reached the banner');
      }
      if (SHEET_OPEN === 'grid-edit-refused') {
        const started = Date.now();
        while (Date.now() - started < 6000) {
          const text = document.querySelector('[data-catalog-live]')?.textContent ?? '';
          if (text.trim()) return;
          await new Promise((resolve) => setTimeout(resolve, 60));
        }
        return fail('the refusal was never announced');
      }
      const started = Date.now();
      while (Date.now() - started < 8000) {
        const text = document.querySelector('[data-catalog-live]')?.textContent ?? '';
        if (text.includes('تم حفظ')) return;
        await new Promise((resolve) => setTimeout(resolve, 60));
      }
      fail('the saved value was never announced');
    })();
  }
}

// ?open=import opens the catalogue's import dialog. The catalogue shoot lane captured a real dialog with a
// scrim, children, the lock warning and three actions on 38070e54, but it got there by CLICKING «استيراد»
// inside its own shooter - and a click inside one shooter is not a state: no guard can reach it, and the
// next shooter has to rediscover which control to press. Fourteen ?open= states existed; none was a dialog
// outside the POS.
//
// The wait is on [role=dialog] AND on the dialog's own accessible name, because a state that opens the
// wrong dialog and still exits 0 is worse than no state at all: it certifies a frame of something else.
// Modal names itself through aria-labelledby pointing at its <h2> (packages/ui/src/modal.tsx:225-228), so
// the name is read the way a screen reader reads it rather than from a copy of the title string.
if (params.get('open') === 'import') {
  const TRIGGER_LABELS = ['استيراد', 'Import'];
  const DIALOG_NAMES = ['استيراد الكتالوج', 'Import catalog'];
  const accessibleName = (el: Element): string => {
    const by = el.getAttribute('aria-labelledby');
    if (by) {
      const named = by
        .split(/\s+/)
        .map((id) => document.getElementById(id)?.textContent ?? '')
        .join(' ')
        .trim();
      if (named) return named;
    }
    return (el.getAttribute('aria-label') ?? '').trim();
  };
  const stateFailed = (why: string) => {
    const note = document.createElement('div');
    note.id = 'harness-state-error';
    note.setAttribute('data-harness-state', 'import');
    note.textContent = `?open=import: ${why}`;
    note.style.cssText =
      'position:fixed;inset:auto 0 0 0;z-index:2147483647;background:#b91c1c;color:#fff;padding:10px;font:14px system-ui';
    document.body.appendChild(note);
  };
  setTimeout(() => {
    const trigger = Array.from(document.querySelectorAll('button')).find((b) =>
      TRIGGER_LABELS.some((label) => (b.textContent ?? '').trim() === label),
    );
    if (!trigger) {
      stateFailed(
        'no «استيراد» control on this page, so this state was asked for where the control is not',
      );
      return;
    }
    trigger.click();
    const deadline = Date.now() + 4000;
    const settle = () => {
      const dialog = document.querySelector('[role=dialog]');
      if (dialog) {
        const name = accessibleName(dialog);
        if (DIALOG_NAMES.some((want) => name.includes(want))) return;
        stateFailed(`the dialog that opened is named "${name}", not ${DIALOG_NAMES.join(' / ')}`);
        return;
      }
      if (Date.now() > deadline) {
        stateFailed('the click produced no [role=dialog] within 4s');
        return;
      }
      setTimeout(settle, 100);
    };
    settle();
  }, 1600);
}

// THE SHELL IS FOR SIGNED-IN SCREENS, AND LOGIN IS NOT ONE. The real /login route sits outside the (app) group
// and gets no navigation, no notification bell and no menu; this harness wrapped EVERY page in AppLayout, so the
// first frame of the login arm showed a bell with unread items on a screen nobody has logged into. That is a
// fixture artefact, not a product defect - and it was the only picture of the first screen a pharmacy sees, so
// it would have misled the next reader. A page that declares itself shell-free is rendered bare.
// THE LICENCE RECOVERY SCREEN IS THE SECOND: the (app) layout RETURNS <LicenseRequiredScreen/> before it
// renders any navigation - the licence gate sits above the shell - so the real screen a customer meets when the
// till will not open has no menu and no bell. The harness mounted its three states inside AppLayout, so all
// three frames showed chrome the screen does not have, on the one screen that exists for a customer's worst
// moment. Two pages, one cause: the harness mounted every page the same way.
const SHELL_FREE = new Set(['login', 'license']);
createRoot(document.getElementById('root') as HTMLElement).render(
  <QueryClientProvider client={client}>
    {SHELL_FREE.has(REQUESTED_PAGE) ? (
      <Page />
    ) : (
      <AppLayout>
        <Page />
      </AppLayout>
    )}
  </QueryClientProvider>,
);
