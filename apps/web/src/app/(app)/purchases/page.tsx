'use client';

import {
  ConfirmDialog,
  Badge,
  Button,
  Card,
  CardContent,
  EmptyState,
  Input,
  Label,
  Modal,
  Select,
  Spinner,
  Tabs,
} from '@pharmaos/ui';

import { BranchReadFailed, BranchReadFailedInline } from '@/components/branch-read-failed';
import { DateInput } from '@/components/date-input';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';

import {
  ApiRequestError,
  createPurchaseOrder,
  createPurchaseSupplier,
  getMedication,
  getSupplierBalance,
  getPurchaseOrder,
  listInventoryBranches,
  listPurchaseOrders,
  listPurchaseSuppliers,
  purchaseOrderAction,
  receivePurchaseOrder,
  recordSupplierPayment,
  searchMedications,
  updatePurchaseSupplier,
  type MedOption,
  type PackagingLevel,
  type PurchaseOrder,
  type PurchaseSettlement,
  type SupplierDetail,
} from '@/lib/api';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { formatDate, formatMoney, formatQty } from '@/lib/format';
import { RequirePermission } from '@/components/require-permission';
import { NoBranchState } from '@/components/no-branch-state';
import { PlanTab } from './plan-tab';
import { useSelectedBranch } from '@/lib/use-selected-branch';
import { useAuth } from '@/lib/auth-store';
import { useDebouncedValue } from '@/lib/use-debounced-value';
import { toast } from '@/lib/toast-store';

/** Every failure the user sees is Arabic and tells them what to do next: a
 * known API code gets its translated sentence, anything else gets one plain
 * instruction instead of a raw code or an English server message. */
function errorCodeOf(e: unknown): string {
  return e instanceof ApiRequestError ? e.code : 'E-SYS-001';
}

function errorText(code: string | null): string {
  if (!code) return '';
  const localized = formatApiErrorMessage({ code });
  return localized === `errors.${code}` ? t('purch.generic_error') : localized;
}

export default function PurchasesPage() {
  return (
    <RequirePermission permission="purchases.view">
      <PurchasesShell />
    </RequirePermission>
  );
}

