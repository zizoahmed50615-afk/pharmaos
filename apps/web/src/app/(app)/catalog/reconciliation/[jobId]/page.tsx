'use client';

/** Compare the pharmacy's declarations with the opening snapshot before signing. */

import { Badge, Button, Card, CardContent, Input, Spinner } from '@pharmaos/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'next/navigation';
import { useState } from 'react';

import { RequirePermission } from '@/components/require-permission';
import {
  ApiRequestError,
  getReconciliation,
  signOffReconciliation,
  type Reconciliation,
  type ReconciliationLine,
} from '@/lib/api';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { useAuth } from '@/lib/auth-store';
import { toast } from '@/lib/toast-store';

const MONEY_LINES = new Set([
  'stock_at_cost',
  'customer_debt',
  'supplier_debt',
  'expired_stock_at_cost',
]);

// The API supplies decimal strings. Group their digits without a binary float.
function amount(value: string): string {
  const [whole, fractional = ''] = value.split('.');
  const grouped = (whole ?? '0').replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  return `${grouped}.${fractional.padEnd(2, '0')}`;
}

function lineLabel(line: ReconciliationLine): string {
  return t(`reconcile.line.${line.key}`);
}

export default function ReconciliationPage() {
  return (
    <RequirePermission permission="catalog.import">
      <ReconciliationView />
    </RequirePermission>
  );
}

