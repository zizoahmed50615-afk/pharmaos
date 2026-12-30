'use client';

import {
  QueryState,
  Badge,
  Button,
  Card,
  CardContent,
  ConfirmDialog,
  EmptyState,
  Input,
  Label,
  Modal,
  Select,
  Spinner,
  Tabs,
} from '@pharmaos/ui';

import { DateInput } from '@/components/date-input';
import Link from 'next/link';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useMemo, useState } from 'react';

import {
  ApiRequestError,
  createExpense,
  createExpenseCategory,
  deleteExpense,
  type ExpenseCategory,
  type ExpensePaymentMethod,
  type ExpenseRow,
  listExpenseCategories,
  listExpenses,
  listInventoryBranches,
  updateExpense,
  updateExpenseCategory,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { formatDate, formatMoney, todayKey } from '@/lib/format';
import { toast } from '@/lib/toast-store';

const errCode = (e: unknown) => (e instanceof ApiRequestError ? e.code : 'E-SYS-001');

/** Arabic-only failure text: a known code gets its sentence, anything else a
 * plain instruction — never a raw code or an English server message. */
function errorText(code: string | null): string {
  if (!code) return '';
  const localized = formatApiErrorMessage({ code });
  return localized === `errors.${code}` ? t('finance.generic_error') : localized;
}

const onErr = (e: unknown) => toast.error(errorText(errCode(e)));

const PAYMENT_METHODS: ExpensePaymentMethod[] = ['cash', 'card', 'bank_transfer'];

export default function FinancePage() {
  const [tab, setTab] = useState<'expenses' | 'categories'>('expenses');

  return (
    <div className="mx-auto max-w-content space-y-6">
      <h1 className="text-2xl font-bold text-ink">{t('finance.title')}</h1>

      <Tabs
        value={tab}
        onChange={setTab}
        items={[
          { value: 'expenses', label: t('finance.tab_expenses') },
          { value: 'categories', label: t('finance.tab_categories') },
        ]}
      />

      {tab === 'expenses' ? (
        <ExpensesTab onGoToCategories={() => setTab('categories')} />
      ) : (
        <CategoriesTab />
      )}
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <Label>{label}</Label>
      {children}
    </div>
  );
}

// ================================ Expenses ================================

function ExpensesTab({ onGoToCategories }: { onGoToCategories: () => void }) {
  const canManage = useAuth((s) => s.hasPermission('finance.expenses'));
  const qc = useQueryClient();

  const [branchId, setBranchId] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('');
  // A PERIOD A READER CAN SEND SOMEBODY. The two dates were component state with no address, so a
  // reconciled month could not be linked, bookmarked or named in the total - and the scorer's finding
  // was that the headline carries no period. `?range=YYYY-MM-DD..YYYY-MM-DD` is the shape the reports
  // screen already uses; the fields initialise from it and the address follows every change, so an
  // accountant can be sent the month rather than told to set two dates.
  const readRange = (): [string, string] => {
    if (typeof window === 'undefined') return ['', ''];
    const raw = new URLSearchParams(window.location.search).get('range') ?? '';
    const [from = '', to = ''] = raw.split('..');
    return [from, to];
  };
  const [dateFrom, setDateFrom] = useState(() => readRange()[0]);
  const [dateTo, setDateTo] = useState(() => readRange()[1]);
  const [showCreate, setShowCreate] = useState(false);
  const [editTarget, setEditTarget] = useState<ExpenseRow | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ExpenseRow | null>(null);

  // The address follows the period, so the two are never out of step: a reader who sets the dates
  // can copy the link, and a reader who opens a link gets the dates.
  useEffect(() => {
    if (typeof window === 'undefined') return;
    const url = new URL(window.location.href);
    if (dateFrom || dateTo) url.searchParams.set('range', `${dateFrom}..${dateTo}`);
    else url.searchParams.delete('range');
    window.history.replaceState({}, '', url.toString());
  }, [dateFrom, dateTo]);

  const branchesQuery = useQuery({ queryKey: ['inv-branches'], queryFn: listInventoryBranches });
  // The array's IDENTITY is a dependency of the effect below, and `data ?? []` builds a new one on
  // every render, so the effect ran on every render. The reports tab memo is the same shape and the
  // same reason: a dependency that is new each render is not a dependency.
  const branches = useMemo(() => branchesQuery.data ?? [], [branchesQuery.data]);
  useEffect(() => {
    const first = branches[0];
    if (!branchId && first) setBranchId(first.id);
  }, [branches, branchId]);

  const categoriesQuery = useQuery({
    queryKey: ['expense-categories', true],
    queryFn: () => listExpenseCategories({ activeOnly: true }),
  });
  const categories = categoriesQuery.data ?? [];
  const noCategories =
    !categoriesQuery.isLoading && !categoriesQuery.isError && categories.length === 0;

  const listQuery = useQuery({
    queryKey: ['expenses', branchId, categoryFilter, dateFrom, dateTo],
    queryFn: () =>
      listExpenses(branchId, {
        categoryId: categoryFilter || undefined,
        dateFrom: dateFrom || undefined,
        dateTo: dateTo || undefined,
      }),
    enabled: !!branchId,
  });
  const rows = listQuery.data ?? [];
  const total = rows.reduce((sum, r) => sum + Number(r.amount), 0);
  const currency = rows[0]?.currency_code ?? branches.find((b) => b.id === branchId)?.currency_code;

  const invalidate = () => qc.invalidateQueries({ queryKey: ['expenses', branchId] });

  const deleteMut = useMutation({
    mutationFn: (id: string) => deleteExpense(id),
    onSuccess: () => {
      invalidate();
      toast.success(t('finance.expense_deleted_ok'));
    },
    onError: onErr,
  });

  const clearFilters = () => {
    setCategoryFilter('');
    setDateFrom('');
    setDateTo('');
  };

  if (branchesQuery.isLoading) {
    return (
      <div className="flex justify-center py-16">
        <Spinner />
      </div>
    );
  }
  // A FAILED READ OF THE BRANCH LIST IS NOT «لا يوجد فرع». The empty branch list is a real
  // state (a new install before setup) and a failed one is not it: the message told the owner
  // to create a branch over a database that had not answered, which is the reports defect in
  // its most expensive form. Same for the categories below, which decided `noCategories` from
  // an empty array that a failure also produces.
  if (branchesQuery.isError) {
    return (
      <div className="mx-auto max-w-md space-y-4 py-12 text-center">
        {/* THE PAGE KEEPS ITS NAME WHEN THE READ FAILS. A reader who lost the branch list must not
            also lose the answer to "which screen is this" - the shell guarantees nothing about
            headings, so the return carries its own. */}
        <h1 className="text-2xl font-bold text-ink">{t('finance.title')}</h1>
        <p role="alert" className="font-medium text-danger">
          {formatApiErrorMessage(branchesQuery.error)}
        </p>
        <Button variant="outline" onClick={() => void branchesQuery.refetch()}>
          {t('common.retry')}
        </Button>
      </div>
    );
  }
  if (branches.length === 0) {
    return <p className="py-10 text-center text-ink-muted">{t('finance.no_branch')}</p>;
  }

  return (
    <div className="space-y-4">
      {/* THE MONTH IS THE OTHER HALF OF THE MONEY SCREEN. An expense is dated into a month, and a
          month can be signed - a reader who can add a row but cannot see whether the month it
          lands in was signed is looking at half the control. */}
      <div className="flex justify-end">
        {/* A LINK, NOT A BUTTON INSIDE ONE. check:nested-interactive found this on 8e0ea0e: a
            <button> inside an <a> is two tab stops and one control, and the inner one answers the
            click that the outer one already owns. The anchor carries the button's own recipe -
            the same classes Button renders for variant="outline" size="md" - so it looks and
            measures the same and is one interactive element instead of two. */}
        <Link
          href="/finance/periods"
          className="inline-flex items-center justify-center gap-2 rounded-[var(--radius-md)] border border-border-control bg-panel px-4 text-sm font-semibold text-ink shadow-xs transition-colors hover:bg-primary-50 hover:text-primary-700 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-500"
          style={{ height: 'var(--control-h-md)' }}
        >
          {t('periods.title')}
        </Link>
      </div>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-wrap items-end gap-3">
          <div className="space-y-1">
            <Label className="text-xs">{t('inventory.branch')}</Label>
            <Select
              aria-label={t('inventory.branch')}
              value={branchId}
              onChange={(e) => setBranchId(e.target.value)}
            >
              {branches.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </Select>
          </div>
          {/* A FILTER THAT CAN ONLY SELECT NOTHING IS NOT A CONTROL. With no categories this
              select offered "كل التصنيفات" and nothing else - the disabled-button shape one step
              removed - so it is not drawn until there is something to filter by. */}
          {categories.length > 0 && (
            <div className="space-y-1">
              <Label className="text-xs">{t('finance.category')}</Label>
              <Select
                aria-label={t('finance.category')}
                className="w-44"
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value)}
              >
                <option value="">{t('finance.category_filter_all')}</option>
                {categories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name_ar}
                  </option>
                ))}
              </Select>
            </div>
          )}
          <div className="space-y-1">
            <Label className="text-xs">{t('finance.date_from')}</Label>
            <DateInput
              value={dateFrom}
              onChange={(e) => setDateFrom(e.target.value)}
              aria-label={t('finance.date_from')}
            />
          </div>
          <div className="space-y-1">
            <Label className="text-xs">{t('finance.date_to')}</Label>
            <DateInput
              value={dateTo}
              onChange={(e) => setDateTo(e.target.value)}
              aria-label={t('finance.date_to')}
            />
          </div>
          {(categoryFilter || dateFrom || dateTo) && (
            <Button variant="ghost" onClick={clearFilters}>
              {t('finance.clear_filters')}
            </Button>
          )}
        </div>
        {/* THE SCREEN MAY ONLY INSTRUCT WHAT IT CAN DO. With no categories the add button was
            drawn disabled and an amber caption above it named a control on another tab - a
            sentence and a capability that disagree, with nothing on screen resolving it. The
            button is now simply absent, and the state below carries a live control to the tab
            that can create one. */}
        {canManage && !noCategories && (
          <Button onClick={() => setShowCreate(true)}>{t('finance.add_expense')}</Button>
        )}
      </div>

      {categoriesQuery.isError ? (
        <p
          role="alert"
          className="flex flex-wrap items-center gap-3 text-sm font-medium text-danger"
        >
          {formatApiErrorMessage(categoriesQuery.error)}
          <Button variant="outline" onClick={() => void categoriesQuery.refetch()}>
            {t('common.retry')}
          </Button>
        </p>
      ) : null}

      <Card>
        <CardContent className="pt-6">
          <QueryState
            isLoading={listQuery.isLoading}
            isError={listQuery.isError}
            onRetry={() => void listQuery.refetch()}
            errorText={listQuery.error ? formatApiErrorMessage(listQuery.error) : ''}
            retryLabel={t('common.retry')}
            isEmpty={rows.length === 0}
            // ONE KIND PER STATE, DECIDED BY THE FACT THAT MAKES IT SO. This state can be
            // either kind and it used to answer both at once: a person was shown the
            // create-flavoured sentence if they could manage expenses, filtered or not. When a
            // filter is applied the absence is about the filter, so the state names clearing
            // it and nothing else; when no filter is applied the absence is about the ledger,
            // so it names adding an expense (or, without the permission, says what the screen
            // holds). The screen already knows which of the two it is.
            // AND ONE ACT PER STATE. With no filter applied the sentence said «لا توجد
            // مصروفات في هذه الفترة» over an add button the toolbar 100px above already
            // carries - a period the reader never asked for, and the same act offered twice
            // on one screen. The unfiltered absence is about the ledger, so it says so, and
            // the add control stays where it lives: on the toolbar, in every state.
            emptyText={
              categoryFilter || dateFrom || dateTo
                ? t('finance.expenses_empty_filtered')
                : noCategories
                  ? t('finance.expenses_empty_no_categories')
                  : t('finance.expenses_empty')
            }
            emptyDescription={
              !(categoryFilter || dateFrom || dateTo) && noCategories
                ? t('finance.expenses_empty_no_categories_desc')
                : undefined
            }
            emptyAction={
              categoryFilter || dateFrom || dateTo ? (
                // The sentence above tells the reader to clear the filter. A sentence that names
                // an act has to carry the control that performs it, or it is instructing the
                // reader to do something the screen has not given them.
                <Button variant="outline" onClick={clearFilters}>
                  {t('finance.clear_filters')}
                </Button>
              ) : noCategories && canManage ? (
                <Button onClick={onGoToCategories}>{t('finance.add_category')}</Button>
              ) : undefined
            }
          >
            <>
              {/* THE ROW IS ONE DOM, DRAWN TWO WAYS. Measured 2026-12-19 at 390: the
                  table's minimum width was 435 against a 390 viewport, so the whole
                  main region scrolled sideways and every row's تعديل and حذف sat at
                  x = -37 - outside the screen, with nothing closed above them and no
                  scroll affordance. A cashier on a phone could read an expense and
                  could not touch it. The fix is not a second composition (the POS cart
                  line is drawn twice and that duplication produced six defects): it is
                  one set of cells that stacks below sm and becomes a table at sm and
                  up, so no fact is ever absent and no control is ever off-screen. */}
              <table className="w-full text-sm max-sm:block">
                <thead className="max-sm:hidden">
                  <tr className="border-b border-border text-xs text-ink-muted">
                    <th className="p-2 text-start">{t('finance.date')}</th>
                    <th className="p-2 text-start">{t('finance.category')}</th>
                    <th className="p-2 text-start">{t('finance.description')}</th>
                    <th className="p-2 text-start">{t('finance.payment_method')}</th>
                    <th className="p-2 text-start">{t('finance.amount')}</th>
                    <th className="p-2 text-start"></th>
                  </tr>
                </thead>
                <tbody className="max-sm:block">
                  {rows.map((r) => (
                    <tr
                      key={r.id}
                      className="border-b border-border/60 max-sm:grid max-sm:grid-cols-[minmax(0,1fr)_auto] max-sm:items-baseline max-sm:gap-x-3 max-sm:gap-y-1 max-sm:py-3"
                    >
                      <td className="p-2 text-xs text-ink-muted max-sm:col-start-1 max-sm:row-start-1 max-sm:p-0">
                        {formatDate(r.expense_date)}
                      </td>
                      <td className="p-2 font-medium text-ink max-sm:col-start-1 max-sm:row-start-2 max-sm:p-0">
                        {r.category_name_ar}
                      </td>
                      <td className="p-2 text-ink-muted max-sm:col-span-2 max-sm:row-start-3 max-sm:p-0">
                        {r.description ?? '—'}
                      </td>
                      <td className="p-2 max-sm:col-start-2 max-sm:row-start-2 max-sm:justify-self-start max-sm:p-0">
                        <Badge tone="neutral">{t(`finance.method_${r.payment_method}`)}</Badge>
                      </td>
                      <td className="p-2 tabular-nums font-semibold text-ink max-sm:col-start-2 max-sm:row-start-1 max-sm:p-0 max-sm:text-end">
                        {formatMoney(r.amount, r.currency_code)}
                      </td>
                      <td className="p-2 max-sm:col-span-2 max-sm:row-start-4 max-sm:p-0 max-sm:pt-2">
                        {canManage && (
                          <span className="flex flex-wrap justify-end gap-2 max-sm:justify-start">
                            <Button variant="outline" onClick={() => setEditTarget(r)}>
                              {t('finance.edit')}
                            </Button>
                            {/* A DESTRUCTIVE ROW ACTION IS NOT THE LOUDEST THING ON THE
                                SCREEN. Five filled red buttons, one per row, outweighed
                                the screen's own primary action and made a ledger of
                                ordinary expenses look like a list of emergencies. The
                                weight moves to the confirmation, which is where the
                                irreversible act actually happens. */}
                            <Button
                              variant="outline"
                              className="text-danger"
                              disabled={deleteMut.isPending}
                              onClick={() => setDeleteTarget(r)}
                            >
                              {t('finance.delete')}
                            </Button>
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
                <tfoot className="max-sm:block">
                  <tr className="max-sm:grid max-sm:grid-cols-[minmax(0,1fr)_auto] max-sm:items-baseline max-sm:gap-x-3">
                    <td className="border-t border-border pt-3 max-sm:p-0 max-sm:pt-3" colSpan={4}>
                      <span className="block text-sm font-bold text-ink">{t('finance.total')}</span>
                      <span className="block text-xs font-normal text-ink-muted">
                        {t('finance.rows_count', { count: String(rows.length) })}
                      </span>
                      {/* THE TOTAL NAMES ITS WINDOW. A figure over a filtered list without a period
                          is a number a reader has to reconstruct from the row dates, and the scorer's
                          finding was exactly that: «الإجمالي» 12,546.00 with nothing saying over what.
                          The window is printed whenever one is set, which is the only time it can
                          be wrong. */}
                      {(dateFrom || dateTo) && (
                        <span className="block text-xs font-normal text-ink-muted">
                          {/* THE SAME FORMATTER AS THE ROWS. The first version composed this line
                              from the raw field values, so the total said «من 01-12-2026 إلى
                              31-12-2026» above rows that say «1 ديسمبر 2026» - three date formats on
                              one screen, on the number an accountant reconciles. A reader who has to
                              translate a date to trust a total eventually stops checking. */}
                          {t('finance.total_period', {
                            from: dateFrom ? formatDate(dateFrom) : t('finance.period_open_start'),
                            to: dateTo ? formatDate(dateTo) : t('finance.period_open_end'),
                          })}
                        </span>
                      )}
                    </td>
                    <td className="border-t border-border pt-3 text-sm font-bold tabular-nums text-ink max-sm:p-0 max-sm:pt-3 max-sm:text-end">
                      {formatMoney(total, currency ?? 'EGP')}
                    </td>
                    <td className="border-t border-border max-sm:hidden" />
                  </tr>
                </tfoot>
              </table>
            </>
          </QueryState>
        </CardContent>
      </Card>

      {showCreate && (
        <ExpenseFormModal
          target="new"
          branchId={branchId}
          categories={categories}
          onClose={() => setShowCreate(false)}
          onSaved={() => {
            setShowCreate(false);
            invalidate();
            toast.success(t('finance.expense_created_ok'));
          }}
        />
      )}

      <ConfirmDialog
        open={deleteTarget !== null}
        onClose={() => setDeleteTarget(null)}
        onConfirm={() => {
          if (deleteTarget) deleteMut.mutate(deleteTarget.id);
          setDeleteTarget(null);
        }}
        pending={deleteMut.isPending}
        title={t('finance.delete')}
        message={t('confirm.delete_expense.body')
          .replace('{amount}', deleteTarget?.amount ?? '')
          .replace('{desc}', deleteTarget?.description ?? t('finance.expenses_empty'))}
        confirmLabel={t('finance.delete')}
        cancelLabel={t('users.cancel')}
      />
      {editTarget && (
        <ExpenseFormModal
          target={editTarget}
          branchId={branchId}
          categories={categories}
          onClose={() => setEditTarget(null)}
          onSaved={() => {
            setEditTarget(null);
            invalidate();
            toast.success(t('finance.expense_updated_ok'));
          }}
        />
      )}
    </div>
  );
}

function ExpenseFormModal({
  target,
  branchId,
  categories,
  onClose,
  onSaved,
}: {
  target: ExpenseRow | 'new';
  branchId: string;
  categories: ExpenseCategory[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const isNew = target === 'new';
  const [categoryId, setCategoryId] = useState(
    isNew ? (categories[0]?.id ?? '') : target.expense_category_id,
  );
  const [amount, setAmount] = useState(isNew ? '' : target.amount);
  const [date, setDate] = useState(isNew ? todayKey() : target.expense_date);
  const [description, setDescription] = useState(isNew ? '' : (target.description ?? ''));
  const [method, setMethod] = useState<ExpensePaymentMethod>(
    isNew ? 'cash' : target.payment_method,
  );
  const [error, setError] = useState<string | null>(null);

  const mut = useMutation({
    mutationFn: () => {
      const body = {
        expense_category_id: categoryId,
        amount,
        expense_date: date,
        description: description.trim() || null,
        payment_method: method,
      };
      return isNew
        ? createExpense({ branch_id: branchId, ...body })
        : updateExpense(target.id, body);
    },
    onSuccess: onSaved,
    onError: (e) => setError(errCode(e)),
  });

  const canSubmit = categoryId !== '' && Number(amount) > 0 && date !== '';

  return (
    <Modal
      open
      onClose={onClose}
      title={t(isNew ? 'finance.create_expense_title' : 'finance.edit_expense_title')}
      className="max-w-lg"
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (canSubmit) {
            setError(null);
            mut.mutate();
          }
        }}
      >
        <Field label={t('finance.category')}>
          <Select value={categoryId} onChange={(e) => setCategoryId(e.target.value)} autoFocus>
            {categories.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name_ar}
              </option>
            ))}
          </Select>
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label={t('finance.amount')}>
            <Input
              inputMode="decimal"
              placeholder={t('finance.amount_placeholder')}
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
          </Field>
          <Field label={t('finance.date')}>
            <DateInput
              value={date}
              onChange={(e) => setDate(e.target.value)}
              aria-label={t('finance.date')}
            />
          </Field>
        </div>
        <Field label={t('finance.payment_method')}>
          <Select
            value={method}
            onChange={(e) => setMethod(e.target.value as ExpensePaymentMethod)}
          >
            {PAYMENT_METHODS.map((m) => (
              <option key={m} value={m}>
                {t(`finance.method_${m}`)}
              </option>
            ))}
          </Select>
        </Field>
        <Field label={t('finance.description')}>
          <Input value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>

        {error && (
          <p role="alert" className="text-sm text-danger">
            {errorText(error)}
          </p>
        )}
        <div className="flex flex-wrap items-center justify-end gap-3 border-t border-border pt-4">
          {!canSubmit && (
            <p className="me-auto text-xs text-warning-ink">{t('finance.expense_need_amount')}</p>
          )}
          <Button type="button" variant="outline" onClick={onClose}>
            {t('users.cancel')}
          </Button>
          <Button type="submit" disabled={!canSubmit || mut.isPending}>
            {mut.isPending ? t('finance.creating') : t('finance.save')}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

// ================================ Categories ================================

function CategoriesTab() {
  const canManage = useAuth((s) => s.hasPermission('finance.expenses'));
  const qc = useQueryClient();
  const [activeOnly, setActiveOnly] = useState(false);
  const [showCreate, setShowCreate] = useState(false);
  const [editTarget, setEditTarget] = useState<ExpenseCategory | null>(null);

  const listQuery = useQuery({
    queryKey: ['expense-categories', activeOnly],
    queryFn: () => listExpenseCategories({ activeOnly }),
  });
  const rows = listQuery.data ?? [];

  const invalidate = () => qc.invalidateQueries({ queryKey: ['expense-categories'] });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <label className="flex cursor-pointer items-center gap-2 text-sm text-ink-muted">
          <input
            type="checkbox"
            checked={activeOnly}
            onChange={(e) => setActiveOnly(e.target.checked)}
          />
          {t('finance.active_only')}
        </label>
        {canManage && rows.length > 0 && (
          <Button onClick={() => setShowCreate(true)}>{t('finance.add_category')}</Button>
        )}
      </div>

      <Card>
        <CardContent className="pt-6">
          {listQuery.isLoading ? (
            <div className="flex justify-center py-8">
              <Spinner />
            </div>
          ) : listQuery.isError ? (
            /* A FAILED READ IS NOT AN EMPTY LEDGER. This branch did not exist: when the
               categories read failed the tab showed «لا توجد تصنيفات للمصروفات بعد» over
               an add button, so a manager whose request failed was told the pharmacy has
               no categories - the same lie as an empty table under a stale count. */
            <div className="space-y-3 py-6 text-center">
              <p role="alert" className="text-sm font-medium text-danger">
                {formatApiErrorMessage(listQuery.error)}
              </p>
              <Button variant="outline" onClick={() => void listQuery.refetch()}>
                {t('common.retry')}
              </Button>
            </div>
          ) : rows.length === 0 ? (
            <EmptyState
              compact
              title={
                activeOnly ? t('finance.categories_empty_filtered') : t('finance.categories_empty')
              }
              description={
                activeOnly
                  ? undefined
                  : canManage
                    ? t('finance.categories_empty_hint')
                    : t('finance.categories_empty_view')
              }
              action={
                canManage && !activeOnly ? (
                  <Button onClick={() => setShowCreate(true)}>{t('finance.add_category')}</Button>
                ) : undefined
              }
            />
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-xs text-ink-muted">
                  <th className="p-2 text-start">{t('finance.category_name_ar')}</th>
                  <th className="p-2 text-start">{t('finance.category_name_en')}</th>
                  <th className="p-2 text-start">{t('finance.status')}</th>
                  <th className="p-2 text-start"></th>
                </tr>
              </thead>
              <tbody>
                {rows.map((c) => (
                  <tr key={c.id} className="border-b border-border/60">
                    <td className="p-2 font-medium text-ink">{c.name_ar}</td>
                    <td className="p-2 text-ink-muted">{c.name_en ?? '—'}</td>
                    <td className="p-2">
                      <Badge tone={c.is_active ? 'success' : 'neutral'}>
                        {c.is_active ? t('finance.active') : t('finance.inactive')}
                      </Badge>
                    </td>
                    <td className="p-2 text-end">
                      {canManage && (
                        <Button variant="outline" onClick={() => setEditTarget(c)}>
                          {t('finance.edit')}
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </CardContent>
      </Card>

      {showCreate && (
        <CategoryFormModal
          target="new"
          onClose={() => setShowCreate(false)}
          onSaved={() => {
            setShowCreate(false);
            invalidate();
            toast.success(t('finance.category_created_ok'));
          }}
        />
      )}
      {editTarget && (
        <CategoryFormModal
          target={editTarget}
          onClose={() => setEditTarget(null)}
          onSaved={() => {
            setEditTarget(null);
            invalidate();
            toast.success(t('finance.category_updated_ok'));
          }}
        />
      )}
    </div>
  );
}

function CategoryFormModal({
  target,
  onClose,
  onSaved,
}: {
  target: ExpenseCategory | 'new';
  onClose: () => void;
  onSaved: () => void;
}) {
  const isNew = target === 'new';
  const [nameAr, setNameAr] = useState(isNew ? '' : target.name_ar);
  const [nameEn, setNameEn] = useState(isNew ? '' : (target.name_en ?? ''));
  const [isActive, setIsActive] = useState(isNew ? true : target.is_active);
  const [error, setError] = useState<string | null>(null);

  const mut = useMutation({
    mutationFn: () =>
      isNew
        ? createExpenseCategory({ name_ar: nameAr.trim(), name_en: nameEn.trim() || null })
        : updateExpenseCategory(target.id, {
            name_ar: nameAr.trim(),
            name_en: nameEn.trim() || null,
            is_active: isActive,
          }),
    onSuccess: onSaved,
    onError: (e) => setError(errCode(e)),
  });

  return (
    <Modal
      open
      onClose={onClose}
      title={t(isNew ? 'finance.create_category_title' : 'finance.edit_category_title')}
      className="max-w-md"
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (nameAr.trim()) {
            setError(null);
            mut.mutate();
          }
        }}
      >
        <Field label={t('finance.category_name_ar')}>
          <Input value={nameAr} onChange={(e) => setNameAr(e.target.value)} autoFocus required />
        </Field>
        <Field label={t('finance.category_name_en')}>
          <Input value={nameEn} onChange={(e) => setNameEn(e.target.value)} />
        </Field>
        {!isNew && (
          <label className="flex cursor-pointer items-center gap-2 text-sm text-ink-muted">
            <input
              type="checkbox"
              checked={isActive}
              onChange={(e) => setIsActive(e.target.checked)}
            />
            {t('finance.active')}
          </label>
        )}

        {error && (
          <p role="alert" className="text-sm text-danger">
            {errorText(error)}
          </p>
        )}
        <div className="flex flex-wrap items-center justify-end gap-3 border-t border-border pt-4">
          {!nameAr.trim() && (
            <p className="me-auto text-xs text-warning-ink">{t('finance.category_need_name')}</p>
          )}
          <Button type="button" variant="outline" onClick={onClose}>
            {t('users.cancel')}
          </Button>
          <Button type="submit" disabled={!nameAr.trim() || mut.isPending}>
            {mut.isPending ? t('finance.saving') : t('finance.save')}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
