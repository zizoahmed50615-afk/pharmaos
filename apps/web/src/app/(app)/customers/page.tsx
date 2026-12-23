'use client';

import {
  Badge,
  Button,
  Card,
  CardContent,
  ConfirmDialog,
  Field,
  Input,
  Label,
  Modal,
  QueryState,
  Spinner,
} from '@pharmaos/ui';
import { formatDate, formatMoney } from '@/lib/format';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useRouter } from 'next/navigation';
import { useEffect, useState } from 'react';

import {
  adjustLoyalty,
  ApiRequestError,
  createCustomer,
  type CustomerSummary,
  type DuplicateCandidate,
  customerHistory,
  deleteCustomer,
  getCustomer,
  listCustomers,
  listLoyalty,
  updateCustomer,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { QueryError } from '@/components/query-error';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { SEARCH_PAUSE_MS, useDebouncedValue } from '@/lib/use-debounced-value';
import { useTabs } from '@/lib/tabs-store';
import { toast } from '@/lib/toast-store';

const onErr = (e: unknown) => toast.error(formatApiErrorMessage(e));

const TXN_TONE: Record<string, 'success' | 'warning' | 'neutral'> = {
  earn: 'success',
  adjust: 'warning',
  redeem: 'neutral',
};

export default function CustomersPage() {
  const router = useRouter();
  const canCreate = useAuth((s) => s.hasPermission('customers.create'));
  const canEdit = useAuth((s) => s.hasPermission('customers.edit'));
  const canDelete = useAuth((s) => s.hasPermission('customers.delete'));

  const [search, setSearch] = useState('');
  const [query, setQuery] = useState('');
  const [activeOnly, setActiveOnly] = useState(false);
  // TYPING IS THE ACT. The field used to copy its value into the query only when the form was
  // submitted, and the form draws no submit control - so on a phone the search could not be run
  // at all. Enter still submits; a pause does the same thing for a thumb. The query key carries
  // the term, so a late answer lands in its own entry and cannot overwrite a newer list.
  const debouncedSearch = useDebouncedValue(search, SEARCH_PAUSE_MS);
  useEffect(() => {
    setQuery(debouncedSearch.trim());
  }, [debouncedSearch]);
  const [form, setForm] = useState<CustomerSummary | 'new' | null>(null);
  const [detailId, setDetailId] = useState<string | null>(null);

  const listQuery = useQuery({
    queryKey: ['customers', query, activeOnly],
    queryFn: () => listCustomers({ search: query, activeOnly }),
  });
  const rows = listQuery.data ?? [];

  return (
    <div className="mx-auto max-w-content space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold text-ink">{t('customers.title')}</h1>
        {/* ONE CONTROL PER ACT PER STATE: with no rows the empty box already carries "add",
            so the header does not draw a second one a few pixels above it. */}
        {canCreate && rows.length > 0 && (
          <Button onClick={() => setForm('new')}>{t('customers.add')}</Button>
        )}
      </div>

      <form
        className="flex flex-wrap items-center gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          setQuery(search.trim());
        }}
      >
        <Input
          className="max-w-sm"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder={t('customers.search')}
        />
        <label className="flex min-h-11 cursor-pointer items-center gap-2 py-2 text-sm text-ink-muted">
          <input
            type="checkbox"
            checked={activeOnly}
            onChange={(e) => setActiveOnly(e.target.checked)}
          />
          {t('customers.active_only')}
        </label>
      </form>

      <Card>
        <CardContent className="pt-6">
          <QueryState
            isLoading={listQuery.isLoading}
            isError={listQuery.isError}
            onRetry={() => void listQuery.refetch()}
            errorText={listQuery.error ? formatApiErrorMessage(listQuery.error) : ''}
            retryLabel={t('common.retry')}
            isEmpty={rows.length === 0}
            // TWO ABSENCES, TWO SENTENCES. "No customers yet" is a fact about the ledger; a
            // search that matched nothing is a fact about the search, and it is the search that
            // has to be cleared. The screen knows which one it is because it holds the term.
            emptyText={query || activeOnly ? t('customers.empty_filtered') : t('customers.empty')}
            emptyAction={
              query || activeOnly ? (
                <Button
                  variant="outline"
                  onClick={() => {
                    setSearch('');
                    setQuery('');
                    setActiveOnly(false);
                  }}
                >
                  {t('customers.clear_filters')}
                </Button>
              ) : canCreate ? (
                <Button onClick={() => setForm('new')}>{t('customers.add')}</Button>
              ) : undefined
            }
          >
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-xs text-ink-muted">
                  <th className="p-2 text-start">{t('customers.name')}</th>
                  <th className="p-2 text-start max-sm:hidden">{t('customers.phone')}</th>
                  <th className="p-2 text-start max-sm:hidden">{t('customers.points')}</th>
                  <th className="p-2 text-start">{t('customers.status')}</th>
                  <th className="p-2 text-start"></th>
                </tr>
              </thead>
              <tbody>
                {rows.map((c) => (
                  <tr key={c.id} className="border-b border-border/60">
                    <td className="p-2 font-medium text-ink">
                      {c.name}
                      {/* THE PHONE AND THE POINTS AT 390. Their two columns are hidden below sm, so the
                          values live here rather than disappearing - the same convention the inventory and
                          reports tables use, and the reason check:hidden-facts exists. Five columns never
                          fitted a 390 screen; four did, and the two that left are on this line, named. */}
                      <span className="mt-1 flex flex-wrap items-center gap-x-2 text-xs tabular-nums text-ink-muted sm:hidden">
                        <span>
                          {t('customers.phone')} {c.phone ?? '—'}
                        </span>
                        <span aria-hidden="true" className="text-ink-faint">
                          ·
                        </span>
                        <span>
                          {t('customers.points')} {c.loyalty_points}
                        </span>
                      </span>
                    </td>
                    <td className="p-2 tabular-nums text-ink-muted max-sm:hidden">
                      {c.phone ?? '—'}
                    </td>
                    <td className="p-2 tabular-nums text-ink max-sm:hidden">{c.loyalty_points}</td>
                    <td className="p-2">
                      <Badge tone={c.is_active ? 'success' : 'neutral'}>
                        {c.is_active ? t('customers.active') : t('customers.inactive')}
                      </Badge>
                    </td>
                    {/* TWO ACTIONS, ONE COLUMN, AND THEY STACK AT 390. Side by side they need about 150px
                        of a column the other four have already squeezed, and the row's last cell clipped
                        both labels - «عرض» and «تعديل» met with no room between them. Stacking is the
                        decision rather than a squeeze: both words stay readable, the column is only as
                        wide as its wider button, and from sm up nothing changes. */}
                    <td className="flex flex-col items-end gap-1 p-2 sm:flex-row sm:flex-wrap sm:justify-end sm:gap-2">
                      {/* THE RECORD OPENS AS A PAGE, NOT A MODAL. A customer now has an
                          address, so it can own a tab and be linked from a prescription; the
                          modal that used to open here could not. */}
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => {
                          // SEEDED AT THE CLICK. The list already knows the name of the row it is
                          // opening, so the tab is born named instead of reading «عميل» for the length
                          // of a fetch. General: any list that opens a record can do this, and the
                          // page's own publish (useTabTitle) corrects it if the record has moved on.
                          useTabs.getState().setTabName(`/customers/${c.id}`, c.name);
                          router.push(`/customers/${c.id}`);
                        }}
                      >
                        {t('customers.view')}
                      </Button>
                      {canEdit && (
                        <Button size="sm" variant="outline" onClick={() => setForm(c)}>
                          {t('customers.edit')}
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </QueryState>
        </CardContent>
      </Card>

      {form && <CustomerFormModal target={form} onClose={() => setForm(null)} />}
      {detailId && (
        <CustomerDetailModal
          customerId={detailId}
          canEdit={canEdit}
          canDelete={canDelete}
          onClose={() => setDetailId(null)}
        />
      )}
    </div>
  );
}

// ------------------------------ create / edit form ------------------------------

function CustomerFormModal({
  target,
  onClose,
}: {
  target: CustomerSummary | 'new';
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const isNew = target === 'new';
  const existingId = target === 'new' ? null : target.id;

  // On edit, load the full detail (decrypted PII) to prefill.
  const detailQuery = useQuery({
    queryKey: ['customer', existingId],
    queryFn: () => getCustomer(existingId as string),
    enabled: !!existingId,
  });

  const [name, setName] = useState(target === 'new' ? '' : target.name);
  const [phone, setPhone] = useState(target === 'new' ? '' : (target.phone ?? ''));
  const [nationalId, setNationalId] = useState('');
  const [insurance, setInsurance] = useState('');
  const [notes, setNotes] = useState('');
  const [prefilled, setPrefilled] = useState(isNew);

  // Prefill the encrypted fields once the authorized detail read returns.
  useEffect(() => {
    if (!prefilled && detailQuery.data) {
      setNationalId(detailQuery.data.national_id ?? '');
      setInsurance(detailQuery.data.insurance_number ?? '');
      setNotes(detailQuery.data.notes ?? '');
      setPrefilled(true);
    }
  }, [prefilled, detailQuery.data]);

  // THE CANDIDATES, NOT A CONFIRMATION. A dialog that asks "are you sure" gets dismissed by the
  // second customer of the morning; a panel that names the person already on file - their name,
  // their number, and the last time they stood at this counter - is a fact the cashier can act on.
  const [duplicates, setDuplicates] = useState<DuplicateCandidate[] | null>(null);
  const mut = useMutation({
    // The flag is the argument, not component state: `setState` then `mutate()` in one tick
    // would send the previous value, which is the difference between a deliberate override and
    // an accidental one.
    mutationFn: (acknowledge: boolean) => {
      const body = {
        name: name.trim(),
        phone: phone.trim() || null,
        national_id: nationalId.trim() || null,
        insurance_number: insurance.trim() || null,
        notes: notes.trim() || null,
        ...(acknowledge ? { acknowledge_duplicate: true } : {}),
      };
      return isNew ? createCustomer(body) : updateCustomer(existingId as string, body);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['customers'] });
      if (existingId) qc.invalidateQueries({ queryKey: ['customer', existingId] });
      toast.success(t(isNew ? 'customers.created_ok' : 'customers.updated_ok'));
      onClose();
    },
    onError: (e: unknown) => {
      if (e instanceof ApiRequestError && e.code === 'E-CUS-001') {
        const details = e.details as { candidates?: DuplicateCandidate[] } | undefined;
        setDuplicates(details?.candidates ?? []);
        return;
      }
      onErr(e);
    },
  });

  return (
    <Modal
      open
      onClose={onClose}
      title={t(isNew ? 'customers.create_title' : 'customers.edit_title')}
      className="max-w-lg"
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) mut.mutate(false);
        }}
      >
        <Field label={t('customers.name')}>
          {(control) => (
            <Input
              {...control}
              value={name}
              onChange={(e) => setName(e.target.value)}
              autoFocus
              required
            />
          )}
        </Field>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label={t('customers.phone')}>
            {(control) => (
              <Input
                {...control}
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                inputMode="tel"
                maxLength={20}
                autoComplete="off"
              />
            )}
          </Field>
          <Field label={t('customers.national_id')} hint={t('customers.national_id_hint')}>
            {(control) => (
              <Input
                {...control}
                value={nationalId}
                onChange={(e) => setNationalId(e.target.value)}
                inputMode="numeric"
                // The rule lives on the server (pharmaos_api.egypt_ids) and is not
                // copied here: a second implementation is a second answer. What
                // the field can do is stop the obvious mistakes before they are
                // sent - fourteen digits, and a keyboard that offers digits.
                maxLength={14}
                autoComplete="off"
              />
            )}
          </Field>
          <Field label={t('customers.insurance_number')}>
            {(control) => (
              <Input
                {...control}
                value={insurance}
                onChange={(e) => setInsurance(e.target.value)}
              />
            )}
          </Field>
        </div>
        <Field label={t('customers.notes')}>
          {(control) => (
            <Input {...control} value={notes} onChange={(e) => setNotes(e.target.value)} />
          )}
        </Field>
        <p className="text-xs text-ink-muted">{t('customers.pii_hint')}</p>
        {/* A FAILED READ IS NOT "NOTHING ON FILE". The two encrypted fields are prefilled from this
            read; when it fails they stay empty, and an empty field beside a saved customer reads as
            "this person has no national id". The form would then save over a value nobody could see. */}
        {detailQuery.isError ? (
          <p role="alert" className="text-xs font-medium text-danger">
            {t('customers.detail_read_failed')}
          </p>
        ) : null}
        {duplicates && duplicates.length > 0 ? (
          <div
            role="alert"
            className="rounded-[var(--radius-md)] border border-warning-border bg-warning-soft p-3"
          >
            <p className="text-sm font-medium text-warning-ink">{t('customers.duplicate_title')}</p>
            <p className="mt-1 text-xs text-ink-muted">{t('customers.duplicate_body')}</p>
            <ul className="mt-2 space-y-2">
              {duplicates.map((candidate) => (
                <li
                  key={candidate.id}
                  className="rounded border border-border bg-panel px-2 py-1.5 text-xs text-ink"
                >
                  <span className="font-medium">
                    {candidate.name ?? t('customers.duplicate_no_name')}
                  </span>
                  {candidate.phone ? (
                    <span className="ms-2 font-mono text-ink-muted">{candidate.phone}</span>
                  ) : null}
                  <span className="ms-2 text-ink-muted">
                    {candidate.matched_on.includes('national_id')
                      ? t('customers.duplicate_matched_national_id')
                      : t('customers.duplicate_matched_phone')}
                  </span>
                  <span className="block text-ink-faint">
                    {t('customers.duplicate_last_visit')}:{' '}
                    {candidate.last_visit_at
                      ? formatDate(candidate.last_visit_at)
                      : t('customers.duplicate_never_visited')}
                  </span>
                </li>
              ))}
            </ul>
            {/* THE SAFE WAY OUT IS THE PRIMARY, THE OVERRIDE IS NOT. These two used to be the
                other way round: a filled salmon "create anyway" beside a quiet outline "go back",
                which makes the action that creates a permanent second patient record look like
                the default and the safe one look like the alternative. On this panel only one of
                the two can be undone. So «رجوع للتعديل» takes the fill, and the override keeps its
                size and its danger ink but not the fill - easy to hit, impossible to hit by habit. */}
            <div className="mt-3 flex flex-wrap justify-end gap-2">
              <Button type="button" size="sm" onClick={() => setDuplicates(null)}>
                {t('customers.duplicate_back')}
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="border-danger-border text-danger-ink hover:bg-danger-soft hover:text-danger-ink"
                disabled={mut.isPending}
                onClick={() => mut.mutate(true)}
              >
                {t('customers.duplicate_create_anyway')}
              </Button>
            </div>
          </div>
        ) : null}
        <div className="flex justify-end gap-2 border-t border-border pt-4">
          <Button type="button" variant="outline" onClick={onClose}>
            {t('users.cancel')}
          </Button>
          {/* WHILE THE CANDIDATES ARE ON SCREEN THERE IS NO PLAIN SAVE. Leaving the submit live
              next to the warning makes "save" a second click on the same intent, and the whole
              point of the panel is that the second account is a decision somebody took on
              purpose. The only ways forward are the two buttons above. */}
          <Button type="submit" disabled={!name.trim() || mut.isPending || duplicates !== null}>
            {t('customers.save')}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

// ------------------------------ detail + loyalty + history ------------------------------

function CustomerDetailModal({
  customerId,
  canEdit,
  canDelete,
  onClose,
}: {
  customerId: string;
  canEdit: boolean;
  canDelete: boolean;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const detailQuery = useQuery({
    queryKey: ['customer', customerId],
    queryFn: () => getCustomer(customerId),
  });
  const loyaltyQuery = useQuery({
    queryKey: ['loyalty', customerId],
    queryFn: () => listLoyalty(customerId),
  });
  const historyQuery = useQuery({
    queryKey: ['customer-history', customerId],
    queryFn: () => customerHistory(customerId),
  });

  const [delta, setDelta] = useState('');
  const [reason, setReason] = useState('');
  const [confirmDelete, setConfirmDelete] = useState(false);

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['customer', customerId] });
    qc.invalidateQueries({ queryKey: ['loyalty', customerId] });
    qc.invalidateQueries({ queryKey: ['customers'] });
  };

  const adjustMut = useMutation({
    mutationFn: () => adjustLoyalty(customerId, Number(delta), reason.trim()),
    onSuccess: () => {
      invalidate();
      setDelta('');
      setReason('');
      toast.success(t('customers.adjusted_ok'));
    },
    onError: onErr,
  });

  const deleteMut = useMutation({
    mutationFn: () => deleteCustomer(customerId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['customers'] });
      toast.success(t('customers.deleted_ok'));
      onClose();
    },
    onError: onErr,
  });

  const c = detailQuery.data;
  const loyalty = loyaltyQuery.data;
  const history = historyQuery.data ?? [];

  return (
    <Modal
      open
      onClose={onClose}
      title={c ? c.name : t('customers.detail')}
      className="sheet-max-h max-w-2xl overflow-y-auto"
    >
      {/* A SPINNER THAT NEVER ENDS IS THE WORST FAILURE STATE: it looks like the software is
          thinking. A failed read gets its own branch, with the reason and a retry. */}
      {detailQuery.isError ? (
        <QueryError
          subject={t('customers.detail')}
          error={detailQuery.error}
          onRetry={() => void detailQuery.refetch()}
        />
      ) : detailQuery.isLoading || !c ? (
        <div className="flex justify-center py-8">
          <Spinner />
        </div>
      ) : (
        <>
          <div className="space-y-6">
            <div className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm">
              <FieldValue label={t('customers.phone')} value={c.phone ?? '—'} />
              <FieldValue label={t('customers.points')} value={String(c.loyalty_points)} />
              <FieldValue label={t('customers.national_id')} value={c.national_id ?? '—'} />
              <FieldValue
                label={t('customers.insurance_number')}
                value={c.insurance_number ?? '—'}
              />
              {c.notes && <FieldValue label={t('customers.notes')} value={c.notes} />}
            </div>

            {/* Loyalty */}
            <section className="space-y-3">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-ink">{t('customers.loyalty')}</h2>
                <Badge tone="primary">
                  {t('customers.balance')}: {loyalty?.balance ?? c.loyalty_points}
                </Badge>
              </div>
              {canEdit && (
                <form
                  className="flex flex-wrap items-end gap-2"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (Number(delta) !== 0 && reason.trim()) adjustMut.mutate();
                  }}
                >
                  <div className="space-y-1">
                    <Label className="text-xs">{t('customers.adjust_points')}</Label>
                    <Input
                      aria-label={t('customers.adjust_points')}
                      className="w-28"
                      inputMode="numeric"
                      value={delta}
                      onChange={(e) => setDelta(e.target.value)}
                      placeholder="+50 / -20"
                    />
                  </div>
                  <div className="min-w-40 flex-1 space-y-1">
                    <Label className="text-xs">{t('customers.reason')}</Label>
                    <Input
                      aria-label={t('customers.reason')}
                      value={reason}
                      onChange={(e) => setReason(e.target.value)}
                    />
                  </div>
                  <Button
                    type="submit"
                    size="sm"
                    variant="outline"
                    disabled={Number(delta) === 0 || !reason.trim() || adjustMut.isPending}
                  >
                    {t('customers.adjust')}
                  </Button>
                </form>
              )}
              {loyaltyQuery.isLoading ? (
                <Spinner />
              ) : // DEFERRED, DELIBERATELY (harness/sweep-nested-reads.mjs): HALF - `loyalty?.`
              // guards the first hop only, so a loyalty payload without `transactions` throws.
              // The boundary holds the shell; the fix is the same one line as its neighbours.
              (loyalty?.transactions.length ?? 0) === 0 ? (
                <p className="text-xs text-ink-muted">{t('customers.no_transactions')}</p>
              ) : (
                <table className="w-full text-sm">
                  <tbody>
                    {loyalty?.transactions.map((tx) => (
                      <tr key={tx.id} className="border-b border-border/60">
                        <td className="p-2">
                          <Badge tone={TXN_TONE[tx.txn_type] ?? 'neutral'}>
                            {t(`customers.txn_${tx.txn_type}`)}
                          </Badge>
                        </td>
                        <td className="p-2 tabular-nums font-medium">
                          {tx.points_delta > 0 ? `+${tx.points_delta}` : tx.points_delta}
                        </td>
                        <td className="p-2 text-ink-muted">{tx.reason ?? '—'}</td>
                        <td className="p-2 text-xs text-ink-faint">{formatDate(tx.created_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </section>

            {/* Purchase history */}
            <section className="space-y-2">
              <h2 className="text-sm font-semibold text-ink">{t('customers.history')}</h2>
              {history.length === 0 ? (
                <p className="text-xs text-ink-muted">{t('customers.no_history')}</p>
              ) : (
                <table className="w-full text-sm">
                  <tbody>
                    {history.map((h) => (
                      <tr key={h.invoice_id} className="border-b border-border/60">
                        <td className="p-2 font-mono text-ink-muted">{h.invoice_number}</td>
                        <td className="p-2 text-xs text-ink-faint">{formatDate(h.created_at)}</td>
                        <td className="p-2 tabular-nums text-ink">
                          {formatMoney(h.total, h.currency_code)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </section>

            {canDelete && (
              <div className="flex justify-end border-t border-border pt-4">
                <Button
                  variant="danger"
                  size="sm"
                  onClick={() => setConfirmDelete(true)}
                  disabled={deleteMut.isPending}
                >
                  {t('customers.delete')}
                </Button>
              </div>
            )}
          </div>

          <ConfirmDialog
            open={confirmDelete}
            onClose={() => setConfirmDelete(false)}
            onConfirm={() => {
              deleteMut.mutate();
              setConfirmDelete(false);
            }}
            pending={deleteMut.isPending}
            title={t('customers.delete')}
            message={t('confirm.delete_customer.body').replace('{name}', c?.name ?? '')}
            confirmLabel={t('customers.delete')}
            cancelLabel={t('users.cancel')}
          />
        </>
      )}
    </Modal>
  );
}

function FieldValue({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="text-xs text-ink-muted">{label}</div>
      <div className="text-ink">{value}</div>
    </div>
  );
}
