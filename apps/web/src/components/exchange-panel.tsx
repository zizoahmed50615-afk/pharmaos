'use client';

import { Badge, Button, Card, CardContent, Input, Label, Select } from '@pharmaos/ui';
import { useMutation } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';

import {
  ApiRequestError,
  createExchange,
  type ExchangeResult,
  getInvoiceReceipt,
  getMedication,
  lookupInvoiceForReturn,
  posScan,
  type PosLevel,
  type RefundMethod,
  type ReturnableInvoice,
  searchPosMedications,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import {
  changeEstimate,
  creditEstimate,
  exchangeDifference,
  replacementEstimate,
  settlementOf,
} from '@/lib/exchange-math';
import { formatMoney, formatMoneyHalfEven } from '@/lib/format';
import { t, formatApiErrorMessage } from '@/lib/i18n';
import { toast } from '@/lib/toast-store';
import { useDebouncedValue } from '@/lib/use-debounced-value';

const onErr = (e: unknown) => toast.error(formatApiErrorMessage(e));

const REFUND_METHODS: RefundMethod[] = ['cash', 'card', 'store_credit'];
const PAY_METHODS: Array<'cash' | 'card'> = ['cash', 'card'];
const BARCODE_SHAPE = /^\d{6,}$/;

/** The condition a trade-in comes back in. The owner's rule (app chat 2026-12-15
 *  18:11): sound returns to sellable stock, damaged never does. The exchange is the
 *  one flow where the pharmacy definitely knows the pack came back, so it is the one
 *  flow that must ask - until 2026-12-22 it did not, and every exchange line was
 *  written 'unrecorded' and held for inspection while nobody was asked. */
type ReturnCondition = 'sound' | 'damaged';

/** One replacement line the cashier added (priced locally for display only). */
interface ExchangeLine {
  key: string;
  medicationId: string;
  name: string;
  levels: PosLevel[];
  packagingId: string;
  unitName: string;
  unitPrice: string;
  qty: string;
}

const lineTotal = (line: ExchangeLine): number => {
  const qty = Number(line.qty);
  return Number.isFinite(qty) && qty > 0 ? qty * Number(line.unitPrice) : 0;
};

/**
 * Exchange (WAVE 2 / B19) — "الاستبدال".
 *
 * A return and its replacement in ONE movement: the returned lines become a
 * credit note, the replacement is sold, and the trade-in is applied to it, so
 * only the difference moves money. The screen prices both sides for the cashier,
 * but the server prices the replacement again at submit and settles the exact
 * difference — the payment line is sent without an amount so the server takes
 * the rest (a client figure that drifted by a piaster would be refused).
 *
 * Needs BOTH sales.return and sales.create (an exchange is a return and a sale).
 */
export function ExchangePanel({ branchId, currency }: { branchId: string; currency: string }) {
  const canReturn = useAuth((s) => s.hasPermission('sales.return'));
  const canSell = useAuth((s) => s.hasPermission('sales.create'));
  const allowed = canReturn && canSell;

  const [invoiceNumber, setInvoiceNumber] = useState('');
  const [invoice, setInvoice] = useState<ReturnableInvoice | null>(null);
  /** True when the original sale carried a `credit` tender (E-EXC-001). */
  const [creditSale, setCreditSale] = useState(false);
  const [returnQty, setReturnQty] = useState<Record<string, string>>({});
  // Sound is preselected for the same reason the returns screen preselects it: it is
  // the common case, and a default that held every trade-in would be switched off
  // wholesale. It is never silent - the state is on the line, and the effect on stock
  // sits beside it, exactly as it does on a return.
  const [conditions, setConditions] = useState<Record<string, ReturnCondition>>({});
  const [lines, setLines] = useState<ExchangeLine[]>([]);
  const [term, setTerm] = useState('');
  const [results, setResults] = useState<Array<{ id: string; name: string }> | null>(null);
  const [searching, setSearching] = useState(false);
  const [payMethod, setPayMethod] = useState<'cash' | 'card'>('cash');
  const [refundMethod, setRefundMethod] = useState<RefundMethod>('cash');
  const [tendered, setTendered] = useState('');
  const [reason, setReason] = useState('');
  const [result, setResult] = useState<ExchangeResult | null>(null);
  const debouncedTerm = useDebouncedValue(term, 250);
  // Which invoice the screen is showing: the tender pre-check is async, so a
  // slow answer for a previously looked-up invoice must not label this one.
  const invoiceIdRef = useRef<string | null>(null);

  const reset = () => {
    invoiceIdRef.current = null;
    setInvoiceNumber('');
    setInvoice(null);
    setCreditSale(false);
    setReturnQty({});
    setConditions({});
    setLines([]);
    setTerm('');
    setResults(null);
    setTendered('');
    setReason('');
  };

  const lookupMut = useMutation({
    mutationFn: () => lookupInvoiceForReturn(branchId, invoiceNumber.trim()),
    onSuccess: (data) => {
      invoiceIdRef.current = data.invoice_id;
      setInvoice(data);
      setReturnQty({});
      setConditions({});
      setLines([]);
      setCreditSale(false);
      if (data.status !== 'completed') toast.info(t('returns.not_completed'));
      // The server refuses an exchange on a sale that was paid on account
      // (E-EXC-001): its return has to cancel debt first. The composed receipt
      // carries the tender lines, so the screen can say so before the cashier
      // fills a whole exchange in. Best effort — a receipt that cannot be read
      // leaves the submit-time check to the server.
      void getInvoiceReceipt(data.invoice_id)
        .then((receipt) => {
          if (invoiceIdRef.current !== data.invoice_id) return;
          const credit = (receipt.payments ?? []).some((p) => p.method === 'credit');
          setCreditSale(credit);
        })
        .catch(() => {
          if (invoiceIdRef.current === data.invoice_id) setCreditSale(false);
        });
    },
    onError: onErr,
  });

  const search = async (raw: string) => {
    const text = raw.trim();
    if (text.length < 2 || !branchId) return;
    if (BARCODE_SHAPE.test(text)) {
      await addByBarcode(text);
      return;
    }
    setSearching(true);
    try {
      const rows = await searchPosMedications(branchId, text);
      setResults(rows.map((r) => ({ id: r.medication_id, name: r.trade_name_ar ?? r.trade_name })));
    } catch (e) {
      toast.error(formatApiErrorMessage(e));
    } finally {
      setSearching(false);
    }
  };

  // Live name search while typing (same behaviour as the POS box), so the
  // cashier never has to press a search key.
  useEffect(() => {
    const text = debouncedTerm.trim();
    if (text.length < 2 || BARCODE_SHAPE.test(text) || !branchId) return;
    let cancelled = false;
    setSearching(true);
    searchPosMedications(branchId, text)
      .then((rows) => {
        if (cancelled) return;
        setResults(
          rows.map((r) => ({ id: r.medication_id, name: r.trade_name_ar ?? r.trade_name })),
        );
      })
      .catch((e: unknown) => {
        if (!cancelled) toast.error(formatApiErrorMessage(e));
      })
      .finally(() => {
        if (!cancelled) setSearching(false);
      });
    return () => {
      cancelled = true;
    };
  }, [debouncedTerm, branchId]);

  const pushLine = (line: Omit<ExchangeLine, 'key'>) => {
    setLines((prev) => {
      const at = prev.findIndex(
        (l) => l.medicationId === line.medicationId && l.packagingId === line.packagingId,
      );
      if (at >= 0) {
        const existing = prev[at];
        if (!existing) return prev;
        const merged = String((Number(existing.qty) || 0) + (Number(line.qty) || 0));
        return prev.map((l, i) => (i === at ? { ...l, qty: merged } : l));
      }
      return [...prev, { ...line, key: `${line.medicationId}:${line.packagingId}` }];
    });
    setTerm('');
    setResults(null);
  };

  // A DECLARATION, NOT AN ARROW CONST: the scan handler above this line calls it, and a `const` read
  // before its own line is a temporal-dead-zone hazard the lint rule is right to name.
  async function addByBarcode(code: string) {
    try {
      const scan = await posScan(code, branchId);
      pushLine({
        medicationId: scan.medication_id,
        name: scan.trade_name_ar ?? scan.trade_name,
        levels: scan.levels,
        packagingId: scan.packaging_id,
        unitName: scan.packaging_name_ar,
        unitPrice: scan.selling_price,
        qty: '1',
      });
    } catch (e) {
      toast.error(formatApiErrorMessage(e));
    }
  }

  const addByMedication = async (medicationId: string) => {
    try {
      const detail = await getMedication(medicationId);
      const sellable = detail.packaging
        .filter((p) => p.is_sellable)
        .sort((a, b) => a.level - b.level);
      const def = sellable.find((p) => p.is_default_sale) ?? sellable[0];
      if (!def) {
        toast.error(t('pos.no_sellable'));
        return;
      }
      pushLine({
        medicationId: detail.id,
        name: detail.trade_name_ar ?? detail.trade_name,
        levels: sellable.map((p) => ({
          id: p.id,
          level: p.level,
          name_ar: p.name_ar,
          selling_price: p.selling_price,
          is_default_sale: p.is_default_sale,
          smallest_unit_factor: null,
        })),
        packagingId: def.id,
        unitName: def.name_ar,
        unitPrice: def.selling_price,
        qty: '1',
      });
    } catch (e) {
      toast.error(formatApiErrorMessage(e));
    }
  };

  const setQty = (key: string, qty: string) =>
    setLines((prev) => prev.map((l) => (l.key === key ? { ...l, qty } : l)));

  const switchUnit = (key: string, packagingId: string) =>
    setLines((prev) =>
      prev.map((l) => {
        if (l.key !== key) return l;
        const level = l.levels.find((x) => x.id === packagingId);
        if (!level) return l;
        return {
          ...l,
          packagingId: level.id,
          unitName: level.name_ar,
          unitPrice: level.selling_price,
        };
      }),
    );

  const removeLine = (key: string) => setLines((prev) => prev.filter((l) => l.key !== key));

  // ---- display estimates (the server re-prices at submit) ----
  const paidRatio = invoice?.paid_ratio ?? 1;
  const returnLines = (invoice?.lines ?? [])
    .map((line) => ({ line, qty: Number(returnQty[line.invoice_item_id] ?? 0) }))
    .filter((row) => Number.isFinite(row.qty) && row.qty > 0);
  // The arithmetic lives in @/lib/exchange-math so a test can hold it to the fixture that
  // feeds this screen. Three figures a cashier reads and then money moves.
  const creditEst = creditEstimate(
    returnLines.map((row) => ({ qty: row.qty, unitPrice: Number(row.line.unit_price) })),
    paidRatio,
  );
  const replacementEst = replacementEstimate(
    lines.map((line) => ({ qty: Number(line.qty), unitPrice: Number(line.unitPrice) })),
  );
  const differenceEst = exchangeDifference(replacementEst, creditEst);
  const { pays, getsBack } = settlementOf(differenceEst);
  const changeEst = changeEstimate(tendered, differenceEst);

  const canSubmit =
    !!invoice &&
    invoice.status === 'completed' &&
    !creditSale &&
    returnLines.length > 0 &&
    lines.length > 0 &&
    !lookupMut.isPending;

  const mut = useMutation({
    mutationFn: async () => {
      if (!invoice) throw new Error('no invoice');
      const payload = {
        branch_id: branchId,
        original_invoice_id: invoice.invoice_id,
        return_lines: returnLines.map((row) => ({
          invoice_item_id: row.line.invoice_item_id,
          quantity: String(row.qty),
          condition: conditions[row.line.invoice_item_id] ?? 'sound',
        })),
        new_lines: lines.map((line) => ({
          quantity: line.qty,
          medication_id: line.medicationId,
          packaging_id: line.packagingId,
        })),
        payments: pays
          ? [{ method: payMethod, amount: null } as { method: typeof payMethod; amount: null }]
          : [],
        refund_method: refundMethod,
        reason: reason.trim() || null,
      };
      try {
        return await createExchange(payload);
      } catch (e) {
        // E-EXC-003 is "the difference is not settled" and it fires in BOTH
        // directions: something is still owed, or the trade-in already covers
        // everything and a payment line must not be sent. The screen's figures
        // are estimates (the server prices the replacement itself), so on that
        // one code retry ONCE with the other settlement shape before showing it.
        if (e instanceof ApiRequestError && e.code === 'E-EXC-003') {
          return await createExchange({
            ...payload,
            payments: payload.payments.length ? [] : [{ method: payMethod, amount: null }],
          });
        }
        throw e;
      }
    },
    onSuccess: (data) => {
      setResult(data);
      reset();
      toast.success(t('exchange.done'));
    },
    onError: onErr,
  });

  if (!allowed) {
    return (
      <div className="mx-auto max-w-md space-y-3 py-16 text-center">
        <p className="text-3xl" role="img" aria-label={t('errors.E-AUTH-002')}>
          🔒
        </p>
        <p className="text-lg font-semibold text-ink">{t('errors.E-AUTH-002')}</p>
        <p className="text-sm text-ink-muted">{t('require_permission.hint')}</p>
      </div>
    );
  }

  if (result) {
    return (
      <ExchangeResultCard
        result={result}
        currency={result.currency_code || currency}
        onNew={() => setResult(null)}
      />
    );
  }

  return (
    <div className="space-y-6">
      <p className="text-sm text-ink-muted">{t('exchange.intro')}</p>

      <form
        className="flex flex-wrap items-end gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (invoiceNumber.trim() && !lookupMut.isPending) lookupMut.mutate();
        }}
      >
        <div className="min-w-56 flex-1 space-y-1.5">
          <Label>{t('returns.invoice_number')}</Label>
          <Input
            aria-label={t('returns.invoice_number')}
            data-exchange-invoice=""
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
        {invoice && (
          <Button type="button" variant="ghost" onClick={reset}>
            {t('exchange.change_invoice')}
          </Button>
        )}
      </form>

      {invoice && (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-md)] border border-border bg-panel px-3 py-2 text-sm">
            <span className="text-ink-muted">
              {t('returns.invoice_number')}:{' '}
              <span className="font-mono font-semibold text-ink">{invoice.invoice_number}</span>
            </span>
            <Badge tone={invoice.status === 'completed' ? 'success' : 'danger'}>
              {t(`returns.status_${invoice.status}`) === `returns.status_${invoice.status}`
                ? invoice.status
                : t(`returns.status_${invoice.status}`)}
            </Badge>
          </div>

          {invoice.status !== 'completed' ? (
            <p className="text-sm text-danger">{t('returns.not_completed')}</p>
          ) : creditSale ? (
            <p className="rounded-[var(--radius-md)] border border-warning-border bg-warning-soft px-3 py-2 text-sm text-warning-ink">
              {t('exchange.blocked_credit')}
            </p>
          ) : (
            <>
              {/* 1) what comes back */}
              <Card>
                <CardContent className="space-y-3 pt-6">
                  <h2 className="text-sm text-ink">{t('exchange.returns_title')}</h2>
                  {/* A TABLE IS THE WRONG SHAPE FOR THREE INPUTS ON A PHONE. At 390 this was a
                      544px table inside a 390 scroller: the quantity field - the one field the
                      exchange exists to set - sat at x = -94, and nothing said the table could be
                      swiped. One card per line below sm, the same composition the returns lines
                      use, with «القابل للإرجاع» as a line rather than a column. */}
                  <div className="overflow-x-auto max-sm:overflow-visible">
                    <table className="w-full min-w-[34rem] text-sm max-sm:block max-sm:min-w-0">
                      <thead className="max-sm:hidden">
                        <tr className="border-b border-border text-xs text-ink-muted">
                          <th className="p-2 text-start">{t('returns.medication')}</th>
                          <th className="p-2 text-start">{t('returns.sold')}</th>
                          <th className="p-2 text-start">{t('returns.returnable')}</th>
                          <th className="p-2 text-start">{t('exchange.return_qty')}</th>
                          <th className="p-2 text-start">{t('returns.condition')}</th>
                          <th className="p-2 text-start">{t('pos.unit_price')}</th>
                        </tr>
                      </thead>
                      <tbody className="max-sm:block">
                        {invoice.lines.map((line) => {
                          const max = Number(line.returnable_qty);
                          const lineName = line.trade_name_ar ?? line.trade_name;
                          return (
                            <tr
                              key={line.invoice_item_id}
                              className="border-b border-border/60 max-sm:mb-3 max-sm:block max-sm:rounded-[var(--radius-md)] max-sm:border max-sm:p-2"
                            >
                              <td className="p-2 font-medium text-ink max-sm:block max-sm:p-0">
                                {lineName}
                                <span className="ms-1 text-xs text-ink-faint">
                                  ({line.packaging_name_ar})
                                </span>
                              </td>
                              <td className="p-2 tabular-nums text-ink-muted max-sm:flex max-sm:justify-between max-sm:p-0">
                                <span className="text-xs text-ink-muted sm:hidden">
                                  {t('returns.sold')}
                                </span>
                                <span>{line.sold_qty}</span>
                              </td>
                              <td className="p-2 tabular-nums text-ink-muted max-sm:flex max-sm:justify-between max-sm:p-0">
                                <span className="text-xs text-ink-muted sm:hidden">
                                  {t('returns.returnable')}
                                </span>
                                <span>{line.returnable_qty}</span>
                              </td>
                              <td className="p-2 max-sm:block max-sm:p-0 max-sm:pt-2">
                                <span className="mb-1 block text-xs text-ink-muted sm:hidden">
                                  {t('exchange.return_qty')}
                                </span>
                                {/* A FIELD ANNOUNCED BY ITS OWN VALUE IS NOT A FIELD. The input had
                                    no name, so a screen reader read «0» - a quantity with no
                                    thing it is the quantity of. */}
                                <Input
                                  data-exchange-return-qty=""
                                  aria-label={`${lineName} — ${t('exchange.return_qty')}`}
                                  className="w-24 max-sm:w-full"
                                  inputMode="decimal"
                                  disabled={max <= 0}
                                  value={returnQty[line.invoice_item_id] ?? ''}
                                  onChange={(e) =>
                                    setReturnQty((q) => ({
                                      ...q,
                                      [line.invoice_item_id]: e.target.value,
                                    }))
                                  }
                                  placeholder="0"
                                />
                              </td>
                              {/* WHAT STATE THE PACK CAME BACK IN. The exchange is the one
                                  flow where the pharmacy definitely knows, and the API has no
                                  default for it: without this column the line was written
                                  'unrecorded' and held for inspection, so a sound trade-in
                                  never went back on the shelf and a damaged one was never
                                  written down as damaged. The two buttons and the sentence
                                  under them are the returns screen's, because it is the same
                                  question about the same pack. */}
                              <td className="p-2 max-sm:block max-sm:p-0 max-sm:pt-2">
                                <span className="mb-1 block text-xs text-ink-muted sm:hidden">
                                  {t('returns.condition')}
                                </span>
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
                                        data-exchange-condition={`${line.invoice_item_id}:${c}`}
                                        disabled={max <= 0}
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
                                <span
                                  data-exchange-effect=""
                                  className={
                                    (conditions[line.invoice_item_id] ?? 'sound') === 'damaged'
                                      ? 'mt-1 block text-xs text-danger'
                                      : 'mt-1 block text-xs text-ink-muted'
                                  }
                                >
                                  {t(
                                    (conditions[line.invoice_item_id] ?? 'sound') === 'damaged'
                                      ? 'returns.condition_damaged_effect'
                                      : 'returns.condition_sound_effect',
                                  )}
                                </span>
                              </td>
                              <td className="p-2 tabular-nums text-ink-muted max-sm:flex max-sm:justify-between max-sm:p-0">
                                <span className="text-xs text-ink-muted sm:hidden">
                                  {t('pos.unit_price')}
                                </span>
                                <span>{formatMoney(line.unit_price, currency)}</span>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </CardContent>
              </Card>

              {/* 2) what goes out instead */}
              <Card>
                <CardContent className="space-y-3 pt-6">
                  <h2 className="text-sm text-ink">{t('exchange.replacements_title')}</h2>
                  <div className="relative">
                    <Input
                      data-exchange-search=""
                      className="h-11"
                      value={term}
                      onChange={(e) => {
                        setTerm(e.target.value);
                        setResults(null);
                      }}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          void search(term);
                        } else if (e.key === 'Escape') {
                          setResults(null);
                        }
                      }}
                      placeholder={t('exchange.add_placeholder')}
                    />
                    {searching && (
                      <p className="absolute mt-1 text-xs text-ink-muted">{t('pos.searching')}</p>
                    )}
                    {results && (
                      <div
                        data-exchange-results=""
                        className="absolute z-10 mt-1 max-h-56 w-full overflow-y-auto rounded-[var(--radius-md)] border border-border bg-panel shadow-lg"
                      >
                        {results.length === 0 ? (
                          <p className="px-3 py-2 text-sm text-ink-muted">
                            {t('exchange.search_empty')}
                          </p>
                        ) : (
                          results.map((r) => (
                            <button
                              key={r.id}
                              type="button"
                              className="block w-full px-3 py-2 text-start text-sm hover:bg-primary-50"
                              onClick={() => void addByMedication(r.id)}
                            >
                              {r.name}
                            </button>
                          ))
                        )}
                      </div>
                    )}
                  </div>

                  {lines.length === 0 ? (
                    <p className="py-4 text-center text-sm text-ink-muted">
                      {t('exchange.no_replacements')}
                    </p>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full min-w-[34rem] text-sm">
                        <thead>
                          <tr className="border-b border-border text-xs text-ink-muted">
                            <th className="p-2 text-start">{t('inventory.medication')}</th>
                            <th className="p-2 text-start">{t('pos.unit')}</th>
                            <th className="p-2 text-start">{t('pos.qty')}</th>
                            <th className="p-2 text-start">{t('pos.unit_price')}</th>
                            <th className="p-2 text-start">{t('pos.line_total')}</th>
                            <th className="p-2"></th>
                          </tr>
                        </thead>
                        <tbody>
                          {lines.map((line) => (
                            <tr key={line.key} className="border-b border-border/60">
                              <td className="p-2 font-medium text-ink">{line.name}</td>
                              <td className="p-2">
                                {/* 32px tall was the smallest select in any pack here. The floor
                                    is 44 and it applies to a unit picker as much as to a button. */}
                                <Select
                                  className="h-11 precise:h-8"
                                  aria-label={`${line.name} — ${t('pos.unit')}`}
                                  value={line.packagingId}
                                  onChange={(e) => switchUnit(line.key, e.target.value)}
                                >
                                  {line.levels.map((lv) => (
                                    <option key={lv.id} value={lv.id}>
                                      {lv.name_ar}
                                    </option>
                                  ))}
                                </Select>
                              </td>
                              <td className="p-2">
                                <Input
                                  className="w-20 max-sm:w-full"
                                  aria-label={`${line.name} — ${t('pos.qty')}`}
                                  inputMode="decimal"
                                  value={line.qty}
                                  onChange={(e) => setQty(line.key, e.target.value)}
                                />
                              </td>
                              <td className="p-2 tabular-nums text-ink-muted">
                                {formatMoney(line.unitPrice, currency)}
                              </td>
                              <td className="p-2 tabular-nums font-semibold text-ink">
                                {formatMoneyHalfEven(lineTotal(line))}
                              </td>
                              <td className="p-2">
                                {/* 12x22 WAS THE SMALLEST CONTROL IN ANY PACK HERE, and it is the
                                    row's destructive one. A 44px target is not a style preference:
                                    a thumb that misses it removes the wrong line. */}
                                <button
                                  type="button"
                                  className="inline-flex h-11 w-11 items-center justify-center rounded-[var(--radius-sm)] text-danger hover:bg-danger/10"
                                  aria-label={`${t('pos.remove')} — ${line.name}`}
                                  onClick={() => removeLine(line.key)}
                                >
                                  ✕
                                </button>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                  <p className="text-xs text-ink-faint">{t('exchange.add_hint')}</p>
                </CardContent>
              </Card>

              {/* 3) the difference, and how it settles */}
              <Card>
                <CardContent className="space-y-4 pt-6">
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                    <Summary
                      label={t('exchange.credit')}
                      value={formatMoneyHalfEven(creditEst)}
                      currency={currency}
                      hook="data-exchange-credit"
                    />
                    <Summary
                      label={t('exchange.new_total')}
                      value={formatMoneyHalfEven(replacementEst)}
                      currency={currency}
                      hook="data-exchange-new-total"
                    />
                    <Summary
                      label={
                        pays
                          ? t('exchange.difference_pay')
                          : getsBack
                            ? t('exchange.difference_back')
                            : t('exchange.difference_none')
                      }
                      value={
                        pays || getsBack
                          ? formatMoneyHalfEven(Math.abs(differenceEst))
                          : formatMoneyHalfEven(0)
                      }
                      currency={currency}
                      hook="data-exchange-difference"
                      highlight
                    />
                  </div>

                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    {pays ? (
                      <>
                        <div className="space-y-1.5">
                          <Label>{t('exchange.pay_method')}</Label>
                          <Select
                            aria-label={t('exchange.pay_method')}
                            value={payMethod}
                            onChange={(e) => setPayMethod(e.target.value as 'cash' | 'card')}
                          >
                            {PAY_METHODS.map((m) => (
                              <option key={m} value={m}>
                                {t(`exchange.settle_${m}`)}
                              </option>
                            ))}
                          </Select>
                        </div>
                        {payMethod === 'cash' && (
                          <div className="space-y-1.5">
                            <Label>{t('exchange.tendered')}</Label>
                            <Input
                              aria-label={t('exchange.tendered')}
                              data-exchange-tendered=""
                              inputMode="decimal"
                              value={tendered}
                              onChange={(e) => setTendered(e.target.value)}
                              placeholder={formatMoneyHalfEven(differenceEst)}
                            />
                            {changeEst !== null && (
                              <p className="text-xs text-ink-muted">
                                {t('exchange.change')}:{' '}
                                <span className="font-semibold tabular-nums">
                                  {formatMoneyHalfEven(changeEst)}
                                </span>{' '}
                                {currency}
                              </p>
                            )}
                          </div>
                        )}
                      </>
                    ) : getsBack ? (
                      <div className="space-y-1.5">
                        <Label>{t('exchange.refund_method')}</Label>
                        <Select
                          aria-label={t('exchange.refund_method')}
                          value={refundMethod}
                          onChange={(e) => setRefundMethod(e.target.value as RefundMethod)}
                        >
                          {REFUND_METHODS.map((m) => (
                            <option key={m} value={m}>
                              {t(`returns.method_${m}`)}
                            </option>
                          ))}
                        </Select>
                      </div>
                    ) : null}
                    <div className="space-y-1.5">
                      <Label>{t('exchange.reason')}</Label>
                      <Input
                        aria-label={t('exchange.reason')}
                        value={reason}
                        maxLength={500}
                        onChange={(e) => setReason(e.target.value)}
                        placeholder={t('exchange.reason_placeholder')}
                      />
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border pt-4">
                    {!canSubmit && (
                      <span className="me-auto text-xs text-ink-muted">
                        {t('exchange.need_both')}
                      </span>
                    )}
                    <Button
                      type="button"
                      size="lg"
                      disabled={!canSubmit || mut.isPending}
                      onClick={() => mut.mutate()}
                      // THE CONTROL THE SWEEP CLICKS, NAMED. Without this the exchange driver guessed:
                      // "the first enabled button whose class contains h-", which is a description of the
                      // design system, not of a submit. The result state never happened and the contrast
                      // row refused the pair as "identical text to a sibling" - the driver was clicking
                      // something else and nothing on the page said which button submits.
                      data-exchange-submit=""
                    >
                      {mut.isPending ? t('exchange.submitting') : t('exchange.submit')}
                    </Button>
                  </div>
                </CardContent>
              </Card>
            </>
          )}
        </>
      )}
    </div>
  );
}

function Summary({
  label,
  value,
  currency,
  highlight = false,
  hook,
}: {
  label: string;
  value: string;
  currency: string;
  highlight?: boolean;
  /** The data hook that lets a capture read this figure. */
  hook?: string;
}) {
  return (
    <div
      {...(hook ? { [hook]: '' } : {})}
      className={`rounded-[var(--radius-md)] border p-3 ${
        highlight ? 'border-primary-500 bg-primary-50/60' : 'border-border'
      }`}
    >
      <p className="text-xs text-ink-muted">{label}</p>
      <p className="tabular-nums text-lg font-semibold text-ink">
        {value} <span className="text-xs font-medium text-ink-muted">{currency}</span>
      </p>
    </div>
  );
}

function ExchangeResultCard({
  result,
  currency,
  onNew,
}: {
  result: ExchangeResult;
  currency: string;
  onNew: () => void;
}) {
  const difference = Number(result.difference);
  return (
    <div data-exchange-result="">
      <Card>
        <CardContent className="space-y-4 pt-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-lg text-ink">{t('exchange.done')}</h2>
            <Badge tone="success">{t(`exchange.settle_${result.settlement_method}`)}</Badge>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="rounded-[var(--radius-md)] border border-border p-3">
              <p className="text-xs text-ink-muted">{t('exchange.credit_note')}</p>
              <p className="font-mono text-sm font-semibold text-ink">{result.return_number}</p>
              <p className="mt-1 tabular-nums text-sm text-ink-muted">
                {formatMoney(result.return_total, currency)}
              </p>
            </div>
            <div className="rounded-[var(--radius-md)] border border-border p-3">
              <p className="text-xs text-ink-muted">{t('exchange.new_invoice')}</p>
              <p className="font-mono text-sm font-semibold text-ink">
                {result.new_invoice_number}
              </p>
              <p className="mt-1 tabular-nums text-sm text-ink-muted">
                {formatMoney(result.new_total, currency)}
              </p>
            </div>
          </div>
          <div className="flex items-center justify-between rounded-[var(--radius-md)] border border-primary-500 bg-primary-50/60 p-3">
            <span className="text-sm text-ink">
              {difference > 0
                ? t('exchange.difference_pay')
                : difference < 0
                  ? t('exchange.difference_back')
                  : t('exchange.difference_none')}
            </span>
            <span className="tabular-nums text-lg font-semibold text-ink">
              {formatMoney(Math.abs(difference).toFixed(2), currency)}
            </span>
          </div>
          <div className="flex justify-end">
            <Button onClick={onNew}>{t('exchange.new')}</Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
