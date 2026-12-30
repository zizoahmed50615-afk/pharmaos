'use client';

import {
  Badge,
  Button,
  Card,
  CardContent,
  DataTable,
  EmptyState,
  Input,
  Label,
  Modal,
  PageHeader,
  Spinner,
  Stat,
  StatRow,
  type DataTableColumn,
} from '@pharmaos/ui';
import { FINANCIAL_PERMISSION } from '@pharmaos/shared';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import Link from 'next/link';
import { useParams } from 'next/navigation';

import { useTabTitle } from '@/lib/use-tab-title';
import { useMemo, useState } from 'react';

import {
  changeUserRole,
  getStaffSummary,
  getStaffTimeline,
  listRoles,
  type StaffSummary,
} from '@/lib/api';
import { RequirePermission } from '@/components/require-permission';
import { useAuth } from '@/lib/auth-store';
import {
  AnalyticsCard,
  EmploymentCard,
  FinancialActivityCard,
  OverviewCounters,
  ReturnsAndCancellationsCard,
  SalesHistoryCard,
  SessionsCard,
  TimelineCard,
} from './sections';
import { formatDateTime, formatMoney } from '@/lib/format';
import { formatApiErrorMessage, formatLoadErrorMessage, t, textForKey } from '@/lib/i18n';
import { toast } from '@/lib/toast-store';

/**
 * كل شيء عن هذا الموظف — one page about one person.
 *
 * WHY ONE PAGE. A manager asking about a cashier is asking one question with several parts: what
 * did they sell, which drawers did they hold and did the money agree, what did they refund, and
 * what are they allowed to do. Split across five screens, the answer needs five navigations and the
 * manager stops asking.
 *
 * EVERY FIGURE ON THIS PAGE COMES FROM A DOCUMENT the pharmacy already records - the seller of an
 * invoice, the cashier of a drawer, the person who processed a credit note. Nothing here is
 * derived from a second ledger that could disagree with the first.
 */

/**
 * THE DICTIONARY'S WORD FOR A PERMISSION CODE.
 *
 * `t(`perm.${code}`)` was the shape here, and it is the shape the dynamic-key row exists to remove: the
 * dictionary answers the template itself, so a code this build has no word for prints as
 * `perm.customers.merge` in Latin inside an Arabic sentence. `textForKey` answers null instead, and the
 * code stands in - visible, searchable, and the one thing a manager can quote to whoever fixes the copy.
 *
 * The fallback is reachable only for a code the shared matrix does not carry: `check:permission-strings`
 * holds the matrix and the seed to the same 66 codes and holds both dictionaries to a word for each of
 * them, so a granted code always has its word.
 */
function permissionLabel(code: string): string {
  return textForKey(`perm.${code}`) ?? code;
}

export default function StaffPersonPage() {
  // THE PAGE'S ACCESS IS THE API'S ACCESS. `/staff/{id}` is gated on `settings.users` — the
  // permission that already governs accounts — so a screen that rendered for anyone else would be
  // a screen of 403s. Making the page reachable by a branch manager is a backend permission
  // decision, not a screen one; what the SCREEN decides is which parts of an allowed read are
  // shown, and that is `reports.financial` for the money figures below (withheld with a line that
  // names the permission, never a blank that reads as "there was no money").
  return (
    <RequirePermission permission="settings.users">
      <StaffPersonView />
    </RequirePermission>
  );
}

