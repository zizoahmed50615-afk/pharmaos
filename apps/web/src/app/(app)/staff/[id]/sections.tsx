'use client';

import {
  Badge,
  Card,
  CardContent,
  DataTable,
  EmptyState,
  Ltr,
  Stat,
  StatRow,
  type DataTableColumn,
} from '@pharmaos/ui';
import { useMemo } from 'react';

import { formatDate, formatDateTime, formatMoney, formatPercent } from '@/lib/format';
import { t } from '@/lib/i18n';
import type { StaffSummary, StaffTimelineEntry } from '@/lib/api';

/**
 * The sections of the employee page, in the order a manager reads them.
 *
 * THREE RULES, and each one is why a piece of this file looks the way it does:
 *
 * 1. NO FIGURE IS SUMMED FROM A PAGE. Every total on this screen comes from the server's own
 *    aggregate (`sales_history.count`/`total`/`discount_total`, `analytics.sales`, the money groups
 *    in `financial_activity`). The rows below a total are a page of the window, and a total added up
 *    from them would be a number about the page — the defect that was found and closed in the
 *    customer balance, and it does not get a second life here.
 *
 * 2. WHAT A ROLE DOES NOT NEED IS WITHHELD, NOT THE WHOLE PAGE. The money figures are rendered only
 *    for a holder of `reports.financial`, and when they are withheld the screen says which figures
 *    and which permission — never an empty space that reads as "there was no money". Operational
 *    facts a manager acts on (who the person is, their shifts, an open drawer, their timeline) are
 *    not behind that permission: a page that hides an open drawer from the person who has to close
 *    it trades a privacy harm for a cash one.
 *
 * 3. AN EMPTY SECTION SAYS WHICH EMPTY IT IS. "No sales in this window" and "no hire date recorded"
 *    and "not wired yet" are three different sentences, and a blank card is none of them.
 */

/** The caveat keys the server may send, spelled out so the i18n gate can see every string this
 * screen renders. A key the map does not know falls back to the one caveat that exists, and a test
 * asserts the API's literal is in here - the two copies have to agree, so one of them is checked. */
const COMPARISON_NOTE_KEYS: Record<string, 'staff.comparison_note'> = {
  'staff.comparison_note': 'staff.comparison_note',
};

function Money({ value, currency }: { value: string | null; currency: string | null }) {
  // A figure without a unit is not shown as a figure. When the API could not name the currency it
  // returns the amount as null and the screen prints the dash, not a bare number.
  if (value === null || currency === null) return <span className="numeric text-sm">—</span>;
  return (
    <span className="numeric text-sm font-medium text-ink">{formatMoney(value, currency)}</span>
  );
}

// The API's enums, in the dictionary's words. A map with literal keys rather than a composed key,
// so every string on this page is a key the i18n gate can find; the four lookups below are declared
// in lib/i18n-dynamic-keys.ts, which is how this tree checks an argument it cannot see.
const STATE_LABEL: Record<string, string> = {
  completed: t('staff.state_completed'),
  partly_returned: t('staff.state_partly_returned'),
  cancelled: t('staff.state_cancelled'),
};

const FIELD_LABEL: Record<string, string> = {
  hire_date: t('staff.hire_date'),
  job_title: t('staff.job_title'),
  employment_status: t('staff.employment_status'),
};

const METHOD_LABEL: Record<string, string> = {
  cash: t('pos.cash'),
  card: t('pos.card'),
  credit: t('pos.credit'),
  wallet: t('staff.method_wallet'),
  bank_transfer: t('staff.method_bank_transfer'),
  store_credit: t('staff.method_store_credit'),
};

// A STATUS CODE IS NOT A SENTENCE. The API sends the Arabic label for the CURRENT status
// (employment_status_label_ar) but not for the from/to values inside a history row, so those are
// named here, once, in the dictionary - a screen that prints `active` is printing the database.
const STATUS_VALUE_LABEL: Record<string, string> = {
  active: t('staff.status_value_active'),
  probation: t('staff.status_value_probation'),
  on_leave: t('staff.status_value_on_leave'),
  suspended: t('staff.status_value_suspended'),
  terminated: t('staff.status_value_terminated'),
};

/** An unknown status still says something true: the token, not a blank. */
function statusValueLabel(code: string | null): string {
  if (!code) return '—';
  return STATUS_VALUE_LABEL[code] ?? code;
}

