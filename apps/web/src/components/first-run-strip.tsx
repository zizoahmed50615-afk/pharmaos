'use client';

import { Button } from '@pharmaos/ui';
import { useQuery } from '@tanstack/react-query';
import { useRouter } from 'next/navigation';

import { getCurrentCashSession, getSetupReadiness } from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { t } from '@/lib/i18n';

/**
 * What this device still needs before it can take money, said on the screen a
 * person lands on.
 *
 * Before this, the first-run path did not exist as a path: signing in put an
 * owner on the launcher, and the wizard that answers "what do I do now" lived
 * behind a nav item nobody had a reason to open. A pharmacy learned the install
 * was unfinished by meeting a sentence on a screen it had opened for another
 * reason. So the strip is the entry point, and the empty states elsewhere are
 * the places it is also true.
 *
 * Two states, in the order they block:
 *   1. setup is not finished - name the one next action and send them to it;
 *   2. setup is finished and no shift is open - say so, because a sale answers
 *      `E-CSH-005` until a drawer is open, and that belongs before the first
 *      customer rather than at the pay button.
 *
 * The shift is deliberately NOT a readiness check: a drawer is opened every
 * morning, not once, and a report that called a working install un-ready because
 * the pharmacy went home would be wrong every night.
 */

/** The wizard's next action in the reader's words. Static keys only: a key built
 *  from a server string is one nothing can check exists. */
const ACTION_KEY: Record<string, string> = {
  activate_license: 'setup.action.activate_license',
  create_owner: 'setup.action.create_owner',
  create_branch: 'setup.action.create_branch',
  set_pharmacy_identity: 'setup.action.set_pharmacy_identity',
  manage_users: 'setup.action.manage_users',
  set_prices: 'setup.action.set_prices',
  create_till: 'setup.action.create_till',
  set_printer: 'setup.action.set_printer',
  test_print: 'setup.action.test_print',
  import_catalog: 'setup.action.import_catalog',
  export_backup_key: 'setup.action.export_backup_key',
  contact_supplier: 'setup.action.contact_supplier',
};

export function FirstRunStrip({ branchId }: { branchId: string }) {
  const router = useRouter();
  const canEdit = useAuth((s) => s.hasPermission('settings.edit'));

  const readiness = useQuery({
    queryKey: ['setup-readiness'],
    queryFn: getSetupReadiness,
    // A reader who cannot run the wizard is not shown an instruction to run it.
    enabled: canEdit,
    retry: false,
    staleTime: 60_000,
  });
  const nextAction = readiness.data?.next_action ?? null;
  const setupOpen = canEdit && nextAction !== null;

  const shift = useQuery({
    queryKey: ['cashier-current', branchId],
    queryFn: () => getCurrentCashSession(branchId),
    enabled: !setupOpen && !!branchId,
    retry: false,
  });
  const shiftClosed = !setupOpen && !!branchId && shift.isSuccess && shift.data?.session == null;

  if (setupOpen) {
    return (
      <div
        data-first-run-strip="setup"
        className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-md)] border border-primary-500/30 bg-primary-50 px-4 py-2.5"
      >
        <div className="min-w-0">
          <p className="text-sm font-semibold text-ink">{t('first_run.title')}</p>
          <p className="text-xs text-ink-muted">
            {t('first_run.next')}{' '}
            <span className="font-semibold text-ink">
              {t(ACTION_KEY[nextAction] ?? 'first_run.action')}
            </span>
          </p>
        </div>
        <Button size="sm" onClick={() => router.push('/setup')} data-first-run-action="">
          {t('first_run.action')}
        </Button>
      </div>
    );
  }

  if (!shiftClosed) return null;

  return (
    <div
      data-first-run-strip="shift"
      className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-md)] border border-warning-border bg-warning-soft px-4 py-2.5"
    >
      <div className="min-w-0">
        <p className="text-sm font-semibold text-warning-ink">{t('first_run.shift_title')}</p>
        <p className="text-xs text-warning-ink">{t('first_run.shift_body')}</p>
      </div>
      <Button size="sm" onClick={() => router.push('/cashier')} data-first-run-action="">
        {t('first_run.shift_action')}
      </Button>
    </div>
  );
}
