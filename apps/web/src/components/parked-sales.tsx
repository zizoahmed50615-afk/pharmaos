'use client';

import { Badge, Button, ConfirmDialog, Input, Label, Modal, Spinner } from '@pharmaos/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';

import {
  ApiRequestError,
  cancelParkedSale,
  listParkedSales,
  parkSale,
  requeueParkedSale,
  resumeParkedSale,
  type ParkedSale,
  type ParkedSaleCartLine,
  type ParkedSaleCustomer,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { formatDateTime, formatMoney } from '@/lib/format';
import { t, formatApiErrorMessage } from '@/lib/i18n';
import { parkedAge } from '@/lib/parked-age';
import { toast } from '@/lib/toast-store';

// The page size listParkedSales asks for (lib/api.ts). The panel does not paginate: when the answer
// comes back this full there may be more carts than it can show, and it says so.
const PARKED_PAGE = 100;

const onErr = (e: unknown) => toast.error(formatApiErrorMessage(e));

/**
 * Park the current cart (WAVE 2 / B18) — "تعليق البيع".
 *
 * Parking books nothing: no stock is reserved and no money moves, so a parked
 * cart can never make the drawer disagree with reality. The cart is stored as the
 * POS built it, which is what makes resuming "give me that cart back" instead of
 * a re-entry. The customer rides along as a display snapshot (name/phone) while
 * `customer_id` stays the real link.
 */
export function ParkSaleModal({
  branchId,
  lines,
  customer,
  expectedTotal,
  currency,
  onClose,
  onParked,
}: {
  branchId: string;
  lines: ParkedSaleCartLine[];
  customer: ParkedSaleCustomer | null;
  expectedTotal: string;
  currency: string;
  onClose: () => void;
  onParked: (row: ParkedSale) => void;
}) {
  const [label, setLabel] = useState('');

  const mut = useMutation({
    mutationFn: () =>
      parkSale({
        branch_id: branchId,
        cart: { lines, customer },
        label: label.trim() || null,
        customer_id: customer?.id ?? null,
        expected_total: expectedTotal || null,
        currency_code: currency,
      }),
    onSuccess: (row) => {
      toast.success(t('parked.parked_ok'));
      onParked(row);
    },
    onError: onErr,
  });

  return (
    <Modal open onClose={onClose} title={t('parked.park_title')}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (lines.length > 0 && !mut.isPending) mut.mutate();
        }}
      >
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-md)] border border-border bg-surface p-3 text-sm">
          <span className="text-ink-muted">
            {t('parked.col_lines')}:{' '}
            <span className="tabular-nums font-semibold">{lines.length}</span>
          </span>
          <span className="text-ink-muted">
            {t('parked.expected_total')}:{' '}
            <span className="tabular-nums font-semibold">
              {formatMoney(expectedTotal, currency)}
            </span>
          </span>
        </div>
        <div className="space-y-1.5">
          <Label>{t('parked.label')}</Label>
          <Input
            aria-label={t('parked.label')}
            value={label}
            maxLength={120}
            autoFocus
            onChange={(e) => setLabel(e.target.value)}
            placeholder={t('parked.label_placeholder')}
          />
        </div>
        {customer && (
          <p className="text-sm text-ink-muted">
            {t('parked.col_customer')}: <span className="font-semibold">{customer.name}</span>
          </p>
        )}
        <p className="text-xs text-ink-muted">{t('parked.park_hint')}</p>
        <div className="flex justify-end gap-2 border-t border-border pt-4">
          <Button type="button" variant="outline" onClick={onClose}>
            {t('users.cancel')}
          </Button>
          <Button type="submit" disabled={lines.length === 0 || mut.isPending}>
            {mut.isPending ? t('parked.park_confirm') : t('parked.park')}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

/**
 * The branch's parked carts (WAVE 2 / B18): who it is for, what it holds, what it
 * was worth when it was parked, and when. Resuming hands the cart back to the POS;
 * the parked row is closed (status resumed, linked to the invoice) when that sale
 * actually completes, so an abandoned cart never silently disappears.
 */