/**
 * WHO DID IT, as a person rather than as an audit identifier.
 *
 * `OWNER` is the login handle, and printed bare it reads as a code or a shout. The API sends a
 * full name where it has one (the timeline) and only a username where it does not (the approver
 * columns), so: the name when there is one, and the handle marked as a handle when there is not.
 */
function personLabel(who: { username: string | null; full_name?: string | null } | null): string {
  if (!who) return '—';
  return who.full_name ?? (who.username ? `@${who.username}` : '—');
}

const STATUS_TONE: Record<string, 'success' | 'neutral' | 'danger' | 'primary'> = {
  active: 'success',
  probation: 'primary',
  on_leave: 'neutral',
  suspended: 'danger',
  terminated: 'danger',
};

export function EmploymentCard({
  employment,
  canManage,
}: {
  employment: StaffSummary['employment'];
  canManage: boolean | null;
}) {
  // The API already sends the Arabic label for a known status; an unknown one falls back to the
  // token rather than to a blank, so a status added to the API before the dictionary still says
  // something true.
  const statusLabel = employment.employment_status_label_ar ?? employment.employment_status;
  return (
    <Card>
      <CardContent className="space-y-4 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold text-ink">{t('staff.employment_title')}</h2>
          <span className="flex items-center gap-2">
            <Badge tone={STATUS_TONE[employment.employment_status] ?? 'neutral'}>
              {statusLabel}
            </Badge>
            {employment.status_effective_from ? (
              <span className="text-xs text-ink-muted">
                {t('staff.status_since')} {formatDate(employment.status_effective_from)}
              </span>
            ) : null}
          </span>
        </div>

        {/* ONE ROW, LABEL AND VALUE TOGETHER. A two-column grid in a card this wide put the hire date
            at the right edge and the job title at the card's midpoint, which reads as a field
            floating in the middle of nothing - the same class as the customer identity card, and
            here the cause is the grid's width rather than a direction mismatch. */}
        <dl className="flex flex-wrap items-baseline gap-x-8 gap-y-2">
          <div className="flex items-baseline gap-2">
            <dt className="text-xs text-ink-muted">{t('staff.hire_date')}</dt>
            <dd className="text-sm text-ink">
              {/* A NULL HIRE DATE IS AN ANSWER, not a blank: nobody recorded it, and inventing one
                  from the account's creation date would be a fact no payroll conversation can
                  trace back to anything. */}
              {employment.hire_date_recorded && employment.hire_date
                ? formatDate(employment.hire_date)
                : t('staff.hire_date_missing')}
            </dd>
          </div>
          <div className="flex items-baseline gap-2">
            <dt className="text-xs text-ink-muted">{t('staff.job_title')}</dt>
            <dd className="text-sm text-ink">
              {employment.job_title ?? t('staff.job_title_missing')}
            </dd>
          </div>
        </dl>

        {employment.record_source === 'account_backfill' ? (
          <p className="text-xs text-ink-muted">{t('staff.record_source_backfill')}</p>
        ) : null}

        <div className="space-y-2">
          <h3 className="text-sm font-medium text-ink">{t('staff.employment_history')}</h3>
          {employment.history.length === 0 ? (
            <p className="text-sm text-ink-muted">{t('staff.no_employment_history')}</p>
          ) : (
            <ul className="divide-y divide-border">
              {employment.history.map((entry, index) => (
                <li key={`${entry.at}-${index}`} className="space-y-1 py-2">
                  <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                    <span className="text-sm text-ink">
                      {Object.entries(entry.changes)
                        .map(([field, change]) => {
                          // A STATUS VALUE IS A WORD, NOT A TOKEN: `active` in an Arabic row is the
                          // database showing through. Every other field is free text.
                          const say = (value: string | null) =>
                            field === 'employment_status'
                              ? statusValueLabel(value)
                              : (value ?? '—');
                          return `${FIELD_LABEL[field] ?? field}: ${say(change.from)} ← ${say(change.to)}`;
                        })
                        .join(' · ') || entry.action}
                    </span>
                    <span className="text-xs text-ink-muted">{formatDateTime(entry.at)}</span>
                  </div>
                  <p className="text-xs text-ink-muted">
                    {entry.reason ?? ''}
                    {entry.actor.username ? ` — ${personLabel(entry.actor)}` : ''}
                  </p>
                </li>
              ))}
            </ul>
          )}
        </div>
        {canManage ? null : (
          <p className="text-xs text-ink-muted">{t('staff.employment_read_only')}</p>
        )}
      </CardContent>
    </Card>
  );
}

