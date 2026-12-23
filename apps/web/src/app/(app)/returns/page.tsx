'use client';

import {
  ConfirmDialog,
  Badge,
  Button,
  Ltr,
  Card,
  CardContent,
  Input,
  Label,
  Modal,
  Select,
  Spinner,
  Tabs,
  PageHeader,
} from '@pharmaos/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';

import { ExchangePanel } from '@/components/exchange-panel';
import {
  ApiRequestError,
  createReturn,
  getReturn,
  listInventoryBranches,
  listReturnsPage,
  lookupInvoiceForReturn,
  type RefundMethod,
  type ReturnableInvoice,
  type ReturnDetail,
  type ReturnSummary,
  type ReturnsFilters,
} from '@/lib/api';
import {
  currencySymbol,
  formatAmount,
  formatDate,
  formatDateTime,
  formatMoney,
  formatMoneyHalfEven,
} from '@/lib/format';
import { printPageBox } from '@/lib/print-page';
import { useAuth } from '@/lib/auth-store';
import { useSelectedBranch } from '@/lib/use-selected-branch';
import { formatApiErrorMessage, formatLoadErrorMessage, t } from '@/lib/i18n';
import { toast, useToasts } from '@/lib/toast-store';

/**
 * THE TOAST'S MEASURED HEIGHT PLUS ITS OWN MARGIN, in pixels.
 *
 * The toaster publishes --toast-height from the rendered stack. A screen that reserves a constant
 * instead reserves the wrong number the first time a message wraps to two lines - which is exactly
 * what «تم إنشاء الإشعار الدائن» does - and a fixed overlay 21px taller than the reservation still
 * covers the control it is describing.
 */
const toastReserve = () => {
  const raw = getComputedStyle(document.documentElement).getPropertyValue('--toast-height');
  const measured = Number.parseFloat(raw);
  return (Number.isFinite(measured) ? measured : 56) + 24;
};

const onErr = (e: unknown) => toast.error(formatApiErrorMessage(e));

/** The condition a returned line comes back in. The owner's rule (app chat
 *  2026-12-15 18:11): sound returns to sellable stock, damaged never does. */
type ReturnCondition = 'sound' | 'damaged';

const REFUND_METHODS: RefundMethod[] = ['cash', 'card', 'store_credit'];

