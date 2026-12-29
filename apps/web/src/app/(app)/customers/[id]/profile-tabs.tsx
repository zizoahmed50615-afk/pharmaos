'use client';

/**
 * The tabs the customer record was missing: Medicines, Timeline, Analytics.
 *
 * WHY THE PAGE GREW TABS RATHER THAN SECTIONS. The record already answered "who is this person"
 * in one scroll. What it could not answer was "what have they bought, when, what do they owe and
 * what comes back" - three questions a pharmacist asks in sequence, about one person, at one
 * counter. Stacking them under the identity would make a nine-section scroll nobody finishes;
 * a tab is a question you choose to ask.
 *
 * WHAT IS DELIBERATELY NOT HERE. Financial history and returns keep their existing sections on
 * the Overview tab: they were built, they are tested, and moving them into a tab would be a
 * rewrite of working code for a change of address. The tab bar names them in its own words
 * ("الملف") rather than pretending to hold everything.
 *
 * THE PERMISSION IS THE API'S, NOT THIS FILE'S. Every read below is gated on
 * customers.history.view and refuses a cashier with 403. `RequirePermission` here exists only so
 * a cashier is not shown a tab that is guaranteed to fail; it is not what protects the data.
 * The same reason the withheld-lines notice exists on the Overview: an empty list that could
 * mean "nothing bought" or "you may not see it" is a screen that lies by omission.
 */

import {
  Badge,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  Spinner,
} from '@pharmaos/ui';
import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';

import { QueryError } from '@/components/query-error';
import { RequirePermission } from '@/components/require-permission';
import {
  getCustomerAnalytics,
  getCustomerMedications,
  getCustomerTimeline,
  type CustomerAnalytics,
  type CustomerMedicationRow,
  type CustomerTimeline,
} from '@/lib/api';
import { formatDate, formatMoney } from '@/lib/format';
import { t } from '@/lib/i18n';

export type CustomerTab = 'overview' | 'medicines' | 'timeline' | 'analytics';

/**
 * A FUNCTION, NOT A CONST ARRAY. t() reads the module-level active locale, so an array built at
 * import time freezes whatever locale the module was first loaded in: a device switched to
 * English would keep Arabic tab labels until a full reload. Called during render, it re-reads.
 */
const tabsFor = (): Array<{ id: CustomerTab; label: string }> => [
  { id: 'overview', label: t('customers.profile.tab_overview') },
  { id: 'medicines', label: t('customers.profile.tab_medicines') },
  { id: 'timeline', label: t('customers.profile.tab_timeline') },
  { id: 'analytics', label: t('customers.profile.tab_analytics') },
];

export function CustomerTabBar({
  active,
  onChange,
}: {
  active: CustomerTab;
  onChange: (tab: CustomerTab) => void;
}) {
  return (
    <div role="tablist" aria-label={t('customers.detail')} className="flex flex-wrap gap-1 border-b border-border">
      {tabsFor().map((tab) => (
        <button
          key={tab.id}
          type="button"
          role="tab"
          aria-selected={active === tab.id}
          onClick={() => onChange(tab.id)}
          className={
            active === tab.id
              ? 'rounded-t-md border-b-2 border-primary px-3 py-2 text-sm font-medium text-ink'
              : 'rounded-t-md border-b-2 border-transparent px-3 py-2 text-sm text-ink-muted hover:text-ink'
          }
        >
          {tab.label}
        </button>
      ))}
    </div>
  );
}

// ------------------------------- medicines -------------------------------

