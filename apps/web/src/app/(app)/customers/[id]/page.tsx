'use client';

/**
 * One customer, everything the pharmacy knows, on one page.
 *
 * WHY A ROUTE AND NOT A MODAL. The old detail was a modal inside the list, so a customer had
 * no address: it could not be opened in a tab, linked from a prescription, or kept open while
 * the pharmacist rang up the sale behind it. PharmaOS's shell is a tabbed one; a record that
 * cannot own a tab is a record the shell cannot hold.
 *
 * THE ERASED BRANCH IS FIRST, NOT LAST. A person who asked to be forgotten has no name, no
 * phone and no history on this page, and the page says why. That is the PDPL work that already
 * shipped, and it is a test (`tests/test_customer_profile.py`), not a note.
 *
 * Every section has its own empty sentence; the page has one loading state and one failure
 * state, because it is one read. A section that quietly renders nothing when it failed is the
 * blank screen this page exists to replace.
 */

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  DataTable,
  EmptyState,
  Input,
  PageHeader,
  Select,
  Spinner,
} from '@pharmaos/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams, useRouter } from 'next/navigation';
import { useState, type ReactNode } from 'react';

import { QueryError } from '@/components/query-error';
import { RequirePermission } from '@/components/require-permission';
import {
  addClinicalFlag,
  type CustomerClinicalFlag,
  type CustomerProfile,
  getCustomerProfile,
  removeClinicalFlag,
  revealCustomerIdentifiers,
  setCreditLimit,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { enumLabel } from '@/lib/enums';
import { formatDate, formatMoney } from '@/lib/format';
import {
  AnalyticsPanel,
  CustomerTabBar,
  MedicinesPanel,
  TimelinePanel,
  type CustomerTab,
} from './profile-tabs';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { toast } from '@/lib/toast-store';
import { useTabTitle } from '@/lib/use-tab-title';

export default function CustomerProfilePage() {
  return (
    <RequirePermission permission="customers.view">
      <ProfileView />
    </RequirePermission>
  );
}

function ProfileView() {
  const [tab, setTab] = useState<CustomerTab>('overview');
  const params = useParams<{ id: string }>();
  const id = params?.id ?? '';
  const router = useRouter();
  const query = useQuery({
    queryKey: ['customer-profile', id],
    queryFn: () => getCustomerProfile(id),
    enabled: id !== '',
  });

  // THE TAB IS NAMED AFTER THE PERSON, NOT AFTER THE ID IN THE ADDRESS.
  // Until this read lands the tab reads «عميل» (the kind, from tab-titles.ts); the moment it lands it
  // reads the name, and it follows a rename because the name published is the one on screen. An erased
  // customer publishes null, so the tab goes back to the kind instead of naming someone who asked to
  // be forgotten.
  // The last four digits travel with the name as its hint: two customers called «محمد أحمد» both open
  // is the common case, and the strip uses the hint only when it sees that collision.
  // THE REFERENCE, NOT THE PHONE. A household shares a phone number, so a father and a son with the same
  // name and the same number produced two identical tabs - the exact pair the hint exists for. The
  // record's own reference is unique, and it is on this screen so a reader can match the tab to the page.
  // SIX DIGITS, NOT FOUR. Four hex digits is 65,536 values: with fifteen tabs open the chance that two
  // collide is about one in a thousand - small, but a collision here is two identical tabs, the failure
  // the hint exists to prevent. Six is 16.7 million, where it is not a risk worth a sentence. The same
  // six are printed on the record and drawn on the tab.
  const reference = id.replace(/-/g, '').slice(-6);
  useTabTitle(query.data && !query.data.is_anonymised ? query.data.customer.name : null, reference);

  const back = (
    <Button variant="outline" onClick={() => router.push('/customers')}>
      {t('customers.profile.back')}
    </Button>
  );

  if (query.isLoading) {
    return (
      <div className="mx-auto max-w-content space-y-6">
        <PageHeader title={t('customers.detail')} actions={back} />
        <Card>
          <CardContent className="flex justify-center py-12">
            <Spinner />
          </CardContent>
        </Card>
      </div>
    );
  }

  if (query.isError || !query.data) {
    return (
      <div className="mx-auto max-w-content space-y-6">
        <PageHeader title={t('customers.detail')} actions={back} />
        <Card>
          <CardContent className="py-8">
            <QueryError
              subject={t('customers.profile.load_failed')}
              error={query.error}
              onRetry={() => void query.refetch()}
            />
          </CardContent>
        </Card>
      </div>
    );
  }

  const profile = query.data;
  // THE CURRENCY THE TABS FORMAT IN, read from the customer's own invoices exactly as the
  // account section below reads it: an amount formatted without its code is a guess.
  const currency = profile.invoices[0]?.currency_code ?? 'EGP';
  const c = profile.customer;

  // An erased person has nothing to show, and the page says so instead of drawing five empty
  // sections that read as a broken record.
  if (profile.is_anonymised) {
    return (
      <div className="mx-auto max-w-content space-y-6">
        <PageHeader title={t('customers.profile.erased_title')} actions={back} />
        <Card>
          <CardContent className="space-y-3 py-8">
            <p className="text-sm text-ink">{t('customers.profile.erased_body')}</p>
            {profile.erased_at ? (
              <p className="text-xs text-ink-muted">
                {t('customers.profile.erased_at')}: {formatDate(profile.erased_at)}
              </p>
            ) : null}
          </CardContent>
        </Card>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-content space-y-6">
      <PageHeader
        title={c.name ?? t('customers.detail')}
        description={c.phone ?? undefined}
        meta={
          <>
            <Badge tone={profile.account.is_active ? 'success' : 'neutral'}>
              {profile.account.is_active ? t('customers.active') : t('customers.profile.inactive')}
            </Badge>
            <Badge tone="primary">
              {t('customers.points')}: {profile.loyalty.balance}
            </Badge>
            <span className="text-xs text-ink-muted">
              {t('customers.profile.reference')}: <span dir="ltr">#{reference}</span>
            </span>
            <span className="text-xs text-ink-muted">
              {t('customers.profile.created')}: {formatDate(c.created_at)}
            </span>
            <span className="text-xs text-ink-muted">
              {t('customers.profile.last_interaction')}:{' '}
              {profile.last_interaction_at
                ? formatDate(profile.last_interaction_at)
                : t('customers.profile.never')}
            </span>
          </>
        }
        actions={back}
      />

      {/* THE TABS ARE THE QUESTIONS, THE PAGE IS THE PERSON. Overview is the record as it was;
          the other three are the questions it could not answer: what did they buy, what happened,
          what do the numbers say. */}
      <CustomerTabBar active={tab} onChange={setTab} />

      {tab === 'overview' ? (
        <>
          <IdentitySection customerId={id} profile={profile} />
          <ClinicalSection customerId={id} profile={profile} />
          <AccountSection profile={profile} />
          {profile.history_withheld ? (
            /* AN EMPTY LIST THAT COULD MEAN TWO THINGS IS A SCREEN THAT LIES BY OMISSION. The
               headers stay because a cashier taking a payment needs the number, the status and
               what is owed; the medicine lines are withheld because what a person bought is
               health data, and this says which of the two happened. */
            <Card>
              <CardContent>
                <p className="text-sm text-ink-muted">{t('customers.profile.history_withheld')}</p>
              </CardContent>
            </Card>
          ) : null}
          <PurchasesSection profile={profile} />
          <PrescriptionsSection profile={profile} />
          <ReturnsSection profile={profile} />
          <LedgerSection profile={profile} />
          <LoyaltySection profile={profile} />
        </>
      ) : null}
      {tab === 'medicines' ? <MedicinesPanel customerId={id} currency={currency} /> : null}
      {tab === 'timeline' ? <TimelinePanel customerId={id} currency={currency} /> : null}
      {tab === 'analytics' ? <AnalyticsPanel customerId={id} /> : null}
    </div>
  );
}

// ------------------------------- identity -------------------------------

function IdentitySection({
  customerId,
  profile,
}: {
  customerId: string;
  profile: CustomerProfile;
}) {
  // THE REVEALED NUMBERS LIVE HERE AND NOWHERE ELSE: component state, gone when the section goes.
  // Never in the query cache - a cached reveal would come back on the next visit without a reveal
  // call and therefore without a row in the trail, which is the defect this section exists to avoid.
  const [revealed, setRevealed] = useState<{
    national_id: string | null;
    insurance_number: string | null;
  } | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  const reveal = useMutation({
    mutationFn: () => revealCustomerIdentifiers(customerId),
    onSuccess: (data) => {
      setRevealed(data);
      setRefused(null);
    },
    onError: (e) => {
      setRevealed(null);
      setRefused(formatApiErrorMessage(e));
    },
  });

  // A LOCKED ROW IS NOT A FAILED ROW. `identifiers_withheld` says this user cannot reveal, so the
  // screen says what is withheld and offers nothing that could only fail. The refusal state below is
  // the other case: a reveal this user was allowed to attempt and the API said no to.
  const withheld = profile.customer.identifiers_withheld;
  const rows = [
    {
      key: 'national_id',
      label: t('customers.identity.national_id'),
      value: revealed?.national_id ?? null,
      // WHETHER IT IS ON FILE AT ALL, AND THE SHAPE OF THE FIELD. A national ID is exactly 14
      // digits (egypt_ids.py:36), so its mask is 14 long and says what the field is; an insurance
      // number has no contractual length, and its mask is deliberately shorter, so the two masked
      // rows are distinguishable at a glance without either one revealing a digit.
      present: profile.customer.has_national_id,
      shape: 14,
    },
    {
      key: 'insurance_number',
      label: t('customers.identity.insurance'),
      value: revealed?.insurance_number ?? null,
      present: profile.customer.has_insurance_number,
      shape: 8,
    },
  ];

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('customers.identity.title')}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <dl className="grid gap-3 sm:grid-cols-2">
          {rows.map((row) => (
            <div key={row.key}>
              {/* THE LABEL AND THE VALUE ARE ONE UNIT AND SIT AT THE SAME EDGE. The digits keep
                  dir="ltr" so a number reads left to right, but an ltr <dd> inside an rtl cell
                  started at the far edge of the cell: at 1440 the label sat at the right of one
                  column and its dots at the left of the next, so the card read as four unlabelled
                  items and either masked number could be paired with either label. */}
              <dt className="text-xs text-ink-muted">{row.label}</dt>
              <dd className="mt-1 text-start font-mono text-sm">
                <span dir="ltr">
                  {revealed
                    ? (row.value ?? t('customers.identity.none'))
                    : row.present
                      ? '•'.repeat(row.shape)
                      : t('customers.identity.none')}
                </span>
              </dd>
            </div>
          ))}
        </dl>
        {withheld ? (
          <p className="text-sm text-ink-muted">{t('customers.identity.locked')}</p>
        ) : (
          <div className="flex flex-wrap items-center gap-3">
            {revealed ? (
              <Button type="button" variant="outline" size="sm" onClick={() => setRevealed(null)}>
                {t('customers.identity.hide')}
              </Button>
            ) : (
              <Button
                type="button"
                size="sm"
                disabled={reveal.isPending}
                onClick={() => reveal.mutate()}
              >
                {reveal.isPending
                  ? t('customers.identity.revealing')
                  : t('customers.identity.reveal')}
              </Button>
            )}
            <span className="text-xs text-ink-muted">{t('customers.identity.audited')}</span>
          </div>
        )}
        {refused ? (
          <p className="text-sm text-danger-ink">
            {t('customers.identity.denied')} {refused}
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}

// ------------------------------- clinical -------------------------------

function ClinicalSection({
  customerId,
  profile,
}: {
  customerId: string;
  profile: CustomerProfile;
}) {
  const canEdit = useAuth((s) => s.hasPermission('customers.edit'));
  const qc = useQueryClient();
  const [kind, setKind] = useState<'allergy' | 'condition'>('allergy');
  const [label, setLabel] = useState('');
  const [severity, setSeverity] = useState('');
  // THE FORM IS BEHIND AN AFFORDANCE, NOT UNDER THE EMPTY SENTENCE. With the form always open, a
  // customer with nothing recorded read as "لا حساسية مسجلة لهذا العميل" followed by a row of
  // inputs, which looks like an edit field for the thing that is not there.
  const [adding, setAdding] = useState(false);

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['customer-profile', customerId] });
  };

  const add = useMutation({
    mutationFn: () =>
      addClinicalFlag(customerId, {
        kind,
        label: label.trim(),
        severity: kind === 'allergy' && severity !== '' ? severity : null,
      }),
    onSuccess: () => {
      setLabel('');
      setSeverity('');
      invalidate();
      toast.success(t('customers.updated_ok'));
    },
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });

  const remove = useMutation({
    mutationFn: (flagId: string) => removeClinicalFlag(customerId, flagId),
    onSuccess: invalidate,
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('customers.profile.clinical')}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <FlagList
            title={t('customers.profile.allergies')}
            empty={t('customers.profile.no_allergies')}
            flags={profile.clinical.allergies}
            canEdit={canEdit}
            onRemove={(flagId) => remove.mutate(flagId)}
            showSeverity
          />
          <FlagList
            title={t('customers.profile.conditions')}
            empty={t('customers.profile.no_conditions')}
            flags={profile.clinical.conditions}
            canEdit={canEdit}
            onRemove={(flagId) => remove.mutate(flagId)}
          />
        </div>

        {canEdit && adding ? (
          <form
            className="flex flex-wrap items-end gap-2 border-t border-border pt-4"
            onSubmit={(e) => {
              e.preventDefault();
              if (label.trim()) add.mutate();
            }}
          >
            <div className="space-y-1">
              <label className="text-xs text-ink-muted" htmlFor="flag-kind">
                {t('customers.profile.flag_kind')}
              </label>
              <Select
                id="flag-kind"
                value={kind}
                onChange={(e) => setKind(e.target.value as 'allergy' | 'condition')}
              >
                <option value="allergy">{t('customers.profile.allergies')}</option>
                <option value="condition">{t('customers.profile.conditions')}</option>
              </Select>
            </div>
            <div className="min-w-40 flex-1 space-y-1">
              <label className="text-xs text-ink-muted" htmlFor="flag-label">
                {t('customers.profile.flag_label')}
              </label>
              <Input
                id="flag-label"
                value={label}
                onChange={(e) => setLabel(e.target.value)}
                maxLength={160}
                required
              />
            </div>
            {kind === 'allergy' ? (
              <div className="space-y-1">
                <label className="text-xs text-ink-muted" htmlFor="flag-severity">
                  {t('customers.profile.flag_severity')}
                </label>
                <Select
                  id="flag-severity"
                  value={severity}
                  onChange={(e) => setSeverity(e.target.value)}
                >
                  <option value="">{t('customers.profile.severity_none')}</option>
                  <option value="mild">{t('customers.profile.severity_mild')}</option>
                  <option value="moderate">{t('customers.profile.severity_moderate')}</option>
                  <option value="severe">{t('customers.profile.severity_severe')}</option>
                </Select>
              </div>
            ) : null}
            <Button type="submit" size="sm" disabled={!label.trim() || add.isPending}>
              {t('customers.profile.add_flag')}
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => {
                setAdding(false);
                setLabel('');
                setSeverity('');
              }}
            >
              {t('customers.profile.add_flag_cancel')}
            </Button>
          </form>
        ) : canEdit ? (
          <div className="border-t border-border pt-4">
            <Button type="button" variant="outline" size="sm" onClick={() => setAdding(true)}>
              {t('customers.profile.add_flag_open')}
            </Button>
          </div>
        ) : null}

        {profile.customer.notes ? (
          <div className="border-t border-border pt-4">
            <div className="text-xs text-ink-muted">{t('customers.profile.notes')}</div>
            <p className="text-sm text-ink">{profile.customer.notes}</p>
          </div>
        ) : (
          <p className="border-t border-border pt-4 text-xs text-ink-muted">
            {t('customers.profile.no_notes')}
          </p>
        )}
      </CardContent>
    </Card>
  );
}

