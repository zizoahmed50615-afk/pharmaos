'use client';

import {
  Badge,
  Button,
  Card,
  CardContent,
  Input,
  Label,
  Modal,
  QueryState,
  Select,
  Spinner,
} from '@pharmaos/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';

import {
  collectDebt,
  type Debtor,
  getCustomerLedger,
  getStoreCredit,
  listCustomers,
  listDebtors,
  listInventoryBranches,
  setCreditLimit,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { useSelectedBranch } from '@/lib/use-selected-branch';
import { formatDateTime, formatMoney } from '@/lib/format';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { toast } from '@/lib/toast-store';
import { BranchReadFailed } from '@/components/branch-read-failed';
import { NoBranchState } from '@/components/no-branch-state';

const CURRENCY = 'EGP';
const onErr = (e: unknown) => toast.error(formatApiErrorMessage(e));

/** Credit sales (آجل) and what customers owe (WAVE 2 / D-03). Everything shown is
 * read from the server ledger; collecting more than is owed is refused there. */
export default function ReceivablesPage() {
  const canCollect = useAuth((s) => s.hasPermission('receivables.collect'));
  const canSetLimit = useAuth((s) => s.hasPermission('receivables.set_limit'));
  const qc = useQueryClient();

  const [collectFor, setCollectFor] = useState<Debtor | null>(null);
  const [statementFor, setStatementFor] = useState<string | null>(null);
  const [limitOpen, setLimitOpen] = useState(false);

  const branchesQuery = useQuery({ queryKey: ['inv-branches'], queryFn: listInventoryBranches });
  const branches = branchesQuery.data ?? [];
  // The branch the user last worked in, not simply the first one in the list.
  const { branchId, selectBranch } = useSelectedBranch(branches);

  const debtorsQuery = useQuery({
    queryKey: ['debtors', branchId],
    queryFn: () => listDebtors(branchId),
    enabled: !!branchId,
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
      <div className="mx-auto max-w-content space-y-6">
        {/* THE PAGE KEEPS ITS NAME WHEN THE BRANCH READ FAILS. The shell guarantees nothing about
            headings, and BranchReadFailed renders the error and the retry only, so without this the
            failed screen has no title at all. */}
        <h1 className="text-2xl font-bold text-ink">{t('receivables.title')}</h1>
        <BranchReadFailed error={branchesQuery.error} onRetry={() => void branchesQuery.refetch()} />
      </div>
    );
  }
  if (branches.length === 0) {
    // THE SCREEN KEEPS ITS NAME WHEN IT HAS NO BRANCH. Returning the state on its own left a centred
    // box with no title, and the shell's tab was the only thing naming the page; the heading stays in
    // the frame, the shape the prescriptions page uses on its failed-read path.
    return (
      <div className="mx-auto max-w-content space-y-6">
        <h1 className="text-2xl font-bold text-ink">{t('receivables.title')}</h1>
        <NoBranchState className="my-8" />
      </div>
    );
  }

  const data = debtorsQuery.data;
  const refresh = () => void qc.invalidateQueries({ queryKey: ['debtors'] });

  return (
    <div className="mx-auto max-w-content space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">{t('receivables.title')}</h1>
          <p className="text-sm text-ink-muted">{t('receivables.subtitle')}</p>
        </div>
        <div className="flex items-center gap-2">
          {canSetLimit && (
            <Button variant="outline" size="sm" onClick={() => setLimitOpen(true)}>
              {t('receivables.limit_title')}
            </Button>
          )}
          <Select value={branchId} onChange={(e) => selectBranch(e.target.value)}>
            {branches.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </Select>
        </div>
      </div>

      <QueryState
        isLoading={debtorsQuery.isLoading}
        isError={debtorsQuery.isError}
        onRetry={() => void debtorsQuery.refetch()}
        errorText={debtorsQuery.error ? formatApiErrorMessage(debtorsQuery.error) : ''}
        retryLabel={t('common.retry')}
        isEmpty={!!data?.debtors && data.debtors.length === 0}
        emptyText={t('receivables.empty')}
      >
        {data?.debtors && (
          <div className="space-y-4">
            <Card>
              <CardContent className="flex items-center gap-3 pt-4">
                <span className="font-semibold">{t('receivables.total_outstanding')}</span>
                <span className="text-xl font-semibold tabular-nums text-ink">
                  {formatMoney(data.total_outstanding, CURRENCY)}
                </span>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="overflow-x-auto p-0">
                <table className="w-full text-sm">
                  <thead className="bg-surface text-ink-muted">
                    <tr>
                      <th className="p-2 text-start">{t('receivables.customer')}</th>
                      <th className="p-2 text-start max-sm:hidden">{t('receivables.phone')}</th>
                      <th className="p-2 text-end">{t('receivables.balance')}</th>
                      <th className="p-2 text-end max-sm:hidden">{t('receivables.limit')}</th>
                      <th className="p-2" />
                    </tr>
                  </thead>
                  <tbody>
                    {data.debtors.map((d) => (
                      <tr key={d.customer_id} className="border-t border-border">
                        <td className="p-2 font-medium text-ink">
                          {d.name}
                          {/* THE PHONE AND THE LIMIT AT 390, on the row rather than gone with their
                              columns - the same convention the customers and inventory tables use, and the
                              reason check:hidden-facts exists. */}
                          <span className="mt-1 flex flex-wrap items-center gap-x-2 text-xs tabular-nums text-ink-muted sm:hidden">
                            <span dir="ltr">{d.phone ?? '—'}</span>
                            <span aria-hidden="true" className="text-ink-faint">
                              ·
                            </span>
                            <span>
                              {t('receivables.limit')}{' '}
                              {d.credit_limit === null
                                ? t('receivables.no_limit')
                                : formatMoney(d.credit_limit, CURRENCY)}
                            </span>
                          </span>
                        </td>
                        <td className="p-2 text-ink-muted max-sm:hidden" dir="ltr">
                          {d.phone ?? '—'}
                        </td>
                        <td className="p-2 text-end font-semibold tabular-nums">
                          {formatMoney(d.balance, CURRENCY)}
                        </td>
                        <td className="p-2 text-end tabular-nums max-sm:hidden">
                          {d.credit_limit === null ? (
                            <Badge tone="neutral">{t('receivables.no_limit')}</Badge>
                          ) : (
                            formatMoney(d.credit_limit, CURRENCY)
                          )}
                        </td>
                        {/* TWO ACTIONS, ONE COLUMN, STACKED AT 390. Side by side they need more width than the
                            four columns leave, and the cell clipped both labels rather than wrapping them. */}
                        <td className="flex flex-col items-end gap-1 p-2 sm:flex-row sm:justify-end sm:gap-2">
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => setStatementFor(d.customer_id)}
                          >
                            {t('receivables.statement')}
                          </Button>
                          {canCollect && (
                            <Button size="sm" onClick={() => setCollectFor(d)}>
                              {t('receivables.collect')}
                            </Button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </CardContent>
            </Card>
          </div>
        )}
      </QueryState>

      {collectFor && (
        <CollectModal
          debtor={collectFor}
          branchId={branchId}
          onClose={() => setCollectFor(null)}
          onDone={() => {
            setCollectFor(null);
            refresh();
          }}
        />
      )}
      {statementFor && (
        <StatementModal customerId={statementFor} onClose={() => setStatementFor(null)} />
      )}
      {limitOpen && (
        <LimitModal
          onClose={() => setLimitOpen(false)}
          onSaved={() => {
            setLimitOpen(false);
            refresh();
          }}
        />
      )}
    </div>
  );
}

function CollectModal({
  debtor,
  branchId,
  onClose,
  onDone,
}: {
  debtor: Debtor;
  branchId: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const [amount, setAmount] = useState(debtor.balance);
  const [method, setMethod] = useState<'cash' | 'card'>('cash');
  const [note, setNote] = useState('');
  const num = Number(amount);
  const invalid = !Number.isFinite(num) || num <= 0 || num > Number(debtor.balance);

  const mut = useMutation({
    mutationFn: () =>
      collectDebt(debtor.customer_id, {
        branch_id: branchId,
        amount: String(num),
        method,
        ...(note.trim() ? { note: note.trim() } : {}),
      }),
    onSuccess: () => {
      toast.success(t('receivables.collected'));
      onDone();
    },
    onError: onErr,
  });

  return (
    <Modal open onClose={onClose} title={`${t('receivables.collect')} — ${debtor.name}`}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!invalid && !mut.isPending) mut.mutate();
        }}
      >
        <p className="text-sm text-ink-muted">
          {t('receivables.balance')}:{' '}
          <span className="font-semibold tabular-nums">
            {formatMoney(debtor.balance, CURRENCY)}
          </span>
        </p>
        <div className="space-y-1.5">
          <Label>{t('receivables.amount')}</Label>
          <Input
            aria-label={t('receivables.amount')}
            inputMode="decimal"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            autoFocus
            className="h-12 text-center text-lg tabular-nums"
          />
          {/* THE SENTENCE SAYS THE STATE; THE COLOUR ONLY AGREES WITH IT. This line used to print the same
              hint whether the amount was valid or not, and the whole difference between the two states was
              that it went red - invisible in greyscale, invisible to a deuteranope, and nothing a screen
              reader announces. The words change now, and text-danger follows them. */}
          <p className={`text-xs ${invalid ? 'text-danger' : 'text-ink-muted'}`}>
            {invalid ? t('receivables.amount_invalid') : t('receivables.collect_hint')}
          </p>
        </div>
        <div className="space-y-1.5">
          <Label>{t('receivables.method')}</Label>
          <div className="flex gap-2">
            <Button
              type="button"
              variant={method === 'cash' ? 'primary' : 'outline'}
              onClick={() => setMethod('cash')}
            >
              {t('receivables.cash')}
            </Button>
            <Button
              type="button"
              variant={method === 'card' ? 'primary' : 'outline'}
              onClick={() => setMethod('card')}
            >
              {t('receivables.card')}
            </Button>
          </div>
        </div>
        <div className="space-y-1.5">
          <Label>{t('receivables.note')}</Label>
          <Input
            aria-label={t('receivables.note')}
            value={note}
            maxLength={200}
            onChange={(e) => setNote(e.target.value)}
          />
        </div>
        <div className="flex justify-end gap-2 border-t border-border pt-4">
          <Button type="button" variant="outline" onClick={onClose}>
            {t('receivables.close')}
          </Button>
          <Button type="submit" disabled={invalid || mut.isPending}>
            {t('receivables.collect')}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

function StatementModal({ customerId, onClose }: { customerId: string; onClose: () => void }) {
  const q = useQuery({
    queryKey: ['customer-ledger', customerId],
    queryFn: () => getCustomerLedger(customerId),
  });
  const data = q.data;
  const credit = useQuery({
    queryKey: ['store-credit', customerId],
    queryFn: () => getStoreCredit(customerId),
  });
  return (
    <Modal open onClose={onClose} title={data ? data.name : t('receivables.statement')}>
      <QueryState
        isLoading={q.isLoading}
        isError={q.isError}
        onRetry={() => void q.refetch()}
        errorText={q.error ? formatApiErrorMessage(q.error) : ''}
        retryLabel={t('common.retry')}
        isEmpty={!!data && data.entries.length === 0}
        emptyText={t('receivables.ledger_empty')}
      >
        {data && (
          <div className="space-y-3">
            <p className="text-sm text-ink-muted">
              {t('receivables.balance')}:{' '}
              <span className="font-semibold tabular-nums">
                {formatMoney(data.balance, CURRENCY)}
              </span>
              {data.credit_limit !== null && (
                <>
                  {' · '}
                  {t('receivables.limit')}:{' '}
                  <span className="tabular-nums">{formatMoney(data.credit_limit, CURRENCY)}</span>
                </>
              )}
              {credit.data && Number(credit.data.balance) > 0 && (
                <>
                  {' · '}
                  {t('receivables.store_credit_balance')}:{' '}
                  <span className="tabular-nums">{formatMoney(credit.data.balance, CURRENCY)}</span>
                </>
              )}
              {Number(data.unapproved_opening) > 0 && data.available !== null && (
                <span className="block">
                  {t('receivables.available_with_unapproved', {
                    available: formatMoney(data.available, CURRENCY),
                    unapproved: formatMoney(data.unapproved_opening, CURRENCY),
                  })}
                </span>
              )}
            </p>
            <div className="max-h-80 overflow-y-auto">
              <table className="w-full text-sm">
                <thead className="text-ink-muted">
                  <tr>
                    <th className="p-1.5 text-start">{t('receivables.date')}</th>
                    <th className="p-1.5 text-start">{t('receivables.type')}</th>
                    <th className="p-1.5 text-end">{t('receivables.amount')}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.entries.map((e) => (
                    <tr key={e.id} className="border-t border-border">
                      <td className="p-1.5 text-ink-muted">{formatDateTime(e.created_at)}</td>
                      <td className="p-1.5">{t(`receivables.entry_${e.entry_type}`)}</td>
                      <td
                        className={`p-1.5 text-end font-semibold tabular-nums ${
                          Number(e.amount) > 0 ? 'text-danger' : 'text-success'
                        }`}
                        dir="ltr"
                      >
                        {formatMoney(e.amount, CURRENCY)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </QueryState>
    </Modal>
  );
}

/** Set / clear a customer's credit limit. Search by name or phone, pick, type. */
function LimitModal({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const [term, setTerm] = useState('');
  const [picked, setPicked] = useState<{ id: string; name: string } | null>(null);
  const [limit, setLimit] = useState('');

  const results = useQuery({
    queryKey: ['limit-customer-search', term],
    queryFn: () => listCustomers({ search: term, activeOnly: true }),
    enabled: term.trim().length >= 2 && !picked,
  });
  const current = useQuery({
    queryKey: ['customer-ledger', picked?.id],
    queryFn: () => getCustomerLedger(picked?.id ?? ''),
    enabled: !!picked,
  });
  useEffect(() => {
    if (current.data) setLimit(current.data.credit_limit ?? '');
  }, [current.data]);

  const limitNum = Number(limit);
  const invalid = limit.trim() !== '' && (!Number.isFinite(limitNum) || limitNum < 0);
  const mut = useMutation({
    mutationFn: () =>
      setCreditLimit(picked?.id ?? '', limit.trim() === '' ? null : String(limitNum)),
    onSuccess: () => {
      toast.success(t('receivables.limit_saved'));
      onSaved();
    },
    onError: onErr,
  });

  return (
    <Modal open onClose={onClose} title={t('receivables.limit_title')}>
      <div className="space-y-4">
        {!picked ? (
          <div className="space-y-2">
            <Label>{t('receivables.customer')}</Label>
            <Input
              aria-label={t('receivables.customer')}
              value={term}
              onChange={(e) => setTerm(e.target.value)}
              autoFocus
            />
            <ul className="max-h-48 divide-y divide-border overflow-y-auto rounded border border-border">
              {(results.data ?? []).slice(0, 10).map((c) => (
                <li key={c.id}>
                  <button
                    type="button"
                    className="w-full p-2 text-start hover:bg-surface"
                    onClick={() => setPicked({ id: c.id, name: c.name })}
                  >
                    {c.name} {c.phone && <span className="text-ink-muted">· {c.phone}</span>}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ) : (
          <form
            className="space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              if (!invalid && !mut.isPending) mut.mutate();
            }}
          >
            <p className="font-semibold text-ink">{picked.name}</p>
            {current.data && (
              <p className="text-sm text-ink-muted">
                {t('receivables.balance')}:{' '}
                <span className="font-semibold tabular-nums">
                  {formatMoney(current.data.balance, CURRENCY)}
                </span>
              </p>
            )}
            <div className="space-y-1.5">
              <Label>{t('receivables.limit')}</Label>
              <Input
                aria-label={t('receivables.limit')}
                inputMode="decimal"
                value={limit}
                onChange={(e) => setLimit(e.target.value)}
                className="h-12 text-center text-lg tabular-nums"
              />
              <p className="text-xs text-ink-muted">{t('receivables.limit_help')}</p>
            </div>
            <div className="flex justify-end gap-2 border-t border-border pt-4">
              <Button type="button" variant="outline" onClick={() => setPicked(null)}>
                {t('receivables.close')}
              </Button>
              <Button type="submit" disabled={invalid || mut.isPending}>
                {t('receivables.save')}
              </Button>
            </div>
          </form>
        )}
      </div>
    </Modal>
  );
}