export function OverviewCounters({ overview }: { overview: StaffSummary['overview'] }) {
  return (
    <Card>
      <CardContent className="space-y-3 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold text-ink">{t('staff.counters_title')}</h2>
          <span className="text-xs text-ink-muted">
            {t('staff.last_activity')}:{' '}
            {overview.last_activity_at
              ? formatDateTime(overview.last_activity_at)
              : t('staff.never_active')}
          </span>
        </div>
        <StatRow>
          <Stat label={t('staff.sales_count')} value={String(overview.counters.invoices)} />
          <Stat label={t('staff.count_returns')} value={String(overview.counters.returns)} />
          <Stat
            label={t('staff.count_cancellations')}
            value={String(overview.counters.cancellations)}
          />
          <Stat label={t('staff.count_drawers')} value={String(overview.counters.drawers)} />
        </StatRow>
      </CardContent>
    </Card>
  );
}

export function SalesHistoryCard({
  history,
  canSeeMoney,
}: {
  history: StaffSummary['sales_history'];
  canSeeMoney: boolean;
}) {
  const columns = useMemo<DataTableColumn<StaffSummary['sales_history']['rows'][number]>[]>(
    () => [
      {
        key: 'day',
        header: t('staff.col_day'),
        cell: (row) => <span className="text-sm">{row.business_day}</span>,
      },
      {
        key: 'number',
        header: t('returns.invoice_number'),
        headerDir: 'ltr',
        cell: (row) => (
          <span className="font-mono text-xs text-ink-muted" dir="ltr">
            {row.invoice_number}
          </span>
        ),
      },
      {
        key: 'customer',
        header: t('staff.col_customer'),
        cell: (row) => (
          <span className="text-sm text-ink">{row.customer?.name ?? t('staff.walk_in')}</span>
        ),
      },
      {
        key: 'state',
        header: t('staff.col_state'),
        cell: (row) => (
          <Badge
            tone={
              row.state === 'cancelled'
                ? 'danger'
                : row.state === 'partly_returned'
                  ? 'primary'
                  : 'neutral'
            }
          >
            {STATE_LABEL[row.state] ?? row.state}
          </Badge>
        ),
      },
      {
        key: 'total',
        header: t('staff.col_total'),
        align: 'end',
        cell: (row) => <Money value={row.total} currency={row.currency_code} />,
      },
      {
        key: 'discount',
        header: t('staff.col_discount'),
        align: 'end',
        hideOnPhone: true,
        cell: (row) => <Money value={row.discount_amount} currency={row.currency_code} />,
      },
      {
        key: 'due',
        header: t('staff.col_due'),
        align: 'end',
        hideOnPhone: true,
        cell: (row) => <Money value={row.due} currency={row.currency_code} />,
      },
    ],
    [],
  );

  return (
    <Card>
      <CardContent className="space-y-3 p-4">
        <h2 className="text-base font-semibold text-ink">{t('staff.sales_title')}</h2>
        {/* THE TOTALS ARE THE SERVER'S, for the whole window — the table below is a page of it. */}
        <StatRow>
          <Stat label={t('staff.sales_count')} value={String(history.count)} />
          {canSeeMoney ? (
            <>
              <Stat label={t('staff.sales_total')} value={formatMoney(history.total, 'EGP')} />
              <Stat
                label={t('staff.discount_total')}
                value={formatMoney(history.discount_total, 'EGP')}
              />
            </>
          ) : (
            <Stat label={t('staff.money_withheld')} value="—" />
          )}
        </StatRow>
        {history.rows.length === 0 ? (
          <EmptyState title={t('staff.no_sales')} description={t('staff.no_sales_desc')} />
        ) : (
          <DataTable
            columns={columns}
            rows={history.rows}
            rowKey={(row) => row.id}
            caption={t('staff.sales_title')}
          />
        )}
      </CardContent>
    </Card>
  );
}

