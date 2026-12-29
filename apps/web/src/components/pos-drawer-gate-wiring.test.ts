/**
 * Wiring: the drawer gate is on the sale screen and the till can clear it there.
 *
 * The API refuses a sale with no open cash session (E-CSH-005). That refusal is
 * only acceptable because the person at the till can clear it in one step, so
 * what matters is not that the API refuses but that the screen carries the way
 * out. A later edit could keep the API gate and drop the control, and every
 * server test would stay green while the pharmacy got a dead end at the counter.
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const page = readFileSync(
  fileURLToPath(new URL('../app/(app)/pos/page.tsx', import.meta.url)),
  'utf8',
);

describe('pos drawer gate wiring', () => {
  it('drawer.blocked-state-is-rendered-on-the-sale-screen', () => {
    expect(page).toContain('<PosDrawerGate');
    expect(page).toContain('blocked={drawerClosed}');
  });

  it('drawer.blocked-comes-from-the-server-session-not-a-guess', () => {
    expect(page).toContain("queryKey: ['cashier-current', branchId]");
    expect(page).toContain('getCurrentCashSession(branchId as string)');
    // An answer still in flight must not flash the block.
    expect(page).toContain('cashierSession.isSuccess && cashierSession.data?.session == null');
  });

  it('drawer.the-action-opens-the-session-in-place', () => {
    expect(page).toContain('openCashSession(branchId as string, openingFloat)');
    expect(page).toContain(
      "void qc.invalidateQueries({ queryKey: ['cashier-current', branchId] });",
    );
  });

  it('drawer.the-blocked-sale-says-so-before-the-cashier-presses-pay', () => {
    expect(page).toContain("t('pos.pay_blocked_drawer')");
  });

  it('drawer.a-drawer-closed-mid-sale-is-recovered-not-refused', () => {
    // The drawer can close between opening the payment sheet and pressing pay,
    // or more than one drawer is open and this client is on none. BOTH refusals
    // are asserted, not just the first: a guard that checked only E-CSH-005
    // would pass again on a page that had lost the ambiguous case entirely, and
    // that case only fires when a till cannot be placed, so nobody would notice
    // for months.
    expect(page).toContain("code === 'E-CSH-005'");
    expect(page).toContain("code === 'E-CSH-006'");
    // The refusal carries one action, and it opens a shift for the reader.
    expect(page).toContain('toast.action(');
    expect(page).toContain("label: t('pos.drawer_open_action')");
  });
});
