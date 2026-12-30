'use client';

import {
  Badge,
  Button,
  Card,
  CardContent,
  DataTable,
  Input,
  Label,
  Modal,
  QueryState,
  Spinner,
} from '@pharmaos/ui';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useMemo, useState } from 'react';

import {
  ApiRequestError,
  closePeriod,
  listInventoryBranches,
  listPeriods,
  readPeriod,
  reopenPeriod,
  type PeriodMonth,
} from '@/lib/api';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { useAuth } from '@/lib/auth-store';
import { formatMoney } from '@/lib/format';
import { toast } from '@/lib/toast-store';

const errCode = (e: unknown) => (e instanceof ApiRequestError ? e.code : 'E-SYS-001');

const monthLabel = (start: string) => start.slice(0, 7);

/**
 * THE PERIOD SCREEN (plan ٥.٣). A drawer closes every night; a month closes when somebody reads
 * a figure and signs it. Three things this screen refuses to do:
 *
 *   - hide a month that was never signed. The unclosed list leads, above the calendar, because a
 *     pharmacy that has never closed anything must not be able to miss that fact;
 *   - sign a figure nobody saw. The close dialog reads the month first and shows its total, and
 *     the request sends that total back - a month that moved in between is refused and re-read;
 *   - let a month be reopened without a reason and a name, because the constraint is only a
 *     control if the person typing it feels it.
 */