export function ParkedSalesModal({
  branchId,
  currency,
  activeId,
  hasCart,
  onClose,
  onResume,
  onRequeued,
}: {
  branchId: string;
  currency: string;
  /** The parked cart currently loaded in the POS, if any. */
  activeId: string | null;
  /** The POS already holds a cart (resuming would replace it). */
  hasCart: boolean;
  onClose: () => void;
  onResume: (row: ParkedSale) => void;
  /** The cart went back to the queue, so the POS should stop calling it resumed. */
  onRequeued?: (row: ParkedSale) => void;
}) {
  const qc = useQueryClient();
  const meId = useAuth((s) => s.user?.id ?? null);
  // The server lets a manager release a cart another till claimed (parked_sale_service.requeue: the
  // claimer, or a manager). The screen has to know the same two roles, or it offers a control that
  // answers 403 - or hides the only way to free a cart whose cashier has gone home.
  const role = useAuth((s) => s.user?.role ?? null);
  const isManager = role === 'super_admin' || role === 'branch_manager';
  const [resumeTarget, setResumeTarget] = useState<ParkedSale | null>(null);
  const [cancelTarget, setCancelTarget] = useState<ParkedSale | null>(null);

  // EVERY CART THIS BRANCH IS HOLDING, INCLUDING THE ONE ANOTHER TILL HAS.
  //
  // A resume CLAIMS the cart (parked_sale_service.resume flips it to `resumed` for the cashier who
  // took it), so a cart whose cashier went off shift, whose terminal died, or who simply walked away
  // is neither open nor this till's. Filtering to "open plus mine" drew it nowhere: invisible in every
  // list, and every other till refused with E-PRK-001 when it tried to take it. Nothing requeues on
  // shift close, so the customer's cart sat there until somebody called the API by hand. The row is
  // drawn now, says who holds it and since when, and a manager gets the release the server allows.
  const listQuery = useQuery({
    queryKey: ['parked-sales', branchId, meId],
    queryFn: () => listParkedSales(branchId, 'all'),
    enabled: !!branchId,
  });
  const rows = (listQuery.data ?? []).filter(
    (row) => row.status === 'parked' || row.status === 'resumed',
  );
  // THE PRICE MOVED SINCE IT WAS PARKED. A parked cart is a snapshot, not a price reservation: the
  // sale prices from the catalogue when it is rung, so a shelf price that moved under a held cart
  // makes the panel's figure a number the invoice will not honour. Measured on the real stack: parked
  // at 30.00, moved to 35.00, the panel still said 30.00 and the sale answered 409 E-SYN-001 - the
  // cashier's only paths were a refusal to decode or a charge 5.00 above what they read out.
  const currentOf = (row: ParkedSale): string | null => row.current_total ?? null;
  const priceMoved = (row: ParkedSale): boolean => {
    const now = currentOf(row);
    if (!now) return false;
    if (!row.expected_total) return true;
    return Number(now) !== Number(row.expected_total);
  };

  /** Who is holding the cart: nobody, this till, or another till. */
  const claimOf = (row: ParkedSale): 'free' | 'mine' | 'other' => {
    if (row.status !== 'resumed') return 'free';
    return meId && row.resumed_by === meId ? 'mine' : 'other';
  };

  const cancelMut = useMutation({
    mutationFn: (row: ParkedSale) => cancelParkedSale(row.id, branchId),
    onSuccess: () => {
      toast.success(t('parked.cancelled_ok'));
      setCancelTarget(null);
      qc.invalidateQueries({ queryKey: ['parked-sales', branchId] });
    },
    onError: (e) => {
      setCancelTarget(null);
      onErr(e);
    },
  });

  // Resuming is a claim on the server (WAVE 2 / B18): the parked row flips to
  // `resumed` for this cashier before the cart comes back, so two tills can never
  // work the same held cart. A 409 means somebody else already took it.
  const resumeMut = useMutation({
    mutationFn: (row: ParkedSale) => resumeParkedSale(row.id, branchId),
    onSuccess: (_row, parked) => {
      setResumeTarget(null);
      qc.invalidateQueries({ queryKey: ['parked-sales', branchId] });
      onResume(parked);
      onClose();
    },
    onError: (e) => {
      setResumeTarget(null);
      qc.invalidateQueries({ queryKey: ['parked-sales', branchId] });
      if (e instanceof ApiRequestError && e.code === 'E-PRK-001') {
        toast.error(t('parked.resumed_elsewhere'));
        return;
      }
      onErr(e);
    },
  });

  const requeueMut = useMutation({
    mutationFn: (row: ParkedSale) => requeueParkedSale(row.id, branchId),
    onSuccess: (_row, parked) => {
      toast.success(t('parked.requeued_ok'));
      qc.invalidateQueries({ queryKey: ['parked-sales', branchId] });
      onRequeued?.(parked);
    },
    onError: (e) => {
      // Not ours (or already closed): the truth is on the server, so reload it.
      qc.invalidateQueries({ queryKey: ['parked-sales', branchId] });
      if (e instanceof ApiRequestError && (e.code === 'E-PRK-001' || e.code === 'E-AUTH-002')) {
        toast.error(t('parked.requeue_failed'));
        return;
      }
      onErr(e);
    },
  });

  const pick = (row: ParkedSale) => {
    if (hasCart) {
      setResumeTarget(row);
      return;
    }
    resumeMut.mutate(row);
  };

  // WHAT THE DELETE IS ABOUT TO DESTROY, IN ONE SENTENCE. The total's slot fell back to «بدون عميل»
  // when a cart had no recorded total, so the confirmation told the cashier the cart had no customer
  // in the place where the money goes - a sentence about the wrong fact, in the one dialog where the
  // cashier decides whether to destroy a customer's order. A missing total is now absent instead.
  const cancelMessage = (row: ParkedSale): string => {
    const money = row.expected_total
      ? formatMoney(row.expected_total, row.currency_code ?? currency)
      : '';
    const items = `${row.cart.lines
      .slice(0, 4)
      .map((l) => l.name)
      .filter(Boolean)
      .join('، ')}${
      row.cart.lines.length > 4
        ? ` ${t('parked.items_more', { count: row.cart.lines.length - 4 })}`
        : ''
    }`;
    return `${[row.label || t('parked.no_label'), money, items].filter(Boolean).join(' — ')}. ${t(
      'parked.confirm_cancel',
    )}`;
  };

  // Both layouts render the same actions from one place, so a button cannot exist
  // in the table and be missing from the stacked cards, and the disabled rules
  // cannot drift between them.
  //
  // Round 1 of the design council, all three judges: discarding a held sale sat as
  // plain grey text immediately beside the filled blue استئناف, one mis-tap from
  // the action the cashier was aiming at, in the quietest style on the row. It is
  // now destructive on its face, behind a rule that separates it from resume, and
  // it says what it does - the old label read as "cancel the hold" rather than
  // "delete this sale". The confirmation it already had names the sale and its
  // total.
  const renderActions = (
    row: ParkedSale,
    active: boolean,
    claim: 'free' | 'mine' | 'other',
    alignEnd: boolean,
  ) => (
    <div className={`flex flex-nowrap items-center gap-2${alignEnd ? ' justify-end' : ''}`}>
      {claim === 'mine' || (claim === 'other' && isManager) ? (
        <Button
          size="sm"
          variant="outline"
          className="h-11"
          disabled={requeueMut.isPending}
          onClick={() => requeueMut.mutate(row)}
        >
          {t('parked.requeue')}
        </Button>
      ) : claim === 'other' ? (
        // NO BUTTON, AND THE REASON IN WORDS. The server answers 403 to a cashier releasing somebody
        // else's claim, so a disabled control here would be a control with no stated reason; the
        // sentence says who can do it instead of leaving the cashier to guess.
        <p className="text-xs text-ink-muted">{t('parked.held_elsewhere_hint')}</p>
      ) : (
        <>
          {/* 44 AT EVERY WIDTH. The floor was the stores lane's, applied where a mouse is the
              pointer; a till's counter is a touchscreen as often as not, and these two sit side by
              side with one of them throwing the sale away. */}
          <Button
            size="sm"
            className="h-11"
            disabled={active || resumeMut.isPending}
            onClick={() => pick(row)}
          >
            {t('parked.resume')}
          </Button>
          <span aria-hidden className="mx-1 h-6 w-px bg-border" />
          <Button
            size="sm"
            variant="outline"
            className="h-11 border-danger-border text-danger-ink hover:bg-danger-soft hover:text-danger-ink"
            disabled={active || cancelMut.isPending}
            onClick={() => setCancelTarget(row)}
          >
            {t('parked.cancel')}
          </Button>
        </>
      )}
    </div>
  );

  return (
    <>
      <Modal
        open
        onClose={onClose}
        title={t('parked.list_title')}
        closeLabel={t('common.close')}
        className="sheet-max-h max-w-3xl overflow-y-auto lg:max-w-5xl"
      >
        {listQuery.isLoading ? (
          <div className="flex justify-center py-8">
            <Spinner />
          </div>
        ) : listQuery.isError ? (
          <div className="space-y-3 py-6 text-center">
            <p role="alert" className="text-sm font-medium text-danger">
              {formatApiErrorMessage(listQuery.error)}
            </p>
            <Button variant="outline" size="sm" onClick={() => void listQuery.refetch()}>
              {t('common.retry')}
            </Button>
          </div>
        ) : rows.length === 0 ? (
          <div className="space-y-1 py-8 text-center">
            <p className="text-sm text-ink-muted">{t('parked.empty')}</p>
            <p className="text-xs text-ink-muted">{t('parked.empty_hint')}</p>
          </div>
        ) : (
          <>
            {/* THE PRICE IS A SNAPSHOT AND THE SCREEN SAYS SO. A cart parked at 68.00 that rings up at
                71.50 is discovered at the counter by the customer; the panel cannot know whether a
                price moved, and pretending the figure is the live one is the absence of a fact dressed
                as the fact. One sentence above the list covers every row, which is why it is here and
                not repeated on each of twelve cards. */}
            <p className="mb-2 text-xs text-ink-muted" data-parked-price-note="">
              {t('parked.price_note')}
            </p>
            {/* A LIST THAT STOPS AT A LIMIT AND SAYS NOTHING READS AS COMPLETE. The client asks for
                100 rows and the server's meta.total is the length of that page, so neither side can
                state a true total; what the client CAN see is that its own request came back full.
                «100 of an unknown number» is a worse sentence than «100», and both are better than a
                list that looks finished. */}
            {(listQuery.data ?? []).length >= PARKED_PAGE ? (
              <p className="mb-2 text-xs text-ink-muted" data-parked-capped="">
                {t('parked.list_capped', { count: PARKED_PAGE })}
              </p>
            ) : null}
            {/* At 390 the six-column table was 576px wide inside a 308px wrapper
              inside a 358px dialog, so the customer, the line count and the total
              were clipped rather than scrollable into view. Below sm the same rows
              are stacked cards with the label, customer, count, total and time on
              their own lines and the actions on the card; from sm up the table is
              unchanged. One renderActions feeds both, so neither can lose a
              button. */}
            <ul className="space-y-2 sm:hidden" data-parked-cards="">
              {rows.map((row) => {
                const active = row.id === activeId;
                const claim = claimOf(row);
                const customer = row.cart.customer;
                return (
                  <li key={row.id} className="rounded-md border border-border p-3">
                    <div className="flex items-start justify-between gap-2">
                      {/* THE DESCRIPTION IS WHAT A CASHIER LOOKS FOR, SO IT WRAPS. `truncate` cut it
                          with an ellipsis at 390 - a 52-character description lost its tail in the
                          one column that identifies the cart, while the item preview underneath it
                          wrapped onto three lines. Touch has no hover, so an ellipsis here is a fact a
                          phone cannot recover. */}
                      <div className="min-w-0">
                        <p className="break-words font-medium text-ink">
                          {row.label || t('parked.no_label')}
                        </p>
                        <p className="break-words text-xs text-ink-muted">
                          {customer?.name ?? customer?.phone ?? t('parked.no_customer')}
                        </p>
                        {/* THE PHONE IS HOW THE CART IS GIVEN BACK. It used to be drawn only when
                            there was no name, so the one field a cashier needs to call the customer
                            who is coming back for a held sale disappeared the moment a name existed. */}
                        {customer?.name && customer.phone ? (
                          <p className="text-xs text-ink-muted">
                            <span dir="ltr" className="tabular-nums">
                              {customer.phone}
                            </span>
                          </p>
                        ) : null}
                        {row.cart.lines.length > 0 && (
                          <p className="mt-1 text-xs text-ink-muted" data-parked-items="">
                            {row.cart.lines
                              .slice(0, 3)
                              .map((l) => l.name)
                              .filter(Boolean)
                              .join('، ')}
                            {row.cart.lines.length > 3
                              ? ` ${t('parked.items_more', { count: row.cart.lines.length - 3 })}`
                              : ''}
                          </p>
                        )}
                        {/* WHOSE CART IT IS TO ASK ABOUT. The payload carries the parker as an id,
                            and a till cannot turn an id into a name; the server resolves it now. */}
                        {row.created_by_name ? (
                          <p className="mt-1 text-xs text-ink-muted" data-parked-by="">
                            {t('parked.parked_by')}: {row.created_by_name}
                          </p>
                        ) : null}
                      </div>
                      {claim !== 'free' && (
                        <Badge tone="primary">
                          {claim === 'other'
                            ? t('parked.held_elsewhere')
                            : active
                              ? t('parked.in_progress')
                              : t('parked.status_resumed')}
                        </Badge>
                      )}
                    </div>
                    <dl className="mt-2 flex flex-wrap items-baseline gap-x-4 gap-y-1 text-xs text-ink-muted">
                      <div className="flex gap-1">
                        <dt>{t('parked.col_lines')}:</dt>
                        <dd className="tabular-nums text-ink">{row.line_count}</dd>
                      </div>
                      <div className="flex gap-1">
                        <dt>{t('parked.col_total')}:</dt>
                        <dd className="font-semibold tabular-nums text-ink">
                          {row.expected_total
                            ? formatMoney(row.expected_total, row.currency_code ?? currency)
                            : t('parked.total_unknown')}
                        </dd>
                      </div>
                      {priceMoved(row) ? (
                        <div className="flex gap-1" data-parked-current-total="">
                          <dt>{t('parked.current_total')}:</dt>
                          <dd className="font-semibold tabular-nums text-warning-ink">
                            {formatMoney(currentOf(row), row.currency_code ?? currency)}
                          </dd>
                        </div>
                      ) : null}
                      <div className="flex gap-1">
                        <dt>{t('parked.col_time')}:</dt>
                        <dd>
                          {formatDateTime(row.parked_at)}
                          {' · '}
                          <span className="tabular-nums">{parkedAge(row.parked_at)}</span>
                        </dd>
                      </div>
                      {/* SINCE WHEN SOMEBODY ELSE HAS HAD IT. A manager deciding whether to release a
                          cart needs to know whether it was claimed a minute ago or last night. */}
                      {claim === 'other' && row.resumed_at ? (
                        <div className="flex gap-1">
                          <dt>{t('parked.held_since_label')}:</dt>
                          <dd>{formatDateTime(row.resumed_at)}</dd>
                        </div>
                      ) : null}
                    </dl>
                    {priceMoved(row) ? (
                      <p className="mt-1 text-xs text-warning-ink" data-parked-price-moved="">
                        {t('parked.price_moved')}
                      </p>
                    ) : null}
                    <div className="mt-3">{renderActions(row, active, claim, false)}</div>
                  </li>
                );
              })}
            </ul>
            <div className="hidden overflow-x-auto sm:block">
              <table className="w-full min-w-[36rem] text-sm">
                <thead>
                  <tr className="border-b border-border text-xs text-ink-muted">
                    <th className="p-2 text-start">{t('parked.col_label')}</th>
                    <th className="p-2 text-start">{t('parked.col_customer')}</th>
                    <th className="p-2 text-start">{t('parked.col_lines')}</th>
                    <th className="p-2 text-start">{t('parked.col_total')}</th>
                    <th className="p-2 text-start">{t('parked.col_time')}</th>
                    <th className="p-2 text-end">{t('parked.col_actions')}</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => {
                    const active = row.id === activeId;
                    const claim = claimOf(row);
                    const customer = row.cart.customer;
                    return (
                      <tr key={row.id} className="border-b border-border/60 align-top">
                        <td className="p-2">
                          <p className="font-medium text-ink">
                            {row.label || t('parked.no_label')}
                          </p>
                          {row.cart.lines.length > 0 && (
                            <p className="mt-1 text-xs text-ink-muted" data-parked-items="">
                              {row.cart.lines
                                .slice(0, 3)
                                .map((l) => l.name)
                                .filter(Boolean)
                                .join('، ')}
                              {row.cart.lines.length > 3
                                ? ` ${t('parked.items_more', { count: row.cart.lines.length - 3 })}`
                                : ''}
                            </p>
                          )}
                          {row.created_by_name ? (
                            <p className="mt-1 text-xs text-ink-muted" data-parked-by="">
                              {t('parked.parked_by')}: {row.created_by_name}
                            </p>
                          ) : null}
                          {claim !== 'free' && (
                            <Badge tone="primary" className="mt-1">
                              {claim === 'other'
                                ? t('parked.held_elsewhere')
                                : active
                                  ? t('parked.in_progress')
                                  : t('parked.status_resumed')}
                            </Badge>
                          )}
                          {claim === 'other' && row.resumed_at ? (
                            <p className="mt-1 text-xs text-ink-muted">
                              {t('parked.held_since', { time: formatDateTime(row.resumed_at) })}
                            </p>
                          ) : null}
                        </td>
                        <td className="p-2 text-ink-muted">
                          {customer?.name ?? customer?.phone ?? t('parked.no_customer')}
                          {customer?.name && customer.phone ? (
                            <p className="text-xs">
                              <span dir="ltr" className="tabular-nums">
                                {customer.phone}
                              </span>
                            </p>
                          ) : null}
                        </td>
                        <td className="p-2 tabular-nums text-ink-muted">{row.line_count}</td>
                        <td className="whitespace-nowrap p-2 tabular-nums text-ink">
                          {row.expected_total
                            ? formatMoney(row.expected_total, row.currency_code ?? currency)
                            : t('parked.total_unknown')}
                          {priceMoved(row) ? (
                            <p
                              className="text-xs font-semibold text-warning-ink"
                              data-parked-current-total=""
                            >
                              {t('parked.current_total')}:{' '}
                              {formatMoney(currentOf(row), row.currency_code ?? currency)}
                            </p>
                          ) : null}
                          {priceMoved(row) ? (
                            <p className="text-xs text-warning-ink" data-parked-price-moved="">
                              {t('parked.price_moved')}
                            </p>
                          ) : null}
                        </td>
                        <td className="whitespace-nowrap p-2 text-xs text-ink-muted">
                          <span className="block">{formatDateTime(row.parked_at)}</span>
                          <span className="block tabular-nums">{parkedAge(row.parked_at)}</span>
                        </td>
                        <td className="whitespace-nowrap p-2">
                          {renderActions(row, active, claim, true)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </>
        )}
      </Modal>

      <ConfirmDialog
        open={resumeTarget !== null}
        onClose={() => setResumeTarget(null)}
        onConfirm={() => {
          if (resumeTarget) resumeMut.mutate(resumeTarget);
        }}
        pending={resumeMut.isPending}
        title={t('parked.resume')}
        message={t('parked.confirm_replace')}
        confirmLabel={t('parked.resume')}
        cancelLabel={t('users.cancel')}
      />

      <ConfirmDialog
        open={cancelTarget !== null}
        onClose={() => setCancelTarget(null)}
        onConfirm={() => {
          if (cancelTarget) cancelMut.mutate(cancelTarget);
        }}
        pending={cancelMut.isPending}
        title={t('parked.cancel')}
        message={cancelTarget ? cancelMessage(cancelTarget) : ''}
        /* THE TITLE NAMES THE OBJECT; THE BUTTON NAMES THE ACT. Both carried «حذف البيع المعلّق»,
        so the dialog said the same sentence twice and the confirm button read as a second heading. */
        confirmLabel={t('parked.delete_action')}
        cancelLabel={t('users.cancel')}
      />
    </>
  );
}