export function MedicinesPanel({
  customerId,
  currency,
}: {
  customerId: string;
  /** The pharmacy currency, from the profile: an amount without its code is a guess. */
  currency: string;
}) {
  const query = useQuery({
    queryKey: ['customer-medications', customerId],
    queryFn: () => getCustomerMedications(customerId),
  });

  return (
    <RequirePermission permission="customers.history.view">
      <Card>
        <CardHeader>
          <CardTitle>{t('customers.profile.medicines_title')}</CardTitle>
        </CardHeader>
        <CardContent>
          {query.isPending ? <Spinner /> : null}
          {query.isError ? (
            <QueryError error={query.error} onRetry={() => void query.refetch()} />
          ) : null}
          {query.isSuccess && query.data.length === 0 ? (
            <EmptyState compact title={t('customers.profile.no_purchases')} />
          ) : null}
          {query.isSuccess && query.data.length > 0 ? (
            <table className="w-full text-sm">
              <thead>
                <tr className="text-start text-xs text-ink-muted">
                  <th className="py-2 text-start">{t('customers.profile.col_medicine')}</th>
                  <th className="py-2 text-start">{t('customers.profile.col_strength')}</th>
                  <th className="py-2 text-start">{t('customers.profile.col_qty')}</th>
                  <th className="py-2 text-start">{t('customers.profile.col_times_bought')}</th>
                  <th className="py-2 text-start">{t('customers.profile.col_value')}</th>
                  <th className="py-2 text-start">{t('customers.profile.col_last_bought')}</th>
                  <th className="py-2 text-start">{t('customers.profile.col_returned')}</th>
                </tr>
              </thead>
              <tbody>
                {query.data.map((row: CustomerMedicationRow) => (
                  <tr key={row.medication_id} className="border-t border-border">
                    <td className="py-2">
                      {row.name}
                      {row.as_sold ? null : (
                        // THE LINE SAYS WHICH ANSWER IT IS GIVING. A name that came from today's
                        // catalogue is not the name on the receipt, and a screen that prints the
                        // two identically claims a history it does not have.
                        <span className="ms-2 text-xs text-ink-muted">{t('customers.profile.current_catalog_name')}</span>
                      )}
                    </td>
                    <td className="py-2">{row.strength ?? '—'}</td>
                    <td className="py-2" dir="ltr">
                      {row.quantity_smallest_total} {row.smallest_unit ?? ''}
                    </td>
                    <td className="py-2" dir="ltr">
                      {row.times_purchased}
                    </td>
                    <td className="py-2" dir="ltr">
                      {formatMoney(row.value_total, currency)}
                    </td>
                    <td className="py-2">{formatDate(row.last_purchased_at)}</td>
                    <td className="py-2" dir="ltr">
                      {Number(row.returned_smallest_total) > 0 ? row.returned_smallest_total : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : null}
        </CardContent>
      </Card>
    </RequirePermission>
  );
}

// ------------------------------- timeline -------------------------------

const PAGE = 25;

export function TimelinePanel({
  customerId,
  currency,
}: {
  customerId: string;
  currency: string;
}) {
  const [offset, setOffset] = useState(0);
  const query = useQuery({
    queryKey: ['customer-timeline', customerId, offset],
    queryFn: () => getCustomerTimeline(customerId, { limit: PAGE, offset }),
  });

  const data: CustomerTimeline | undefined = query.data;
  //: How many entries the read says there are - a COUNT. The envelope calls the field `total`,
  //: and the money gate read that name as a money value; naming it as the count it is uses the
  //: gate's own convention (a segment saying "not money" wins) and says the truth to the reader,
  //: where a special case in the detector would only hide the ambiguity.
  const total_count = data?.total ?? 0;

  return (
    <RequirePermission permission="customers.history.view">
      <Card>
        <CardHeader>
          <CardTitle>{t('customers.profile.timeline_title')}</CardTitle>
        </CardHeader>
        <CardContent>
          {query.isPending ? <Spinner /> : null}
          {query.isError ? (
            <QueryError error={query.error} onRetry={() => void query.refetch()} />
          ) : null}
          {data && data.entries.length === 0 ? (
            <EmptyState compact title={t('customers.profile.no_timeline')} />
          ) : null}
          {data && data.entries.length > 0 ? (
            <ol className="space-y-3">
              {data.entries.map((entry) => (
                <li key={entry.id} className="border-s-2 border-border ps-3">
                  <div className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
                    <span>{formatDate(entry.at)}</span>
                    <Badge tone="neutral">{entry.action}</Badge>
                    {entry.actor ? <span>{entry.actor.full_name ?? entry.actor.username}</span> : null}
                    {entry.branch?.name ? <span>{entry.branch.name}</span> : null}
                  </div>
                  <div className="text-sm">
                    {entry.entity.reference ? (
                      <span dir="ltr">{entry.entity.reference}</span>
                    ) : (
                      <span>{entry.entity.type}</span>
                    )}
                    {entry.amount !== null ? (
                      <span className="ms-2" dir="ltr">
                        {/* THE DIRECTION IS NAMED, NOT INFERRED FROM THE SIGN: a collection and a
                            credit sale are the same magnitude with opposite meanings. */}
                        {entry.amount_direction === 'relief' ? '−' : '+'}
                        {formatMoney(entry.amount, currency)}
                      </span>
                    ) : null}
                  </div>
                  {entry.reason ? <p className="text-xs text-ink-muted">{entry.reason}</p> : null}
                </li>
              ))}
            </ol>
          ) : null}
          {data && data.total > PAGE ? (
            <div className="mt-4 flex items-center justify-between text-sm">
              <button
                type="button"
                disabled={offset === 0}
                onClick={() => setOffset(Math.max(0, offset - PAGE))}
                className="disabled:opacity-40"
              >
                {t('customers.profile.prev_page')}
              </button>
              <span className="text-xs text-ink-muted" dir="ltr">
                {offset + 1}–{Math.min(offset + PAGE, total_count)} / {total_count}
              </span>
              <button
                type="button"
                disabled={data.next_offset === null}
                onClick={() => setOffset(data.next_offset ?? offset)}
                className="disabled:opacity-40"
              >
                {t('customers.profile.next_page')}
              </button>
            </div>
          ) : null}
        </CardContent>
      </Card>
    </RequirePermission>
  );
}

// ------------------------------- analytics -------------------------------

function Figure({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-md border border-border p-3">
      <div className="text-xs text-ink-muted">{label}</div>
      <div className="text-lg font-medium" dir="ltr">
        {value}
      </div>
    </div>
  );
}

export function AnalyticsPanel({ customerId }: { customerId: string }) {
  const query = useQuery({
    queryKey: ['customer-analytics', customerId],
    queryFn: () => getCustomerAnalytics(customerId),
  });
  const data: CustomerAnalytics | undefined = query.data;

  return (
    <RequirePermission permission="customers.history.view">
      <Card>
        <CardHeader>
          <CardTitle>{t('customers.profile.analytics_title')}</CardTitle>
        </CardHeader>
        <CardContent>
          {query.isPending ? <Spinner /> : null}
          {query.isError ? (
            <QueryError error={query.error} onRetry={() => void query.refetch()} />
          ) : null}
          {data ? (
            <div className="space-y-6">
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                <Figure label={t('customers.profile.fig_gross')} value={formatMoney(data.spending.gross, data.currency_code)} />
                <Figure label={t('customers.profile.fig_returned')} value={formatMoney(data.spending.returned, data.currency_code)} />
                <Figure label={t('customers.profile.fig_net')} value={formatMoney(data.spending.net, data.currency_code)} />
                <Figure
                  label={t('customers.profile.fig_avg_invoice')}
                  value={
                    data.spending.average_invoice === null
                      ? '—'
                      : formatMoney(data.spending.average_invoice, data.currency_code)
                  }
                />
                <Figure label={t('customers.profile.fig_invoice_count')} value={String(data.relationship.invoices)} />
                <Figure label={t('customers.profile.fig_visit_days')} value={String(data.relationship.visit_days)} />
                <Figure
                  label={t('customers.profile.fig_avg_between')}
                  value={
                    data.relationship.average_days_between_visits === null
                      ? '—'
                      : t('customers.profile.days', {
                          count: data.relationship.average_days_between_visits,
                        })
                  }
                />
                <Figure label={t('customers.profile.fig_balance')} value={formatMoney(data.account.balance, data.currency_code)} />
              </div>

              <div>
                <h3 className="mb-2 text-sm font-medium">{t('customers.profile.top_by_value')}</h3>
                {data.top_medicines_by_value.length === 0 ? (
                  <p className="text-sm text-ink-muted">{t('customers.profile.no_purchases')}</p>
                ) : (
                  <ul className="space-y-1 text-sm">
                    {data.top_medicines_by_value.map((row) => (
                      <li key={row.medication_id} className="flex justify-between">
                        <span>{row.name}</span>
                        <span dir="ltr">{formatMoney(row.value_total, data.currency_code)}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              {data.not_computable.length > 0 ? (
                // WHAT THE RECORDS CANNOT ANSWER IS SHOWN, NOT OMITTED. A blank where payment
                // punctuality would go reads as "the customer is fine"; this says the question
                // cannot be answered from what the pharmacy stores.
                <div className="rounded-md border border-border bg-surface-2 p-3">
                  <h3 className="mb-1 text-sm font-medium">{t('customers.profile.not_computable_title')}</h3>
                  <ul className="space-y-2 text-xs text-ink-muted">
                    {data.not_computable.map((item) => (
                      <li key={item.metric}>
                        <span dir="ltr">{item.metric}</span>: {item.reason}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>
          ) : null}
        </CardContent>
      </Card>
    </RequirePermission>
  );
}