function FlagList({
  title,
  empty,
  flags,
  canEdit,
  onRemove,
  showSeverity = false,
}: {
  title: string;
  empty: string;
  flags: CustomerClinicalFlag[];
  canEdit: boolean;
  onRemove: (id: string) => void;
  showSeverity?: boolean;
}) {
  return (
    <div className="space-y-2">
      <h3 className="text-sm font-semibold text-ink">{title}</h3>
      {flags.length === 0 ? (
        <p className="text-xs text-ink-muted">{empty}</p>
      ) : (
        <ul className="space-y-1">
          {flags.map((flag) => (
            <li key={flag.id} className="flex flex-wrap items-center gap-2 text-sm text-ink">
              <span>{flag.label}</span>
              {showSeverity && flag.severity ? (
                <Badge tone={flag.severity === 'severe' ? 'danger' : 'warning'}>
                  {enumLabel('clinical_flag_severity', flag.severity)}
                </Badge>
              ) : null}
              {canEdit ? (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => onRemove(flag.id)}
                  aria-label={`${t('customers.profile.remove_flag')} ${flag.label}`}
                >
                  {t('customers.profile.remove_flag')}
                </Button>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// ------------------------------- account -------------------------------

function AccountSection({ profile }: { profile: CustomerProfile }) {
  const a = profile.account;
  const canEdit = useAuth((s) => s.hasPermission('customers.edit'));
  const qc = useQueryClient();
  const [limit, setLimit] = useState(a.credit_limit ?? '');
  const save = useMutation({
    mutationFn: () =>
      setCreditLimit(profile.customer.id, limit.trim() === '' ? null : limit.trim()),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['customer-profile', profile.customer.id] });
      toast.success(t('customers.updated_ok'));
    },
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });
  const currency = profile.invoices[0]?.currency_code ?? 'EGP';
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('customers.profile.account')}</CardTitle>
      </CardHeader>
      <CardContent>
        {/* FOUR FIGURES IN TWO COLUMNS AT 768. At four columns a 768 viewport broke «البيع الآجل
            غير مسموح لهذا العميل» across two lines under a heading whose value is a dash. */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Figure label={t('customers.profile.balance')} value={formatMoney(a.balance, currency)} />
          <Figure
            label={t('customers.profile.credit_limit')}
            value={
              a.credit_limit
                ? formatMoney(a.credit_limit, currency)
                : t('customers.profile.no_credit')
            }
          />
          <Figure
            label={t('customers.profile.available')}
            value={a.available_credit ? formatMoney(a.available_credit, currency) : '—'}
          />
          <Figure
            label={t('customers.profile.store_credit')}
            value={formatMoney(a.store_credit_balance, currency)}
          />
        </div>
        {/* THE CREDIT LIMIT IS SET WHERE IT IS READ. The route existed and no screen reached
            it, so the only way to grant credit was an API call. */}
        {canEdit ? (
          <form
            className="mt-4 flex flex-wrap items-end gap-2 border-t border-border pt-4"
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate();
            }}
          >
            <div className="space-y-1">
              <label className="text-xs text-ink-muted" htmlFor="credit-limit">
                {t('customers.profile.credit_limit_edit')}
              </label>
              <Input
                id="credit-limit"
                className="w-32"
                inputMode="decimal"
                value={limit}
                onChange={(e) => setLimit(e.target.value)}
              />
            </div>
            <Button type="submit" size="sm" variant="outline" disabled={save.isPending}>
              {t('customers.save')}
            </Button>
          </form>
        ) : null}
      </CardContent>
    </Card>
  );
}

function Figure({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="text-xs text-ink-muted">{label}</div>
      <div className="tabular-nums text-sm font-medium text-ink">{value}</div>
    </div>
  );
}

// ------------------------------- purchases -------------------------------

function InvoiceLines({ invoice }: { invoice: CustomerProfile['invoices'][number] }) {
  return (
    <DataTable
      stickyHeader={false}
      rows={invoice.lines}
      rowKey={(line, index) => `${invoice.id}-${index}`}
      caption={`${invoice.invoice_number} - ${t('customers.profile.purchases')}`}
      columns={[
        {
          key: 'medicine',
          header: t('customers.profile.medicine'),
          cell: (line) => (
            <span className="text-ink">
              {line.name}
              <span className="block text-xs text-ink-muted sm:hidden">
                {t('customers.profile.qty')} {line.quantity} {line.unit}
              </span>
            </span>
          ),
        },
        {
          key: 'qty',
          header: t('customers.profile.qty'),
          hideOnPhone: true,
          cellClassName: 'tabular-nums text-ink-muted',
          cell: (line) => `${line.quantity} ${line.unit}`,
        },
        {
          key: 'total',
          header: t('customers.profile.line_total'),
          align: 'end',
          cellClassName: 'tabular-nums text-ink',
          cell: (line) => formatMoney(line.line_total, invoice.currency_code),
        },
      ]}
    />
  );
}

function PurchasesSection({ profile }: { profile: CustomerProfile }) {
  // THE WIDTH IS THE FACT, NOT THE STYLE. Fourteen stacked rows at 1440 put the invoice number and
  // the date against one edge and the amount and status against the other, with about a thousand
  // pixels of nothing between them: a list that has given up on the width it was given. Above `sm`
  // the same facts are a table, and the rows below `sm` - where a stacked card is the right shape -
  // are untouched. Selecting a row is how the lines stay reachable at both sizes; the first invoice
  // is open so the panel is never an empty box waiting for a click.
  const [openId, setOpenId] = useState<string | null>(profile.invoices[0]?.id ?? null);
  const open =
    profile.invoices.find((invoice) => invoice.id === openId) ?? profile.invoices[0] ?? null;

  return (
    <Card>
      <CardHeader>
        <CardTitle>
          {t('customers.profile.purchases')}{' '}
          <span className="text-ink-muted">({profile.invoices.length})</span>
        </CardTitle>
      </CardHeader>
      <CardContent>
        {profile.invoices.length === 0 ? (
          <EmptyState compact title={t('customers.profile.no_purchases')} />
        ) : (
          <>
            <div className="hidden sm:block">
              <DataTable
                stickyHeader={false}
                rows={profile.invoices}
                rowKey={(invoice) => invoice.id}
                caption={t('customers.profile.purchases')}
                columns={[
                  {
                    key: 'number',
                    header: t('customers.profile.col_invoice'),
                    cell: (invoice) => (
                      <span className="font-mono text-ink">{invoice.invoice_number}</span>
                    ),
                  },
                  {
                    key: 'date',
                    header: t('customers.profile.col_date'),
                    cell: (invoice) => (
                      <span className="text-xs text-ink-faint">
                        {formatDate(invoice.created_at)}
                      </span>
                    ),
                  },
                  {
                    key: 'amount',
                    header: t('customers.profile.col_amount'),
                    align: 'end',
                    cellClassName: 'tabular-nums text-ink',
                    cell: (invoice) => formatMoney(invoice.total, invoice.currency_code),
                  },
                  {
                    key: 'status',
                    header: t('customers.profile.col_status'),
                    align: 'end',
                    // THE API ANSWERS IN ENGLISH CODES; THE SCREEN SPEAKS ARABIC. An untranslated
                    // "completed" in an Arabic invoice row reads as a bug in the program.
                    cell: (invoice) => (
                      <Badge tone="neutral">{enumLabel('invoice_status', invoice.status)}</Badge>
                    ),
                  },
                ]}
                rowClassName={(invoice) => (invoice.id === open?.id ? 'bg-surface-2' : '')}
                onRowActivate={(invoice) => setOpenId(invoice.id)}
                rowLabel={(invoice) => invoice.invoice_number}
              />
              {open ? (
                <div className="mt-4">
                  <div className="mb-2 text-xs text-ink-muted">
                    {t('customers.profile.lines_of')} ·{' '}
                    <span className="font-mono">{open.invoice_number}</span>
                  </div>
                  <InvoiceLines invoice={open} />
                </div>
              ) : null}
            </div>

            <ul className="space-y-2 sm:hidden">
              {profile.invoices.map((invoice) => (
                <li key={invoice.id}>
                  <details className="rounded border border-border p-3">
                    <summary className="flex cursor-pointer flex-wrap items-center gap-2 text-sm text-ink">
                      <span className="font-mono text-ink-muted">{invoice.invoice_number}</span>
                      <span className="text-xs text-ink-faint">
                        {formatDate(invoice.created_at)}
                      </span>
                      <span className="tabular-nums font-medium">
                        {formatMoney(invoice.total, invoice.currency_code)}
                      </span>
                      <Badge tone="neutral">{enumLabel('invoice_status', invoice.status)}</Badge>
                    </summary>
                    <div className="mt-3">
                      <InvoiceLines invoice={invoice} />
                    </div>
                  </details>
                </li>
              ))}
            </ul>
          </>
        )}
      </CardContent>
    </Card>
  );
}

// ----------------------------- prescriptions -----------------------------

function PrescriptionsSection({ profile }: { profile: CustomerProfile }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          {t('customers.profile.prescriptions')}{' '}
          <span className="text-ink-muted">({profile.prescriptions.length})</span>
        </CardTitle>
      </CardHeader>
      <CardContent>
        {profile.prescriptions.length === 0 ? (
          <EmptyState compact title={t('customers.profile.no_prescriptions')} />
        ) : (
          <ul className="space-y-3">
            {profile.prescriptions.map((rx) => (
              <li key={rx.id} className="rounded border border-border p-3">
                <div className="flex flex-wrap items-center gap-2 text-sm text-ink">
                  <span className="font-mono text-ink-muted">{rx.reference}</span>
                  <span className="text-xs text-ink-faint">
                    {formatDate(rx.prescription_date)} · {rx.doctor_name}
                  </span>
                  {/* THE API ANSWERS IN ENGLISH CODES; THE SCREEN SPEAKS ARABIC. The invoice
                      status taught this once; the prescription status is the same defect. */}
                  <Badge tone={rx.status === 'fulfilled' ? 'success' : 'warning'}>
                    {enumLabel('customer_rx_status', rx.status)}
                  </Badge>
                </div>
                <DataTable
                  className="mt-2"
                  stickyHeader={false}
                  rows={rx.items}
                  rowKey={(item, index) => `${rx.id}-${index}`}
                  caption={`${rx.reference} - ${t('customers.profile.prescriptions')}`}
                  columns={[
                    {
                      key: 'medicine',
                      header: t('customers.profile.medicine'),
                      cell: (item) => <span className="text-ink">{item.name}</span>,
                    },
                    {
                      key: 'prescribed',
                      header: t('customers.profile.prescribed'),
                      cellClassName: 'tabular-nums text-ink-muted',
                      cell: (item) => item.prescribed,
                    },
                    {
                      key: 'dispensed',
                      header: t('customers.profile.dispensed'),
                      cellClassName: 'tabular-nums',
                      // A BADGE DOES NOT FIT A 390 COLUMN. "لا يوجد" wrapped to two lines inside a
                      // column three characters wide, which reads as broken text. The heading
                      // already says "المصروف"; an em dash says "none" without wrapping.
                      cell: (item) =>
                        item.is_dispensed ? (
                          <span className="text-ink">{item.dispensed_smallest}</span>
                        ) : (
                          <span
                            className="text-ink-muted"
                            aria-label={t('customers.profile.never')}
                          >
                            —
                          </span>
                        ),
                    },
                  ]}
                />
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

// -------------------------------- returns --------------------------------

function ReturnsSection({ profile }: { profile: CustomerProfile }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          {t('customers.profile.returns')}{' '}
          <span className="text-ink-muted">({profile.returns.length})</span>
        </CardTitle>
      </CardHeader>
      <CardContent>
        {profile.returns.length === 0 ? (
          <EmptyState compact title={t('customers.profile.no_returns')} />
        ) : (
          <ul className="space-y-3">
            {profile.returns.map((ret) => (
              <li key={ret.id} className="rounded border border-border p-3">
                <div className="flex flex-wrap items-center gap-2 text-sm text-ink">
                  <span className="font-mono text-ink-muted">{ret.return_number}</span>
                  <span className="text-xs text-ink-faint">{formatDate(ret.created_at)}</span>
                  <span className="tabular-nums font-medium">
                    {formatMoney(ret.total, ret.currency_code)}
                  </span>
                  <span className="text-xs text-ink-muted">{ret.invoice_number}</span>
                </div>
                {ret.reason ? <p className="mt-1 text-xs text-ink-muted">{ret.reason}</p> : null}
                <ul className="mt-2 space-y-1 text-sm text-ink">
                  {ret.lines.map((line, index) => (
                    <li key={`${ret.id}-${index}`} className="flex justify-between gap-2">
                      <span>{line.name}</span>
                      <span className="tabular-nums text-ink-muted">
                        {line.quantity} · {formatMoney(line.line_total, ret.currency_code)}
                      </span>
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

// -------------------------------- ledger --------------------------------

function LedgerSection({ profile }: { profile: CustomerProfile }) {
  const rows = profile.ledger;
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          {t('customers.profile.ledger')} <span className="text-ink-muted">({rows.length})</span>
        </CardTitle>
      </CardHeader>
      <CardContent>
        {rows.length === 0 ? (
          <EmptyState compact title={t('customers.profile.no_ledger')} />
        ) : (
          <table className="w-full text-sm">
            <tbody>
              {rows.map((entry, index) => (
                <tr key={`${entry.created_at}-${index}`} className="border-b border-border/60">
                  <td className="p-2 text-ink">
                    {enumLabel('customer_ledger_entry', entry.entry_type)}
                  </td>
                  <td className="p-2 tabular-nums font-medium text-ink">
                    {formatMoney(entry.amount, 'EGP')}
                  </td>
                  <td className="p-2 text-xs text-ink-faint">{formatDate(entry.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </CardContent>
    </Card>
  );
}

// -------------------------------- loyalty --------------------------------

// A MOVEMENT WITH A REFERENCE IS NOT A MOVEMENT WITH NO REASON. Earning points on a sale writes
// `reason: NULL` on purpose - the invoice is the reason, and it is held in `reference_id`, not
// copied into a free-text column where it could drift from the invoice it names. The ledger used to
// render that as «-», which reads as "the ledger does not know what this was". It does: it knows
// the invoice. Only a movement with neither a reason nor a resolvable reference gets a dash.
function loyaltyReason(
  tx: CustomerProfile['loyalty']['transactions'][number],
  invoiceNumbers: Map<string, string>,
): ReactNode {
  if (tx.reason) return tx.reason;
  if (tx.reference_type === 'invoice' && tx.reference_id) {
    const number = invoiceNumbers.get(tx.reference_id);
    // THE NUMBER IS THE FACT, NOT THE SENTENCE. «من فاتورة INV-20261222-0009» is 34 characters that
    // have to share a 390px row with a badge, a delta and a date, and it broke mid-number across
    // three lines - so the three earning rows stood three times as tall as the two above them and
    // the ledger read as ragged. The identifier stands alone, unbroken, and the row keeps one line.
    return number ? (
      <span className="whitespace-nowrap font-mono text-xs">{number}</span>
    ) : (
      t('customers.profile.from_invoice_plain')
    );
  }
  if (tx.reference_type === 'return') return t('customers.profile.from_return');
  return '—';
}

function LoyaltySection({ profile }: { profile: CustomerProfile }) {
  const rows = profile.loyalty.transactions;
  const invoiceNumbers = new Map(
    profile.invoices.map((invoice) => [invoice.id, invoice.invoice_number]),
  );
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('customers.profile.loyalty')}</CardTitle>
      </CardHeader>
      <CardContent>
        {rows.length === 0 ? (
          <EmptyState compact title={t('customers.profile.no_loyalty')} />
        ) : (
          <table className="w-full text-sm">
            <tbody>
              {rows.map((tx) => (
                <tr key={tx.id} className="border-b border-border/60">
                  {/* TIGHTER CELLS ON A PHONE. Four columns - badge, points, reference, date - with two
                      of them unbreakable do not fit a 390px card at the desktop padding; the date ran
                      off the card's edge. The padding gives way on the phone and comes back above
                      `sm`, rather than any of the four facts giving way. */}
                  <td className="px-1 py-2 sm:px-2">
                    <Badge
                      tone={
                        tx.txn_type === 'return_reversal'
                          ? 'warning'
                          : tx.points_delta > 0
                            ? 'success'
                            : 'neutral'
                      }
                    >
                      {enumLabel('customer_points_txn', tx.txn_type)}
                    </Badge>
                  </td>
                  <td className="px-1 py-2 tabular-nums font-medium text-ink sm:px-2">
                    {tx.points_delta > 0 ? `+${tx.points_delta}` : tx.points_delta}
                  </td>
                  <td className="px-1 py-2 text-ink-muted sm:px-2">
                    {loyaltyReason(tx, invoiceNumbers)}
                  </td>
                  <td className="px-1 py-2 text-xs text-ink-faint whitespace-nowrap sm:px-2">
                    {formatDate(tx.created_at)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </CardContent>
    </Card>
  );
}