export function FinancialActivityCard({
  activity,
  canSeeMoney,
}: {
  activity: StaffSummary['financial_activity'];
  canSeeMoney: boolean;
}) {
  const currency = activity.currency_code;
  const groups: { key: string; title: string; body: React.ReactNode }[] = [
    {
      key: 'created',
      title: t('staff.fin_created'),
      body: (
        <MethodList
          rows={activity.created.by_method}
          canSeeMoney={canSeeMoney}
          currency={currency}
        />
      ),
    },
    {
      key: 'performed',
      title: t('staff.fin_performed'),
      body: (
        <div className="space-y-1">
          <FinRow label={t('staff.fin_refunds')}>
            {canSeeMoney ? (
              <Money value={activity.performed.refunds.amount} currency={currency} />
            ) : (
              <span>{activity.performed.refunds.count}</span>
            )}
          </FinRow>
          <FinRow label={t('staff.fin_collections')}>
            {canSeeMoney ? (
              <Money value={activity.performed.collections.amount} currency={currency} />
            ) : (
              <span>{activity.performed.collections.count}</span>
            )}
          </FinRow>
        </div>
      ),
    },
    {
      key: 'received',
      title: t('staff.fin_received'),
      body: (
        <MethodList
          rows={activity.received.by_method}
          canSeeMoney={canSeeMoney}
          currency={currency}
        />
      ),
    },
    {
      key: 'approved',
      title: t('staff.fin_approved'),
      body: (
        <div className="space-y-1">
          {/* COUNTS ARE COUNTS. This group used to print «190.00 · 1» on one line and two bare
              numbers under it, so the eye could not tell which rows were money and which were
              events. The count rows now count, and the money has its own row. */}
          <FinRow label={t('staff.fin_cancellations')}>
            <span>{activity.approved.cancellations.count}</span>
          </FinRow>
          {canSeeMoney && activity.approved.cancellations.amount !== null ? (
            <FinRow label={t('staff.fin_cancelled_value')}>
              <Money
                value={activity.approved.cancellations.amount}
                currency={activity.approved.cancellations.currency_code ?? currency}
              />
            </FinRow>
          ) : null}
          <FinRow label={t('staff.fin_returns')}>
            <span>{activity.approved.returns.count}</span>
          </FinRow>
          <FinRow label={t('staff.fin_discounts')}>
            <span>{activity.approved.discounts.count}</span>
          </FinRow>
        </div>
      ),
    },
  ];

  return (
    <Card>
      <CardContent className="space-y-4 p-4">
        <h2 className="text-base font-semibold text-ink">{t('staff.financial_title')}</h2>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {groups.map((group) => (
            <div key={group.key} className="space-y-1">
              <h3 className="text-sm font-medium text-ink">{group.title}</h3>
              {group.body}
            </div>
          ))}
        </div>
        {canSeeMoney ? null : <p className="text-xs text-ink-muted">{t('staff.money_withheld')}</p>}
      </CardContent>
    </Card>
  );
}

function FinRow({ label, children }: { label: string; children: React.ReactNode }) {
  // THE VALUE COLUMN IS FIXED AND THE PAIR IS PACKED TO THE START. justify-between put each amount at
  // the far edge of its group, so the numbers landed at four different x positions and «آجل 225.00»
  // read as floating above its own row; a 1fr label column then left a 500px gap between a label and
  // its own amount. A 10rem label column and a 6rem value column, packed to the start, keep the two
  // adjacent and still line the amounts up inside a group.
  return (
    <div className="grid grid-cols-[10rem_6rem] items-baseline justify-start gap-x-3">
      <span className="text-sm text-ink-muted">{label}</span>
      <span className="numeric text-end text-sm text-ink">{children}</span>
    </div>
  );
}

function MethodList({
  rows,
  canSeeMoney,
  currency,
}: {
  rows: StaffSummary['financial_activity']['created']['by_method'];
  canSeeMoney: boolean;
  currency: string | null;
}) {
  if (rows.length === 0) {
    return <p className="text-sm text-ink-muted">{t('staff.none')}</p>;
  }
  return (
    <div className="space-y-1">
      {rows.map((row) => (
        <FinRow key={row.method} label={METHOD_LABEL[row.method] ?? row.method}>
          {canSeeMoney ? (
            <Money value={row.amount} currency={row.currency_code ?? currency} />
          ) : (
            <span>{row.count}</span>
          )}
        </FinRow>
      ))}
    </div>
  );
}

