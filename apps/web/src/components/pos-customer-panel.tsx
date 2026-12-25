'use client';

/**
 * THE CUSTOMER, ON THE SALE, AS ONE SURFACE.
 *
 * What this replaces, and why the replacement is smaller than the sum of its parts: the screen
 * had a customer card with a search field at lg and up, a Modal sheet with a SECOND copy of the
 * same picker below lg, and a quick-bar button that opened the sheet. Two copies of one search
 * is two searches that drift, and the hidden copy was still the first match in the document -
 * which is how the 390 capture of the customer state typed into an input nobody could see and
 * photographed the cart twice. One Drawer on the design-system primitive, at every width, with
 * one search field, is the same capability with one place to be wrong.
 *
 * The rules this file is held to, each with the test that measures it:
 *
 * - A WALK-IN SALE COSTS NOTHING EXTRA. The drawer is closed at sale start and nothing here is
 *   required: no field is `required`, no overlay is open, and the only control in the closed
 *   state is a button the cashier never has to press. `anonymousSaleSteps` counts that, and the
 *   test asserts the number rather than the intent.
 * - A CUSTOMER IS NEVER CREATED FROM A PARTIAL NUMBER. Typing searches; it never writes. The one
 *   path that writes is a form with a name and a phone and a button whose label says it saves,
 *   and a phone is required there because a record with a name and no number is a record that
 *   cannot be told from the next person with that name.
 * - THE FOUR FACTS, AND NOTHING ELSE. Name, phone, loyalty points, what they owe. The purchase
 *   history, the invoices and the debt ledger are the customer screen's, and the POS response
 *   does not carry them - so a screen cannot draw what it was never sent.
 * - CREDIT IS A GATE, NOT A CHECKBOX. The on-account control exists only when the customer has
 *   credit terms AND the cashier holds `sales.credit`. The server refuses the tender without the
 *   grant as well; this is the half that stops the control being drawn.
 */

import * as React from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';

import { Badge, Button, Drawer, Input, Label, Ltr } from '@pharmaos/ui';

import {
  ApiRequestError,
  createCustomer,
  getPosCustomer,
  searchPosCustomers,
  type DuplicateCandidate,
  type PosCustomer,
} from '@/lib/api';
import { formatMoney } from '@/lib/format';
import { t } from '@/lib/i18n';
import { useDebouncedValue } from '@/lib/use-debounced-value';

/** The digits of a typed phone number, in whatever form the cashier typed it. */
export function phoneDigits(value: string): string {
  return value.replace(/[^0-9]/g, '');
}

/** A term a phone arm can answer: digits, and not a name that happens to contain one. */
export function looksLikePhone(term: string): boolean {
  return phoneDigits(term).length >= 3 && !/[\p{L}]/u.test(term);
}

/**
 * Phone matches first, then everything else.
 *
 * The counter's order is not the phone book's: a cashier reading a number off a prescription
 * wants the person with that number, and the API's order is a name order because that is what a
 * customers list is for. Ordering here, on the way to the list, keeps the server's search (which
 * is the same search the customers screen uses) and the counter's priority separate.
 */
export function orderMatches(rows: PosCustomer[], term: string): PosCustomer[] {
  const digits = phoneDigits(term);
  if (digits.length < 3) return rows;
  const rank = (row: PosCustomer) =>
    row.phone && phoneDigits(row.phone).includes(digits) ? 0 : 1;
  return [...rows].sort((a, b) => rank(a) - rank(b));
}

/**
 * Whether the on-account control may be drawn at all.
 *
 * Two conditions, and both are needed: credit terms on the account (a null limit means the
 * pharmacy does not lend to this person) and the grant to open a debt. A control drawn on one
 * of the two is a control that offers a refusal.
 */
export function onAccountAllowed(customer: PosCustomer | null, canCredit: boolean): boolean {
  return Boolean(customer && customer.credit_limit !== null && canCredit);
}

/** The creation form's own gate: a name, and a number that could be a mobile. */
export function newCustomerReady(name: string, phone: string): boolean {
  return name.trim().length >= 2 && phoneDigits(phone).length >= 8;
}

