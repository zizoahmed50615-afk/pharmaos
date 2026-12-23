'use client';

/**
 * /analytics — the figures, and the operations behind each one.
 *
 * The reports page answers "what was the number". This screen answers the next question, which is
 * the one the owner actually asks: "which operations is it made of". Every figure here is a button
 * that opens the operations its own `drill` names, and the drill is not rebuilt on this side: the
 * API sends the endpoint and the filters, this screen puts them on the wire as they came, so what
 * opens is exactly the set the figure counted. Rebuilding the filter here is how a drill comes to
 * disagree with its own number.
 *
 * Four views: the executive summary, employees, returns, debts. Each is read from one endpoint;
 * each carries the export that leaves the device.
 */

import { Badge, Card, CardContent, QueryState, Spinner, Tabs } from '@pharmaos/ui';
import { useQuery } from '@tanstack/react-query';
import { type ReactNode, useMemo, useState } from 'react';

import { DayFirstDateInput } from '@/components/date-input';
import { ExportLink } from '@/components/export-link';
import { NoBranchState } from '@/components/no-branch-state';
import { QueryError } from '@/components/query-error';
import {
  analyticsExportUrl,
  type AnalyticsDrill,
  type AnalyticsExecutive,
  type AnalyticsFigure,
  type AnalyticsInvoiceDetail,
  type AnalyticsInvoiceOperations,
  type AnalyticsLedgerOperations,
  type AnalyticsReturnOperations,
  getAnalyticsDebts,
  getAnalyticsEmployees,
  getAnalyticsExecutive,
  getAnalyticsInvoiceDetail,
  getAnalyticsReturns,
  getInvoiceOperations,
  getLedgerOperations,
  getReturnOperations,
  listInventoryBranches,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { enumLabel, operationCount } from '@/lib/enums';
import { formatAmount, formatCount, formatDate, formatMoney, todayKey } from '@/lib/format';
import { t } from '@/lib/i18n';

type AnalyticsTab = 'executive' | 'employees' | 'returns' | 'debts';

function defaultFrom(): string {
  const d = new Date();
  d.setDate(d.getDate() - 29);
  // THE DEVICE'S OWN DAY, NOT UTC'S. `toISOString().slice(0, 10)` takes the UTC calendar day and calls
  // it the reader's: in Cairo (UTC+2) a window opened between midnight and 02:00 started two days
  // early, and every figure was counted over a period nobody asked for. `todayKey` writes the local
  // day, which is the same key the end of the window already uses.
  return todayKey(d);
}

/** The figures that exist in a report, with their labels: the lookup is narrowed HERE, once, so a
 *  screen cannot pass `undefined` to a card that needs a figure. */
function presentFigures(
  keys: ReadonlyArray<readonly [string, string]>,
  figures: Record<string, AnalyticsFigure>,
): Array<{ key: string; label: string; figure: AnalyticsFigure }> {
  const present: Array<{ key: string; label: string; figure: AnalyticsFigure }> = [];
  for (const [key, label] of keys) {
    const figure = figures[key];
    if (figure) present.push({ key, label, figure });
  }
  return present;
}

/** A figure and the button that opens its operations. The value is formatted, the drill is the
 *  API's own descriptor - this screen never constructs a filter the figure did not name. */
function FigureCard({
  label,
  figure,
  currency,
  onOpen,
  isMoney = true,
}: {
  label: string;
  figure: AnalyticsFigure;
  currency: string;
  onOpen: (drill: AnalyticsDrill, label: string) => void;
  isMoney?: boolean;
}) {
  const value =
    typeof figure.value === 'number'
      ? String(figure.value)
      : isMoney
        ? formatMoney(figure.value, currency)
        : figure.value;
  return (
    <Card>
      <CardContent className="space-y-1 pt-5">
        <div className="min-h-10 text-xs text-ink-muted">{label}</div>
        <div className="text-2xl font-semibold tabular-nums text-ink">{value}</div>
        <button
          type="button"
          className="text-xs text-primary-700 underline-offset-4 hover:underline"
          onClick={() => onOpen(figure.drill, label)}
        >
          {t('analytics.open_drill')}
        </button>
      </CardContent>
    </Card>
  );
}

/** The drill panel: the operations behind one figure, with the totals the API computed for the
 *  whole filtered set (not for this page - the page is for reading, the totals are for proving).
 *
 *  THE KIND IS THE DISCRIMINANT. `drill.kind` is what the API sends, and each kind has its own
 *  reader and its own table, so the operations type is reached by narrowing rather than by a cast:
 *  a cast here is how an invoice figure's totals end up read as a credit note's. */
function DrillPanel({
  drill,
  label,
  onClose,
}: {
  drill: AnalyticsDrill;
  label: string;
  onClose: () => void;
}) {
  if (drill.kind === 'invoice') {
    return <InvoiceDrill drill={drill} label={label} onClose={onClose} />;
  }
  if (drill.kind === 'return') {
    return <ReturnDrill drill={drill} label={label} onClose={onClose} />;
  }
  return <LedgerDrill drill={drill} label={label} onClose={onClose} />;
}

function DrillShell({
  label,
  onClose,
  children,
}: {
  label: string;
  onClose: () => void;
  children: ReactNode;
}) {
  return (
    <Card>
      <CardContent className="space-y-3 pt-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="text-sm font-semibold text-ink">{t('analytics.drill_title')}</div>
            <div className="text-xs text-ink-muted">{label}</div>
          </div>
          <button type="button" className="text-xs text-ink-muted underline" onClick={onClose}>
            ✕
          </button>
        </div>
        {children}
      </CardContent>
    </Card>
  );
}

function DrillState({
  isLoading,
  isError,
  onRetry,
}: {
  isLoading: boolean;
  isError: boolean;
  onRetry: () => void;
}) {
  return (
    <QueryState
      isLoading={isLoading}
      isError={isError}
      isEmpty={false}
      emptyText={t('analytics.no_rows')}
      errorText={t('reports.branch_read_error')}
      retryLabel={t('common.retry')}
      onRetry={onRetry}
    >
      {null}
    </QueryState>
  );
}

function InvoiceDrill({
  drill,
  label,
  onClose,
}: {
  drill: AnalyticsDrill;
  label: string;
  onClose: () => void;
}) {
  const [invoiceId, setInvoiceId] = useState<string | null>(null);
  const query = useQuery({
    queryKey: ['analytics-drill', drill.endpoint, drill.params],
    queryFn: () => getInvoiceOperations(drill),
  });
  return (
    <DrillShell label={label} onClose={onClose}>
      <DrillState
        isLoading={query.isLoading}
        isError={query.isError}
        onRetry={() => void query.refetch()}
      />
      {query.data && <InvoiceOperationsTable data={query.data} onOpen={setInvoiceId} />}
      {invoiceId && <InvoiceDetailPanel invoiceId={invoiceId} onClose={() => setInvoiceId(null)} />}
    </DrillShell>
  );
}

function ReturnDrill({
  drill,
  label,
  onClose,
}: {
  drill: AnalyticsDrill;
  label: string;
  onClose: () => void;
}) {
  const query = useQuery({
    queryKey: ['analytics-drill', drill.endpoint, drill.params],
    queryFn: () => getReturnOperations(drill),
  });
  return (
    <DrillShell label={label} onClose={onClose}>
      <DrillState
        isLoading={query.isLoading}
        isError={query.isError}
        onRetry={() => void query.refetch()}
      />
      {query.data && <ReturnOperationsTable data={query.data} />}
    </DrillShell>
  );
}

function LedgerDrill({
  drill,
  label,
  onClose,
}: {
  drill: AnalyticsDrill;
  label: string;
  onClose: () => void;
}) {
  const query = useQuery({
    queryKey: ['analytics-drill', drill.endpoint, drill.params],
    queryFn: () => getLedgerOperations(drill),
  });
  return (
    <DrillShell label={label} onClose={onClose}>
      <DrillState
        isLoading={query.isLoading}
        isError={query.isError}
        onRetry={() => void query.refetch()}
      />
      {query.data && <LedgerOperationsTable data={query.data} drill={drill} />}
    </DrillShell>
  );
}

function InvoiceOperationsTable({
  data,
  onOpen,
}: {
  data: AnalyticsInvoiceOperations;
  onOpen: (id: string) => void;
}) {
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-3 text-xs text-ink-muted">
        <span>
          {t('analytics.drill_totals')}: {formatAmount(data.totals.gross_sales)} ·{' '}
          {operationCount(data.totals.invoice_count)}
        </span>
        {/* The panel states the returns leg and the net, because a net figure opened here
            must show net and not gross under a net label. */}
        <span>
          {t('analytics.refunds_total')}: {formatAmount(data.totals.refunds_total)}
        </span>
        <span>
          {t('analytics.net_sales')}: {formatAmount(data.totals.net_sales)}
        </span>
      </div>
      {data.operations.length === 0 ? (
        <p className="text-sm text-ink-muted">{t('analytics.no_rows')}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-start text-xs text-ink-muted">
                <th className="py-1 text-start">{t('analytics.invoice')}</th>
                <th className="py-1 text-start">{t('analytics.day')}</th>
                <th className="py-1 text-start">{t('analytics.employee')}</th>
                <th className="py-1 text-start">{t('analytics.customer')}</th>
                <th className="py-1 text-start">{t('analytics.method')}</th>
                <th className="py-1 text-end">{t('analytics.total')}</th>
              </tr>
            </thead>
            <tbody>
              {data.operations.map((row) => (
                <tr key={row.id} className="border-t border-border-subtle">
                  <td className="py-1">
                    <button
                      type="button"
                      className="text-primary-700 underline-offset-4 hover:underline"
                      onClick={() => onOpen(row.id)}
                    >
                      {row.invoice_number}
                    </button>
                    {row.return_count > 0 && (
                      <span className="ms-2 text-xs text-ink-muted">
                        {row.return_count} {t('analytics.returns_on_invoice')}
                      </span>
                    )}
                  </td>
                  <td className="py-1">{formatDate(row.business_day)}</td>
                  <td className="py-1">{row.employee_name ?? '—'}</td>
                  <td className="py-1">{row.customer_name ?? '—'}</td>
                  <td className="py-1">{enumLabel('payment_method', row.payment_method)}</td>
                  <td className="py-1 text-end tabular-nums">{formatAmount(row.total)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function ReturnOperationsTable({ data }: { data: AnalyticsReturnOperations }) {
  return (
    <div className="space-y-2">
      <div className="text-xs text-ink-muted">
        {t('analytics.drill_totals')}: {formatAmount(data.totals.return_value)} ·{' '}
        {operationCount(data.totals.return_count)}
      </div>
      {data.operations.length === 0 ? (
        <p className="text-sm text-ink-muted">{t('analytics.no_rows')}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-xs text-ink-muted">
                <th className="py-1 text-start">{t('analytics.invoice')}</th>
                <th className="py-1 text-start">{t('analytics.day')}</th>
                <th className="py-1 text-start">{t('analytics.employee')}</th>
                <th className="py-1 text-start">{t('analytics.reason')}</th>
                <th className="py-1 text-end">{t('analytics.total')}</th>
              </tr>
            </thead>
            <tbody>
              {data.operations.map((row) => (
                <tr key={row.id} className="border-t border-border-subtle">
                  <td className="py-1">{row.return_number}</td>
                  <td className="py-1">{formatDate(row.business_day)}</td>
                  <td className="py-1">{row.employee_name ?? '—'}</td>
                  <td className="py-1">{row.reason ?? '—'}</td>
                  <td className="py-1 text-end tabular-nums">{formatAmount(row.total)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function LedgerOperationsTable({
  data,
  drill,
}: {
  data: AnalyticsLedgerOperations;
  drill: AnalyticsDrill;
}) {
  // A collections figure is money collected; the signed ledger sum would show it negative.
  const total =
    drill.params.entry_type === 'collection'
      ? data.totals.collected_total
      : data.totals.amount_total;
  return (
    <div className="space-y-2">
      <div className="text-xs text-ink-muted">
        {t('analytics.drill_totals')}: {formatAmount(total)} ·{' '}
        {operationCount(data.totals.entry_count)}
      </div>
      {data.operations.length === 0 ? (
        <p className="text-sm text-ink-muted">{t('analytics.no_rows')}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-xs text-ink-muted">
                <th className="py-1 text-start">{t('analytics.day')}</th>
                <th className="py-1 text-start">{t('analytics.customer')}</th>
                <th className="py-1 text-start">{t('analytics.method')}</th>
                <th className="py-1 text-start">{t('analytics.invoice')}</th>
                <th className="py-1 text-end">{t('analytics.total')}</th>
              </tr>
            </thead>
            <tbody>
              {data.operations.map((row) => (
                <tr key={row.id} className="border-t border-border-subtle">
                  <td className="py-1">{formatDate(row.business_day)}</td>
                  <td className="py-1">{row.customer_name ?? '—'}</td>
                  <td className="py-1">
                    {row.method
                      ? enumLabel('payment_method', row.method)
                      : enumLabel('ledger_entry_type', row.entry_type)}
                  </td>
                  <td className="py-1">{row.invoice_number ?? '—'}</td>
                  <td className="py-1 text-end tabular-nums">{formatAmount(row.amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

/** The last step of a drill: the document itself, with the tenders that composed its payment and
 *  the credit notes that name it. */
function InvoiceDetailPanel({ invoiceId, onClose }: { invoiceId: string; onClose: () => void }) {
  const query = useQuery({
    queryKey: ['analytics-invoice', invoiceId],
    queryFn: () => getAnalyticsInvoiceDetail(invoiceId),
  });
  if (query.isLoading) return <Spinner />;
  if (query.isError || !query.data) {
    return <p className="text-sm text-danger">{t('reports.branch_read_error')}</p>;
  }
  const invoice: AnalyticsInvoiceDetail = query.data;
  return (
    <div className="space-y-2 rounded-md border border-border-subtle p-3">
      <div className="flex items-center justify-between">
        <div className="text-sm font-semibold text-ink">
          {invoice.invoice_number} · {formatDate(invoice.business_day)}
        </div>
        <button type="button" className="text-xs text-ink-muted underline" onClick={onClose}>
          ✕
        </button>
      </div>
      <div className="flex flex-wrap gap-2 text-xs text-ink-muted">
        <Badge>{enumLabel('invoice_status', invoice.status)}</Badge>
        <span>
          {invoice.employee.name ?? '—'} · {invoice.customer?.name ?? '—'}
        </span>
        <span className="tabular-nums">{formatAmount(invoice.total)}</span>
      </div>
      <table className="w-full text-sm">
        <tbody>
          {invoice.lines.map((line) => (
            <tr key={line.id} className="border-t border-border-subtle">
              <td className="py-1">{line.name_ar ?? line.name}</td>
              <td className="py-1 text-end tabular-nums">{line.qty_smallest}</td>
              <td className="py-1 text-end tabular-nums">{formatAmount(line.line_total)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="flex flex-wrap gap-2 text-xs text-ink-muted">
        {invoice.tenders.map((tender) => (
          <span key={`${tender.method}-${tender.amount}`} className="tabular-nums">
            {enumLabel('payment_method', tender.method)}: {formatAmount(tender.amount)}
          </span>
        ))}
      </div>
      {invoice.returns.length > 0 && (
        <ul className="text-xs text-ink-muted">
          {invoice.returns.map((row) => (
            <li key={row.id}>
              {row.return_number} · {formatAmount(row.total)} ·{' '}
              {enumLabel('payment_method', row.refund_method)}
              {row.exchange_invoice_number ? ` → ${row.exchange_invoice_number}` : ''}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ExecutiveView({
  data,
  currency,
  onOpen,
}: {
  data: AnalyticsExecutive;
  currency: string;
  onOpen: (drill: AnalyticsDrill, label: string) => void;
}) {
  const f = data.figures;
  const cards: Array<[string, string]> = [
    ['gross_sales', t('analytics.gross_sales')],
    ['net_sales', t('analytics.net_sales')],
    ['invoice_count', t('analytics.invoice_count')],
    ['average_invoice', t('analytics.average_invoice')],
    ['discount_total', t('analytics.discount_total')],
    ['refunds_total', t('analytics.refunds_total')],
    ['collections_total', t('analytics.collections_total')],
    ['outstanding_debt', t('analytics.outstanding_debt')],
  ];
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {presentFigures(cards, f).map(({ key, label, figure }) => (
          <FigureCard
            key={key}
            label={label}
            figure={figure}
            currency={currency}
            onOpen={onOpen}
            isMoney={key !== 'invoice_count'}
          />
        ))}
      </div>
      <Card>
        <CardContent className="space-y-2 pt-5">
          <div className="text-sm font-semibold text-ink">{t('analytics.tender_mix')}</div>
          <table className="w-full text-sm">
            <tbody>
              {data.tender_mix.map((row) => (
                <tr key={row.method} className="border-t border-border-subtle">
                  <td className="py-1">{enumLabel('payment_method', row.method)}</td>
                  <td className="py-1 text-end tabular-nums">{row.count}</td>
                  <td className="py-1 text-end tabular-nums">{formatAmount(row.total)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="flex flex-wrap gap-3 text-xs text-ink-muted">
            <span>
              {t('analytics.buying_customers')}: {data.customers.buying_customers}
            </span>
            <span>
              {t('analytics.average_ticket')}: {formatAmount(data.customers.average_ticket)}
            </span>
            <span>
              {t('analytics.inventory_low')}: {data.inventory.low_stock}
            </span>
            <span>
              {t('analytics.inventory_out')}: {data.inventory.out_of_stock}
            </span>
          </div>
        </CardContent>
      </Card>
      <Card>
        <CardContent className="space-y-2 pt-5">
          <div className="text-sm font-semibold text-ink">{t('analytics.employee')}</div>
          <table className="w-full text-sm">
            <tbody>
              {data.employees.map((row) => (
                <tr key={row.employee_id ?? 'none'} className="border-t border-border-subtle">
                  <td className="py-1">{row.name ?? '—'}</td>
                  <td className="py-1 text-end tabular-nums">{row.invoice_count}</td>
                  <td className="py-1 text-end tabular-nums">{formatAmount(row.gross_sales)}</td>
                  <td className="py-1 text-end">
                    <button
                      type="button"
                      className="text-xs text-primary-700 underline-offset-4 hover:underline"
                      onClick={() => onOpen(row.drill, row.name ?? t('analytics.employee'))}
                    >
                      {t('analytics.open_drill')}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>
    </div>
  );
}

export default function AnalyticsPage() {
  const canSales = useAuth((s) => s.hasPermission('reports.sales'));
  const canExport = useAuth((s) => s.hasPermission('reports.export'));
  const [branchId, setBranchId] = useState('');
  const [dateFrom, setDateFrom] = useState(defaultFrom());
  const [dateTo, setDateTo] = useState(todayKey());
  const [tab, setTab] = useState<AnalyticsTab>('executive');
  const [drill, setDrill] = useState<{ drill: AnalyticsDrill; label: string } | null>(null);

  const branchesQuery = useQuery({ queryKey: ['inv-branches'], queryFn: listInventoryBranches });
  const branches = useMemo(() => branchesQuery.data ?? [], [branchesQuery.data]);
  const activeBranch = branchId || branches[0]?.id || '';
  const currency = branches.find((b) => b.id === activeBranch)?.currency_code ?? 'EGP';

  const executive = useQuery({
    queryKey: ['analytics-executive', activeBranch, dateFrom, dateTo],
    queryFn: () => getAnalyticsExecutive({ branchId: activeBranch, dateFrom, dateTo }),
    enabled: Boolean(activeBranch) && tab === 'executive',
  });
  const employees = useQuery({
    queryKey: ['analytics-employees', activeBranch, dateFrom, dateTo],
    queryFn: () => getAnalyticsEmployees({ branchId: activeBranch, dateFrom, dateTo }),
    enabled: Boolean(activeBranch) && tab === 'employees',
  });
  const returns = useQuery({
    queryKey: ['analytics-returns', activeBranch, dateFrom, dateTo],
    queryFn: () => getAnalyticsReturns({ branchId: activeBranch, dateFrom, dateTo }),
    enabled: Boolean(activeBranch) && tab === 'returns',
  });
  const debts = useQuery({
    queryKey: ['analytics-debts', activeBranch, dateFrom, dateTo],
    queryFn: () => getAnalyticsDebts({ branchId: activeBranch, asOf: dateTo, dateFrom, dateTo }),
    enabled: Boolean(activeBranch) && tab === 'debts',
  });

  if (branchesQuery.isLoading) {
    return (
      <div className="flex justify-center py-16">
        <Spinner />
      </div>
    );
  }
  if (branchesQuery.isError) {
    // A FAILED READ IS NOT A MISSING BRANCH. The empty branch below tells the owner the pharmacy has no
    // branch and offers to create one - over a database that did not answer. That is how a duplicate
    // branch gets created, and it is the defect the reports screen already shipped once.
    return (
      <div className="mx-auto max-w-6xl space-y-6">
        <h1 className="text-2xl font-bold text-ink">{t('analytics.title')}</h1>
        <QueryError
          subject={t('reports.branch_read_error')}
          error={branchesQuery.error}
          onRetry={() => void branchesQuery.refetch()}
        />
      </div>
    );
  }
  if (branches.length === 0) {
    return (
      <div className="mx-auto max-w-6xl space-y-6">
        <h1 className="text-2xl font-bold text-ink">{t('analytics.title')}</h1>
        <NoBranchState className="my-8" />
      </div>
    );
  }
  if (!canSales) {
    return (
      <div className="mx-auto max-w-md space-y-3 py-16 text-center">
        <p className="text-lg font-semibold text-ink">{t('errors.E-AUTH-002')}</p>
        <p className="text-sm text-ink-muted">{t('require_permission.hint')}</p>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">{t('analytics.title')}</h1>
          <p className="text-xs text-ink-muted">{t('analytics.subtitle')}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="text-xs text-ink-muted" htmlFor="analytics-branch">
            {t('analytics.branch')}
          </label>
          <select
            id="analytics-branch"
            className="rounded-md border border-border bg-surface px-2 py-1 text-sm"
            value={activeBranch}
            onChange={(e) => setBranchId(e.target.value)}
          >
            {branches.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </select>
          <DayFirstDateInput
            aria-label={t('analytics.from')}
            value={dateFrom}
            onValueChange={setDateFrom}
          />
          <DayFirstDateInput
            aria-label={t('analytics.to')}
            value={dateTo}
            onValueChange={setDateTo}
          />
        </div>
      </div>

      <Tabs
        value={tab}
        onChange={setTab}
        className="tab-strip"
        items={[
          { value: 'executive', label: t('analytics.tab_executive') },
          { value: 'employees', label: t('analytics.tab_employees') },
          { value: 'returns', label: t('analytics.tab_returns') },
          { value: 'debts', label: t('analytics.tab_debts') },
        ]}
      />

      {/* The debts tab has no export route; the button used to send the executive report. */}
      {canExport && tab !== 'debts' && (
        <div className="flex flex-wrap gap-2 text-xs">
          <ExportLink
            href={analyticsExportUrl({
              report:
                tab === 'employees' ? 'employees' : tab === 'returns' ? 'returns' : 'executive',
              branchId: activeBranch,
              dateFrom,
              dateTo,
              format: 'csv',
            })}
          >
            {t('analytics.export_csv')}
          </ExportLink>
          <ExportLink
            href={analyticsExportUrl({
              report:
                tab === 'employees' ? 'employees' : tab === 'returns' ? 'returns' : 'executive',
              branchId: activeBranch,
              dateFrom,
              dateTo,
              format: 'xlsx',
            })}
          >
            {t('analytics.export_xlsx')}
          </ExportLink>
        </div>
      )}

      {tab === 'executive' && (
        <QueryState
          isLoading={executive.isLoading}
          isError={executive.isError}
          isEmpty={false}
          emptyText={t('analytics.no_rows')}
          errorText={t('reports.branch_read_error')}
          retryLabel={t('common.retry')}
          onRetry={() => void executive.refetch()}
        >
          {executive.data ? (
            <ExecutiveView
              data={executive.data}
              currency={currency}
              onOpen={(d, label) => setDrill({ drill: d, label })}
            />
          ) : null}
        </QueryState>
      )}

      {/* EACH TAB'S READ SAYS WHEN IT FAILED. These three used to render nothing at all on a failed
          read - the tab was simply blank - which is indistinguishable from a tab that has no rows, and
          a manager reading "no employee sold anything" over a request that never answered is the exact
          defect this screen's empty sentences exist to avoid. */}
      {tab === 'employees' && employees.isError && (
        <QueryState
          isLoading={false}
          isError
          isEmpty={false}
          emptyText={t('analytics.no_rows')}
          errorText={t('reports.branch_read_error')}
          retryLabel={t('common.retry')}
          onRetry={() => void employees.refetch()}
        >
          {/* Nothing to draw under the failed read: the panel is the whole statement, and the tab's
              own table renders below it only once the read has answered. */}
          {null}
        </QueryState>
      )}
      {tab === 'returns' && returns.isError && (
        <QueryState
          isLoading={false}
          isError
          isEmpty={false}
          emptyText={t('analytics.no_rows')}
          errorText={t('reports.branch_read_error')}
          retryLabel={t('common.retry')}
          onRetry={() => void returns.refetch()}
        >
          {/* Nothing to draw under the failed read: the panel is the whole statement, and the tab's
              own table renders below it only once the read has answered. */}
          {null}
        </QueryState>
      )}
      {tab === 'debts' && debts.isError && (
        <QueryState
          isLoading={false}
          isError
          isEmpty={false}
          emptyText={t('analytics.no_rows')}
          errorText={t('reports.branch_read_error')}
          retryLabel={t('common.retry')}
          onRetry={() => void debts.refetch()}
        >
          {/* Nothing to draw under the failed read: the panel is the whole statement, and the tab's
              own table renders below it only once the read has answered. */}
          {null}
        </QueryState>
      )}

      {tab === 'employees' && employees.data && (
        <Card>
          <CardContent className="space-y-2 pt-5">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-xs text-ink-muted">
                  <th className="py-1 text-start">{t('analytics.employee')}</th>
                  <th className="py-1 text-end">{t('analytics.invoice_count')}</th>
                  <th className="py-1 text-end">{t('analytics.gross_sales')}</th>
                  <th className="py-1 text-end">{t('analytics.discount_total')}</th>
                  <th className="py-1 text-end">{t('analytics.refunds_total')}</th>
                  <th className="py-1 text-end">{t('analytics.collections_total')}</th>
                  <th className="py-1" />
                </tr>
              </thead>
              <tbody>
                {employees.data.employees.map((row) => (
                  <tr key={row.employee_id ?? 'none'} className="border-t border-border-subtle">
                    <td className="py-1">{row.name ?? '—'}</td>
                    <td className="py-1 text-end tabular-nums">{row.invoice_count}</td>
                    <td className="py-1 text-end tabular-nums">{formatAmount(row.gross_sales)}</td>
                    <td className="py-1 text-end tabular-nums">
                      {formatAmount(row.discount_total)}
                    </td>
                    <td className="py-1 text-end tabular-nums">
                      {formatAmount(row.returns_total)}
                    </td>
                    <td className="py-1 text-end tabular-nums">
                      {formatAmount(row.collections_total)}
                    </td>
                    <td className="py-1 text-end">
                      <button
                        type="button"
                        className="text-xs text-primary-700 underline-offset-4 hover:underline"
                        onClick={() => setDrill({ drill: row.drill, label: row.name ?? '' })}
                      >
                        {t('analytics.open_drill')}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </CardContent>
        </Card>
      )}

      {tab === 'returns' && returns.data && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            {presentFigures(
              [
                ['return_count', t('analytics.refund_count')],
                ['return_value', t('analytics.refunds_total')],
              ],
              returns.data.figures,
            ).map(({ key, label, figure }) => (
              <FigureCard
                key={key}
                label={label}
                figure={figure}
                currency={currency}
                onOpen={(d, labelText) => setDrill({ drill: d, label: labelText })}
                isMoney={key === 'return_value'}
              />
            ))}
          </div>

          {/* WHO TOOK THE GOODS BACK and WHO APPROVED THE MONEY BACK are two lists, not one.
              A cashier performing a return and a manager authorizing it are different facts,
              and a single "person" column would answer neither question. */}
          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardContent className="space-y-2 pt-5">
                <div className="text-sm font-semibold text-ink">
                  {t('analytics.returns_by_employee')}
                </div>
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-xs text-ink-muted">
                      <th className="py-1 text-start">{t('analytics.employee')}</th>
                      <th className="py-1 text-end">{t('analytics.refund_count')}</th>
                      <th className="py-1 text-end">{t('analytics.total')}</th>
                      <th className="py-1 text-end">{t('analytics.returns_refund_paid')}</th>
                      <th className="py-1 text-end" />
                    </tr>
                  </thead>
                  <tbody>
                    {returns.data.by_executor.map((row) => (
                      <tr
                        key={row.employee_id ?? 'unknown'}
                        className="border-t border-border-subtle"
                      >
                        <td className="py-1">{row.name ?? '—'}</td>
                        <td className="py-1 text-end tabular-nums">{row.count}</td>
                        <td className="py-1 text-end tabular-nums">{formatAmount(row.total)}</td>
                        <td className="py-1 text-end tabular-nums">
                          {formatAmount(row.refund_paid)}
                        </td>
                        <td className="py-1 text-end">
                          <button
                            type="button"
                            className="text-xs text-primary-700 underline-offset-4 hover:underline"
                            onClick={() =>
                              setDrill({
                                drill: row.drill,
                                label: row.name ?? t('analytics.employee'),
                              })
                            }
                          >
                            {t('analytics.open_drill')}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {returns.data.by_executor.length === 0 && (
                  <p className="text-xs text-ink-muted">{t('analytics.no_rows')}</p>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardContent className="space-y-2 pt-5">
                <div className="text-sm font-semibold text-ink">
                  {t('analytics.returns_by_approver')}
                </div>
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-xs text-ink-muted">
                      <th className="py-1 text-start">{t('analytics.employee')}</th>
                      <th className="py-1 text-end">{t('analytics.refund_count')}</th>
                      <th className="py-1 text-end">{t('analytics.total')}</th>
                      <th className="py-1 text-end">{t('analytics.returns_refund_paid')}</th>
                      <th className="py-1 text-end" />
                    </tr>
                  </thead>
                  <tbody>
                    {returns.data.by_approver.map((row) => (
                      <tr key={row.employee_id} className="border-t border-border-subtle">
                        <td className="py-1">{row.name ?? '—'}</td>
                        <td className="py-1 text-end tabular-nums">{row.count}</td>
                        <td className="py-1 text-end tabular-nums">{formatAmount(row.total)}</td>
                        <td className="py-1 text-end tabular-nums">
                          {formatAmount(row.refund_paid)}
                        </td>
                        <td className="py-1 text-end">
                          <button
                            type="button"
                            className="text-xs text-primary-700 underline-offset-4 hover:underline"
                            onClick={() =>
                              setDrill({
                                drill: row.drill,
                                label: row.name ?? t('analytics.employee'),
                              })
                            }
                          >
                            {t('analytics.open_drill')}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {/* The remainder, stated: a return performed under the performer's own
                    permission has no approver, and it belongs to no name in this table. */}
                {returns.data.self_authorized.count > 0 && (
                  <p className="text-xs text-ink-muted">
                    {t('analytics.returns_no_approver', {
                      count: returns.data.self_authorized.count,
                    })}
                  </p>
                )}
                {returns.data.by_approver.length === 0 &&
                  returns.data.self_authorized.count === 0 && (
                    <p className="text-xs text-ink-muted">{t('analytics.no_rows')}</p>
                  )}
              </CardContent>
            </Card>
          </div>

          {/* TWO RANKINGS of the same lines. Value answers "what costs us most"; count answers
              "what comes back most", and that one carries the reason, because the decision it
              feeds is whether to keep stocking it. */}
          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardContent className="space-y-2 pt-5">
                <div className="text-sm font-semibold text-ink">
                  {t('analytics.returns_top_products')}{' '}
                  <span className="text-xs font-normal text-ink-muted">
                    {t('analytics.returns_rank_value')}
                  </span>
                </div>
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-xs text-ink-muted">
                      <th className="py-1 text-start">{t('reports.medication')}</th>
                      <th className="py-1 text-end">{t('returns.qty_to_return')}</th>
                      <th className="py-1 text-end">{t('analytics.total')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {returns.data.top_products_by_value.map((row) => (
                      <tr key={row.medication_id} className="border-t border-border-subtle">
                        <td className="py-1">{row.name_ar ?? row.name}</td>
                        <td className="py-1 text-end tabular-nums">
                          {formatCount(Number(row.qty_smallest))}
                        </td>
                        <td className="py-1 text-end tabular-nums">{formatAmount(row.value)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {returns.data.top_products_by_value.length === 0 && (
                  <p className="text-xs text-ink-muted">{t('analytics.no_rows')}</p>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardContent className="space-y-2 pt-5">
                <div className="text-sm font-semibold text-ink">
                  {t('analytics.returns_top_products')}{' '}
                  <span className="text-xs font-normal text-ink-muted">
                    {t('analytics.returns_rank_count')}
                  </span>
                </div>
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-xs text-ink-muted">
                      <th className="py-1 text-start">{t('reports.medication')}</th>
                      <th className="py-1 text-end">{t('analytics.returns_times')}</th>
                      <th className="py-1 text-end">{t('returns.qty_to_return')}</th>
                      <th className="py-1 text-end">{t('analytics.total')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {returns.data.top_products_by_count.map((row) => (
                      <tr key={row.medication_id} className="border-t border-border-subtle">
                        <td className="py-1">
                          {row.name_ar ?? row.name}
                          <span className="block text-xs text-ink-muted">
                            {row.reason
                              ? `${t('analytics.reason')}: ${row.reason} (${row.reason_count})`
                              : t('analytics.reason_none')}
                            {row.reason_unstated > 0
                              ? ` · ${t('analytics.returns_reason_unstated', { count: row.reason_unstated })}`
                              : ''}
                          </span>
                        </td>
                        <td className="py-1 text-end tabular-nums">{row.count}</td>
                        <td className="py-1 text-end tabular-nums">
                          {formatCount(Number(row.qty_smallest))}
                        </td>
                        <td className="py-1 text-end tabular-nums">{formatAmount(row.value)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {returns.data.top_products_by_count.length === 0 && (
                  <p className="text-xs text-ink-muted">{t('analytics.no_rows')}</p>
                )}
              </CardContent>
            </Card>
          </div>

          {/* What the figures leave out, in the slot it belongs to. */}
          {returns.data.excluded.voided_count > 0 && (
            <p className="text-xs text-ink-muted">
              {t('analytics.returns_voided_note', {
                count: returns.data.excluded.voided_count,
                value: formatAmount(returns.data.excluded.voided_value),
              })}
            </p>
          )}

          <Card>
            <CardContent className="space-y-2 pt-5">
              <div className="text-sm font-semibold text-ink">
                {t('analytics.returns_by_reason')}
              </div>
              <table className="w-full text-sm">
                <tbody>
                  {returns.data.by_reason.map((row) => (
                    <tr key={row.reason} className="border-t border-border-subtle">
                      <td className="py-1">{row.reason}</td>
                      <td className="py-1 text-end tabular-nums">{row.count}</td>
                      <td className="py-1 text-end tabular-nums">{formatAmount(row.total)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </CardContent>
          </Card>
        </div>
      )}

      {tab === 'debts' && debts.data && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Card>
              <CardContent className="space-y-1 pt-5">
                <div className="text-xs text-ink-muted">{t('analytics.outstanding_debt')}</div>
                <div className="text-2xl font-semibold tabular-nums text-ink">
                  {formatMoney(debts.data.totals.outstanding, currency)}
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="space-y-1 pt-5">
                <div className="text-xs text-ink-muted">{t('analytics.collections_total')}</div>
                <div className="text-2xl font-semibold tabular-nums text-ink">
                  {formatMoney(debts.data.totals.collections_total, currency)}
                </div>
              </CardContent>
            </Card>
          </div>
          <Card>
            <CardContent className="space-y-2 pt-5">
              <div className="text-sm font-semibold text-ink">{t('analytics.aging')}</div>
              <div className="flex flex-wrap gap-3 text-xs text-ink-muted">
                {Object.entries(debts.data.totals.buckets).map(([bucket, value]) => (
                  <span key={bucket} className="tabular-nums">
                    {bucket}: {formatAmount(value)}
                  </span>
                ))}
              </div>
              {/* The rule, said out loud: the ledger records a collection against the customer,
                  not against the invoice it settles, so the ageing is an allocation. */}
              <p className="text-xs text-ink-muted">{t('analytics.allocation_note')}</p>
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-xs text-ink-muted">
                    <th className="py-1 text-start">{t('analytics.customer')}</th>
                    <th className="py-1 text-start">{t('analytics.phone')}</th>
                    <th className="py-1 text-end">{t('analytics.balance')}</th>
                    <th className="py-1 text-end">{t('analytics.age_days')}</th>
                  </tr>
                </thead>
                <tbody>
                  {debts.data.customers.map((row) => (
                    <tr key={row.customer_id} className="border-t border-border-subtle">
                      <td className="py-1">{row.name ?? '—'}</td>
                      <td className="py-1">{row.phone ?? '—'}</td>
                      <td className="py-1 text-end tabular-nums">
                        {formatAmount(row.outstanding)}
                      </td>
                      <td className="py-1 text-end tabular-nums">{row.age_days ?? '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </CardContent>
          </Card>
        </div>
      )}

      {drill && (
        <DrillPanel drill={drill.drill} label={drill.label} onClose={() => setDrill(null)} />
      )}
    </div>
  );
}