export function ReturnsAndCancellationsCard({
  data,
  canSeeMoney,
}: {
  data: StaffSummary['returns_and_cancellations'];
  canSeeMoney: boolean;
}) {
  return (
    <Card>
      <CardContent className="space-y-5 p-4">
        <h2 className="text-base font-semibold text-ink">{t('staff.returns_cancel_title')}</h2>

        <div className="space-y-2">
          <h3 className="text-sm font-medium text-ink">{t('staff.returns_title')}</h3>
          {data.returns.rows.length === 0 ? (
            <p className="text-sm text-ink-muted">{t('staff.no_returns')}</p>
          ) : (
            <ul className="divide-y divide-border">
              {data.returns.rows.map((row) => (
                <li key={row.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                  <span className="font-mono text-xs text-ink-muted" dir="ltr">
                    {row.return_number}
                  </span>
                  <span className="text-xs text-ink-muted">{row.business_day}</span>
                  <span className="text-xs text-ink-muted" dir="ltr">
                    {row.invoice_number}
                  </span>
                  {row.reason ? <span className="text-xs text-ink-muted">{row.reason}</span> : null}
                  {row.damaged_lines > 0 ? (
                    <Badge tone="danger">{t('staff.damaged_lines')}</Badge>
                  ) : null}
                  <span className="text-xs text-ink-muted">
                    {row.approved_by
                      ? `${t('staff.col_approver')}: ${personLabel(row.approved_by)}`
                      : t('staff.own_permission')}
                  </span>
                  <Money value={row.total} currency={row.currency_code} />
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="space-y-2">
          <h3 className="text-sm font-medium text-ink">{t('staff.cancel_title')}</h3>
          {data.cancellations.rows.length === 0 ? (
            <p className="text-sm text-ink-muted">{t('staff.no_cancellations')}</p>
          ) : (
            <ul className="divide-y divide-border">
              {data.cancellations.rows.map((row) => (
                <li key={row.id} className="space-y-1 py-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-xs text-ink-muted" dir="ltr">
                      {row.invoice_number}
                    </span>
                    <Badge tone={row.their_role === 'approved' ? 'primary' : 'danger'}>
                      {row.their_role === 'approved'
                        ? t('staff.their_role_approved')
                        : t('staff.their_role_performed')}
                    </Badge>
                    {canSeeMoney ? <Money value={row.total} currency={row.currency_code} /> : null}
                  </div>
                  <p className="text-xs text-ink-muted">
                    {row.reason} — {t('staff.col_approver')}: {personLabel(row.approved_by)}
                  </p>
                  <p className="text-xs text-ink-muted">{formatDateTime(row.cancelled_at)}</p>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="space-y-2">
          <h3 className="text-sm font-medium text-ink">{t('staff.exceptional_discounts')}</h3>
          {data.exceptional_discounts.rows.length === 0 ? (
            <p className="text-sm text-ink-muted">{t('staff.no_discounts')}</p>
          ) : (
            <ul className="divide-y divide-border">
              {data.exceptional_discounts.rows.map((row) => (
                <li
                  key={row.invoice_id}
                  className="flex flex-wrap items-center justify-between gap-2 py-2"
                >
                  <span className="font-mono text-xs text-ink-muted" dir="ltr">
                    {row.invoice_number}
                  </span>
                  <span className="text-xs text-ink-muted">{row.business_day}</span>
                  {row.manual_percent ? (
                    <span className="text-xs text-ink-muted">
                      {formatPercent(Number(row.manual_percent))}
                    </span>
                  ) : null}
                  <span className="text-xs text-ink-muted">
                    {row.approved_by
                      ? `${t('staff.col_approver')}: ${personLabel(row.approved_by)}`
                      : t('staff.own_permission')}
                  </span>
                  <Money value={row.discount_amount} currency={row.currency_code} />
                </li>
              ))}
            </ul>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

export function AnalyticsCard({
  analytics,
  canSeeMoney,
}: {
  analytics: StaffSummary['analytics'];
  canSeeMoney: boolean;
}) {
  return (
    <Card>
      <CardContent className="space-y-3 p-4">
        <h2 className="text-base font-semibold text-ink">{t('staff.analytics_title')}</h2>
        {/* THE CAVEAT IS ABOVE THE FIGURES, NOT UNDER THEM. A manager who has already read a
            ranking has already formed the judgement, and a note underneath changes nothing. The
            server decides WHICH caveat (`comparison_note_key`); its words are the dictionary's, so
            it can be read in the reader's language - the English prose this field used to carry was
            rendered verbatim on an Arabic page until the 27 Dec frames caught it. */}
        <p className="rounded-[var(--radius-md)] bg-surface-2 p-3 text-xs text-ink-muted">
          {t(COMPARISON_NOTE_KEYS[analytics.comparison_note_key] ?? 'staff.comparison_note')}
        </p>
        <StatRow>
          <Stat label={t('staff.sales_count')} value={String(analytics.sales.count)} />
          {canSeeMoney ? (
            <>
              <Stat
                label={t('staff.sales_total')}
                value={formatMoney(analytics.sales.total, analytics.currency_code ?? 'EGP')}
              />
              <Stat
                label={t('staff.average_invoice')}
                value={
                  analytics.sales.average_invoice === null
                    ? '—'
                    : formatMoney(analytics.sales.average_invoice, analytics.currency_code ?? 'EGP')
                }
              />
              <Stat
                label={t('staff.discount_total')}
                value={formatMoney(
                  analytics.sales.discount_total,
                  analytics.currency_code ?? 'EGP',
                )}
              />
            </>
          ) : (
            <Stat label={t('staff.money_withheld')} value="—" />
          )}
          <Stat label={t('staff.customers_served')} value={String(analytics.customers_served)} />
          <Stat label={t('staff.count_returns')} value={String(analytics.returns.count)} />
          <Stat
            label={t('staff.count_cancellations')}
            value={String(analytics.cancellations.count)}
          />
        </StatRow>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <h3 className="text-sm font-medium text-ink">{t('staff.comparison_title')}</h3>
            <ul className="mt-1 space-y-1 text-xs text-ink-muted">
              <li>
                {t('staff.comparison_shifts')}: {analytics.comparison.shifts}
              </li>
              <li>
                {t('staff.comparison_days')}: {analytics.comparison.days_worked}
              </li>
              <li>
                {t('staff.comparison_branches')}:{' '}
                {analytics.comparison.branches.map((branch) => branch.name).join('، ') ||
                  t('staff.no_branches')}
              </li>
            </ul>
          </div>
          <div>
            <h3 className="text-sm font-medium text-ink">{t('staff.top_products')}</h3>
            {analytics.top_products.length === 0 ? (
              <p className="mt-1 text-xs text-ink-muted">{t('staff.none')}</p>
            ) : (
              <ul className="mt-1 space-y-1 text-xs text-ink-muted">
                {analytics.top_products.map((product) => (
                  <li
                    key={`${product.name_ar ?? product.name}`}
                    className="flex justify-between gap-2"
                  >
                    <span>{product.name_ar ?? product.name}</span>
                    {canSeeMoney ? (
                      <Money value={product.revenue} currency={analytics.currency_code ?? 'EGP'} />
                    ) : (
                      <span className="numeric">{product.quantity}</span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

export function SessionsCard({ sessions }: { sessions: StaffSummary['sessions'] }) {
  return (
    <Card>
      <CardContent className="space-y-3 p-4">
        <h2 className="text-base font-semibold text-ink">{t('staff.sessions_title')}</h2>
        {sessions.count === 0 ? (
          <p className="text-sm text-ink-muted">{t('staff.no_sessions')}</p>
        ) : (
          <>
            {sessions.open_drawers.length > 0 ? (
              <div className="space-y-1">
                <h3 className="text-sm font-medium text-ink">{t('staff.open_drawers')}</h3>
                <ul className="divide-y divide-border">
                  {sessions.open_drawers.map((drawer) => (
                    <li
                      key={drawer.id}
                      className="flex flex-wrap items-center justify-between gap-2 py-2"
                    >
                      <span className="text-sm text-ink">{drawer.branch_name}</span>
                      <span className="text-xs text-ink-muted">{drawer.business_day}</span>
                      <span className="numeric text-sm">
                        {formatMoney(drawer.opening_float, 'EGP')}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
            {sessions.mobile.length > 0 ? (
              <div className="space-y-1">
                <h3 className="text-sm font-medium text-ink">{t('staff.mobile_sessions')}</h3>
                <ul className="divide-y divide-border">
                  {sessions.mobile.map((device) => (
                    <li
                      key={device.session_id}
                      className="flex flex-wrap items-center justify-between gap-2 py-2"
                    >
                      <span className="text-sm text-ink">{device.platform ?? '—'}</span>
                      <span className="text-xs text-ink-muted" dir="ltr">
                        {device.app_version ?? ''}
                      </span>
                      <span className="text-xs text-ink-muted">
                        {device.last_seen_at ? formatDateTime(device.last_seen_at) : ''}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
          </>
        )}
      </CardContent>
    </Card>
  );
}

const ROLE_LABEL: Record<string, string> = {
  actor: t('staff.role_actor'),
  approver: t('staff.role_approver'),
  subject: t('staff.role_subject'),
};

export function TimelineCard({
  timeline,
  loading,
  failed,
  onRetry,
  onLoadMore,
  canSeeMoney,
}: {
  timeline:
    | { entries: StaffTimelineEntry[]; total: number; next_offset: number | null }
    | undefined;
  loading: boolean;
  failed: boolean;
  onRetry: () => void;
  onLoadMore: () => void;
  canSeeMoney: boolean;
}) {
  const entries = timeline?.entries ?? [];
  return (
    <Card>
      <CardContent className="space-y-3 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold text-ink">{t('staff.timeline_title')}</h2>
          {timeline ? (
            <span className="text-xs text-ink-muted">
              {t('staff.timeline_showing')
                .replace('{shown}', String(entries.length))
                .replace('{total}', String(timeline.total))}
            </span>
          ) : null}
        </div>
        {/* A FAILED READ IS NOT AN EMPTY LOG. "This person did nothing" and "the log did not answer"
            are different statements, and the first one is a claim about a person that a manager acts on. */}
        {failed ? (
          <div className="space-y-2">
            <p role="alert" className="text-sm font-medium text-danger">
              {t('staff.timeline_read_failed')}
            </p>
            <button
              type="button"
              className="min-h-11 text-sm text-primary-700 underline"
              onClick={onRetry}
            >
              {t('common.retry')}
            </button>
          </div>
        ) : entries.length === 0 ? (
          <p className="text-sm text-ink-muted">{t('staff.timeline_empty')}</p>
        ) : (
          <ul className="divide-y divide-border">
            {entries.map((entry) => (
              <li key={entry.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <span className="text-xs text-ink-muted">{formatDateTime(entry.at)}</span>
                <Badge tone={entry.role === 'approver' ? 'primary' : 'neutral'}>
                  {ROLE_LABEL[entry.role] ?? entry.role}
                </Badge>
                <span className="font-mono text-2xs text-ink-muted" dir="ltr">
                  {entry.action}
                </span>
                {entry.subject_label ? (
                  <span className="text-xs text-ink-muted">{entry.subject_label}</span>
                ) : null}
                {canSeeMoney && entry.amount !== null ? (
                  <span className="numeric text-sm">
                    {/* THE SIGN AND THE FIGURE ARE ONE RUN. A sign written as its own text node beside a
                        formatted amount ends the number run at the sign, and in a right-to-left row the
                        two resolve separately - the minus lands on the wrong side of the figure, which
                        turns money out of the drawer into money into it. */}
                    <Ltr>
                      {entry.amount_direction === 'out'
                        ? '−'
                        : entry.amount_direction === 'in'
                          ? '+'
                          : ''}
                      {formatMoney(entry.amount, entry.currency_code ?? 'EGP')}
                    </Ltr>
                  </span>
                ) : null}
                {entry.reason ? (
                  <span className="text-xs text-ink-muted">{entry.reason}</span>
                ) : null}
                {entry.approver?.username ? (
                  <span className="text-xs text-ink-muted">
                    {t('staff.col_approver')}: {personLabel(entry.approver)}
                  </span>
                ) : null}
              </li>
            ))}
          </ul>
        )}
        {timeline?.next_offset !== null && timeline?.next_offset !== undefined ? (
          <button
            type="button"
            className="min-h-11 text-sm text-primary-700 underline"
            onClick={onLoadMore}
            disabled={loading}
          >
            {t('staff.timeline_load_more')}
          </button>
        ) : null}
      </CardContent>
    </Card>
  );
}