function PurchasesShell() {
  // THE TAB IS ADDRESSABLE. Every screen with tabs reads ?tab=: a pharmacist can bookmark "the suppliers
  // tab" and send it to a colleague, the back button and a reload land where they were, and a support call
  // can be given a link instead of a description. The harness being able to reach the tab is the fourth
  // benefit, not the reason - and a click-driven state would have been a workaround for a screen that could
  // not address its own second half.
  const [tab, setTab] = useState<'orders' | 'suppliers' | 'plan'>(() => {
    if (typeof window === 'undefined') return 'orders';
    const wanted = new URLSearchParams(window.location.search).get('tab');
    if (wanted === 'suppliers') return 'suppliers';
    if (wanted === 'plan') return 'plan';
    return 'orders';
  });
  return (
    <div className="mx-auto max-w-6xl space-y-6">
      {/* Every other screen in the app says its own name at the top; this one opened straight
          into its tabs, so a person arriving here from the sidebar saw two tabs and no title and
          had to infer which screen they were on. The h1 is the same shape as its siblings'. */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold text-ink">{t('purchases.page_title')}</h1>
      </div>
      <div className="flex gap-1 border-b border-border">
        <Tabs
          value={tab}
          onChange={setTab}
          items={[
            { value: 'orders', label: t('po.tab_orders') },
            { value: 'suppliers', label: t('po.tab_suppliers') },
            { value: 'plan', label: t('plan.tab') },
          ]}
        />
      </div>
      {tab === 'orders' ? <OrdersTab /> : tab === 'suppliers' ? <SuppliersTab /> : <PlanTab />}
    </div>
  );
}

// ================================ Orders ================================

/**
 * A date the way a delivery note writes it: 14/12/2026, Latin digits.
 *
 * One shape at every width on purpose. A row that shows "14 ديسمبر 2026" on a
 * desktop and "14/12/2026" on a phone is a date two people can read two ways,
 * and the long form is four lines tall in a 68px column.
 */
function orderDate(iso: string): string {
  const d = new Date(`${iso}T00:00:00`);
  if (Number.isNaN(d.getTime())) return iso;
  const two = (n: number) => String(n).padStart(2, '0');
  return `${two(d.getDate())}/${two(d.getMonth() + 1)}/${d.getFullYear()}`;
}

const STATUS_TONE: Record<string, 'neutral' | 'warning' | 'primary' | 'success' | 'danger'> = {
  draft: 'neutral',
  pending_approval: 'warning',
  approved: 'primary',
  partially_received: 'warning',
  received: 'success',
  cancelled: 'danger',
};

function OrderStatusBadge({ status }: { status: string }) {
  return <Badge tone={STATUS_TONE[status] ?? 'neutral'}>{t(`po.status_${status}`)}</Badge>;
}

/**
 * Whether the distributor has been paid for this order — read from the supplier
 * ledger by the API, never stored on the order, so it cannot drift from the
 * ledger it comes from.
 *
 * Nothing is drawn for an order that has not been billed yet: "unpaid" on a
 * draft would be a debt the pharmacy does not owe, and the status badge beside
 * it already says where the order is in its life.
 */
const PAYMENT_TONE: Record<string, 'success' | 'warning' | 'danger'> = {
  paid: 'success',
  part_paid: 'warning',
  unpaid: 'danger',
};

function PaymentStateBadge({ settlement }: { settlement?: PurchaseSettlement | null }) {
  if (!settlement || settlement.state === 'uninvoiced') {
    // Nothing is billed on this order, so nothing is owed on it. A dash says
    // "nothing here, deliberately": a blank cell reads as data that failed to
    // load, and "غير مدفوع" would invent a debt on a draft. The dash is also
    // spoken, because a punctuation mark read aloud is silence.
    return (
      <span className="text-ink-faint" aria-label={t('po.payment_none')}>
        —
      </span>
    );
  }
  return (
    <Badge tone={PAYMENT_TONE[settlement.state] ?? 'neutral'}>
      {t(`po.payment_${settlement.state}`)}
    </Badge>
  );
}

function OrdersTab() {
  const canCreatePo = useAuth((s) => s.hasPermission('purchases.create'));
  const qc = useQueryClient();
  const [branchId, setBranchId] = useState('');
  const [showCreate, setShowCreate] = useState(false);
  const [detailId, setDetailId] = useState<string | null>(null);

  const branchesQuery = useQuery({ queryKey: ['inv-branches'], queryFn: listInventoryBranches });
  useEffect(() => {
    const first = branchesQuery.data?.[0];
    if (!branchId && first) setBranchId(first.id);
  }, [branchId, branchesQuery.data]);

  const suppliersQuery = useQuery({
    queryKey: ['po-suppliers-active'],
    queryFn: () => listPurchaseSuppliers({ activeOnly: true }),
  });
  const ordersQuery = useQuery({
    queryKey: ['po-orders', branchId],
    queryFn: () => listPurchaseOrders({ branch_id: branchId }),
    enabled: !!branchId,
  });
  const invalidate = () => qc.invalidateQueries({ queryKey: ['po-orders'] });
  const supplierName = (id: string) =>
    suppliersQuery.data?.find((s) => s.id === id)?.name ?? id.slice(0, 8);

  const branches = branchesQuery.data ?? [];
  if (branchesQuery.isLoading) {
    return (
      <div className="flex justify-center py-8">
        <Spinner />
      </div>
    );
  }
  if (branchesQuery.isError) {
    // A FAILED READ IS NOT AN EMPTY LIST. Without this the screen fell through to the branch
    // list's empty state and told the pharmacy it had no branch - over a database that did not
    // answer - and offered to create one. Only a successful empty read may say that.
    return (
      <BranchReadFailed
        error={branchesQuery.error}
        onRetry={() => void branchesQuery.refetch()}
        title={t('purchases.page_title')}
      />
    );
  }
  if (branches.length === 0) {
    return (
      <div className="space-y-4">
        <h1 className="text-2xl font-bold text-ink">{t('purchases.page_title')}</h1>
        <NoBranchState className="my-8" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Label>{t('po.branch')}</Label>
          <Select
            aria-label={t('po.branch')}
            value={branchId}
            onChange={(e) => setBranchId(e.target.value)}
            className="h-11 precise:h-9"
          >
            {branches.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </Select>
        </div>
        {canCreatePo && (ordersQuery.data ?? []).length > 0 && (
          <Button onClick={() => setShowCreate(true)}>{t('po.new')}</Button>
        )}
      </div>

      <Card>
        <CardContent className="pt-6">
          {ordersQuery.isError ? (
            <p role="alert" className="py-6 text-center text-sm text-danger">
              {formatApiErrorMessage(ordersQuery.error)}
            </p>
          ) : ordersQuery.isLoading ? (
            <div className="flex justify-center py-8">
              <Spinner />
            </div>
          ) : (
            <OrdersTable
              rows={ordersQuery.data ?? []}
              supplierName={supplierName}
              onOpen={setDetailId}
              canCreate={canCreatePo}
              onCreate={() => setShowCreate(true)}
              filtered={!!branchId}
            />
          )}
        </CardContent>
      </Card>

      {showCreate && (
        <CreateOrderModal
          branchId={branchId}
          currency={branches.find((b) => b.id === branchId)?.currency_code ?? 'EGP'}
          suppliers={suppliersQuery.data ?? []}
          onClose={() => setShowCreate(false)}
          onCreated={() => {
            setShowCreate(false);
            invalidate();
            toast.success(t('po.created_ok'));
          }}
        />
      )}

      {detailId && (
        <OrderDetailModal
          poId={detailId}
          onClose={() => setDetailId(null)}
          onChanged={invalidate}
        />
      )}
    </div>
  );
}

function OrdersTable({
  rows,
  supplierName,
  onOpen,
  canCreate,
  onCreate,
  filtered = false,
}: {
  rows: PurchaseOrder[];
  supplierName: (id: string) => string;
  onOpen: (id: string) => void;
  canCreate: boolean;
  onCreate: () => void;
  /** The branch selector is a filter: an empty list here means none in THIS branch. */
  filtered?: boolean;
}) {
  if (rows.length === 0) {
    // THE CONTROL, NOT A SENTENCE NAMING IT. This state used to say "press new order" while the
    // button it named sat in the header a hundred pixels above - the sentence and the control
    // apart, and the box unable to do the one thing it was telling you to do. The box now holds
    // the button, and the header draws none while the list is empty.
    return (
      <EmptyState
        compact
        title={filtered ? t('po.empty_filtered') : t('po.empty')}
        description={
          filtered ? t('po.empty_filtered_desc') : canCreate ? undefined : t('po.empty_hint_view')
        }
        action={
          canCreate ? (
            <Button size="sm" onClick={onCreate}>
              {t('po.new')}
            </Button>
          ) : undefined
        }
      />
    );
  }
  // ONE LIST OF WHAT A ROW SHOWS, TWO PRESENTATIONS OF IT.
  //
  // The table is right at a desk and impossible at 390: five columns plus a date
  // in 340px collapsed the supplier name to 55px and pushed the table out of its
  // card (measured: scrollWidth 414 against clientWidth 390). So below md the
  // same facts are a card, which is how the parked-sales dialog already solved
  // the same 340px constraint — one product should not have two answers to one.
  //
  // Both presentations read THIS list. A fact added here appears in the table and
  // in the card by construction, instead of being added to one and discovered
  // missing from the other on a phone six months later.
  const facts = rows.map((po) => orderFacts(po, supplierName, onOpen));
  const inCard = (row: OrderFact[], where: OrderFact['card']) =>
    row.filter((fact) => fact.card === where);

  return (
    <>
      <table className="hidden w-full text-start text-sm md:table">
        <thead>
          <tr className="border-b border-border text-start text-xs text-ink-muted">
            {facts[0]?.map((fact) => (
              <th key={fact.key} className="p-2 text-start">
                {fact.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {facts.map((row, i) => (
            <tr key={rows[i]?.id ?? i} className="border-b border-border/60">
              {row.map((fact) => (
                <td key={fact.key} className={`p-2 ${fact.cellClass ?? ''}`}>
                  {fact.text}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>

      <ul className="space-y-2 md:hidden">
        {facts.map((row, i) => (
          <li
            key={rows[i]?.id ?? i}
            className="rounded-[var(--radius-md)] border border-border p-3"
          >
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
              {inCard(row, 'header').map((fact) => (
                <span key={fact.key} className={fact.cellClass}>
                  {fact.text}
                </span>
              ))}
            </div>
            {inCard(row, 'line').map((fact) => (
              <p key={fact.key} className="mt-1 text-sm text-ink-muted">
                {fact.text}
              </p>
            ))}
            <div className="mt-2 flex flex-wrap items-center gap-1">
              {inCard(row, 'badges').map((fact) => (
                <span key={fact.key}>{fact.text}</span>
              ))}
            </div>
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-border/60 pt-2">
              {inCard(row, 'footer').map((fact) => (
                <span
                  key={fact.key}
                  className={fact.key === 'action' ? '' : 'text-sm text-ink-muted'}
                >
                  {fact.key === 'action' ? null : `${fact.label}: `}
                  {fact.text}
                </span>
              ))}
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}

type OrderFactKey = 'number' | 'date' | 'supplier' | 'status' | 'payment' | 'total' | 'action';

interface OrderFact {
  key: OrderFactKey;
  /** Column heading in the table, and the label in the card. */
  label: string;
  text: React.ReactNode;
  /**
   * Where the card puts it. REQUIRED on purpose: a fact added to the row has to
   * say where it goes in the card, so the phone layout cannot be forgotten. That
   * is the whole reason this list exists instead of two hand-written layouts.
   */
  card: 'header' | 'line' | 'badges' | 'footer';
  cellClass?: string;
}

/** What one order row shows. The table and the card both read this. */
function orderFacts(
  po: PurchaseOrder,
  supplierName: (id: string) => string,
  onOpen: (id: string) => void,
): OrderFact[] {
  return [
    {
      key: 'number',
      label: t('po.number'),
      card: 'header',
      cellClass: 'font-medium text-ink',
      text: (
        // Latin digits inside an Arabic page: it keeps its own direction so it
        // cannot reorder around the punctuation, and it never breaks — a number
        // split at its hyphens reads as three numbers.
        <bdi dir="ltr" className="numeric whitespace-nowrap">
          {po.po_number}
        </bdi>
      ),
    },
    {
      key: 'date',
      label: t('po.ordered_on'),
      card: 'header',
      cellClass: 'text-xs text-ink-muted',
      text: (
        // Numeric on screen at every width — one shape, one meaning — and the
        // long form spoken. "14/12/2026" read aloud is ambiguous, and a
        // screen-reader user should not have to guess which number is the day.
        <span
          className="numeric whitespace-nowrap"
          aria-label={`${t('po.ordered_on')}: ${formatDate(po.order_date)}`}
        >
          {orderDate(po.order_date)}
        </span>
      ),
    },
    {
      key: 'supplier',
      label: t('po.supplier'),
      card: 'line',
      cellClass: 'text-ink-muted',
      text: supplierName(po.supplier_id),
    },
    {
      key: 'status',
      label: t('po.status'),
      card: 'badges',
      text: <OrderStatusBadge status={po.status} />,
    },
    {
      key: 'payment',
      label: t('po.payment_state'),
      card: 'badges',
      text: <PaymentStateBadge settlement={po.settlement} />,
    },
    {
      key: 'total',
      label: t('po.total'),
      card: 'footer',
      cellClass: 'text-ink-muted',
      text: (
        // An amount and its currency on separate lines is how a number gets
        // misread by an order of magnitude.
        <span className="numeric whitespace-nowrap">{formatMoney(po.total, po.currency_code)}</span>
      ),
    },
    {
      key: 'action',
      label: t('po.actions'),
      card: 'footer',
      text: (
        <Button size="sm" variant="ghost" onClick={() => onOpen(po.id)}>
          {t('po.open')}
        </Button>
      ),
    },
  ];
}

interface LineDraft {
  uid: string;
  medication_id: string;
  label: string;
  packaging: PackagingLevel[];
  packaging_id: string;
  qty: string;
  cost: string;
}

/**
 * Smallest-unit equivalent of one unit of the selected packaging level
 * (product of the DEEPER levels' qty_in_parent) — mirrors the server-side
 * catalog_service.smallest_unit_factor used at receiving time.
 */
function baseFactor(packaging: PackagingLevel[], packagingId: string): number {
  const selected = packaging.find((p) => p.id === packagingId);
  if (!selected) return 1;
  return packaging
    .filter((p) => p.level > selected.level)
    .reduce((acc, p) => acc * Number(p.qty_in_parent ?? 1), 1);
}

function deepestUnitName(packaging: PackagingLevel[]): string {
  return [...packaging].sort((a, b) => b.level - a.level)[0]?.name_ar ?? '';
}

function CreateOrderModal({
  branchId,
  currency,
  suppliers,
  onClose,
  onCreated,
}: {
  branchId: string;
  currency: string;
  suppliers: SupplierDetail[];
  onClose: () => void;
  onCreated: () => void;
}) {
  const [supplierId, setSupplierId] = useState(suppliers[0]?.id ?? '');
  const [expectedDate, setExpectedDate] = useState('');
  const [notes, setNotes] = useState('');
  const [lines, setLines] = useState<LineDraft[]>([]);
  const [medTerm, setMedTerm] = useState('');
  const [error, setError] = useState<string | null>(null);

  // Keyboard entry for a PO: type → arrows → Enter adds the line and returns
  // the cursor to the search box; Enter inside qty/cost hops to the next field.
  // The hit list is skipped by Tab (tabIndex -1) so it never traps the cursor.
  const medTermRef = useRef<HTMLInputElement>(null);
  const costRefs = useRef<Record<string, HTMLInputElement | null>>({});
  const [medIdx, setMedIdx] = useState(0);
  const debouncedMedTerm = useDebouncedValue(medTerm, 250);

  const medQuery = useQuery({
    queryKey: ['po-med-search', debouncedMedTerm],
    queryFn: () => searchMedications(debouncedMedTerm),
    enabled: debouncedMedTerm.trim().length >= 2,
  });

  // The debounce holds the PREVIOUS term for up to 250 ms, so right after a line
  // is added the old hit list is still in hand and a fast second Enter would add
  // the same line again. Only trust hits that belong to what is typed now.
  const medHits = debouncedMedTerm === medTerm ? (medQuery.data ?? []) : [];

  const addLineMut = useMutation({
    mutationFn: (m: MedOption) => getMedication(m.id),
    onSuccess: (detail, m) => {
      const def = detail.packaging.find((p) => p.is_default_sale) ?? detail.packaging[0];
      if (!def) {
        // THE FAILURE IS THE DRUG'S MISSING SALE PACKAGING, NOT AN EMPTY SEARCH. «لا نتائج» told the buyer the
        // search found nothing while the search had in fact found the drug and the drug had no unit to sell.
        toast.error(t('pos.no_packaging'));
        return;
      }
      setLines((prev) => [
        ...prev,
        {
          uid: crypto.randomUUID(),
          medication_id: m.id,
          label: m.trade_name_ar ?? m.trade_name,
          packaging: detail.packaging,
          packaging_id: def.id,
          qty: '',
          cost: '',
        },
      ]);
      setMedTerm('');
      setMedIdx(0);
      // Keep the cursor in the search box: the next line is one type-away.
      medTermRef.current?.focus();
    },
    onError: (e) => toast.error(errorText(errorCodeOf(e))),
  });

  const createMut = useMutation({
    mutationFn: () =>
      createPurchaseOrder({
        branch_id: branchId,
        supplier_id: supplierId,
        expected_date: expectedDate || null,
        notes: notes || null,
        lines: lines.map((l) => ({
          medication_id: l.medication_id,
          packaging_id: l.packaging_id,
          qty_ordered: l.qty,
          unit_cost: l.cost,
        })),
      }),
    onSuccess: onCreated,
    onError: (e) => setError(errorCodeOf(e)),
  });

  const updateLine = (uid: string, patch: Partial<LineDraft>) =>
    setLines((prev) => prev.map((l) => (l.uid === uid ? { ...l, ...patch } : l)));
  const removeLine = (uid: string) => setLines((prev) => prev.filter((l) => l.uid !== uid));

  // One plain sentence per missing piece, shown next to the button that is
  // waiting on it — never a bare "validation error".
  const missing: string[] = [];
  if (supplierId === '') missing.push(t('po.need_supplier'));
  if (lines.length === 0) missing.push(t('po.need_lines'));
  else if (lines.some((l) => !(Number(l.qty) > 0) || l.cost === '' || Number(l.cost) < 0))
    missing.push(t('po.need_line_values'));

  const estTotal = lines.reduce((sum, l) => {
    const qty = Number(l.qty);
    const cost = Number(l.cost);
    if (!(qty > 0) || l.cost === '' || !(cost >= 0)) return sum;
    return sum + qty * baseFactor(l.packaging, l.packaging_id) * cost;
  }, 0);

  return (
    <Modal open onClose={onClose} title={t('po.new')} className="max-w-3xl">
      <div className="space-y-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Field label={t('po.supplier')}>
            <Select value={supplierId} onChange={(e) => setSupplierId(e.target.value)}>
              <option value="">{t('common.not_selected')}</option>
              {suppliers.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t('po.expected_date')}>
            <DateInput
              value={expectedDate}
              onChange={(e) => setExpectedDate(e.target.value)}
              aria-label={t('po.expected_date')}
            />
          </Field>
          <Field label={t('po.notes')}>
            <Input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
        </div>

        <div className="space-y-2">
          <Label>{t('po.add_line')}</Label>
          <Input
            aria-label={t('po.add_line')}
            ref={medTermRef}
            placeholder={t('po.search_med')}
            value={medTerm}
            onChange={(e) => {
              setMedTerm(e.target.value);
              setMedIdx(0);
            }}
            onKeyDown={(e) => {
              const hits = medHits;
              if (hits.length === 0) return;
              if (e.key === 'ArrowDown') {
                e.preventDefault();
                setMedIdx((i) => Math.min(i + 1, hits.length - 1));
              } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                setMedIdx((i) => Math.max(i - 1, 0));
              } else if (e.key === 'Enter') {
                e.preventDefault();
                const hit = hits[medIdx];
                // One add at a time: a second Enter while the line is still
                // resolving would queue the same medication twice.
                if (hit && !addLineMut.isPending) addLineMut.mutate(hit);
              } else if (e.key === 'Escape') {
                setMedTerm('');
              }
            }}
          />
          {medTerm.trim().length < 2 && (
            <p className="text-xs text-ink-muted">{t('po.search_hint')}</p>
          )}
          {medTerm.trim().length >= 2 && (
            <div className="max-h-40 overflow-auto rounded-[var(--radius-md)] border border-border">
              {debouncedMedTerm !== medTerm || medQuery.isLoading ? (
                <p className="p-2 text-xs text-ink-muted">{t('po.searching')}</p>
              ) : medHits.length === 0 ? (
                <p className="p-2 text-xs text-ink-muted">{t('po.no_results')}</p>
              ) : (
                medHits.map((m, i) => (
                  <button
                    key={m.id}
                    type="button"
                    tabIndex={-1}
                    onClick={() => {
                      if (!addLineMut.isPending) addLineMut.mutate(m);
                    }}
                    onMouseEnter={() => setMedIdx(i)}
                    className={`block w-full px-3 py-2 text-start text-sm ${
                      i === medIdx ? 'bg-primary-50 text-primary-700' : 'hover:bg-primary-50'
                    }`}
                  >
                    {m.trade_name_ar ?? m.trade_name}
                  </button>
                ))
              )}
            </div>
          )}
        </div>

        {lines.length > 0 && (
          <table className="w-full text-start text-sm">
            <thead>
              <tr className="border-b border-border text-xs text-ink-muted">
                <th className="p-2 text-start">{t('po.medication')}</th>
                <th className="p-2 text-start">{t('po.packaging')}</th>
                <th className="p-2 text-start">{t('po.qty_ordered')}</th>
                <th className="p-2 text-start">{t('po.unit_cost')}</th>
                <th className="p-2" />
              </tr>
            </thead>
            <tbody>
              {lines.map((l) => (
                <tr key={l.uid} className="border-b border-border/60">
                  <td className="p-2 text-ink">{l.label}</td>
                  <td className="p-2">
                    <Select
                      className="h-11 precise:h-8"
                      value={l.packaging_id}
                      onChange={(e) => updateLine(l.uid, { packaging_id: e.target.value })}
                    >
                      {l.packaging.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name_ar}
                        </option>
                      ))}
                    </Select>
                  </td>
                  <td className="p-2">
                    <Input
                      className="numeric h-11 precise:h-8 w-24"
                      placeholder={t('po.qty_placeholder')}
                      value={l.qty}
                      onChange={(e) => updateLine(l.uid, { qty: e.target.value })}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          costRefs.current[l.uid]?.focus();
                        }
                      }}
                    />
                    {Number(l.qty) > 0 && baseFactor(l.packaging, l.packaging_id) > 1 && (
                      <p className="numeric mt-1 text-xs text-ink-muted">
                        = {formatQty(Number(l.qty) * baseFactor(l.packaging, l.packaging_id))}{' '}
                        {deepestUnitName(l.packaging)}
                      </p>
                    )}
                  </td>
                  <td className="p-2">
                    <Input
                      ref={(el) => {
                        costRefs.current[l.uid] = el;
                      }}
                      className="numeric h-11 precise:h-8 w-24"
                      placeholder={t('po.cost_placeholder')}
                      value={l.cost}
                      onChange={(e) => updateLine(l.uid, { cost: e.target.value })}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          medTermRef.current?.focus();
                        }
                      }}
                    />
                  </td>
                  <td className="p-2">
                    <Button size="sm" variant="ghost" onClick={() => removeLine(l.uid)}>
                      {t('po.remove')}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {lines.length > 0 && <p className="text-xs text-ink-muted">{t('po.qty_unit_note')}</p>}

        {error && (
          <p role="alert" className="text-sm text-danger">
            {errorText(error)}
          </p>
        )}
        <div className="flex flex-wrap items-end justify-between gap-3 border-t border-border pt-3">
          <div className="space-y-1">
            <p className="numeric text-sm font-semibold text-ink">
              {t('po.est_total', { total: formatMoney(estTotal, currency) })}
            </p>
            <p
              className={
                missing.length > 0 ? 'text-xs text-warning-ink' : 'text-xs text-success-ink'
              }
            >
              {missing.length > 0 ? missing.join(' ') : t('po.ready_to_create')}
            </p>
          </div>
          <div className="flex gap-2">
            <Button type="button" variant="outline" onClick={onClose}>
              {t('po.cancel')}
            </Button>
            <Button
              type="button"
              disabled={missing.length > 0 || createMut.isPending}
              onClick={() => {
                setError(null);
                createMut.mutate();
              }}
            >
              {createMut.isPending ? t('po.creating') : t('po.create')}
            </Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}

type ReceiptRow = { batch: string; expiry: string; qty: string };

function OrderDetailModal({
  poId,
  onClose,
  onChanged,
}: {
  poId: string;
  onClose: () => void;
  onChanged: () => void;
}) {
  const qc = useQueryClient();
  const [receiving, setReceiving] = useState(false);
  const [rows, setRows] = useState<Record<string, ReceiptRow>>({});
  const detailQuery = useQuery({
    queryKey: ['po-detail', poId],
    queryFn: () => getPurchaseOrder(poId),
  });
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['po-detail', poId] });
    onChanged();
  };

  // The order-detail response names each product on its line, so the screen
  // never fans out one medication request per line.
  const itemName = (it: { medication_name_ar: string | null; medication_name: string | null }) =>
    it.medication_name_ar ?? it.medication_name ?? t('po.item_loading');

  const [confirmCancelPo, setConfirmCancelPo] = useState(false);
  const canSubmitPo = useAuth((s) => s.hasPermission('purchases.create'));
  const canApprovePo = useAuth((s) => s.hasPermission('purchases.approve'));
  const canReceivePo = useAuth((s) => s.hasPermission('purchases.receive'));
  const actionMut = useMutation({
    mutationFn: (action: 'submit' | 'approve' | 'cancel') => purchaseOrderAction(poId, action),
    onSuccess: () => {
      refresh();
      toast.success(t('po.action_ok'));
    },
    onError: (e) => toast.error(errorText(errorCodeOf(e))),
  });
  const receiveMut = useMutation({
    mutationFn: () =>
      receivePurchaseOrder(
        poId,
        Object.entries(rows)
          .filter(([, v]) => Number(v.qty) > 0)
          .map(([itemId, v]) => ({
            purchase_item_id: itemId,
            batch_number: v.batch,
            expiry_date: v.expiry,
            quantity: v.qty,
          })),
      ),
    onSuccess: () => {
      setReceiving(false);
      setRows({});
      refresh();
      toast.success(t('po.received_ok'));
    },
    onError: (e) => toast.error(errorText(errorCodeOf(e))),
  });

  const setRow = (itemId: string, patch: Partial<ReceiptRow>) =>
    setRows((prev) => ({
      ...prev,
      [itemId]: { batch: '', expiry: '', qty: '', ...prev[itemId], ...patch },
    }));

  // A row counts only when it can actually be received: quantity, batch
  // number and expiry date are all required by the API.
  const completeRows = Object.values(rows).filter(
    (r) => Number(r.qty) > 0 && r.batch.trim() !== '' && r.expiry !== '',
  );
  const fillRemaining = () => {
    const next: Record<string, ReceiptRow> = { ...rows };
    for (const it of detailQuery.data?.items ?? []) {
      const remaining = Number(it.qty_ordered) - Number(it.qty_received);
      if (remaining > 0) {
        next[it.id] = { ...(next[it.id] ?? { batch: '', expiry: '' }), qty: formatQty(remaining) };
      }
    }
    setRows(next);
  };

  const po = detailQuery.data;
  return (
    <Modal open onClose={onClose} title={t('po.detail_title')} className="max-w-3xl">
      {!po ? (
        <div className="flex justify-center py-8">
          <Spinner />
        </div>
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="numeric font-semibold text-ink">{po.po_number}</div>
            <OrderStatusBadge status={po.status} />
          </div>
          <div className="text-sm text-ink-muted">
            {t('po.total')}:{' '}
            <span className="numeric">{formatMoney(po.total, po.currency_code)}</span>
          </div>

          {receiving ? (
            <div className="space-y-3">
              {(po.items ?? []).map((it) => {
                const remaining = Math.max(0, Number(it.qty_ordered) - Number(it.qty_received));
                return (
                  <div key={it.id} className="rounded-[var(--radius-md)] border border-border p-3">
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <p className="font-medium text-ink">{itemName(it)}</p>
                      <p className="text-xs text-ink-muted">
                        {t('po.remaining')}: <span className="numeric">{formatQty(remaining)}</span>{' '}
                        {it.packaging_name_ar}
                      </p>
                    </div>
                    <p className="mt-0.5 text-xs text-ink-muted">
                      {t('po.qty_ordered')}: <span className="numeric">{it.qty_ordered}</span>
                      {' · '}
                      {t('po.qty_received')}: <span className="numeric">{it.qty_received}</span>
                      {' · '}
                      {t('po.unit_cost')}:{' '}
                      <span className="numeric">{formatMoney(it.unit_cost, po.currency_code)}</span>
                    </p>
                    <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-3">
                      <Field label={t('po.batch_number')}>
                        <Input
                          className="h-11 precise:h-9"
                          placeholder={t('po.batch_placeholder')}
                          value={rows[it.id]?.batch ?? ''}
                          onChange={(e) => setRow(it.id, { batch: e.target.value })}
                        />
                      </Field>
                      <Field label={t('po.expiry')}>
                        <DateInput
                          className="h-11 precise:h-9"
                          value={rows[it.id]?.expiry ?? ''}
                          onChange={(e) => setRow(it.id, { expiry: e.target.value })}
                          aria-label={t('po.expiry')}
                        />
                      </Field>
                      <Field label={t('po.qty_to_receive')}>
                        <Input
                          className="numeric h-11 precise:h-9"
                          placeholder={it.packaging_name_ar ?? ''}
                          value={rows[it.id]?.qty ?? ''}
                          onChange={(e) => setRow(it.id, { qty: e.target.value })}
                        />
                      </Field>
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            <table className="w-full text-start text-sm">
              <thead>
                <tr className="border-b border-border text-xs text-ink-muted">
                  <th className="p-2 text-start">{t('po.item')}</th>
                  <th className="whitespace-nowrap p-2 text-start">{t('po.qty_ordered')}</th>
                  <th className="whitespace-nowrap p-2 text-start">{t('po.qty_received')}</th>
                  <th className="whitespace-nowrap p-2 text-start">{t('po.remaining')}</th>
                  <th className="whitespace-nowrap p-2 text-start">{t('po.unit_cost')}</th>
                  <th className="whitespace-nowrap p-2 text-start">{t('po.line_total')}</th>
                </tr>
              </thead>
              <tbody>
                {(po.items ?? []).map((it) => (
                  <tr key={it.id} className="border-b border-border/60">
                    <td className="p-2 font-medium text-ink">{itemName(it)}</td>
                    <td className="numeric whitespace-nowrap p-2">
                      {it.qty_ordered}{' '}
                      <span className="text-xs text-ink-muted">{it.packaging_name_ar}</span>
                    </td>
                    <td className="numeric whitespace-nowrap p-2">
                      {it.qty_received}{' '}
                      <span className="text-xs text-ink-muted">{it.packaging_name_ar}</span>
                    </td>
                    <td className="numeric whitespace-nowrap p-2">
                      {formatQty(Math.max(0, Number(it.qty_ordered) - Number(it.qty_received)))}{' '}
                      <span className="text-xs text-ink-muted">{it.packaging_name_ar}</span>
                    </td>
                    <td className="numeric whitespace-nowrap p-2">
                      {formatMoney(it.unit_cost, po.currency_code)}
                      <span className="text-xs text-ink-muted"> / {it.packaging_name_ar}</span>
                    </td>
                    <td className="numeric whitespace-nowrap p-2">
                      {formatMoney(it.line_total, po.currency_code)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}

          {receiving && canReceivePo && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-md)] bg-surface p-3">
              <p className="text-xs text-ink-muted">{t('po.receive_hint')}</p>
              <Button size="sm" variant="outline" onClick={fillRemaining}>
                {t('po.receive_all')}
              </Button>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-end gap-2">
            {receiving && canReceivePo && (
              <p
                className={`me-auto text-xs ${
                  completeRows.length === 0 ? 'text-warning-ink' : 'text-success-ink'
                }`}
              >
                {completeRows.length === 0 ? t('po.receive_need_rows') : t('po.receive_ready')}
              </p>
            )}
            {po.status === 'draft' && canSubmitPo && (
              <Button size="sm" onClick={() => actionMut.mutate('submit')}>
                {t('po.submit')}
              </Button>
            )}
            {po.status === 'pending_approval' && canApprovePo && (
              <Button size="sm" onClick={() => actionMut.mutate('approve')}>
                {t('po.approve')}
              </Button>
            )}
            {['draft', 'pending_approval', 'approved'].includes(po.status) && (
              <>
                <Button size="sm" variant="outline" onClick={() => setConfirmCancelPo(true)}>
                  {t('po.cancel_order')}
                </Button>
                <ConfirmDialog
                  open={confirmCancelPo}
                  onClose={() => setConfirmCancelPo(false)}
                  onConfirm={() => {
                    actionMut.mutate('cancel');
                    setConfirmCancelPo(false);
                  }}
                  pending={actionMut.isPending}
                  title={t('po.cancel_order')}
                  message={t('confirm.cancel_po.body').replace('{po}', po.po_number)}
                  confirmLabel={t('po.cancel_order')}
                  cancelLabel={t('po.cancel')}
                />
              </>
            )}
            {['approved', 'partially_received'].includes(po.status) &&
              !receiving &&
              (canReceivePo ? (
                <Button size="sm" onClick={() => setReceiving(true)}>
                  {t('po.receive')}
                </Button>
              ) : (
                <p className="text-xs text-ink-muted">{t('po.receive_no_permission')}</p>
              ))}
            {receiving && canReceivePo && (
              <Button
                size="sm"
                disabled={completeRows.length === 0 || receiveMut.isPending}
                onClick={() => receiveMut.mutate()}
              >
                {t('po.do_receive')}
              </Button>
            )}
          </div>
        </div>
      )}
    </Modal>
  );
}

// ================================ Suppliers (P2-M1) ================================

interface SupplierForm {
  name: string;
  contact_name: string;
  phone: string;
  email: string;
  address: string;
  tax_registration_no: string;
  payment_terms: string;
  notes: string;
}

const EMPTY_FORM: SupplierForm = {
  name: '',
  contact_name: '',
  phone: '',
  email: '',
  address: '',
  tax_registration_no: '',
  payment_terms: '',
  notes: '',
};

/** Empty text -> null so optional fields clear cleanly (PATCH semantics). */
const nn = (v: string): string | null => (v.trim() === '' ? null : v.trim());

function formToPayload(f: SupplierForm): Record<string, unknown> {
  return {
    name: f.name.trim(),
    contact_name: nn(f.contact_name),
    phone: nn(f.phone),
    email: nn(f.email),
    address: nn(f.address),
    tax_registration_no: nn(f.tax_registration_no),
    payment_terms: nn(f.payment_terms),
    notes: nn(f.notes),
  };
}

function detailToForm(s: SupplierDetail): SupplierForm {
  return {
    name: s.name,
    contact_name: s.contact_name ?? '',
    phone: s.phone ?? '',
    email: s.email ?? '',
    address: s.address ?? '',
    tax_registration_no: s.tax_registration_no ?? '',
    payment_terms: s.payment_terms ?? '',
    notes: s.notes ?? '',
  };
}

function SuppliersTab() {
  const canManageSup = useAuth((s) => s.hasPermission('purchases.create'));
  const qc = useQueryClient();
  const [search, setSearch] = useState('');
  const [activeOnly, setActiveOnly] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState<SupplierForm>(EMPTY_FORM);
  const [formError, setFormError] = useState<string | null>(null);
  const [ledgerFor, setLedgerFor] = useState<SupplierDetail | null>(null);
  const [editTarget, setEditTarget] = useState<SupplierDetail | null>(null);
  const [editForm, setEditForm] = useState<SupplierForm>(EMPTY_FORM);
  const [editError, setEditError] = useState<string | null>(null);

  const debouncedSearch = useDebouncedValue(search);
  const suppliersQuery = useQuery({
    queryKey: ['po-suppliers', debouncedSearch, activeOnly],
    queryFn: () => listPurchaseSuppliers({ search: debouncedSearch || undefined, activeOnly }),
  });
  const invalidate = () => qc.invalidateQueries({ queryKey: ['po-suppliers'] });

  const createMut = useMutation({
    mutationFn: () =>
      createPurchaseSupplier({
        name: form.name.trim(),
        contact_name: nn(form.contact_name),
        phone: nn(form.phone),
        email: nn(form.email),
        address: nn(form.address),
        tax_registration_no: nn(form.tax_registration_no),
        payment_terms: nn(form.payment_terms),
        notes: nn(form.notes),
      }),
    onSuccess: () => {
      setShowForm(false);
      setForm(EMPTY_FORM);
      setFormError(null);
      invalidate();
      toast.success(t('purchases.created_ok'));
    },
    onError: (e) => setFormError(errorCodeOf(e)),
  });

  const editMut = useMutation({
    mutationFn: (id: string) => updatePurchaseSupplier(id, formToPayload(editForm)),
    onSuccess: () => {
      setEditTarget(null);
      setEditError(null);
      invalidate();
      toast.success(t('purchases.updated_ok'));
    },
    onError: (e) => setEditError(errorCodeOf(e)),
  });

  const activeMut = useMutation({
    mutationFn: (v: { id: string; active: boolean }) =>
      updatePurchaseSupplier(v.id, { is_active: v.active }),
    onSuccess: invalidate,
    onError: (e) => toast.error(errorText(errorCodeOf(e))),
  });

  const openEdit = (s: SupplierDetail) => {
    setEditTarget(s);
    setEditForm(detailToForm(s));
    setEditError(null);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <Input
            className="max-w-xs"
            placeholder={t('purchases.search')}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <label className="flex items-center gap-2 text-sm text-ink-muted">
            <input
              type="checkbox"
              checked={activeOnly}
              onChange={(e) => setActiveOnly(e.target.checked)}
            />
            {t('purchases.active_only')}
          </label>
        </div>
        {canManageSup && ((suppliersQuery.data ?? []).length > 0 || showForm) && (
          <Button onClick={() => setShowForm((v) => !v)}>
            {showForm ? t('purchases.cancel') : t('purchases.add')}
          </Button>
        )}
      </div>

      {showForm && (
        <Card>
          <CardContent className="pt-6">
            <form
              className="grid grid-cols-1 gap-4 sm:grid-cols-2"
              onSubmit={(e) => {
                e.preventDefault();
                createMut.mutate();
              }}
            >
              <Field label={t('purchases.name')}>
                <Input
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  required
                />
              </Field>
              <Field label={t('purchases.contact_name')}>
                <Input
                  value={form.contact_name}
                  onChange={(e) => setForm({ ...form, contact_name: e.target.value })}
                />
              </Field>
              <Field label={t('purchases.phone')}>
                <Input
                  className="numeric"
                  value={form.phone}
                  onChange={(e) => setForm({ ...form, phone: e.target.value })}
                />
              </Field>
              <Field label={t('purchases.email')}>
                <Input
                  type="email"
                  value={form.email}
                  onChange={(e) => setForm({ ...form, email: e.target.value })}
                />
              </Field>
              <Field label={t('purchases.tax_no')}>
                <Input
                  value={form.tax_registration_no}
                  onChange={(e) => setForm({ ...form, tax_registration_no: e.target.value })}
                />
              </Field>
              <Field label={t('purchases.payment_terms')}>
                <Input
                  value={form.payment_terms}
                  onChange={(e) => setForm({ ...form, payment_terms: e.target.value })}
                />
              </Field>
              <Field label={t('purchases.address')}>
                <Input
                  value={form.address}
                  onChange={(e) => setForm({ ...form, address: e.target.value })}
                />
              </Field>
              <Field label={t('purchases.notes')}>
                <Input
                  value={form.notes}
                  onChange={(e) => setForm({ ...form, notes: e.target.value })}
                />
              </Field>

              <div className="flex flex-col items-start gap-1 sm:col-span-2">
                <div className="flex items-center gap-3">
                  <Button type="submit" disabled={form.name.trim() === '' || createMut.isPending}>
                    {createMut.isPending ? t('purchases.creating') : t('purchases.create')}
                  </Button>
                  <Button type="button" variant="outline" onClick={() => setShowForm(false)}>
                    {t('purchases.cancel')}
                  </Button>
                  {form.name.trim() === '' && (
                    <span className="text-xs text-warning-ink">{t('suppliers.need_name')}</span>
                  )}
                </div>
                {formError && (
                  <p role="alert" className="text-sm text-danger">
                    {errorText(formError)}
                  </p>
                )}
              </div>
            </form>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardContent className="pt-6">
          {suppliersQuery.isError ? (
            <p role="alert" className="py-6 text-center text-sm text-danger">
              {formatApiErrorMessage(suppliersQuery.error)}
            </p>
          ) : suppliersQuery.isLoading ? (
            <div className="flex justify-center py-8">
              <Spinner />
            </div>
          ) : (
            /* Seven columns do not fit 390px. Without a scroll container the
               table widens the document instead, and in RTL that pushes every
               fixed overlay, including this page's modals, off the viewport. */
            <div className="overflow-x-auto">
              <SupplierTable
                rows={suppliersQuery.data ?? []}
                canManage={canManageSup}
                onCreate={() => setShowForm(true)}
                onLedger={setLedgerFor}
                onEdit={openEdit}
                onToggle={(s) => activeMut.mutate({ id: s.id, active: !s.is_active })}
                filtered={!!debouncedSearch.trim() || activeOnly}
              />
            </div>
          )}
        </CardContent>
      </Card>

      <Modal
        open={ledgerFor !== null}
        onClose={() => setLedgerFor(null)}
        title={t('supplier_ledger.title', { name: ledgerFor?.name ?? '' })}
        className="max-w-xl"
      >
        {ledgerFor && (
          <SupplierLedgerPanel
            supplier={ledgerFor}
            canPay={canManageSup}
            onClose={() => setLedgerFor(null)}
          />
        )}
      </Modal>

      <Modal
        open={editTarget !== null}
        onClose={() => setEditTarget(null)}
        title={t('purchases.edit_title')}
        className="max-w-2xl"
      >
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (editTarget) editMut.mutate(editTarget.id);
          }}
        >
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label={t('purchases.name')}>
              <Input
                value={editForm.name}
                onChange={(e) => setEditForm({ ...editForm, name: e.target.value })}
                required
              />
            </Field>
            <Field label={t('purchases.contact_name')}>
              <Input
                value={editForm.contact_name}
                onChange={(e) => setEditForm({ ...editForm, contact_name: e.target.value })}
              />
            </Field>
            <Field label={t('purchases.phone')}>
              <Input
                className="numeric"
                value={editForm.phone}
                onChange={(e) => setEditForm({ ...editForm, phone: e.target.value })}
              />
            </Field>
            <Field label={t('purchases.email')}>
              <Input
                type="email"
                value={editForm.email}
                onChange={(e) => setEditForm({ ...editForm, email: e.target.value })}
              />
            </Field>
            <Field label={t('purchases.tax_no')}>
              <Input
                value={editForm.tax_registration_no}
                onChange={(e) => setEditForm({ ...editForm, tax_registration_no: e.target.value })}
              />
            </Field>
            <Field label={t('purchases.payment_terms')}>
              <Input
                value={editForm.payment_terms}
                onChange={(e) => setEditForm({ ...editForm, payment_terms: e.target.value })}
              />
            </Field>
            <Field label={t('purchases.address')}>
              <Input
                value={editForm.address}
                onChange={(e) => setEditForm({ ...editForm, address: e.target.value })}
              />
            </Field>
            <Field label={t('purchases.notes')}>
              <Input
                value={editForm.notes}
                onChange={(e) => setEditForm({ ...editForm, notes: e.target.value })}
              />
            </Field>
          </div>
          {editError && (
            <p role="alert" className="text-sm text-danger">
              {errorText(editError)}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setEditTarget(null)}>
              {t('purchases.cancel')}
            </Button>
            <Button type="submit" disabled={editMut.isPending}>
              {editMut.isPending ? t('purchases.saving') : t('purchases.save')}
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}

function SupplierTable({
  rows,
  canManage,
  onEdit,
  onToggle,
  onLedger,
  onCreate,
  filtered = false,
}: {
  rows: SupplierDetail[];
  canManage: boolean;
  onEdit: (s: SupplierDetail) => void;
  onToggle: (s: SupplierDetail) => void;
  onLedger: (s: SupplierDetail) => void;
  onCreate: () => void;
  /** A search or the active-only toggle is on, so an empty list is about the question. */
  filtered?: boolean;
}) {
  if (rows.length === 0) {
    return (
      <EmptyState
        compact
        title={filtered ? t('purchases.empty_filtered') : t('purchases.empty')}
        description={
          filtered
            ? t('suppliers.empty_filtered')
            : canManage
              ? undefined
              : t('suppliers.empty_hint_view')
        }
        action={
          canManage ? (
            <Button size="sm" onClick={onCreate}>
              {t('purchases.add')}
            </Button>
          ) : undefined
        }
      />
    );
  }
  return (
    <table className="w-full text-start text-sm">
      <thead>
        <tr className="border-b border-border text-start text-xs text-ink-muted">
          <th className="p-2 text-start">{t('purchases.name')}</th>
          <th className="p-2 text-start">{t('purchases.contact_name')}</th>
          <th className="p-2 text-start">{t('purchases.phone')}</th>
          <th className="p-2 text-start">{t('purchases.tax_no')}</th>
          <th className="p-2 text-start">{t('purchases.payment_terms')}</th>
          <th className="p-2 text-start">{t('purchases.status')}</th>
          <th className="p-2 text-start">{t('purchases.actions')}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((s) => (
          <tr key={s.id} className="border-b border-border/60">
            <td className="p-2 font-medium text-ink">{s.name}</td>
            <td className="p-2 text-ink-muted">{s.contact_name ?? '—'}</td>
            <td className="numeric p-2 text-ink-muted">{s.phone ?? '—'}</td>
            <td className="numeric p-2 text-ink-muted">{s.tax_registration_no ?? '—'}</td>
            <td className="p-2 text-ink-muted">{s.payment_terms ?? '—'}</td>
            <td className="p-2">
              <Badge tone={s.is_active ? 'success' : 'neutral'}>
                {s.is_active ? t('purchases.active') : t('purchases.inactive')}
              </Badge>
            </td>
            <td className="flex flex-wrap gap-2 p-2">
              <Button size="sm" variant="ghost" onClick={() => onLedger(s)}>
                {t('supplier_ledger.open')}
              </Button>
              {canManage && (
                <>
                  <Button size="sm" variant="ghost" onClick={() => onEdit(s)}>
                    {t('purchases.edit')}
                  </Button>
                  <Button
                    size="sm"
                    variant={s.is_active ? 'outline' : 'primary'}
                    onClick={() => onToggle(s)}
                  >
                    {s.is_active ? t('purchases.deactivate') : t('purchases.activate')}
                  </Button>
                </>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** The supplier's balance, and the one thing that makes it honest.
 *
 * A balance with no payments behind it is a running total of everything ever
 * delivered, not a debt, and a pharmacist reading it as today's debt would pay
 * the same invoice twice. So the panel asks the API how many payments exist and
 * says so beside the figure while the answer is zero - the note is driven by
 * data, so it disappears the moment a payment is recorded instead of needing
 * somebody to remember to delete a sentence. */
function SupplierLedgerPanel({
  supplier,
  canPay,
  onClose,
}: {
  supplier: SupplierDetail;
  canPay: boolean;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [amount, setAmount] = useState('');
  const [method, setMethod] = useState<'cash' | 'bank' | 'cheque'>('cash');
  const [reference, setReference] = useState('');
  const [note, setNote] = useState('');
  const [error, setError] = useState<string | null>(null);

  const balanceQuery = useQuery({
    queryKey: ['supplier-balance', supplier.id],
    queryFn: () => getSupplierBalance(supplier.id),
  });
  const branchesQuery = useQuery({
    queryKey: ['inventory-branches'],
    queryFn: listInventoryBranches,
  });
  // Which branch the money is posted to. A supplier is global, so this panel has
  // no branch of its own and has to ask the device: the branch the pharmacy is
  // working in, resolved the way every other screen resolves it. It used to be
  // `branches[0]` — the first branch in the list — so in a two-branch pharmacy a
  // payment made in the second branch landed on the first branch's ledger, which
  // then read as settled while the branch that owes the money read as clean.
  const { branchId: activeBranchId } = useSelectedBranch(branchesQuery.data ?? []);

  const payMut = useMutation({
    mutationFn: () =>
      recordSupplierPayment(supplier.id, {
        amount,
        method,
        reference: reference.trim() || undefined,
        note: note.trim() || undefined,
        branch_id: activeBranchId,
      }),
    onSuccess: () => {
      setAmount('');
      setReference('');
      setNote('');
      setError(null);
      qc.invalidateQueries({ queryKey: ['supplier-balance', supplier.id] });
      toast.success(t('supplier_ledger.paid_ok'));
    },
    onError: (e) => setError(errorCodeOf(e)),
  });

  const balance = balanceQuery.data;
  const nothingPaidYet = balance !== undefined && balance.payments_recorded === 0;

  return (
    <div className="space-y-5">
      <div className="rounded-md border border-border bg-surface-2 p-4">
        <p className="text-xs text-ink-muted">{t('supplier_ledger.balance')}</p>
        {balanceQuery.isError ? (
          <p role="alert" className="mt-1 text-sm text-danger">
            {formatApiErrorMessage(balanceQuery.error)}
          </p>
        ) : balanceQuery.isLoading || !balance ? (
          <div className="flex justify-center py-3">
            <Spinner />
          </div>
        ) : (
          <>
            <p className="numeric mt-1 text-2xl font-semibold text-ink">
              {formatMoney(balance.balance, 'EGP')}
            </p>
            {nothingPaidYet && (
              <p className="mt-2 text-sm text-warning-ink">
                {t('supplier_ledger.no_payments_yet')}
              </p>
            )}
            {!nothingPaidYet && (
              <p className="mt-2 text-xs text-ink-muted">
                {t('supplier_ledger.payments_count', { count: String(balance.payments_recorded) })}
              </p>
            )}
          </>
        )}
      </div>

      {canPay ? (
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            payMut.mutate();
          }}
        >
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label={t('supplier_ledger.amount')}>
              <Input
                className="numeric"
                inputMode="decimal"
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
                required
              />
            </Field>
            <Field label={t('supplier_ledger.method')}>
              <Select
                value={method}
                onChange={(e) => setMethod(e.target.value as 'cash' | 'bank' | 'cheque')}
              >
                <option value="cash">{t('supplier_ledger.method_cash')}</option>
                <option value="bank">{t('supplier_ledger.method_bank')}</option>
                <option value="cheque">{t('supplier_ledger.method_cheque')}</option>
              </Select>
            </Field>
            <Field label={t('supplier_ledger.reference')}>
              <Input
                value={reference}
                onChange={(e) => setReference(e.target.value)}
                maxLength={60}
                placeholder={t('supplier_ledger.reference_hint')}
              />
            </Field>
            <Field label={t('supplier_ledger.note')}>
              <Input value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} />
            </Field>
          </div>
          <div className="flex flex-col items-start gap-2">
            {/* A DISABLED BUTTON WITH NO REASON IS A DEAD END. The branch decides which ledger the
                money lands on, so a failed branch read disables the button - and until this line
                nothing on the panel said why it was disabled or that the reason was a read. */}
            {branchesQuery.isError && (
              <BranchReadFailedInline
                error={branchesQuery.error}
                onRetry={() => void branchesQuery.refetch()}
              />
            )}
            <Button
              type="submit"
              // No branch resolved yet means nowhere to post the money: better a
              // disabled button than a payment recorded against a branch nobody
              // chose.
              disabled={payMut.isPending || amount.trim() === '' || activeBranchId === ''}
            >
              {payMut.isPending ? t('supplier_ledger.paying') : t('supplier_ledger.pay')}
            </Button>
            {error && (
              <p role="alert" className="text-sm text-danger">
                {errorText(error)}
              </p>
            )}
          </div>
        </form>
      ) : (
        <p className="text-sm text-ink-muted">{t('supplier_ledger.no_permission')}</p>
      )}

      <div className="flex justify-end">
        <Button type="button" variant="outline" onClick={onClose}>
          {t('supplier_ledger.close')}
        </Button>
      </div>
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