export default function ReturnsPage() {
  const [tab, setTab] = useState<'create' | 'history' | 'exchange'>('create');

  const branchesQuery = useQuery({ queryKey: ['inv-branches'], queryFn: listInventoryBranches });
  const branches = branchesQuery.data ?? [];
  // The branch the user last worked in, not simply the first one in the list.
  const { branchId, selectBranch } = useSelectedBranch(branches);

  if (branchesQuery.isLoading) {
    return (
      <div className="flex justify-center py-16">
        <Spinner />
      </div>
    );
  }
  // A branch list that failed is not a pharmacy with no branches, and the two
  // used to look identical: the screen said "create a branch first" while the
  // API was down. Say which one it is.
  if (branchesQuery.isError) {
    return (
      <p role="alert" className="py-10 text-center text-sm text-danger">
        {formatApiErrorMessage(branchesQuery.error)}
      </p>
    );
  }
  if (branches.length === 0) {
    return <p className="py-10 text-center text-ink-muted">{t('returns.no_branch')}</p>;
  }

  return (
    // THE CREATE VIEW IS AS WIDE AS ITS JOB. Measured at 1440: the band was 896 wide and the
    // form inside it 448, so the right half held one field and the left half held nothing. The
    // title, the tabs, the instruction and the form all share one 560px column now, because a
    // page that asks for one invoice number and nothing else should not present the width of a
    // page that does more. The history tab keeps the wide band: a log of returns is a table and
    // a table earns its width. The exchange panel keeps it too, because it shows a sale with
    // its lines beside the items they become.
    <div
      className={`mx-auto space-y-6 ${
        tab === 'create' ? 'max-w-4xl lg:max-w-[64rem]' : 'max-w-4xl'
      }`}
    >
      <PageHeader
        title={t('returns.title')}
        actions={
          <>
            <Label className="text-xs">{t('inventory.branch')}</Label>
            <Select
              aria-label={t('inventory.branch')}
              value={branchId}
              onChange={(e) => selectBranch(e.target.value)}
            >
              {branches.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </Select>
          </>
        }
      />

      <Tabs
        value={tab}
        onChange={setTab}
        items={[
          { value: 'create', label: t('returns.tab_create') },
          { value: 'exchange', label: t('exchange.tab') },
          { value: 'history', label: t('returns.tab_history') },
        ]}
      />

      {tab === 'create' ? (
        <CreateReturnTab branchId={branchId} onHistory={() => setTab('history')} />
      ) : tab === 'exchange' ? (
        <ExchangePanel
          branchId={branchId}
          currency={branches.find((b) => b.id === branchId)?.currency_code ?? 'EGP'}
        />
      ) : (
        <HistoryTab branchId={branchId} onCreate={() => setTab('create')} />
      )}
    </div>
  );
}

// ================================ Create ================================

function CreateReturnTab({ branchId, onHistory }: { branchId: string; onHistory: () => void }) {
  const canReturn = useAuth((s) => s.hasPermission('sales.return'));
  const qc = useQueryClient();
  // The same query the history tab runs, so the five rows beside the form and the tab's own
  // list are one cache entry and one population.
  const recentQuery = useReturnsHistory(branchId);
  const recentRows = (recentQuery.data?.data ?? []).slice(0, 5);

  const [invoiceNumber, setInvoiceNumber] = useState('');
  const [invoice, setInvoice] = useState<ReturnableInvoice | null>(null);
  const [quantities, setQuantities] = useState<Record<string, string>>({});
  const [reason, setReason] = useState('');
  // A refund in a tender the sale did not take is refused (E-RET-001). The refusal is not a
  // dead end: the screen turns the reason field on and the retry carries the manager's words,
  // which is what the audit row records. A rule with no route forward is a rule that gets
  // worked around off-system.
  const [tenderBlocked, setTenderBlocked] = useState(false);
  const [overrideReason, setOverrideReason] = useState('');
  const overrideRef = useRef<HTMLDivElement | null>(null);
  const overrideInputRef = useRef<HTMLInputElement | null>(null);
  const createBtnRef = useRef<HTMLButtonElement | null>(null);
  // THE REFUSAL HAS TO POINT AT THE WAY FORWARD. The panel sits under the lines, so at 390 the
  // pharmacist saw the error toast and not the field that resolves it - the same "here is what
  // went wrong, find the rest yourself" shape the permission sentence had. On refusal the panel
  // is brought into view and the cursor lands in it.
  useEffect(() => {
    if (!tenderBlocked) return;
    // THE FIELD, NOT THE PANEL. `nearest` on the panel put its heading just inside the
    // viewport and left the input below the fold with the refusal toast on top of it - the
    // frame showed the explanation and not the thing to type in. The input is centred instead,
    // and focus does not scroll again and undo the centring.
    // THE BUTTON, AND ABOVE THE TOAST'S MEASURED BOX. Centring the field put the retry action
    // under the refusal toast; centring the button was still 21px short at 390. The toast's own
    // height is the scroll margin, so the button lands above it rather than near it.
    const reserve = toastReserve();
    if (createBtnRef.current) {
      createBtnRef.current.style.scrollMarginBottom = `${reserve}px`;
      createBtnRef.current.scrollIntoView({ block: 'end' });
    }
    overrideInputRef.current?.focus({ preventScroll: true });
  }, [tenderBlocked]);
  const [refundMethod, setRefundMethod] = useState<RefundMethod>('cash');
  const [created, setCreated] = useState<ReturnDetail | null>(null);

  // A TOAST IS AN OVERLAY ON TOP OF A CARD THAT HAS ITS OWN ACTION BAND. While one is on screen
  // the create column reserves the band's height, so the page can still scroll its button clear
  // of the message instead of the message sitting on the button. Declared with the other hooks:
  // it used to sit after the created-state early return, which made it a conditional hook and
  // unmounted the whole tab the moment a return was created - the frame showed an empty page
  // and the assertion caught it as 0 rows.
  const toastUp = useToasts((s) => s.toasts.length) > 0;
  // THE MONEY AND THE TOAST ARE THE SAME MOMENT. The confirmation toast lands at the bottom of
  // the viewport and the total is the last row of the note, so at 390 the two sat on top of each
  // other and neither label was readable while the money was being confirmed. The total is
  // centred when the note appears.
  useEffect(() => {
    if (!created) return;
    // THE RESERVATION IS THE TOAST'S OWN BOX, NOT A GUESS, AND IT ARRIVES A BEAT LATE. The
    // confirmation toast is raised by the mutation's own success handler and the toaster measures
    // it after it renders, so a scroll that runs on the same tick reserves a number the page has
    // not published yet - which is why the first attempt still left 21px of the button under the
    // toast. The scroll runs again when the toast appears, and again after the measurement lands.
    const place = () => {
      const reserve = toastReserve();
      const actions = document.querySelector(
        '[data-returns-created-actions]',
      ) as HTMLElement | null;
      if (actions) {
        actions.style.scrollMarginBottom = `${reserve}px`;
        actions.scrollIntoView({ block: 'end' });
      } else {
        document.querySelector('[data-returns-note-total]')?.scrollIntoView({ block: 'center' });
      }
    };
    place();
    const t1 = setTimeout(place, 120);
    const t2 = setTimeout(place, 400);
    return () => {
      clearTimeout(t1);
      clearTimeout(t2);
    };
  }, [created, toastUp]);
  // Sound is preselected because a sound return is the common case, and a default
  // that held every return would be switched off wholesale. It is never silent:
  // the state is written on the line and the effect on stock sits beside it.
  const [conditions, setConditions] = useState<Record<string, ReturnCondition>>({});

  // Keyboard model for the counter: after a lookup the cursor lands on the
  // first returnable line, Enter walks the lines and then opens the confirm.
  // A one-line return is therefore lookup → Enter → qty → Enter → Enter.
  const qtyRefs = useRef<Record<string, HTMLInputElement | null>>({});

  const lookupMut = useMutation({
    mutationFn: () => lookupInvoiceForReturn(branchId, invoiceNumber.trim()),
    onSuccess: (data) => {
      setInvoice(data);
      setQuantities({});
      setConditions({});
      if (data.status !== 'completed') toast.info(t('returns.not_completed'));
    },
    onError: onErr,
  });

  const [confirmCreate, setConfirmCreate] = useState(false);
  const createMut = useMutation({
    mutationFn: () => {
      if (!invoice) throw new Error('no invoice selected');
      return createReturn({
        original_invoice_id: invoice.invoice_id,
        lines: Object.entries(quantities)
          .filter(([, qty]) => Number(qty) > 0)
          .map(([invoice_item_id, quantity]) => ({
            invoice_item_id,
            quantity,
            condition: conditions[invoice_item_id] ?? 'sound',
          })),
        reason: reason.trim() || null,
        refund_method: refundMethod,
        tender_override_reason: overrideReason.trim() || null,
      });
    },
    onSuccess: (data) => {
      setCreated(data);
      setInvoice(null);
      setInvoiceNumber('');
      setQuantities({});
      setConditions({});
      setReason('');
      setRefundMethod('cash');
      setTenderBlocked(false);
      setOverrideReason('');
      qc.invalidateQueries({ queryKey: ['returns', branchId] });
      toast.success(t('returns.created_ok'));
    },
    onError: (e) => {
      if (e instanceof ApiRequestError && e.code === 'E-RET-001') setTenderBlocked(true);
      onErr(e);
    },
  });

  const totalQty = Object.values(quantities).reduce((sum, v) => sum + (Number(v) || 0), 0);

  const returnableIds = (invoice?.lines ?? [])
    .filter((l) => Number(l.returnable_qty) > 0)
    .map((l) => l.invoice_item_id);
  const firstReturnableId = returnableIds[0] ?? null;

  // Focus the first line as soon as an invoice loads, so the cashier types the
  // quantity without reaching for the mouse.
  useEffect(() => {
    if (!firstReturnableId) return;
    qtyRefs.current[firstReturnableId]?.focus();
  }, [firstReturnableId]);

  const focusNextReturnable = (fromId: string) => {
    const at = returnableIds.indexOf(fromId);
    const next = returnableIds[at + 1];
    if (next) {
      qtyRefs.current[next]?.focus();
      return;
    }
    if (totalQty > 0 && !createMut.isPending) setConfirmCreate(true);
  };
  // Estimated credit-note total for the confirmation dialog (server total is
  // authoritative after creation — this is a display-only heads-up).
  const estTotal = Object.entries(quantities).reduce((sum, [itemId, q]) => {
    const line = invoice?.lines.find((l) => l.invoice_item_id === itemId);
    return sum + (Number(q) || 0) * Number(line?.unit_price ?? 0) * (invoice?.paid_ratio ?? 1);
  }, 0);
  /** What one line would refund, at the price it was sold and the share that was paid. */
  const lineRefund = (unitPrice: string, itemId: string) =>
    (Number(quantities[itemId]) || 0) * Number(unitPrice) * (invoice?.paid_ratio ?? 1);
  const money = (value: number, code: string) =>
    `${formatMoneyHalfEven(value)}\u00A0${currencySymbol(code)}`;

  if (created) {
    return (
      // THE CREATED VIEW IS ITS OWN TREE, so it needs its own reservation: the grid's padding
      // below does not apply here, and without it the page has no room to scroll its actions
      // above the confirmation toast.
      <div
        className="space-y-4"
        style={toastUp ? { paddingBottom: 'var(--toast-height, 56px)' } : undefined}
      >
        <Card>
          <CardContent className="pt-6">
            <CreditNoteView detail={created} />
          </CardContent>
        </Card>
        <div className="flex justify-center gap-2" data-returns-created-actions="">
          <Button variant="outline" onClick={() => printPageBox('.receipt-print')}>
            {t('returns.print')}
          </Button>
          <Button onClick={() => setCreated(null)}>{t('returns.new_return')}</Button>
        </div>
        <PrintableCreditNote detail={created} />
      </div>
    );
  }

  return (
    // THE WIDTH BESIDE THE FORM IS FOR THE QUESTION THE FORM CANNOT ANSWER. At 1440 the create
    // state used 510 of 1384 pixels: a pharmacist looking at a returnable invoice needs to know
    // whether that invoice has already been returned, and the last five returns say so faster
    // than a tab does. The column exists at lg and above and does not render below it, so the
    // 390 composition is exactly what it was.
    <div
      className="grid gap-6 lg:grid-cols-[minmax(0,35rem)_minmax(0,1fr)] lg:items-start"
      style={toastUp ? { paddingBottom: 'var(--toast-height, 56px)' } : undefined}
    >
      <div className="min-w-0 space-y-6">
        <form
          className="flex flex-wrap items-end gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (invoiceNumber.trim()) lookupMut.mutate();
          }}
        >
          <div className="min-w-56 flex-1 space-y-1.5">
            <Label>{t('returns.invoice_number')}</Label>
            <Input
              aria-label={t('returns.invoice_number')}
              data-returns-invoice=""
              className="font-mono"
              value={invoiceNumber}
              onChange={(e) => setInvoiceNumber(e.target.value)}
              placeholder="INV-YYYYMMDD-NNNN"
              autoFocus
            />
          </div>
          <Button type="submit" disabled={!invoiceNumber.trim() || lookupMut.isPending}>
            {t('returns.search')}
          </Button>
        </form>

        {!invoice && !lookupMut.isPending && (
          <p data-returns-hint="" className="text-sm text-[var(--text-muted)]">
            {t('returns.lookup_hint')}
          </p>
        )}

        {invoice && (
          <Card>
            <CardContent className="space-y-4 pt-6">
              <div className="flex items-center justify-between">
                <div className="text-sm text-ink-muted">
                  {t('returns.invoice_number')}:{' '}
                  <span className="font-mono">{invoice.invoice_number}</span>
                </div>
                <Badge
                  tone={
                    invoice.status === 'completed'
                      ? 'success'
                      : invoice.status === 'cancelled'
                        ? 'danger'
                        : 'neutral'
                  }
                >
                  {t(`returns.status_${invoice.status}`) !== `returns.status_${invoice.status}`
                    ? t(`returns.status_${invoice.status}`)
                    : invoice.status}
                </Badge>
              </div>

              {invoice.status !== 'completed' ? (
                <p className="text-sm text-danger">{t('returns.not_completed')}</p>
              ) : (
                <>
                  {/* THE PERMISSION CLOSES THE DOOR, NOT THE TILL. This sentence sat under the
                    table, so a cashier without sales.return filled three lines and only then
                    found out it could not be submitted - a form that collects work it will
                    refuse. It is now the first thing under the invoice, and the lines below it
                    are drawn dimmed so the state is visible before the first keystroke. */}
                  {!canReturn && (
                    <p
                      role="note"
                      data-returns-no-permission=""
                      className="rounded-[var(--radius-md)] border border-border bg-surface-2 p-3 text-sm text-ink"
                    >
                      {t('returns.no_permission')}
                    </p>
                  )}
                  {/* ONE COMPOSITION, TWO WIDTHS. This table used to be seven columns wide at
                    every width: measured at 390, the condition column - the whole point of the
                    screen, because it is what decides whether the pack goes back on the shelf -
                    was painted off the left edge of the viewport, and the card itself was cut.
                    A second, phone-only composition is the other way to fix it and it is the way
                    that produced six defects on the point of sale: two renderings of one fact
                    drift. So the same cells reflow instead: the header is dropped and each cell
                    carries its own label, from the same strings the header uses. The label is
                    width-scoped; the value never is. */}
                  <table
                    className={`w-full text-sm max-sm:block ${canReturn ? '' : 'opacity-60'}`}
                    aria-disabled={canReturn ? undefined : true}
                  >
                    <thead className="max-sm:hidden">
                      <tr className="border-b border-border text-xs text-ink-muted">
                        <th className="p-2 text-start">{t('returns.medication')}</th>
                        <th className="p-2 text-start">{t('returns.sold')}</th>
                        <th className="p-2 text-start">{t('returns.already_returned')}</th>
                        <th className="p-2 text-start">{t('returns.returnable')}</th>
                        <th className="p-2 text-start">{t('returns.line_refund')}</th>
                        <th className="p-2 text-start">{t('returns.qty_to_return')}</th>
                        <th className="p-2 text-start">{t('returns.condition')}</th>
                      </tr>
                    </thead>
                    <tbody className="max-sm:block">
                      {invoice.lines.map((line) => {
                        const max = Number(line.returnable_qty);
                        const fullyReturned = max <= 0;
                        return (
                          <tr
                            key={line.invoice_item_id}
                            data-returns-line={line.invoice_item_id}
                            className="border-b border-border/60 max-sm:mb-3 max-sm:grid max-sm:grid-cols-6 max-sm:gap-x-2 max-sm:gap-y-1 max-sm:rounded-[var(--radius-md)] max-sm:border max-sm:p-2"
                          >
                            <td
                              className="p-2 font-medium text-ink max-sm:col-span-6 max-sm:block max-sm:p-0"
                              data-returns-name=""
                            >
                              {line.trade_name_ar ?? line.trade_name}
                              {line.packaging_name_ar && (
                                <span className="ms-1 text-xs text-ink-faint">
                                  ({line.packaging_name_ar})
                                </span>
                              )}
                            </td>
                            {/* THREE COUNTS, ONE ROW. At 390 each count had its own labelled row,
                              and three rows of one number is a card a pharmacist reads line by
                              line instead of at a glance: a three-line invoice came to 1,200px
                              of scroll. They sit side by side now, label over value, which is
                              still one cell per fact. */}
                            <td className="p-2 tabular-nums text-ink-muted max-sm:col-span-2 max-sm:block max-sm:p-0">
                              <span className="block text-xs text-ink-muted">
                                {t('returns.sold')}
                              </span>
                              <span data-returns-sold="" className="text-ink">
                                {line.sold_qty}
                              </span>
                            </td>
                            <td className="p-2 tabular-nums text-ink-muted max-sm:col-span-2 max-sm:block max-sm:p-0">
                              <span className="block text-xs text-ink-muted">
                                {t('returns.already_returned')}
                              </span>
                              <span data-returns-returned="" className="text-ink">
                                {line.returned_qty}
                              </span>
                            </td>
                            <td className="p-2 tabular-nums text-ink-muted max-sm:col-span-2 max-sm:block max-sm:p-0">
                              <span className="block text-xs text-ink-muted">
                                {t('returns.returnable')}
                              </span>
                              <span data-returns-returnable="" className="text-ink">
                                {line.returnable_qty}
                              </span>
                            </td>
                            {/* WHAT THIS LINE REFUNDS. The dialog had the only total, so a
                              pharmacist could not see the money per line before committing -
                              and the owner's rule is that the refund and the shelf are two
                              separate facts per line. Estimated here, authoritative on the
                              credit note the server returns. */}
                            <td className="p-2 tabular-nums text-ink max-sm:col-span-3 max-sm:block max-sm:p-0">
                              <span className="block text-xs text-ink-muted">
                                {t('returns.line_refund')}
                              </span>
                              {/* A LINE WITH NO QUANTITY TYPED HAS NO REFUND YET, and it says so
                                rather than 0.00: a zero is a figure, and a row that has not
                                been touched has not computed one. It also stops three
                                untouched lines from all reading 0.00 ج.م, which is a table of
                                three identical numbers that mean three different things. */}
                              <span data-returns-line-refund="">
                                {quantities[line.invoice_item_id]
                                  ? money(
                                      lineRefund(line.unit_price, line.invoice_item_id),
                                      invoice.currency_code,
                                    )
                                  : '—'}
                              </span>
                            </td>
                            <td className="p-2 max-sm:col-span-3 max-sm:block max-sm:p-0">
                              <span className="block text-xs text-ink-muted">
                                {t('returns.qty_to_return')}
                              </span>
                              <span className="flex items-center gap-2">
                                <Input
                                  ref={(el) => {
                                    qtyRefs.current[line.invoice_item_id] = el;
                                  }}
                                  className="w-24"
                                  data-returns-qty={line.invoice_item_id}
                                  inputMode="decimal"
                                  aria-label={`${t('returns.qty_to_return')} — ${line.trade_name_ar ?? line.trade_name}`}
                                  disabled={!canReturn || max <= 0}
                                  value={quantities[line.invoice_item_id] ?? ''}
                                  onChange={(e) =>
                                    setQuantities((q) => ({
                                      ...q,
                                      [line.invoice_item_id]: e.target.value,
                                    }))
                                  }
                                  onKeyDown={(e) => {
                                    if (e.key === 'Enter') {
                                      e.preventDefault();
                                      focusNextReturnable(line.invoice_item_id);
                                    }
                                  }}
                                  placeholder="0"
                                />
                              </span>
                            </td>
                            <td className="p-2 max-sm:col-span-6 max-sm:block max-sm:p-0">
                              <span className="block text-xs text-ink-muted">
                                {t('returns.condition')}
                              </span>
                              <div className="flex flex-col gap-1">
                                <div className="flex items-center gap-1">
                                  {(['sound', 'damaged'] as const).map((c) => {
                                    const active =
                                      (conditions[line.invoice_item_id] ?? 'sound') === c;
                                    return (
                                      <Button
                                        key={c}
                                        type="button"
                                        size="sm"
                                        variant={
                                          active
                                            ? c === 'damaged'
                                              ? 'danger'
                                              : 'primary'
                                            : 'outline'
                                        }
                                        aria-pressed={active}
                                        data-returns-condition={`${line.invoice_item_id}:${c}`}
                                        disabled={!canReturn || max <= 0}
                                        onClick={() =>
                                          setConditions((s) => ({
                                            ...s,
                                            [line.invoice_item_id]: c,
                                          }))
                                        }
                                      >
                                        {t(
                                          c === 'sound'
                                            ? 'returns.condition_sound'
                                            : 'returns.condition_damaged',
                                        )}
                                      </Button>
                                    );
                                  })}
                                </div>
                                {/* WHY THE LINE CANNOT COME BACK AGAIN. The quantity box and the
                                  two condition buttons were simply dead on a fully returned
                                  line, and a dead control with no reason is a control the
                                  pharmacist taps twice and then distrusts. */}
                                {fullyReturned ? (
                                  <span
                                    data-returns-fully-returned=""
                                    className="text-xs text-ink-muted"
                                  >
                                    {t('returns.fully_returned')}
                                  </span>
                                ) : (
                                  <span
                                    data-returns-effect=""
                                    className={
                                      (conditions[line.invoice_item_id] ?? 'sound') === 'damaged'
                                        ? 'text-xs text-danger'
                                        : 'text-xs text-ink-muted'
                                    }
                                  >
                                    {t(
                                      (conditions[line.invoice_item_id] ?? 'sound') === 'damaged'
                                        ? 'returns.condition_damaged_effect'
                                        : 'returns.condition_sound_effect',
                                    )}
                                  </span>
                                )}
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>

                  {/* THE FORM STAYS, AND SAYS WHY IT CANNOT BE USED. A cashier without
                    `sales.return` used to lose the refund method, the reason and the create
                    button entirely: the screen simply had no bottom half, and nothing on it
                    said whether that was the product or a broken page. The controls are drawn
                    and disabled, and one sentence names the permission and who grants it. */}
                  {/* moved to the top of the card below - see the note there */}
                  <form
                    className="space-y-4 border-t border-border pt-4"
                    onSubmit={(e) => {
                      e.preventDefault();
                      // isPending guard lives IN the handler: keyboard submit
                      // (Enter) bypasses the button's disabled state.
                      if (canReturn && totalQty > 0 && !createMut.isPending) setConfirmCreate(true);
                    }}
                  >
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                      <div className="space-y-1.5">
                        <Label>{t('returns.refund_method')}</Label>
                        <Select
                          aria-label={t('returns.refund_method')}
                          value={refundMethod}
                          disabled={!canReturn}
                          onChange={(e) => setRefundMethod(e.target.value as RefundMethod)}
                        >
                          {REFUND_METHODS.map((m) => (
                            <option key={m} value={m}>
                              {t(`returns.method_${m}`)}
                            </option>
                          ))}
                        </Select>
                      </div>
                      <div className="space-y-1.5">
                        <Label>{t('returns.reason')}</Label>
                        <Input
                          aria-label={t('returns.reason')}
                          value={reason}
                          disabled={!canReturn}
                          onChange={(e) => setReason(e.target.value)}
                        />
                      </div>
                    </div>
                    {tenderBlocked && (
                      <div
                        ref={overrideRef}
                        data-returns-tender-override=""
                        className="space-y-1.5 rounded-[var(--radius-md)] border border-border bg-surface-2 p-3"
                      >
                        <p className="text-sm font-medium text-ink">
                          {t('returns.override_title')}
                        </p>
                        <p className="text-xs text-ink-muted">{t('returns.override_hint')}</p>
                        <Input
                          ref={overrideInputRef}
                          aria-label={t('returns.override_reason')}
                          data-returns-override-reason=""
                          value={overrideReason}
                          onChange={(e) => setOverrideReason(e.target.value)}
                          placeholder={t('returns.override_reason')}
                        />
                      </div>
                    )}
                    <div className="flex items-end justify-between gap-3">
                      <p className="text-sm text-ink-muted" data-returns-est-total="">
                        {t('returns.refund_total')}:{' '}
                        <span className="tabular-nums text-ink">
                          {money(estTotal, invoice.currency_code)}
                        </span>
                      </p>
                      <Button
                        type="submit"
                        data-returns-create=""
                        ref={createBtnRef}
                        // THE REFUSAL'S OWN RULE. Once the API has refused a tender for want of a
                        // manager's reason, this button says «إنشاء إشعار دائن» and the reason
                        // field is empty: pressing it re-sends the same refused request. The
                        // service wants ten characters; the button waits for them.
                        disabled={
                          !canReturn ||
                          totalQty <= 0 ||
                          createMut.isPending ||
                          (tenderBlocked && overrideReason.trim().length < 10)
                        }
                      >
                        {t('returns.create')}
                      </Button>
                    </div>
                  </form>
                </>
              )}
            </CardContent>
          </Card>
        )}

        <ConfirmDialog
          open={confirmCreate}
          onClose={() => setConfirmCreate(false)}
          onConfirm={() => {
            createMut.mutate();
            setConfirmCreate(false);
          }}
          pending={createMut.isPending}
          title={t('returns.confirm_title')}
          message={t('confirm.create_return.body').replace(
            '{total}',
            money(estTotal, invoice?.currency_code ?? 'EGP'),
          )}
          confirmLabel={t('returns.confirm_action')}
          cancelLabel={t('users.cancel')}
        />
      </div>
      <aside className="hidden lg:block" data-returns-recent="">
        <Card>
          <CardContent className="space-y-3 pt-6">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-medium text-ink">{t('returns.recent_title')}</h2>
              <Button
                size="sm"
                variant="ghost"
                className="min-h-11"
                data-returns-recent-open=""
                onClick={onHistory}
              >
                {t('returns.recent_open')}
              </Button>
            </div>
            {recentQuery.isError ? (
              // A failed read is not "no returns yet", the same rule the history tab keeps.
              <p role="alert" className="py-4 text-center text-xs text-danger">
                {formatApiErrorMessage(recentQuery.error)}
              </p>
            ) : recentQuery.isLoading ? (
              <div className="flex justify-center py-4">
                <Spinner />
              </div>
            ) : recentRows.length === 0 ? (
              <p className="py-4 text-center text-xs text-ink-muted">{t('returns.recent_empty')}</p>
            ) : (
              <table className="w-full text-sm">
                <tbody>
                  {recentRows.map((r) => (
                    <ReturnHistoryRow
                      key={r.id}
                      r={r}
                      dense
                      highlightInvoice={invoice?.invoice_number}
                      onView={onHistory}
                    />
                  ))}
                </tbody>
              </table>
            )}
          </CardContent>
        </Card>
      </aside>
    </div>
  );
}

// ================================ History ================================

// ONE QUERY, TWO PLACES. The create tab shows the last five returns beside the form and the
// history tab shows the whole list, and both read the same query key, so there is one request,
// one cache entry and one population. Two lists of returns that can disagree is a worse screen
// than a wide page with one column on it.
function useReturnsHistory(branchId: string, limit = 100, filters: ReturnsFilters = {}) {
  return useQuery({
    // THE FILTERS ARE PART OF THE KEY. A cache entry keyed on the branch alone would answer the
    // filtered question with the unfiltered page - the reader would narrow the history and see
    // the same rows, which is the worst answer a filter can give.
    queryKey: ['returns', branchId, limit, filters],
    queryFn: () => listReturnsPage(branchId, limit, 0, filters),
    enabled: !!branchId,
  });
}

// THE ROW, DRAWN ONCE. Seven columns at every width put the date and the money off the left
// edge at 390, so the row is one composition with labelled cells; `dense` is the same
// composition at the width the create tab's side column has, where the viewport is wide but the
// column is not.
function ReturnHistoryRow({
  r,
  onView,
  dense = false,
  highlightInvoice,
}: {
  r: ReturnSummary;
  onView?: () => void;
  dense?: boolean;
  highlightInvoice?: string;
}) {
  const sameInvoice = !!highlightInvoice && r.original_invoice_number === highlightInvoice;
  // THE QUESTION THE FORM CANNOT ANSWER, WHERE IT CAN BE READ. A pharmacist looking at a
  // returnable invoice needs to know whether that invoice has already been returned, and a row
  // that says so beside the invoice number answers it without a second list or a second read.
  const invoiceCell = (
    <span className="flex items-center gap-1">
      <span data-returns-invoice-ref="">{r.original_invoice_number}</span>
      {sameInvoice && (
        <Badge tone="warning" data-returns-same-invoice="">
          {t('returns.same_invoice')}
        </Badge>
      )}
    </span>
  );
  if (dense) {
    // TWO LINES, FOUR FACTS: the note and what it paid back, then the invoice it was against and
    // when. The refund method and the reason are the history tab's business - this column exists
    // to answer "was this invoice already returned", and every extra fact costs a line of scan.
    // The hooks are the same ones the table row carries, so a check that reads a row reads this.
    return (
      <tr data-returns-history-row={r.id} className="block border-b border-border/60">
        <td className="flex items-baseline justify-between gap-2 p-2 pb-0 font-mono">
          <span data-returns-number="">{r.return_number}</span>
          <span className="tabular-nums text-ink" data-returns-total="">
            {formatMoney(r.total, r.currency_code)}
          </span>
        </td>
        <td className="flex items-baseline justify-between gap-2 p-2 pt-1 text-xs text-ink-muted">
          {invoiceCell}
          <span data-returns-date="">{formatDateTime(r.created_at)}</span>
        </td>
      </tr>
    );
  }
  return (
    <tr
      data-returns-history-row={r.id}
      className="border-b border-border/60 max-sm:mb-3 max-sm:block max-sm:rounded-[var(--radius-md)] max-sm:border max-sm:p-2"
    >
      <td className="p-2 font-mono text-ink-muted max-sm:flex max-sm:justify-between">
        <span className="text-xs text-ink-muted sm:hidden">{t('returns.return_number')}</span>
        <span data-returns-number="">{r.return_number}</span>
      </td>
      <td className="p-2 font-mono text-ink-muted max-sm:flex max-sm:justify-between">
        <span className="text-xs text-ink-muted sm:hidden">{t('returns.against_invoice')}</span>
        {invoiceCell}
      </td>
      <td className="p-2 tabular-nums text-ink max-sm:flex max-sm:justify-between">
        <span className="text-xs text-ink-muted sm:hidden">{t('returns.refund_total')}</span>
        <span data-returns-total="">{formatMoney(r.total, r.currency_code)}</span>
      </td>
      <td className="p-2 max-sm:flex max-sm:justify-between">
        <span className="text-xs text-ink-muted sm:hidden">{t('returns.refund_method')}</span>
        <span data-returns-method="">
          <Badge tone="neutral">{t(`returns.method_${r.refund_method}`)}</Badge>
        </span>
      </td>
      <td className="p-2 max-sm:flex max-sm:justify-between">
        <span className="text-xs text-ink-muted sm:hidden">{t('returns.kind')}</span>
        {/* EXCHANGE OR RETURN ONLY, AS ITS OWN ANSWER. The kind comes from the API rather than
            from the absence of an exchange here, because a screen that infers it from a null
            cannot tell "no exchange" from "the read did not join it". */}
        <span data-returns-kind={r.kind ?? 'return_only'}>
          {r.kind === 'exchange' ? (
            <Badge tone="primary">
              {t('returns.kind_exchange')}
              {r.exchange?.new_invoice_number ? ` · ${r.exchange.new_invoice_number}` : ''}
            </Badge>
          ) : (
            <Badge tone="neutral">{t('returns.kind_return_only')}</Badge>
          )}
        </span>
      </td>
      <td className="p-2 text-xs text-ink-faint max-sm:flex max-sm:justify-between">
        <span className="text-xs text-ink-muted sm:hidden">{t('returns.date_time')}</span>
        <span data-returns-date="">{formatDateTime(r.created_at)}</span>
      </td>
      <td className="p-2 text-xs text-ink-muted max-sm:flex max-sm:justify-between">
        <span className="text-xs text-ink-muted sm:hidden">{t('returns.reason')}</span>
        <span data-returns-reason="">{r.reason ?? '—'}</span>
      </td>
      {onView && (
        <td className="p-2 text-end max-sm:block max-sm:text-start">
          {/* 44 TALL: «عرض» measured 52x36 hit-tested, thirteen of them in a hundred-row
              history, every one a thumb miss on a phone. */}
          <Button
            size="sm"
            variant="ghost"
            className="min-h-11"
            data-returns-view=""
            onClick={onView}
          >
            {t('returns.view')}
          </Button>
        </td>
      )}
    </tr>
  );
}

function HistoryTab({ branchId, onCreate }: { branchId: string; onCreate: () => void }) {
  const [detailId, setDetailId] = useState<string | null>(null);
  // THE HISTORY IS A QUESTION, NOT A LIST. The owner's sentence is about a manager asking what
  // came back and what was done with the money, so each control below is one of those questions
  // and the API answers all of them.
  const [filters, setFilters] = useState<ReturnsFilters>({});
  const setFilter = (key: keyof ReturnsFilters, value: string) =>
    setFilters((current) => ({ ...current, [key]: value || undefined }));
  // A PAGE IS NOT THE HISTORY. The list request asks for a hundred rows and the API answers
  // with the branch's total beside them; the screen read only the rows, so a branch with a
  // hundred and thirty-seven returns showed a hundred and said nothing about the other
  // thirty-seven. On a screen that pays money back, a truncated list that looks complete is
  // the same defect as an empty state over a failed read.
  const [limit, setLimit] = useState(100);
  const listQuery = useReturnsHistory(branchId, limit, filters);
  const rows = listQuery.data?.data ?? [];
  const total = listQuery.data?.meta.total ?? rows.length;

  return (
    <>
      <Card>
        <CardContent className="pt-6">
          {listQuery.isError ? (
            // A failed read is not "no returns yet". On a screen that pays money
            // back, an empty list where the truth is unknown is the worst of the
            // two answers, so the error is shown and the empty state is not.
            // A FAILED READ IS A STATE WITH AN ACTION. The purchases branch failure carries
            // «إعادة المحاولة»; this one told the reader the truth and then left them to find
            // the reload themselves, which on a screen that pays money back is a dead end.
            <div className="flex flex-col items-center gap-2 py-6">
              {/* A FAILED READ NAMES WHAT FAILED. «تعذر إتمام العملية» is the same words whatever
                  broke, so the reader is told something went wrong and nothing about what. The
                  screen owns the subject («سجل المرتجعات») and the escalation key, which is the
                  composer the notifications lane built for exactly this. */}
              <p role="alert" className="text-center text-sm text-danger">
                {formatLoadErrorMessage(
                  listQuery.error,
                  t('returns.tab_history'),
                  t('common.load_failed'),
                )}
              </p>
              <Button
                variant="outline"
                size="sm"
                className="min-h-11"
                data-returns-retry=""
                disabled={listQuery.isFetching}
                onClick={() => void listQuery.refetch()}
              >
                {t('common.retry')}
              </Button>
            </div>
          ) : listQuery.isLoading ? (
            <div className="flex justify-center py-8">
              <Spinner />
            </div>
          ) : rows.length === 0 ? (
            // AN EMPTY STATE NAMES THE NEXT ACTION. "No returns yet" says what is absent and
            // stops; the page it sits on has exactly one thing to do, and a person who has just
            // been told there is nothing here should not have to find the tab that changes it.
            // This is the product rule, not this page's taste: an empty state that can name the
            // next step names it, and only the ones that genuinely have no next step (a report
            // with no data for a period) are allowed to say only what is missing.
            <div className="flex flex-col items-center gap-2 py-6">
              {/* A FILTERED EMPTY IS NOT AN EMPTY BRANCH. "No returns yet" over a history that
                  holds returns but none matching the question is the same lie as an empty list
                  over a failed read, so the two states say different things and the filtered one
                  offers the way back. */}
              <p className="text-center text-sm text-ink-muted">
                {Object.values(filters).some(Boolean)
                  ? t('returns.empty_filtered')
                  : t('returns.empty')}
              </p>
              {/* NOT THE TAB'S WORDS. The tab says where you are («إنشاء مرتجع»); the button
                  says what to do about there being nothing here. Two controls with one label
                  is the same defect the confirmation dialog had tonight, one screen over. */}
              {/* 44 TALL, NOT 36. Hit-tested: the small button measured 111x36, and a target a
                  thumb misses on a phone is the same defect as a fact that is not drawn. */}
              <Button
                variant="outline"
                size="sm"
                className="min-h-11"
                onClick={onCreate}
                data-returns-empty-action=""
              >
                {t('returns.empty_action')}
              </Button>
            </div>
          ) : (
            <>
              <div className="mb-3 flex flex-wrap items-end gap-2" data-returns-filters="">
                <div className="flex flex-1 flex-col gap-1">
                  <Label htmlFor="returns-search" className="text-xs">
                    {t('returns.filter_search')}
                  </Label>
                  <Input
                    id="returns-search"
                    data-returns-filter="search"
                    value={filters.search ?? ''}
                    onChange={(e) => setFilter('search', e.target.value)}
                    placeholder={t('returns.filter_search_hint')}
                  />
                </div>
                <div className="flex flex-col gap-1">
                  <Label htmlFor="returns-kind" className="text-xs">
                    {t('returns.kind')}
                  </Label>
                  <Select
                    id="returns-kind"
                    data-returns-filter="kind"
                    value={filters.kind ?? ''}
                    onChange={(e) => setFilter('kind', e.target.value)}
                  >
                    <option value="">{t('returns.filter_any')}</option>
                    <option value="exchange">{t('returns.kind_exchange')}</option>
                    <option value="return_only">{t('returns.kind_return_only')}</option>
                  </Select>
                </div>
                <div className="flex flex-col gap-1">
                  <Label htmlFor="returns-method" className="text-xs">
                    {t('returns.refund_method')}
                  </Label>
                  <Select
                    id="returns-method"
                    data-returns-filter="refund_method"
                    value={filters.refund_method ?? ''}
                    onChange={(e) => setFilter('refund_method', e.target.value)}
                  >
                    <option value="">{t('returns.filter_any')}</option>
                    <option value="cash">{t('returns.method_cash')}</option>
                    <option value="store_credit">{t('returns.method_store_credit')}</option>
                    <option value="card">{t('returns.method_card')}</option>
                  </Select>
                </div>
                <div className="flex flex-col gap-1">
                  <Label htmlFor="returns-from" className="text-xs">
                    {t('returns.filter_from')}
                  </Label>
                  <Input
                    id="returns-from"
                    type="date"
                    data-returns-filter="date_from"
                    value={filters.date_from ?? ''}
                    onChange={(e) => setFilter('date_from', e.target.value)}
                  />
                </div>
                <div className="flex flex-col gap-1">
                  <Label htmlFor="returns-to" className="text-xs">
                    {t('returns.filter_to')}
                  </Label>
                  <Input
                    id="returns-to"
                    type="date"
                    data-returns-filter="date_to"
                    value={filters.date_to ?? ''}
                    onChange={(e) => setFilter('date_to', e.target.value)}
                  />
                </div>
                {Object.values(filters).some(Boolean) && (
                  <Button
                    variant="ghost"
                    size="sm"
                    className="min-h-11"
                    data-returns-filter-clear=""
                    onClick={() => setFilters({})}
                  >
                    {t('returns.filter_clear')}
                  </Button>
                )}
              </div>
              {/* The same reflow as the create table: seven columns at every width put the
                  date and the money off the left edge at 390. One composition, labelled cells
                  on a phone. */}
              <table className="w-full text-sm max-sm:block">
                <thead className="max-sm:hidden">
                  <tr className="border-b border-border text-xs text-ink-muted">
                    <th className="p-2 text-start">{t('returns.return_number')}</th>
                    <th className="p-2 text-start">{t('returns.against_invoice')}</th>
                    <th className="p-2 text-start">{t('returns.refund_total')}</th>
                    <th className="p-2 text-start">{t('returns.refund_method')}</th>
                    <th className="p-2 text-start">{t('returns.kind')}</th>
                    <th className="p-2 text-start">{t('returns.date_time')}</th>
                    <th className="p-2 text-start">{t('returns.reason')}</th>
                    <th className="p-2 text-start"></th>
                  </tr>
                </thead>
                <tbody className="max-sm:block">
                  {rows.map((r) => (
                    <ReturnHistoryRow key={r.id} r={r} onView={() => setDetailId(r.id)} />
                  ))}
                </tbody>
              </table>
              <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
                <p className="text-xs text-ink-muted" data-returns-count="">
                  {total > rows.length
                    ? t('returns.showing_of')
                        .replace('{shown}', String(rows.length))
                        .replace('{total}', String(total))
                    : t('returns.count_all').replace('{n}', String(total))}
                </p>
                {total > rows.length && (
                  <Button
                    size="sm"
                    variant="outline"
                    data-returns-load-more=""
                    disabled={listQuery.isFetching}
                    onClick={() => setLimit((l) => l + 100)}
                  >
                    {t('returns.load_more')}
                  </Button>
                )}
              </div>
            </>
          )}
        </CardContent>
      </Card>
      {detailId && <ReturnDetailModal returnId={detailId} onClose={() => setDetailId(null)} />}
    </>
  );
}

function ReturnDetailModal({ returnId, onClose }: { returnId: string; onClose: () => void }) {
  const query = useQuery({ queryKey: ['return', returnId], queryFn: () => getReturn(returnId) });
  const detail = query.data;
  return (
    <Modal
      open
      onClose={onClose}
      title={t('returns.detail')}
      className="sheet-max-h max-w-2xl overflow-y-auto"
    >
      {/* A FAILED READ IS NOT A LOADING READ. `isLoading || !detail` put a spinner on the
          screen for a request that had already failed, so a credit note that could not be
          read looked like one that was still arriving - forever. */}
      {query.isError ? (
        <p role="alert" className="py-6 text-center text-sm text-danger">
          {formatApiErrorMessage(query.error)}
        </p>
      ) : query.isLoading || !detail ? (
        <div className="flex justify-center py-8">
          <Spinner />
        </div>
      ) : (
        <>
          <CreditNoteView detail={detail} />
          <div className="mt-4 flex justify-end gap-2 border-t border-border pt-4">
            <Button variant="outline" onClick={() => printPageBox('.receipt-print')}>
              {t('returns.print')}
            </Button>
          </div>
          <PrintableCreditNote detail={detail} />
        </>
      )}
    </Modal>
  );
}

// ================================ shared views ================================

function CreditNoteView({ detail }: { detail: ReturnDetail }) {
  return (
    <div className="space-y-4" data-returns-credit-note="">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="text-lg font-semibold text-ink">{detail.return_number}</div>
          <div className="text-xs text-ink-muted">
            {t('returns.against_invoice')}:{' '}
            <span className="font-mono">{detail.original_invoice_number}</span>
          </div>
          {/* WHEN THE MONEY WENT BACK. A credit note that names only its number cannot be
              matched to a drawer or a shift, and this view had no date at all. */}
          <div className="text-xs text-ink-faint" data-returns-credit-date="">
            {formatDateTime(detail.created_at)}
          </div>
        </div>
        <Badge tone="neutral">{t(`returns.method_${detail.refund_method}`)}</Badge>
      </div>
      <table className="w-full text-sm max-sm:block">
        <thead className="max-sm:hidden">
          <tr className="border-b border-border text-xs text-ink-muted">
            <th className="p-2 text-start">{t('returns.medication')}</th>
            <th className="p-2 text-start">{t('returns.quantity')}</th>
            <th className="p-2 text-start">{t('returns.condition')}</th>
            <th className="p-2 text-start">{t('returns.stock_disposition')}</th>
            <th className="p-2 text-start">{t('returns.line_total')}</th>
          </tr>
        </thead>
        <tbody>
          {detail.items.map((item) => (
            <tr
              key={item.id}
              data-returns-credit-line={item.id}
              className="border-b border-border/60 max-sm:block max-sm:py-2"
            >
              <td className="p-2 font-medium text-ink">
                {item.trade_name_ar ?? item.trade_name}
                {item.packaging_name_ar && (
                  <span className="ms-1 text-xs text-ink-faint">({item.packaging_name_ar})</span>
                )}
              </td>
              <td className="p-2 tabular-nums text-ink-muted max-sm:flex max-sm:justify-between">
                <span className="text-xs text-ink-muted sm:hidden">{t('returns.quantity')}</span>
                <span>{item.quantity}</span>
              </td>
              <td className="p-2 max-sm:flex max-sm:justify-between">
                <span className="text-xs text-ink-muted sm:hidden">{t('returns.condition')}</span>
                {item.condition === 'damaged' ? (
                  <span className="text-danger">{t('returns.condition_damaged')}</span>
                ) : item.condition === 'sound' ? (
                  <span className="text-ink-muted">{t('returns.condition_sound')}</span>
                ) : (
                  <span className="text-ink-faint">{t('returns.condition_unrecorded')}</span>
                )}
              </td>
              {/* WHAT THE BUILD DID WITH THE PACK, which is a different fact from what the
                  pharmacist said about it. The API has carried `stock_disposition` since
                  20261218000100 and the screen never drew it: a credit note said «تالف» and
                  left the reader to infer that nothing went back on the shelf. */}
              <td className="p-2 max-sm:flex max-sm:justify-between">
                <span className="text-xs text-ink-muted sm:hidden">
                  {t('returns.stock_disposition')}
                </span>
                <span data-returns-disposition={item.stock_disposition ?? 'unrecorded'}>
                  {item.stock_disposition === 'restocked' ? (
                    <span className="text-ink-muted">{t('returns.disposition_restocked')}</span>
                  ) : item.stock_disposition === 'damaged_not_sellable' ? (
                    <span className="text-danger">
                      {t('returns.disposition_damaged_not_sellable')}
                    </span>
                  ) : item.stock_disposition === 'held_for_inspection' ? (
                    <span className="text-warning-ink">
                      {t('returns.disposition_held_for_inspection')}
                    </span>
                  ) : item.stock_disposition === 'not_restocked_unbatched' ? (
                    /* A line that came from no batch: the sale line had less stock behind
                       it than it sold, so the return credited the variance and no shelf
                       moved. It is not "not recorded" - the pharmacist answered, and the
                       answer is on the line beside this. */
                    <span className="text-ink-muted">
                      {t('returns.disposition_not_restocked_unbatched')}
                    </span>
                  ) : (
                    <span className="text-ink-faint">{t('returns.disposition_unrecorded')}</span>
                  )}
                </span>
                {/* WHICH LOT WENT BACK ON THE SHELF. `restocked` without a lot cannot be
                    defended in a FEFO audit, and an expired pack put back as sellable is
                    invisible without the expiry. A null lot is stated as «بلا دفعة» - it means
                    NO BATCH EXISTED, and a blank there would read as "nobody looked". */}
                {item.stock_disposition === 'restocked' && (
                  <span
                    className="block text-xs text-ink-faint"
                    data-returns-lot={item.lot ?? 'none'}
                  >
                    {item.lot
                      ? `${t('returns.lot')} ${item.lot} · ${t('returns.expiry')} ${
                          item.expiry ? formatDate(item.expiry) : '—'
                        }`
                      : t('returns.lot_none')}
                  </span>
                )}
              </td>
              <td className="p-2 tabular-nums text-ink max-sm:flex max-sm:justify-between">
                <span className="text-xs text-ink-muted sm:hidden">{t('returns.line_total')}</span>
                <span data-returns-note-line-total="">
                  {formatMoney(item.line_total, detail.currency_code)}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="space-y-0.5 border-t border-border pt-2 text-sm">
        <div className="flex justify-between text-ink-muted">
          <span>{t('returns.subtotal')}</span>
          <span className="tabular-nums" data-returns-note-subtotal="">
            {formatMoney(detail.subtotal, detail.currency_code)}
          </span>
        </div>
        {Number(detail.tax_amount) > 0 && (
          <div className="flex justify-between text-ink-muted">
            <span>{t('receipt.tax')}</span>
            <span className="tabular-nums">
              {formatMoney(detail.tax_amount, detail.currency_code)}
            </span>
          </div>
        )}
        <div className="flex justify-between text-base font-bold text-ink">
          <span>{t('returns.refund_total')}</span>
          <span className="tabular-nums" data-returns-note-total="">
            {formatMoney(detail.total, detail.currency_code)}
          </span>
        </div>
      </div>
      {detail.reason && (
        <p className="text-xs text-ink-muted">
          {t('returns.reason')}: {detail.reason}
        </p>
      )}
    </div>
  );
}

/**
 * Browser-print fallback (mirrors PrintableReceipt in pos/page.tsx): hidden on
 * screen, the only visible element in print media (.receipt-print, globals.css).
 */
/**
 * THE UNIT ON THE PAPER IS THE APP'S OWN, NOT THE WIRE'S CODE.
 *
 * This sheet printed `detail.currency_code` - the literal "EGP" the API sends - while the sale
 * receipt and the Z report, from the same system and often for the same money, printed «ج.م».
 * A customer holding a credit note and the receipt it refers to read two currencies, and neither
 * of them is wrong: both are units, which is why the money gate passed all three sheets. It was
 * found by check:receipt-print finally measuring all three side by side (2026-12-19).
 *
 * DECIDED, NOT ASKED: the owner's standing instruction of 16 Dec, 18:01 - «حل المشاكل كلها واي
 * قرار يتطلب موافقة قم بأخذها نيابة عني بشرط الأنسب والافضل علي المدي البعيد» - makes this his
 * delegated call, and the long-term-best answer is one unit in an Arabic-first product for
 * Egyptian pharmacies. It is also the reversible one: one word, and «ج.م» is what two of the
 * three sheets already print.
 */
function PrintableCreditNote({ detail }: { detail: ReturnDetail }) {
  return (
    <div className="receipt-print receipt-sheet receipt-w-sheet mx-auto">
      <p className="text-lg font-bold">{t('returns.credit_note')}</p>
      <hr />
      <div className="flex justify-between text-xs">
        <Ltr className="font-mono">{detail.return_number}</Ltr>
        {/* THE PAPER CARRIES THE INSTANT, NOT JUST THE DAY. A credit note is kept with the
            invoice it reverses, and the drawer it came out of is counted by shift: a date
            with no time cannot be matched to either. */}
        <Ltr className="tabular-nums">{formatDateTime(detail.created_at)}</Ltr>
      </div>
      <div className="text-xs">
        {t('returns.against_invoice')}:{' '}
        <span className="font-mono">{detail.original_invoice_number}</span>
      </div>
      <hr />
      {/* Same geometry as the sale receipt: fixed columns, and the amount cell
          is an LTR island whose end is its right edge, so every number on the
          credit note shares one right edge. */}
      <table className="w-full text-xs">
        <colgroup>
          <col />
          <col style={{ width: '70px' }} />
          <col style={{ width: '30px' }} />
        </colgroup>
        <tbody>
          {detail.items.map((item) => (
            <tr key={item.id}>
              <td className="py-0.5 pe-2 text-start">
                {item.trade_name_ar ?? item.trade_name}
                <span className="text-xs text-ink-muted">
                  {' '}
                  ({Number(item.quantity)} × {item.packaging_name_ar})
                </span>
                {/* THE SHEET SAYS WHERE THE PACK WENT. The screen's condition is what the
                    pharmacist said; this is what the build did with it, and on paper it is
                    the difference between stock that can be sold and stock that cannot. */}
                <span className="block text-xs text-ink-muted">
                  {item.stock_disposition === 'restocked'
                    ? t('returns.disposition_restocked')
                    : item.stock_disposition === 'damaged_not_sellable'
                      ? t('returns.disposition_damaged_not_sellable')
                      : item.stock_disposition === 'held_for_inspection'
                        ? t('returns.disposition_held_for_inspection')
                        : item.stock_disposition === 'not_restocked_unbatched'
                          ? t('returns.disposition_not_restocked_unbatched')
                          : t('returns.disposition_unrecorded')}
                  {item.stock_disposition === 'restocked'
                    ? item.lot
                      ? ` · ${t('returns.lot')} ${item.lot}`
                      : ` · ${t('returns.lot_none')}`
                    : ''}
                </span>
              </td>
              <td dir="ltr" className="py-0.5 text-end tabular-nums">
                <Ltr>{formatAmount(item.line_total)}</Ltr>
              </td>
              <td className="py-0.5 ps-1 text-start">{currencySymbol(detail.currency_code)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <hr />
      <table className="w-full text-xs">
        <colgroup>
          <col />
          <col style={{ width: '70px' }} />
          <col style={{ width: '30px' }} />
        </colgroup>
        <tbody>
          <tr>
            <td className="py-0.5 text-start">{t('returns.subtotal')}</td>
            <td dir="ltr" className="py-0.5 text-end tabular-nums">
              <Ltr>{formatAmount(detail.subtotal)}</Ltr>
            </td>
            <td className="py-0.5 ps-1 text-start">{currencySymbol(detail.currency_code)}</td>
          </tr>
          {Number(detail.tax_amount) > 0 && (
            <tr>
              <td className="py-0.5 text-start">{t('receipt.tax')}</td>
              <td dir="ltr" className="py-0.5 text-end tabular-nums">
                <Ltr>{formatAmount(detail.tax_amount)}</Ltr>
              </td>
              <td className="py-0.5 ps-1 text-start">{currencySymbol(detail.currency_code)}</td>
            </tr>
          )}
          <tr className="font-bold">
            <td className="py-0.5 text-start">{t('returns.refund_total')}</td>
            <td dir="ltr" className="py-0.5 text-end tabular-nums">
              <Ltr>{formatAmount(detail.total)}</Ltr>
            </td>
            <td className="py-0.5 ps-1 text-start">{currencySymbol(detail.currency_code)}</td>
          </tr>
        </tbody>
      </table>
      {detail.reason && (
        <p className="mt-2 receipt-fine">
          {t('returns.reason')}: {detail.reason}
        </p>
      )}
      <p className="mt-2 receipt-fine">{t('returns.print_footer')}</p>
    </div>
  );
}