function ReconciliationView() {
  const params = useParams<{ jobId: string }>();
  const jobId = params?.jobId ?? '';
  const canSign = useAuth((s) => s.hasPermission('catalog.import'));
  const qc = useQueryClient();
  const [theirs, setTheirs] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<Reconciliation | null>(null);
  const [waived, setWaived] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [refusedLines, setRefusedLines] = useState<ReconciliationLine[]>([]);

  const query = useQuery({
    queryKey: ['reconciliation', jobId],
    queryFn: () => getReconciliation(jobId),
    enabled: jobId !== '',
  });

  const compare = useMutation({
    mutationFn: () => signOffReconciliation(jobId, { theirs, preview: true }),
    onSuccess: (result) => {
      setPreview(result);
      setWaived([]);
      setError(null);
      setRefusedLines([]);
    },
    onError: (e) => setError(formatApiErrorMessage(e)),
  });

  const signOff = useMutation({
    mutationFn: () =>
      signOffReconciliation(jobId, {
        theirs,
        acknowledged_unanswered: waived,
        snapshot_revision: preview?.snapshot_revision,
      }),
    onSuccess: (result) => {
      qc.setQueryData(['reconciliation', jobId], result);
      setPreview(null);
      setError(null);
      setRefusedLines([]);
      toast.success(t('reconcile.signed_ok'));
    },
    onError: (e) => {
      const details = e instanceof ApiRequestError ? e.details : null;
      if (details && typeof details === 'object' && 'reason' in details) {
        if (details.reason === 'opening_snapshot_changed' || details.reason === 'already_signed') {
          setPreview(null);
          void qc.invalidateQueries({ queryKey: ['reconciliation', jobId] });
          setError(t('reconcile.snapshot_changed'));
          return;
        }
        if (
          details.reason === 'opening_snapshot_missing' ||
          details.reason === 'figures_unanswered' ||
          details.reason === 'required_figures_mismatch'
        ) {
          const lines =
            'lines' in details && Array.isArray(details.lines)
              ? (details.lines as ReconciliationLine[])
              : [];
          setRefusedLines(lines);
          setPreview((previous) =>
            previous
              ? {
                  ...previous,
                  lines: previous.lines.map(
                    (line) => lines.find((refused) => refused.key === line.key) ?? line,
                  ),
                }
              : null,
          );
          setError(t('reconcile.refused'));
          return;
        }
      }
      setError(formatApiErrorMessage(e));
    },
  });

  const data = preview ?? query.data;
  const signed = Boolean(data?.signed_off_at);
  const noOpening = Boolean(data?.opening_figures_missing.length);
  const optionalUnanswered = data?.lines.filter((line) => !line.required && !line.supplied) ?? [];
  const requiredOff =
    preview?.lines.filter((line) => line.required && line.balanced !== true) ?? [];
  const canClose =
    Boolean(preview?.snapshot_revision) &&
    !noOpening &&
    refusedLines.length === 0 &&
    requiredOff.length === 0 &&
    optionalUnanswered.every((line) => waived.includes(line.key));
  const busy = compare.isPending || signOff.isPending;

  const cell = (line: ReconciliationLine, value: string | null) => {
    if (value === null) return t('reconcile.not_available');
    return MONEY_LINES.has(line.key) ? amount(value) : value;
  };

  const differenceCell = (line: ReconciliationLine) => {
    if (line.declaration_status === 'unreadable') return t('reconcile.unreadable');
    if (line.declaration_status === 'missing_from_export')
      return t('reconcile.missing_from_export');
    if (line.difference === null) return t('reconcile.not_available');
    if (line.balanced) return t('reconcile.matches');
    return MONEY_LINES.has(line.key) ? amount(line.difference) : line.difference;
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-ink">{t('reconcile.title')}</h1>
          <p className="mt-1 text-sm text-ink-muted">{t('reconcile.subtitle')}</p>
          <p className="mt-1 text-xs text-ink-muted">{t('reconcile.currency_note')}</p>
        </div>
        {signed && (
          <Badge tone="success">
            {t('reconcile.signed_at', { when: data?.signed_off_at ?? '' })}
          </Badge>
        )}
      </div>

      {!noOpening && (
        <Card>
          <CardContent className="overflow-x-auto pt-6">
            {query.isError ? (
              <div className="space-y-3 py-6 text-center">
                <p role="alert" className="text-sm text-danger">
                  {formatApiErrorMessage(query.error)}
                </p>
                <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
                  {t('common.retry')}
                </Button>
              </div>
            ) : query.isLoading || !data ? (
              <div className="flex justify-center py-8">
                <Spinner />
              </div>
            ) : (
              <table className="w-full text-start text-sm">
                <thead>
                  <tr className="border-b border-border text-xs text-ink-muted">
                    <th className="p-2 text-start">{t('reconcile.line')}</th>
                    <th className="p-2 text-start">{t('reconcile.ours')}</th>
                    <th className="p-2 text-start">{t('reconcile.theirs')}</th>
                    <th className="p-2 text-start">{t('reconcile.difference')}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.lines.map((line) => (
                    <tr key={line.key} className="border-b border-border/60">
                      <td className="p-2 font-medium text-ink">{lineLabel(line)}</td>
                      <td className="numeric p-2 text-ink-muted">{cell(line, line.ours)}</td>
                      <td className="p-2">
                        {signed ? (
                          <span className="numeric text-ink">{cell(line, line.theirs)}</span>
                        ) : (
                          <Input
                            // Wide enough for the longest figure the column can
                            // hold: an input narrower than its own value clips a
                            // digit and 50,000.00 reads as 5,000.00.
                            className="numeric h-11 precise:h-9 w-full min-w-24 sm:min-w-36"
                            dir="ltr"
                            inputMode="decimal"
                            aria-label={lineLabel(line)}
                            disabled={busy || noOpening}
                            value={theirs[line.key] ?? ''}
                            onChange={(e) => {
                              const value = e.target.value;
                              setTheirs((prev) => ({ ...prev, [line.key]: value }));
                              setPreview(null);
                              setWaived([]);
                              setError(null);
                              setRefusedLines([]);
                            }}
                          />
                        )}
                      </td>
                      <td className="numeric p-2 sm:whitespace-nowrap">
                        {line.theirs === null ? (
                          <span className="text-warning-ink">{differenceCell(line)}</span>
                        ) : (
                          <span
                            className={line.balanced ? 'text-ink-muted' : 'font-semibold text-ink'}
                          >
                            {differenceCell(line)}
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </CardContent>
        </Card>
      )}

      {!signed && data && (
        <Card>
          <CardContent className="space-y-3 pt-6">
            {noOpening ? (
              <p role="status" className="text-sm text-warning-ink">
                {t('reconcile.no_opening_figures')}
              </p>
            ) : (
              <>
                {requiredOff.length > 0 && refusedLines.length === 0 && (
                  <p role="status" className="text-sm text-warning-ink">
                    {t('reconcile.required_mismatch', {
                      names: requiredOff.map(lineLabel).join(', '),
                    })}
                  </p>
                )}
                {preview && optionalUnanswered.length > 0 && (
                  <ul className="space-y-1 text-sm text-ink-muted">
                    {optionalUnanswered.map((line) => {
                      const label = lineLabel(line);
                      return (
                        <li key={line.key}>
                          <label className="flex items-center gap-2">
                            <input
                              type="checkbox"
                              disabled={busy}
                              checked={waived.includes(line.key)}
                              onChange={(e) =>
                                setWaived((prev) =>
                                  e.target.checked
                                    ? [...prev, line.key]
                                    : prev.filter((key) => key !== line.key),
                                )
                              }
                            />
                            <span>{t('reconcile.waive', { line: label })}</span>
                          </label>
                        </li>
                      );
                    })}
                  </ul>
                )}
                <div className="flex flex-wrap gap-2">
                  <Button
                    type="button"
                    disabled={busy || !canSign}
                    onClick={() => compare.mutate()}
                  >
                    {t('reconcile.compare')}
                  </Button>
                  <Button
                    type="button"
                    disabled={busy || !canSign || !canClose}
                    onClick={() => signOff.mutate()}
                  >
                    {signOff.isPending ? t('reconcile.signing') : t('reconcile.sign')}
                  </Button>
                </div>
              </>
            )}
            {!canSign && <p className="text-sm text-ink-muted">{t('reconcile.no_permission')}</p>}
            {error && (
              <div role="alert" className="space-y-1 text-sm text-danger">
                <p>{error}</p>
                {refusedLines.length > 0 && (
                  <ul className="space-y-1">
                    {refusedLines.map((line) => (
                      <li key={line.key}>
                        {lineLabel(line)}: {t('reconcile.ours')} <bdi>{cell(line, line.ours)}</bdi>,{' '}
                        {t('reconcile.theirs')}{' '}
                        <bdi>
                          {line.theirs === null ? differenceCell(line) : cell(line, line.theirs)}
                        </bdi>
                        , {t('reconcile.difference')}{' '}
                        <bdi>
                          {line.difference === null ? cell(line, null) : differenceCell(line)}
                        </bdi>
                        .
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