/**
 * How many actions this surface adds to a walk-in sale.
 *
 * Counted, not asserted: every control the cashier MUST operate to finish a sale with no
 * customer, plus every overlay that is open before they touch anything. The drawer is closed at
 * sale start and nothing in the closed state is required, so the number is zero - and the test
 * that calls this also counts the same two things from the rendered DOM, so the function cannot
 * drift away from the screen it describes.
 */
export function anonymousSaleSteps(surface: {
  drawerOpen: boolean;
  requiredControls: number;
}): number {
  return (surface.drawerOpen ? 1 : 0) + surface.requiredControls;
}

export interface PosCustomerPanelProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  customer: PosCustomer | null;
  onPick: (customer: PosCustomer) => void;
  onClear: () => void;
  currency: string;
  /** `customers.create`: without it there is no add-a-customer path at all. */
  canCreate: boolean;
  /** `sales.credit`: without it the on-account control is not drawn. */
  canCredit: boolean;
  /** The sale is on account: the payment sheet opens with a credit line for the rest. */
  onAccount: boolean;
  onOnAccountChange: (onAccount: boolean) => void;
}

export function PosCustomerPanel({
  open,
  onOpenChange,
  customer,
  onPick,
  onClear,
  currency,
  canCreate,
  canCredit,
  onAccount,
  onOnAccountChange,
}: PosCustomerPanelProps) {
  const [term, setTerm] = React.useState('');
  const [adding, setAdding] = React.useState(false);
  const [newName, setNewName] = React.useState('');
  const [newPhone, setNewPhone] = React.useState('');
  const [formError, setFormError] = React.useState('');
  const [duplicates, setDuplicates] = React.useState<DuplicateCandidate[] | null>(null);
  const [highlight, setHighlight] = React.useState(0);

  const debounced = useDebouncedValue(term.trim(), 250);
  const searchQuery = useQuery({
    queryKey: ['pos-customer-search', debounced],
    queryFn: () => searchPosCustomers(debounced),
    enabled: open && !adding && debounced.length >= 2,
  });
  const rows = React.useMemo(
    () => orderMatches(searchQuery.data ?? [], debounced),
    [searchQuery.data, debounced],
  );
  React.useEffect(() => {
    setHighlight(0);
  }, [debounced]);

  const resetForm = React.useCallback(() => {
    setAdding(false);
    setNewName('');
    setNewPhone('');
    setFormError('');
    setDuplicates(null);
  }, []);

  const pick = React.useCallback(
    (row: PosCustomer) => {
      onPick(row);
      setTerm('');
      resetForm();
      onOpenChange(false);
    },
    [onPick, onOpenChange, resetForm],
  );

  const create = useMutation({
    // The flag is the argument, never component state: the second press of "this is a different
    // person" must send the acknowledgement it is making, not the one before it.
    mutationFn: async (acknowledge: boolean) => {
      const created = await createCustomer({
        name: newName.trim(),
        phone: phoneDigits(newPhone),
        ...(acknowledge ? { acknowledge_duplicate: true } : {}),
      });
      // Read back in the till's shape: the created record answers with the customer screen's
      // model, which does not carry the balance the sale is about to show.
      return getPosCustomer(created.id);
    },
    onSuccess: (row) => pick(row),
    onError: (error: unknown) => {
      if (error instanceof ApiRequestError && error.code === 'E-CUS-001') {
        const details = error.details as { candidates?: DuplicateCandidate[] } | undefined;
        setDuplicates(details?.candidates ?? []);
        return;
      }
      setFormError(error instanceof Error ? error.message : t('pos.customer_no_match'));
    },
  });

  const close = React.useCallback(() => {
    onOpenChange(false);
    setTerm('');
    resetForm();
  }, [onOpenChange, resetForm]);

  return (
    <>
      {/* THE LINE. One row, whether or not somebody is attached: the walk-in case is a button and
          nothing else, and the attached case is the four facts plus the two ways out (switch,
          clear). A cashier never has to leave the sale to change their mind about either. */}
      <div
        data-pos-customer-surface=""
        className="flex flex-wrap items-center gap-2 rounded-[var(--radius-lg)] border border-border bg-panel p-3"
      >
        {customer ? (
          <>
            <span className="font-semibold text-ink" data-pos-customer-name="">
              {customer.name}
            </span>
            {customer.phone ? (
              <span className="text-xs text-ink-muted">
                <Ltr>{customer.phone}</Ltr>
              </span>
            ) : null}
            <Badge tone="primary">
              {t('customers.points')}: <Ltr>{String(customer.loyalty_points)}</Ltr>
            </Badge>
            <span className="text-xs text-ink-muted" data-pos-customer-balance="">
              {t('pos.customer_balance')}: <Ltr>{formatMoney(customer.balance, currency)}</Ltr>
            </span>
            {onAccountAllowed(customer, canCredit) ? (
              <label className="flex min-h-[var(--control-h-md)] items-center gap-2 text-sm text-ink">
                <input
                  type="checkbox"
                  data-pos-on-account=""
                  checked={onAccount}
                  onChange={(e) => onOnAccountChange(e.target.checked)}
                  className="h-5 w-5 accent-[var(--primary-600)]"
                />
                <span>{t('pos.customer_on_account')}</span>
              </label>
            ) : null}
            <Button
              size="sm"
              variant="outline"
              className="h-11"
              onClick={() => onOpenChange(true)}
              data-pos-customer-open=""
            >
              {t('pos.attach_customer')}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              className="h-11"
              onClick={onClear}
              aria-label={t('pos.clear_customer')}
              data-pos-customer-clear=""
            >
              {t('pos.clear_customer')}
            </Button>
          </>
        ) : (
          <Button
            size="sm"
            variant="outline"
            className="h-11"
            onClick={() => onOpenChange(true)}
            aria-keyshortcuts="F2"
            title={`${t('pos.attach_customer')}`}
            data-pos-customer-open=""
          >
            {t('pos.attach_customer')}
          </Button>
        )}
      </div>

      <Drawer
        open={open}
        onClose={close}
        title={t('pos.customer')}
        side="end"
        width="md:w-96"
        closeLabel={t('common.close')}
        scrimLockedLabel={t('common.close')}
      >
        <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-4">
          {adding ? (
            <div className="flex flex-col gap-3">
              <p className="text-sm font-semibold text-ink">{t('pos.customer_new_title')}</p>
              <div>
                <Label htmlFor="pos-customer-new-name" className="text-xs text-ink-muted">
                  {t('pos.customer_new_name')}
                </Label>
                <Input
                  id="pos-customer-new-name"
                  className="mt-1"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  autoComplete="off"
                />
              </div>
              <div>
                <Label htmlFor="pos-customer-new-phone" className="text-xs text-ink-muted">
                  {t('pos.customer_new_phone')}
                </Label>
                <Input
                  id="pos-customer-new-phone"
                  className="mt-1"
                  inputMode="tel"
                  value={newPhone}
                  onChange={(e) => setNewPhone(e.target.value)}
                  autoComplete="off"
                  aria-describedby="pos-customer-phone-rule"
                />
                <p id="pos-customer-phone-rule" className="mt-1 text-xs text-ink-muted">
                  {t('pos.customer_phone_required')}
                </p>
              </div>
              {formError ? (
                <p role="alert" className="text-xs text-danger-ink">
                  {formError}
                </p>
              ) : null}
              {duplicates && duplicates.length > 0 ? (
                <div className="flex flex-col gap-2 rounded-[var(--radius-md)] border border-border p-2">
                  {duplicates.map((candidate) => (
                    <div key={candidate.id} className="flex items-center justify-between gap-2">
                      <span className="text-sm text-ink">{candidate.name}</span>
                      <span className="text-xs text-ink-muted">
                        <Ltr>{candidate.phone ?? ''}</Ltr>
                      </span>
                    </div>
                  ))}
                  {/* THE SECOND PRESS IS THE DECISION. The API refuses a record that looks like
                      one it already has; this button is the cashier saying they looked and it is
                      somebody else. */}
                  <Button
                    size="sm"
                    variant="outline"
                    className="h-11"
                    data-pos-customer-duplicate-ack=""
                    onClick={() => create.mutate(true)}
                  >
                    {t('pos.customer_duplicate_ack')}
                  </Button>
                </div>
              ) : null}
              <div className="flex items-center gap-2">
                <Button
                  size="sm"
                  className="h-11"
                  data-pos-customer-create=""
                  disabled={!newCustomerReady(newName, newPhone) || create.isPending}
                  onClick={() => create.mutate(false)}
                >
                  {t('pos.customer_create_confirm')}
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  className="h-11"
                  onClick={resetForm}
                  data-pos-customer-create-back=""
                >
                  {t('pos.customer_create_back')}
                </Button>
              </div>
            </div>
          ) : (
            <div className="flex flex-col gap-2">
              <Label htmlFor="pos-customer-search" className="text-xs text-ink-muted">
                {t('pos.customer_find')}
              </Label>
              <Input
                id="pos-customer-search"
                data-pos-customer-search=""
                autoFocus
                value={term}
                placeholder={t('pos.search_customer')}
                onChange={(e) => setTerm(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'ArrowDown') {
                    e.preventDefault();
                    setHighlight((h) => Math.min(h + 1, Math.max(rows.length - 1, 0)));
                  } else if (e.key === 'ArrowUp') {
                    e.preventDefault();
                    setHighlight((h) => Math.max(h - 1, 0));
                  } else if (e.key === 'Enter') {
                    // Enter takes the top match, which is the phone match when the term is a
                    // number. Nothing else is pressed to attach the person the cashier typed.
                    e.preventDefault();
                    const row = rows[highlight];
                    if (row) pick(row);
                  }
                }}
              />
              <p className="text-xs text-ink-muted">{t('pos.customer_pick_hint')}</p>
              {debounced.length >= 2 && rows.length === 0 && !searchQuery.isLoading ? (
                <p className="text-sm text-ink-muted" data-pos-customer-empty="">
                  {t('pos.customer_no_match')}
                </p>
              ) : null}
              {rows.length > 0 ? (
                <ul className="flex flex-col" data-pos-customer-results="">
                  {rows.map((row, index) => (
                    <li key={row.id}>
                      <button
                        type="button"
                        data-pos-customer-result=""
                        className={`flex w-full flex-wrap items-center justify-between gap-2 rounded-[var(--radius-md)] px-3 py-2 text-start text-sm ${
                          index === highlight ? 'bg-primary-50 text-primary-700' : 'hover:bg-surface-2'
                        }`}
                        onMouseEnter={() => setHighlight(index)}
                        onClick={() => pick(row)}
                      >
                        <span className="text-ink">{row.name}</span>
                        <span className="text-xs text-ink-muted">
                          <Ltr>{row.phone ?? ''}</Ltr>
                        </span>
                        <span className="text-xs text-ink-muted">
                          {t('customers.points')}: <Ltr>{String(row.loyalty_points)}</Ltr>
                        </span>
                        <span className="text-xs text-ink-muted">
                          {t('pos.customer_balance')}: <Ltr>{formatMoney(row.balance, currency)}</Ltr>
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              ) : null}
              {canCreate ? (
                <Button
                  size="sm"
                  variant="outline"
                  className="h-11 self-start"
                  data-pos-customer-add=""
                  onClick={() => {
                    setAdding(true);
                    setDuplicates(null);
                    setFormError('');
                    // The typed digits follow the cashier into the form: the number they were
                    // searching for is the number the person is giving them.
                    setNewPhone(looksLikePhone(term) ? phoneDigits(term) : '');
                  }}
                >
                  {t('pos.customer_add_new')}
                </Button>
              ) : null}
            </div>
          )}
        </div>
      </Drawer>
    </>
  );
}