function StaffPersonView() {
  // `useParams`, like every other client page in this app: a client component receives `params` as
  // a plain object, so `use(params)` on it throws and the page falls to the boundary.
  const params = useParams<{ id: string }>();
  const id = params.id;
  const qc = useQueryClient();
  const [roleOpen, setRoleOpen] = useState(false);
  const [roleCode, setRoleCode] = useState('');
  const [reason, setReason] = useState('');
  // The timeline is its own request, and it grows: the summary carries the sections a page can
  // hold, and this carries a person's whole history one page at a time.
  const [timelineLimit, setTimelineLimit] = useState(25);
  // THE RULE HAS ONE DEFINITION SITE. reports.financial is FINANCIAL_PERMISSION in
  // @pharmaos/shared; spelling the string here would be a second place to change it.
  const canSeeMoney = useAuth((state) => state.hasPermission(FINANCIAL_PERMISSION));

  const summaryQuery = useQuery({
    queryKey: ['staff', id],
    queryFn: () => getStaffSummary(id),
  });
  const rolesQuery = useQuery({ queryKey: ['roles'], queryFn: listRoles });
  const timelineQuery = useQuery({
    queryKey: ['staff', id, 'timeline', timelineLimit],
    queryFn: () => getStaffTimeline(id, { limit: timelineLimit }),
  });
  const data = summaryQuery.data;
  // The tab reads the employee's name once the read lands; «موظف» until then (tab-titles.ts).
  // The username is the hint: two employees can share a full name, and it is the one short fact the
  // people screen already shows beside the name.
  useTabTitle(data?.profile?.full_name ?? null, data?.profile?.username ?? null);

  const roleChange = useMutation({
    mutationFn: () => changeUserRole(id, roleCode),
    onSuccess: () => {
      setRoleOpen(false);
      setReason('');
      void qc.invalidateQueries({ queryKey: ['staff', id] });
      toast.success(t('staff.role_change_done'));
    },
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });

  const drawerColumns = useMemo<DataTableColumn<StaffSummary['drawers']['sessions'][number]>[]>(
    () => [
      {
        key: 'day',
        header: t('staff.col_day'),
        cell: (row) => <span className="text-sm">{row.business_day}</span>,
      },
      {
        key: 'opening',
        header: t('cashier.opening_float'),
        align: 'end',
        cell: (row) => (
          <span className="numeric text-sm">{formatMoney(row.opening_float, 'EGP')}</span>
        ),
      },
      {
        key: 'counted',
        header: t('cashier.counted'),
        align: 'end',
        cell: (row) => (
          <span className="numeric text-sm">
            {row.counted_cash === null ? '—' : formatMoney(row.counted_cash, 'EGP')}
          </span>
        ),
      },
      {
        key: 'difference',
        header: t('staff.drawer_difference'),
        align: 'end',
        cell: (row) => (
          <span
            className={
              row.difference === null
                ? 'numeric text-sm text-ink-muted'
                : Number(row.difference) === 0
                  ? 'numeric text-sm text-ink'
                  : 'numeric text-sm font-medium text-danger'
            }
          >
            {row.difference === null ? t('staff.drawer_open') : formatMoney(row.difference, 'EGP')}
          </span>
        ),
      },
    ],
    [],
  );

  // EVERY HOOK RUNS BEFORE ANY RETURN. The diff used to be computed below the loading and
  // error returns, so the first render ran fewer hooks than the render that had data and
  // React refused the page (error #310). A hook after an early return is a hook that runs
  // a different number of times depending on the request's state.
  // THE ROLE LOOKUPS ARE HOOK-FREE, but they are read by the diff memo below, so they are declared
  // with the other values the render needs rather than after the early returns.
  const currentRole = rolesQuery.data?.find((role) => role.code === data?.profile?.role);
  const targetRole = rolesQuery.data?.find((role) => role.code === roleCode);

  // THE DIFF A MANAGER SEES BEFORE PRESSING. From the same effective-permission read the page
  // shows: what the person would gain, and - the half a "role changed" toast never says - what
  // they would lose. Computed only when the IAM read is available, because a diff invented from
  // two role definitions is a diff that can disagree with the server.
  const diff = useMemo(() => {
    if (!data?.iam || !data.permissions || !targetRole || !currentRole) return null;
    const current = new Set(data.permissions.filter((p) => p.granted).map((p) => p.code));
    const next = new Set(targetRole.permissions);
    return {
      gains: [...next].filter((code) => !current.has(code)).sort(),
      loses: [...current].filter((code) => !next.has(code)).sort(),
    };
  }, [data?.iam, data?.permissions, currentRole, targetRole]);

  if (summaryQuery.isLoading) {
    return (
      <div className="flex justify-center py-16">
        <Spinner />
      </div>
    );
  }
  if (summaryQuery.isError || !data) {
    // THE PAGE'S OWN NAME STAYS. A branch that returned a bare centred sentence took the title and the
    // nav away at the moment the read failed, so the reader was left in a shell with nothing saying
    // which screen they were on. The person's name is not known here - that is what failed - so the
    // heading is the screen they arrived from, which is the one that owns this record.
    return (
      <div className="mx-auto max-w-content space-y-3">
        <PageHeader
          title={t('staff.title')}
          description={t('staff.record_read_failed')}
          actions={
            <Link
              href="/staff"
              className="inline-flex min-h-11 items-center text-sm text-primary-700 underline"
            >
              {t('staff.title')}
            </Link>
          }
        />
        <div className="py-8 text-center">
          <p role="alert" className="text-sm font-medium text-danger">
            {formatLoadErrorMessage(summaryQuery.error, t('staff.title'), t('common.load_failed'))}
          </p>
          <Button
            variant="outline"
            className="mt-3 min-h-11"
            onClick={() => void summaryQuery.refetch()}
          >
            {t('common.retry')}
          </Button>
        </div>
      </div>
    );
  }

  // Safe after the guard above: the page has data or it has already returned.
  const { profile, sales, drawers, returns } = data;
  // THE SUMMARY'S OWN SUB-OBJECTS, BOUND ONCE. `data.management.can_manage`, `data.window.date_from`
  // and `data.permissions.map` were read straight off the payload: a 200 missing any one of them threw
  // in the header's action, the window sentence or the permissions list. Each is bound here, at the
  // read, so a summary that answers without one of them loses that part instead of the page.
  const canManage = data.management?.can_manage ?? false;
  const period = data.window ?? null;
  const permissions = data.permissions ?? null;

  return (
    <div className="mx-auto max-w-content space-y-6">
      <PageHeader
        title={profile.full_name}
        description={
          <span className="font-mono text-sm text-ink-muted" dir="ltr">
            @{profile.username}
          </span>
        }
        meta={
          <span className="flex flex-wrap items-center gap-2">
            <Badge tone={profile.is_active ? 'success' : 'neutral'}>
              {profile.is_active ? t('users.active') : t('users.inactive')}
            </Badge>
            {profile.role_name ? <Badge tone="primary">{profile.role_name}</Badge> : null}
          </span>
        }
        actions={
          <div className="flex flex-wrap gap-2">
            <Link
              href="/staff"
              className="inline-flex min-h-11 items-center text-sm text-primary-700 underline"
            >
              {t('staff.title')}
            </Link>
            {canManage ? (
              <Button
                variant="outline"
                className="min-h-11"
                onClick={() => {
                  setRoleCode(profile.role ?? '');
                  setRoleOpen(true);
                }}
              >
                {t('staff.role_change')}
              </Button>
            ) : null}
          </div>
        }
      />

      {/* THE FACTS A MANAGER ASKS FIRST, in one line. */}
      <Card>
        <CardContent className="grid grid-cols-1 gap-3 p-4 sm:grid-cols-3">
          <div>
            <p className="text-xs text-ink-muted">{t('staff.last_login')}</p>
            <p className="text-sm text-ink">
              {profile.last_login_at
                ? formatDateTime(profile.last_login_at)
                : t('users.never_signed_in')}
            </p>
          </div>
          <div>
            <p className="text-xs text-ink-muted">{t('staff.created_at')}</p>
            <p className="text-sm text-ink">{formatDateTime(profile.created_at)}</p>
          </div>
          <div>
            <p className="text-xs text-ink-muted">{t('staff.branches')}</p>
            <p className="text-sm text-ink">
              {profile.branches.length === 0
                ? t('staff.no_branches')
                : profile.branches.map((b) => b.name).join('، ')}
            </p>
          </div>
        </CardContent>
      </Card>

      <StatRow>
        {/* `value` rather than `money` here is a leftover, not a rule: this site was written when
            nothing registered the money formatter, so `money` would have thrown on render. The app
            root registers it now (apps/web/src/app/providers.tsx), so this could move to `money`
            and would then print through the same formatter as the cashier. Left as `value` in the
            commit that fixed the registration, because changing 25 call sites and adding a
            registration are two changes and this one is about the registration. */}
        <Stat label={t('staff.sales_total')} value={formatMoney(sales.total, 'EGP')} />
        <Stat label={t('staff.sales_count')} value={String(sales.count)} />
        <Stat
          label={t('staff.average_invoice')}
          value={sales.average_invoice === null ? '—' : formatMoney(sales.average_invoice, 'EGP')}
        />
        <Stat
          label={t('staff.drawer_difference')}
          value={
            drawers.total_difference === null ? '—' : formatMoney(drawers.total_difference, 'EGP')
          }
          state={
            drawers.total_difference !== null && Number(drawers.total_difference) !== 0
              ? 'negative'
              : 'neutral'
          }
        />
      </StatRow>

      {period ? (
        <p className="text-xs text-ink-muted">
          {t('staff.window').replace('{from}', period.date_from).replace('{to}', period.date_to)}
        </p>
      ) : null}

      {/* READING ORDER: who this is (header, above), the job (employment), what they have done
          (counters), what it came to (sales history), the money by role, what came back, the
          figures with their caveat, and what the account can still act through. */}
      <EmploymentCard employment={data.employment} canManage={canManage} />

      <OverviewCounters overview={data.overview} />

      <SalesHistoryCard history={data.sales_history} canSeeMoney={canSeeMoney} />

      <FinancialActivityCard activity={data.financial_activity} canSeeMoney={canSeeMoney} />

      <ReturnsAndCancellationsCard
        data={data.returns_and_cancellations}
        canSeeMoney={canSeeMoney}
      />

      <Card>
        <CardContent className="space-y-3 p-4">
          <h2 className="text-base font-semibold text-ink">{t('staff.drawers_title')}</h2>
          {drawers.sessions.length === 0 ? (
            <EmptyState title={t('staff.no_drawers')} />
          ) : (
            <DataTable
              columns={drawerColumns}
              rows={drawers.sessions}
              rowKey={(row) => row.id}
              caption={t('staff.drawers_title')}
            />
          )}
        </CardContent>
      </Card>

      <AnalyticsCard analytics={data.analytics} canSeeMoney={canSeeMoney} />

      <SessionsCard sessions={data.sessions} />

      <TimelineCard
        timeline={timelineQuery.data}
        loading={timelineQuery.isFetching}
        failed={timelineQuery.isError}
        onRetry={() => void timelineQuery.refetch()}
        canSeeMoney={canSeeMoney}
        onLoadMore={() => setTimelineLimit((current) => current + 25)}
      />

      <Card>
        <CardContent className="space-y-3 p-4">
          <h2 className="text-base font-semibold text-ink">{t('staff.returns_title')}</h2>
          {returns.recent.length === 0 ? (
            <EmptyState title={t('staff.no_returns')} />
          ) : (
            <ul className="divide-y divide-border">
              {returns.recent.map((row) => (
                <li key={row.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                  <span className="text-sm text-ink">{row.return_number}</span>
                  <span className="text-xs text-ink-muted">{row.business_day}</span>
                  <span className="numeric text-sm font-medium text-ink">
                    {formatMoney(row.total, 'EGP')}
                  </span>
                  {row.reason ? <span className="text-xs text-ink-muted">{row.reason}</span> : null}
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardContent className="space-y-3 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-semibold text-ink">{t('staff.permissions_title')}</h2>
            {/* WHERE THE LINK BELONGS. In the header it sat beside «شؤون العاملين» and read as a
                breadcrumb of two different screens; here it is what it is - the place that
                explains and shapes roles. */}
            <Link
              href="/roles"
              className="inline-flex min-h-11 items-center text-sm text-primary-700 underline"
            >
              {t('roles.title')}
            </Link>
          </div>
          {!data.iam || permissions === null ? (
            // NOT AN EMPTY LIST. "Holds nothing" and "cannot answer yet" are different statements,
            // and this says which one it is.
            <p className="text-sm text-ink-muted">{t('staff.permissions_unavailable')}</p>
          ) : (
            <ul className="grid grid-cols-1 gap-1 sm:grid-cols-2">
              {permissions.map((permission) => (
                <li
                  key={permission.code}
                  className="flex items-center justify-between gap-2 border-b border-border py-1.5"
                  data-permission={permission.code}
                  data-granted={permission.granted ? 'true' : 'false'}
                >
                  <span className="text-sm text-ink">{permissionLabel(permission.code)}</span>
                  <span className="flex items-center gap-2">
                    {permission.source === 'user_deny' ? (
                      <Badge tone="neutral">{t('staff.permissions_denied')}</Badge>
                    ) : permission.granted ? (
                      <Badge tone="success">{t('staff.permissions_granted')}</Badge>
                    ) : null}
                    <span className="font-mono text-2xs text-ink-muted" dir="ltr">
                      {permission.code}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      <Modal data-dialog-staff-role-change open={roleOpen} onClose={() => setRoleOpen(false)} title={t('staff.role_change')}>
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            roleChange.mutate();
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor="role-code">{t('staff.role')}</Label>
            <select
              id="role-code"
              className="min-h-11 w-full rounded-[var(--radius-md)] border border-border bg-surface px-3 text-sm"
              value={roleCode}
              onChange={(e) => setRoleCode(e.target.value)}
            >
              {rolesQuery.isError ? <option value="">{t('staff.roles_read_failed')}</option> : null}
              {(rolesQuery.data ?? []).map((role) => (
                <option key={role.code} value={role.code}>
                  {role.name_ar}
                </option>
              ))}
            </select>
          </div>

          {diff ? (
            <div className="space-y-2 rounded-[var(--radius-md)] bg-surface-2 p-3">
              <p className="text-sm font-medium text-ink">{t('staff.role_change_diff')}</p>
              {diff.gains.length === 0 && diff.loses.length === 0 ? (
                <p className="text-xs text-ink-muted">{t('staff.role_change_none')}</p>
              ) : (
                <>
                  {diff.loses.length > 0 ? (
                    <p className="text-xs text-danger">
                      {t('staff.role_change_loses')}: {diff.loses.length}
                    </p>
                  ) : null}
                  {diff.gains.length > 0 ? (
                    <p className="text-xs text-success-ink">
                      {t('staff.role_change_gains')}: {diff.gains.length}
                    </p>
                  ) : null}
                  <ul className="max-h-40 space-y-0.5 overflow-y-auto">
                    {[
                      ...diff.loses.map((c) => ({ c, lose: true })),
                      ...diff.gains.map((c) => ({ c, lose: false })),
                    ].map((item) => (
                      <li
                        key={item.c}
                        className={item.lose ? 'text-xs text-danger' : 'text-xs text-success-ink'}
                      >
                        {item.lose ? '−' : '+'} {permissionLabel(item.c)}
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </div>
          ) : null}

          <div className="space-y-1.5">
            <Label htmlFor="role-reason">{t('staff.role_change_reason')}</Label>
            <Input
              id="role-reason"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              required
            />
          </div>

          {/* THE ACTION BAR IS DECLARED. check:dialog-reach finds a dialog's controls by the
            [data-dialog-actions] bar; these two sat in a bare div, so the row refused to score them
            ("no [data-dialog-actions] bar, and the panel has controls") rather than guessing which
            div was the bar - measured 24 Dec 2026, run 51522645399, at 320 and 390. Same element,
            now saying what it is, the same shape as inventory/opening and the two confirm modals. */}
          <div data-dialog-actions className="flex justify-end gap-2 border-t border-border pt-4">
            <Button type="button" variant="outline" onClick={() => setRoleOpen(false)}>
              {t('users.cancel')}
            </Button>
            <Button
              type="submit"
              variant="danger"
              className="min-h-11"
              disabled={roleChange.isPending || !roleCode || !reason.trim()}
            >
              {t('staff.role_change_confirm')}
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
