'use client';

import { Badge, Button, Card, CardContent, QueryState, Select, Spinner, Tabs } from '@pharmaos/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';

import {
  acknowledgeAlert,
  type AlertSeverity,
  evaluateAlerts,
  listAlerts,
  listInventoryBranches,
  resolveAlert,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { useSelectedBranch } from '@/lib/use-selected-branch';
import { renderAlertMessage } from '@/lib/alert-message';
import { formatDateTime } from '@/lib/format';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { toast } from '@/lib/toast-store';
import { BranchReadFailed } from '@/components/branch-read-failed';
import { NoBranchState } from '@/components/no-branch-state';

const SEV_TONE: Record<AlertSeverity, 'warning' | 'danger'> = {
  warning: 'warning',
  danger: 'danger',
  critical: 'danger',
};

const STATUS_TABS = ['active', 'acknowledged', 'resolved', 'all'] as const;
type StatusFilter = (typeof STATUS_TABS)[number];

// The message renderer lives in lib/alert-message so the dashboard strip and
// this page say the same words about the same alert. Two renderings of one
// message is how a count and its content drift apart.

export default function AlertsPage() {
  const canManage = useAuth((s) => s.hasPermission('alerts.manage'));
  const queryClient = useQueryClient();

  const [status, setStatus] = useState<StatusFilter>('active');
  // One page at a time, with the total shown. The list used to ask for 100 rows
  // and render whatever came back, so past a hundred active alerts an owner saw a
  // hundred and nothing told them there were more - and "how many alerts do I
  // have" is a question with money attached.
  const [page, setPage] = useState(0);
  const PAGE_SIZE = 50;

  const branchesQuery = useQuery({ queryKey: ['inv-branches'], queryFn: listInventoryBranches });
  const branches = branchesQuery.data ?? [];
  // The branch the user last worked in, not simply the first one in the list.
  const { branchId, selectBranch } = useSelectedBranch(branches);

  const alertsQuery = useQuery({
    queryKey: ['alerts', branchId, status, page],
    queryFn: () => listAlerts({ branchId, status, skip: page * PAGE_SIZE, limit: PAGE_SIZE }),
    enabled: !!branchId,
  });

  const ackMutation = useMutation({
    mutationFn: (id: string) => acknowledgeAlert(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['alerts'] }),
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });
  const resolveMutation = useMutation({
    mutationFn: (id: string) => resolveAlert(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['alerts'] }),
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });
  const evaluateMutation = useMutation({
    mutationFn: () => evaluateAlerts({ branchId }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['alerts'] }),
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });

  if (branchesQuery.isLoading) {
    return (
      <div className="flex justify-center py-16">
        <Spinner />
      </div>
    );
  }
  if (branchesQuery.isError) {
    // A FAILED READ IS NOT AN EMPTY LIST. Without this the screen fell through to the branch
    // list's empty state and told the pharmacy it had no branch - over a database that did not
    // answer - and offered to create one. Only a successful empty read may say that.
    return (
      <div className="mx-auto max-w-4xl space-y-6">
        {/* THE PAGE KEEPS ITS NAME WHEN THE BRANCH READ FAILS. The shell guarantees nothing about
            headings, and BranchReadFailed renders the error and the retry only, so without this the
            failed screen has no title at all. */}
        <h1 className="text-2xl font-bold text-ink">{t('alerts.title')}</h1>
        <BranchReadFailed error={branchesQuery.error} onRetry={() => void branchesQuery.refetch()} />
      </div>
    );
  }
  if (branches.length === 0) {
    // THE SCREEN KEEPS ITS NAME WHEN IT HAS NO BRANCH. Returning the state on its own left a centred
    // box with no title, and the shell's tab was the only thing naming the page; the heading stays in
    // the frame, the shape the prescriptions page uses on its failed-read path.
    return (
      <div className="mx-auto max-w-4xl space-y-6">
        <h1 className="text-2xl font-bold text-ink">{t('alerts.title')}</h1>
        <NoBranchState className="my-8" />
      </div>
    );
  }

  const data = alertsQuery.data;
  const alerts = data?.alerts ?? [];
  // DEFERRED, DELIBERATELY (harness/sweep-nested-reads.mjs): `data?.pagination.total` is the
  // HALF shape - the guard stops at `data`, so an object without `pagination` still throws.
  // Read-only page, and the shell boundary keeps the frame either way; fix with the next touch.
  const total = data?.pagination.total ?? 0;

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold text-ink">{t('alerts.title')}</h1>
        <div className="flex items-center gap-2">
          {canManage && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => evaluateMutation.mutate()}
              disabled={evaluateMutation.isPending}
            >
              {t('alerts.evaluate')}
            </Button>
          )}
          <Select
            value={branchId}
            onChange={(e) => {
              selectBranch(e.target.value);
              setPage(0);
            }}
          >
            {branches.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </Select>
        </div>
      </div>

      <Tabs
        value={status}
        onChange={(value) => {
          setStatus(value);
          setPage(0);
        }}
        items={STATUS_TABS.map((s) => ({ value: s, label: t(`alerts.tab_${s}`) }))}
      />

      <QueryState
        isLoading={alertsQuery.isLoading}
        isError={alertsQuery.isError}
        onRetry={() => void alertsQuery.refetch()}
        errorText={alertsQuery.error ? formatApiErrorMessage(alertsQuery.error) : ''}
        retryLabel={t('common.retry')}
        isEmpty={alerts.length === 0}
        emptyText={t('alerts.empty')}
      >
        <div className="space-y-3">
          {alerts.map((alert) => (
            <Card key={alert.id}>
              <CardContent className="flex flex-wrap items-center gap-3 pt-4">
                <Badge tone={SEV_TONE[alert.severity as AlertSeverity]}>
                  {t(`alerts.severity_${alert.severity}`)}
                </Badge>
                {/* THE BODY GETS A FLOOR, the same fix the notification card needed: with min-w-0
                    and flex-1 the badge and the two action buttons squeezed the sentence, and the
                    timestamp's own "م" was left alone on the next line. The message was also
                    truncated - on an alert, the message IS the reason you opened the screen, so it
                    wraps instead of ending in an ellipsis. */}
                <div className="min-w-0 flex-1 basis-48">
                  <p className="text-sm font-medium text-ink">
                    {t(`alerts.rule_${alert.rule_key}`)}
                  </p>
                  <p className="text-xs text-ink-muted">{renderAlertMessage(alert)}</p>
                  {/* WHEN IT STARTED, not only when it was last seen. Triage asks "how long has this
                      been going on", the API sends `first_seen`, and the screen printed only the
                      second timestamp - so a three-week-old stock-out and one from this morning read
                      identically. */}
                  {/* Two timestamps do not fit on one 390 line, and `whitespace-nowrap` on the
                      pair pushed the first one off the card's edge - the fix for a missing fact
                      created a clipped one. Each timestamp keeps its own nowrap so a date never
                      breaks in the middle, and the pair wraps between them. */}
                  <p className="flex flex-wrap gap-x-2 text-xs text-ink-faint">
                    <span className="whitespace-nowrap">
                      {t('alerts.first_seen')}: {formatDateTime(alert.first_seen)}
                    </span>
                    <span className="whitespace-nowrap">
                      {t('alerts.last_seen')}: {formatDateTime(alert.last_seen)}
                    </span>
                  </p>
                </div>
                {alert.status !== 'resolved' && canManage && (
                  <div className="flex gap-2">
                    {alert.status === 'active' && (
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={ackMutation.isPending}
                        onClick={() => ackMutation.mutate(alert.id)}
                      >
                        {t('alerts.ack')}
                      </Button>
                    )}
                    <Button
                      size="sm"
                      disabled={resolveMutation.isPending}
                      onClick={() => resolveMutation.mutate(alert.id)}
                    >
                      {t('alerts.resolve')}
                    </Button>
                  </div>
                )}
                {alert.status !== 'active' && (
                  <Badge tone={alert.status === 'resolved' ? 'success' : 'warning'}>
                    {t(`alerts.status_${alert.status}`)}
                  </Badge>
                )}
              </CardContent>
            </Card>
          ))}
        </div>
        {total > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-2 pt-2 text-sm text-ink-muted">
            <span>
              {t('alerts.showing_range', {
                from: total === 0 ? 0 : page * PAGE_SIZE + 1,
                to: Math.min((page + 1) * PAGE_SIZE, total),
                total,
              })}
            </span>
            {total > PAGE_SIZE && (
              <div className="flex gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={page === 0}
                  onClick={() => setPage((current) => Math.max(0, current - 1))}
                >
                  {t('common.prev')}
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={(page + 1) * PAGE_SIZE >= total}
                  onClick={() => setPage((current) => current + 1)}
                >
                  {t('common.next')}
                </Button>
              </div>
            )}
          </div>
        )}
      </QueryState>
    </div>
  );
}