export default function PeriodsPage() {
  // SIGNING A MONTH IS A MANAGER'S ACT (5.3). The server asks for `finance.periods` on close and on
  // reopen, so a screen that offers the control to everyone offers a button that answers 403 - the
  // cashier's shift ends with a refusal they did nothing to deserve. The two controls are gated the
  // way every other screen gates an act (finance/page.tsx:94): by the effective permission set the
  // server sends, which fails closed, so a page that renders without a permission set shows no act
  // rather than a dead one. The rows still render: reading the month is not signing it.
  const canSign = useAuth((s) => s.hasPermission('finance.periods'));
  const queryClient = useQueryClient();
  const [branchId, setBranchId] = useState('');
  const [closing, setClosing] = useState<PeriodMonth | null>(null);
  const [reopening, setReopening] = useState<PeriodMonth | null>(null);
  const [reason, setReason] = useState('');

  const branchesQuery = useQuery({ queryKey: ['inv-branches'], queryFn: listInventoryBranches });
  const branches = branchesQuery.data ?? [];

  useEffect(() => {
    const first = branches[0];
    if (!branchId && first) setBranchId(first.id);
  }, [branches, branchId]);

  const periodsQuery = useQuery({
    queryKey: ['periods', branchId],
    queryFn: () => listPeriods(branchId),
    enabled: !!branchId,
  });

  const readingQuery = useQuery({
    queryKey: ['period-reading', branchId, closing?.period_start],
    queryFn: () => {
      const parts = (closing?.period_start ?? '').split('-');
      const year = Number(parts[0] ?? 0);
      const month = Number(parts[1] ?? 0);
      return readPeriod(branchId, year, month);
    },
    enabled: !!branchId && !!closing,
  });

  // THE READING IS READ BEFORE THE MUTATION THAT USES IT. `reading` used to be declared sixty lines
  // below this closure, which eslint reports as "used before it was defined": the mutation only runs
  // on a click, so it did not throw - but a binding that is legal by accident is one refactor away
  // from a temporal dead zone, and the closure reads it on the line that builds the close request.
  // THE READING IS READ BEFORE THE MUTATION THAT USES IT. `reading` was declared sixty lines below
  // this closure, which eslint reports as "used before it was defined": the mutation runs on a click,
  // so it did not throw - but a binding that is legal by accident is one refactor from a temporal
  // dead zone, and the closure reads it on the line that builds the close request.
  const reading = readingQuery.data;
  const closeMutation = useMutation({
    mutationFn: async () => {
      if (!closing || !reading) throw new Error('no reading');
      const parts = closing.period_start.split('-');
      const year = Number(parts[0] ?? 0);
      const month = Number(parts[1] ?? 0);
      return closePeriod({
        branch_id: branchId,
        year,
        month,
        expected_total: reading.expenses_total,
      });
    },
    onSuccess: async () => {
      toast.success(t('periods.closed_toast'));
      setClosing(null);
      await queryClient.invalidateQueries({ queryKey: ['periods', branchId] });
      await queryClient.invalidateQueries({ queryKey: ['period-reading'] });
    },
    onError: (e: unknown) => {
      toast.error(formatApiErrorMessage(errCode(e), t('periods.close_failed')));
      // A month that moved is refused on purpose: read it again rather than sign the old figure.
      void readingQuery.refetch();
    },
  });

  const reopenMutation = useMutation({
    mutationFn: async () => {
      if (!reopening) throw new Error('no period');
      return reopenPeriod(reopening.period_id as string, reason.trim());
    },
    onSuccess: async () => {
      toast.success(t('periods.reopened_toast'));
      setReopening(null);
      setReason('');
      await queryClient.invalidateQueries({ queryKey: ['periods', branchId] });
    },
    onError: (e: unknown) => {
      toast.error(formatApiErrorMessage(errCode(e), t('periods.reopen_failed')));
    },
  });

  const unclosed = periodsQuery.data?.unclosed ?? [];
  const periods = useMemo(() => periodsQuery.data?.periods ?? [], [periodsQuery.data]);
  // A 403 IS A REFUSAL, NOT A FAILURE TO LOAD: the server is saying this role does not hold
  // finance.expenses, and no retry changes that.
  const periodsRefused =
    periodsQuery.error instanceof ApiRequestError && periodsQuery.error.status === 403;
  const drawersOpen = (reading?.open_drawers ?? []).length > 0;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-ink">{t('periods.title')}</h1>
        <p className="mt-1 text-sm text-ink-muted">{t('periods.subtitle')}</p>
      </div>

      {branches.length > 1 ? (
        <div className="max-w-xs">
          <Label htmlFor="period-branch">{t('periods.branch')}</Label>
          <select
            id="period-branch"
            className="mt-1 w-full rounded-md border border-border bg-surface px-3 py-2 text-sm"
            value={branchId}
            onChange={(e) => setBranchId(e.target.value)}
          >
            {branches.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </select>
        </div>
      ) : null}

      {branchesQuery.isError ? (
        <QueryState
          isLoading={false}
          isError
          onRetry={() => void branchesQuery.refetch()}
          isEmpty={false}
          emptyText={t('periods.empty')}
          errorText={formatApiErrorMessage(errCode(branchesQuery.error), t('periods.load_failed'))}
          retryLabel={t('common.retry')}
        >
          {null}
        </QueryState>
      ) : null}

      {/* A REFUSAL IS THE CONTENT OF THE SCREEN, NOT AN ERROR INSIDE IT. Through the failed-list
          primitive it sat centred in the space the table used to fill: a mostly empty page with the
          reason a third of the way down, which on a phone reads as a blank screen until the eye finds
          the sentence. It starts where the reading starts now, directly under the intro, and carries
          no retry - the read will refuse this role every time, and a control that cannot succeed is a
          control that lies about what the screen can do. */}
      {periodsRefused ? (
        <p role="alert" className="text-sm font-medium text-danger" data-periods-refused>
          {t('periods.no_permission')}
        </p>
      ) : null}
      {periodsRefused ? null : (
        <QueryState
          isLoading={periodsQuery.isLoading || branchesQuery.isLoading}
          isError={periodsRefused ? false : periodsQuery.isError}
          isEmpty={periods.length === 0 && unclosed.length === 0}
          emptyText={t('periods.empty')}
          errorText={formatApiErrorMessage(errCode(periodsQuery.error), t('periods.load_failed'))}
          onRetry={() => void periodsQuery.refetch()}
          retryLabel={t('common.retry')}
        >
          <Card>
            <CardContent className="pt-6">
              <h2 className="text-sm font-semibold text-ink">{t('periods.unclosed_title')}</h2>
              <p className="mt-1 text-xs text-ink-muted">{t('periods.unclosed_hint')}</p>
              {unclosed.length === 0 ? (
                <p className="mt-4 text-sm text-ink-muted">{t('periods.unclosed_none')}</p>
              ) : (
                <ul className="mt-4 divide-y divide-border">
                  {unclosed.map((p) => (
                    <li
                      key={p.period_start}
                      data-periods-unclosed
                      data-periods-month={monthLabel(p.period_start)}
                      className="flex flex-wrap items-center justify-between gap-3 py-3"
                    >
                      <div>
                        <div className="text-sm font-medium text-ink">
                          {monthLabel(p.period_start)}
                        </div>
                        <div className="text-xs text-ink-muted">
                          {t('periods.expenses_held')}: {p.expenses_count}
                        </div>
                      </div>
                      {canSign ? (
                        <Button variant="outline" data-periods-close onClick={() => setClosing(p)}>
                          {t('periods.close_month')}
                        </Button>
                      ) : null}
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardContent className="pt-6">
              <h2 className="text-sm font-semibold text-ink">{t('periods.months_title')}</h2>
              <DataTable
                stickyHeader={false}
                rows={periods}
                rowKey={(p) => p.period_start}
                caption={t('periods.months_title')}
                rowAttributes={(p) => ({
                  'data-periods-row': '',
                  'data-periods-status': p.status,
                  'data-periods-month': monthLabel(p.period_start),
                })}
                columns={[
                  {
                    key: 'month',
                    header: t('periods.month'),
                    cellClassName: 'tabular-nums',
                    cell: (p) => monthLabel(p.period_start),
                  },
                  {
                    key: 'status',
                    header: t('periods.status'),
                    cell: (p) => (
                      <Badge tone={p.status === 'closed' ? 'success' : 'warning'}>
                        {p.status === 'closed' ? t('periods.signed') : t('periods.open')}
                      </Badge>
                    ),
                  },
                  {
                    key: 'expenses_total',
                    header: t('periods.expenses_total'),
                    cellClassName: 'tabular-nums',
                    cell: (p) => (
                      <span data-periods-total>{formatMoney(p.expenses_total, 'EGP')}</span>
                    ),
                  },
                  // A COLUMN CALLED "ACTION" OVER NOTHING IS THE SAME DEFECT ONE STEP QUIETER. A reader
                  // without `finance.periods` gets no act and therefore no column: the header goes with
                  // the controls, and the twelve months, their totals and their statuses stay.
                  ...(canSign
                    ? [
                        {
                          key: 'action',
                          header: t('periods.action'),
                          // The type is written out because a conditional spread is not a place TypeScript
                          // infers the DataTable's row type from: without it the parameter is `any` and the
                          // whole array stops being checked.
                          cell: (p: PeriodMonth) =>
                            p.status === 'closed' ? (
                              <Button
                                variant="ghost"
                                data-periods-reopen
                                onClick={() => {
                                  setReopening(p);
                                  setReason('');
                                }}
                              >
                                {t('periods.reopen')}
                              </Button>
                            ) : (
                              <Button
                                variant="ghost"
                                data-periods-close
                                onClick={() => setClosing(p)}
                              >
                                {t('periods.close_month')}
                              </Button>
                            ),
                        },
                      ]
                    : []),
                ]}
              />
            </CardContent>
          </Card>
        </QueryState>
      )}

      <Modal
        data-dialog-finance-periods-close
        open={!!closing}
        onClose={() => setClosing(null)}
        title={t('periods.close_dialog_title')}
        closeLabel={t('common.cancel')}
      >
        {readingQuery.isError ? (
          <QueryState
            isLoading={false}
            isError
            onRetry={() => void readingQuery.refetch()}
            isEmpty={false}
            emptyText={t('periods.empty')}
            errorText={formatApiErrorMessage(errCode(readingQuery.error), t('periods.load_failed'))}
            retryLabel={t('common.retry')}
          >
            {null}
          </QueryState>
        ) : readingQuery.isLoading || !reading ? (
          <div className="flex justify-center py-6">
            <Spinner />
          </div>
        ) : (
          <div className="space-y-4">
            <p className="text-sm text-ink-muted">{t('periods.close_dialog_hint')}</p>
            <dl className="space-y-2 text-sm" data-periods-reading>
              <div className="flex justify-between">
                <dt>{t('periods.month')}</dt>
                <dd className="tabular-nums">{monthLabel(reading.period_start)}</dd>
              </div>
              <div className="flex justify-between">
                <dt>{t('periods.expenses_total')}</dt>
                <dd className="tabular-nums">{formatMoney(reading.expenses_total, 'EGP')}</dd>
              </div>
              <div className="flex justify-between">
                <dt>{t('periods.expenses_count')}</dt>
                <dd className="tabular-nums">{reading.expenses_count}</dd>
              </div>
            </dl>
            {drawersOpen ? (
              <div
                data-periods-drawers
                className="rounded-md border border-warning bg-warning-soft p-3 text-sm"
              >
                <p className="font-medium">{t('periods.drawers_open')}</p>
                <ul className="mt-1 list-inside list-disc text-xs">
                  {(reading.open_drawers ?? []).map((d) => (
                    <li key={d.session_id} className="tabular-nums">
                      {d.business_day}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
            {/* THE ACTION BAR IS DECLARED, NOT GUESSED (harness/check-dialog-reach.mjs): the
                footer carries data-dialog-actions so the reach check measures these two buttons and
                not a field-level control that a person scrolls to as part of the form. */}
            <div className="flex justify-end gap-2" data-dialog-actions>
              <Button variant="ghost" onClick={() => setClosing(null)}>
                {t('common.cancel')}
              </Button>
              <Button
                data-periods-sign
                onClick={() => closeMutation.mutate()}
                disabled={drawersOpen || closeMutation.isPending}
              >
                {t('periods.sign_month')}
              </Button>
            </div>
          </div>
        )}
      </Modal>

      <Modal
        data-dialog-finance-periods-reopen
        open={!!reopening}
        onClose={() => setReopening(null)}
        title={t('periods.reopen_dialog_title')}
        closeLabel={t('common.cancel')}
      >
        <div className="space-y-4">
          <p className="text-sm text-ink-muted">{t('periods.reopen_dialog_hint')}</p>
          <div>
            <Label htmlFor="reopen-reason">{t('periods.reason')}</Label>
            <Input
              id="reopen-reason"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder={t('periods.reason_placeholder')}
            />
            <p className="mt-1 text-xs text-ink-muted">{t('periods.reason_hint')}</p>
          </div>
          <div className="flex justify-end gap-2" data-dialog-actions>
            <Button variant="ghost" onClick={() => setReopening(null)}>
              {t('common.cancel')}
            </Button>
            <Button
              data-periods-reopen-confirm
              onClick={() => reopenMutation.mutate()}
              disabled={reason.trim().length < 5 || reopenMutation.isPending}
            >
              {t('periods.reopen_confirm')}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
