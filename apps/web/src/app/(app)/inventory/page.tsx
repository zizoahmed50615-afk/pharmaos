'use client';

import { statusLabelFor } from './status-label';

import {
  Badge,
  Button,
  buttonVariants,
  Card,
  CardContent,
  ConfirmDialog,
  Input,
  Field,
  Label,
  Ltr,
  Modal,
  Popover,
  QueryState,
  Select,
  Spinner,
  Tabs,
} from '@pharmaos/ui';

import { canSeeFinancial } from '@pharmaos/shared';

import { BranchReadFailed } from '@/components/branch-read-failed';
import { DateInput } from '@/components/date-input';
import { ShelfImportModal } from '@/components/shelf-import-modal';
import { NoBranchState } from '@/components/no-branch-state';
import { SEARCH_PAUSE_MS, useDebouncedValue } from '@/lib/use-debounced-value';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';

import {
  adjustBatch,
  releaseBatchHold,
  type Batch,
  type BatchStatus,
  checkDrift,
  createSupplier,
  getBatchReport,
  getExpiryAlerts,
  getMedication,
  type Gs1Parse,
  type InventoryRow,
  listBatches,
  traceLot,
  listInventory,
  listInventoryPage,
  listInventoryBranches,
  listSuppliers,
  type MedOption,
  type PackagingLevel,
  type ReceiptPriceCheck,
  createShortage,
  parseGs1,
  rebuildCache,
  receiveStock,
  awaitExpirySweep,
  runExpirySweep,
  searchMedications,
  setBatchStatus,
  updateBatchPurchasePrice,
  updateStockSettings,
} from '@/lib/api';
import { shelfContents, shelfHistory, type ShelfContentRow } from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { useSelectedBranch } from '@/lib/use-selected-branch';
import {
  currencySymbol,
  formatAmount,
  formatDate,
  formatMoney,
  formatPercent,
  formatDateTime,
  formatQty,
  formatUnitCost,
} from '@/lib/format';
import { suggestedOrder } from '@/lib/stock-suggestion';
import { formatApiErrorMessage, formatLoadErrorMessage, t } from '@/lib/i18n';
import { applyScan, applyScanForReplacement, type ReceiveFields } from './gs1-replace';
import { deepestLevel, visibleAlertBuckets, windowAlertCount } from './derivations';
import { toast } from '@/lib/toast-store';

const onErr = (e: unknown) => toast.error(formatApiErrorMessage(e));

const STATUS_TONE: Record<string, 'success' | 'warning' | 'danger' | 'neutral'> = {
  active: 'success',
  quarantined: 'warning',
  recalled: 'danger',
  expired: 'danger',
  depleted: 'neutral',
};
const statusLabel = (s: string) => statusLabelFor(s);

export default function InventoryPage() {
  const canReceive = useAuth((s) => s.hasPermission('inventory.purchase'));
  // THE ADD LINK LEADS TO THE CATALOGUE'S ADD FLOW, so it is gated on what that flow requires.
  // It was drawn for every role: the viewer (customers.view, inventory.view, sales.view) saw
  // «إضافة دواء» and the catalogue it opens hides its own add control from the same role. A control
  // that offers an act the role cannot perform is worse than a missing one - it is an instruction
  // that ends in a refusal.
  const canAdd = useAuth((s) => s.hasPermission('inventory.add'));
  const canAdjust = useAuth((s) => s.hasPermission('inventory.adjust'));
  const canEdit = useAuth((s) => s.hasPermission('inventory.edit'));
  // THE SAME RULE THE API ENFORCES. `POST /shortages` is `require_any_permission("inventory.edit",
  // "sales.create")`, so a cashier may add to the shortage list - and the client gated one path on
  // `inventory.edit` and the other on nothing at all. One predicate, both paths, and it is the
  // server's predicate rather than a second opinion about it.
  const canSell = useAuth((s) => s.hasPermission('sales.create'));
  const canAddShortage = canEdit || canSell;
  // Decision D53: cost, purchase price and margin are financial data on every
  // channel. The shared probe is the same rule the API applies — a role without
  // it never sees a cost column or a price control it could not use.
  const canSeeCost = useAuth((s) => canSeeFinancial(s.user?.role));
  const [tab, setTab] = useState<'stock' | 'expiry' | 'report'>('stock');
  // Expiry is two jobs, not one: what is already expired, and what expires inside
  // three months. The home tiles promise each of those, so the destination has to
  // arrive in that state - ?tab=expiry&window=expired - the same way /reports
  // learned to read ?tab rather than opening on whichever tab came first.
  const [expiryWindow, setExpiryWindow] = useState<'expired' | 'expiring' | null>(null);
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const wantedTab = params.get('tab');
    if (wantedTab === 'stock' || wantedTab === 'expiry' || wantedTab === 'report') {
      setTab(wantedTab);
    }
    const wantedWindow = params.get('window');
    if (wantedWindow === 'expired' || wantedWindow === 'expiring') setExpiryWindow(wantedWindow);
  }, []);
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
  if (branchesQuery.isError) {
    // A FAILED READ IS NOT AN EMPTY LIST. Without this the screen fell through to the branch
    // list's empty state and told the pharmacy it had no branch - over a database that did not
    // answer - and offered to create one. Only a successful empty read may say that.
    return (
      <BranchReadFailed
        error={branchesQuery.error}
        onRetry={() => void branchesQuery.refetch()}
        title={t('inventory.title')}
      />
    );
  }
  if (branches.length === 0) {
    // THE SCREEN KEEPS ITS NAME WHEN IT HAS NO BRANCH. Returning the state on its own left a centred
    // box with no title, and the shell's tab was the only thing naming the page; the heading stays in
    // the frame, the shape the prescriptions page uses on its failed-read path.
    return (
      <div className="mx-auto max-w-6xl space-y-6">
        <h1 className="text-2xl font-bold text-ink">{t('inventory.title')}</h1>
        <NoBranchState className="my-8" />
      </div>
    );
  }

  const currencyCode = branches.find((b) => b.id === branchId)?.currency_code ?? 'EGP';

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold text-ink">{t('inventory.title')}</h1>
        <div className="flex items-center gap-2">
          {/* The opening-balance screen is reachable from here, not only by typing
              the URL: a control nobody can find is a control nobody uses. */}
          <Link
            href="/inventory/opening"
            className="inline-flex min-h-11 items-center text-sm font-semibold text-primary-700 underline"
          >
            {t('opening.nav_link')}
          </Link>
          {/* A toolbar control rather than a form field: a Field would put the
              label on its own line and push the whole header down, so the label
              stays visible and the control carries its name through aria-label.
              The gate accepts either route; what it refuses is neither. */}
          <Label className="text-xs">{t('inventory.branch')}</Label>
          <Select
            value={branchId}
            onChange={(e) => selectBranch(e.target.value)}
            aria-label={t('inventory.branch')}
          >
            {branches.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </Select>
        </div>
      </div>

      <div className="flex gap-1 border-b border-border">
        <Tabs
          value={tab}
          onChange={setTab}
          items={[
            { value: 'stock', label: t('inventory.tab_stock') },
            { value: 'expiry', label: t('inventory.tab_expiry') },
            { value: 'report', label: t('inventory.tab_report') },
          ]}
        />
      </div>

      {tab === 'stock' && (
        <StockTab
          branchId={branchId}
          currencyCode={currencyCode}
          canReceive={canReceive && canSeeCost}
          canAdjust={canAdjust}
          canEdit={canEdit}
          canAdd={canAdd}
          canAddShortage={canAddShortage}
          canSeeCost={canSeeCost}
        />
      )}
      {tab === 'expiry' && (
        <ExpiryAlertsTab
          branchId={branchId}
          canAdjust={canAdjust}
          canAddShortage={canAddShortage}
          canSeeCost={canSeeCost}
          currencyCode={currencyCode}
          windowKey={expiryWindow}
          onClearWindow={() => setExpiryWindow(null)}
        />
      )}
      {tab === 'report' && (
        <BatchReportTab branchId={branchId} canSeeCost={canSeeCost} currencyCode={currencyCode} />
      )}
    </div>
  );
}

function StockTab({
  branchId,
  currencyCode,
  canReceive,
  canAdjust,
  canEdit,
  canAdd,
  canAddShortage,
  canSeeCost,
}: {
  branchId: string;
  currencyCode: string;
  canReceive: boolean;
  canAdjust: boolean;
  canEdit: boolean;
  canAdd: boolean;
  canAddShortage: boolean;
  canSeeCost: boolean;
}) {
  const [search, setSearch] = useState('');
  const [query, setQuery] = useState('');
  const [lowStock, setLowStock] = useState(false);
  const [shelf, setShelf] = useState('');
  // The shelf filter asks a question the list cannot answer (medicines on a slot, not stock on it),
  // so the same value opens the answer at batch grain instead of pretending the list is the answer.
  const [shelfOpen, setShelfOpen] = useState(false);
  const [shelfQuery, setShelfQuery] = useState('');
  const [zone, setZone] = useState('');
  const [zoneQuery, setZoneQuery] = useState('');
  const [sort, setSort] = useState<'stock' | 'location'>('stock');
  const [showReceive, setShowReceive] = useState(false);
  const [showShelfImport, setShowShelfImport] = useState(false);
  const [batchesFor, setBatchesFor] = useState<{ id: string; name: string } | null>(null);
  const [settingsFor, setSettingsFor] = useState<InventoryRow | null>(null);
  // HOW MUCH OF THE SHELF IS ON SCREEN. The API caps a page at 100 and counts the whole set; a
  // list that silently stops at the cap reads as the complete shelf. `pages` is how many pages the
  // reader has asked for, and it resets whenever a filter changes so a narrowed list never opens
  // with somebody else's pages already loaded.
  const [pages, setPages] = useState(1);

  const invQuery = useQuery({
    queryKey: ['inventory', branchId, query, lowStock, shelfQuery, zoneQuery, sort, pages],
    queryFn: async () => {
      const opts = {
        search: query,
        lowStock,
        shelf: shelfQuery || undefined,
        zone: zoneQuery || undefined,
        sort,
      };
      const first = await listInventoryPage(branchId, { ...opts, skip: 0, limit: 100 });
      let rows = first.rows;
      for (let p = 1; p < pages && rows.length < first.total; p++) {
        const next = await listInventoryPage(branchId, { ...opts, skip: p * 100, limit: 100 });
        if (next.rows.length === 0) break;
        rows = rows.concat(next.rows);
      }
      return { rows, total: first.total };
    },
    enabled: !!branchId,
  });
  const driftQuery = useQuery({
    queryKey: ['drift', branchId],
    queryFn: () => checkDrift(branchId),
    enabled: !!branchId,
  });

  const rows = invQuery.data?.rows ?? [];
  const inventoryTotal = invQuery.data?.total ?? rows.length;
  // A FILTER CHANGE STARTS A NEW LIST. Keeping the pages would open a narrowed search with pages
  // the reader asked for while looking at something else.
  useEffect(() => {
    setPages(1);
  }, [branchId, query, lowStock, shelfQuery, zoneQuery, sort]);
  // A FILTER THAT DROPS ROWS SILENTLY IS A LIE OF OMISSION. The low-stock filter returns only
  // rows that have a threshold; rows with none cannot match it and simply vanish from the
  // count. While the filter is on, ask for the unfiltered list too, so the screen can say how
  // many items it is holding back and why.
  const unfilteredQuery = useQuery({
    queryKey: ['inventory-unfiltered', branchId, query, shelfQuery, zoneQuery, sort],
    queryFn: () =>
      listInventory(branchId, {
        search: query,
        shelf: shelfQuery || undefined,
        zone: zoneQuery || undefined,
        sort,
      }),
    enabled: !!branchId && lowStock,
  });
  const excludedByFilter = lowStock
    ? (unfilteredQuery.data ?? []).filter((row) => thresholdSource(row) === null).length
    : 0;
  // The two location filters exist only where locations exist (see the note at the fields).
  const anyLocated = rows.some((row) => (row.shelf_location ?? '').trim() !== '');
  // THE LOW-STOCK FILTER ACTS ON A THRESHOLD, and this branch has none: min_stock_level
  // sits at its column default of 0 on every row and reorder_point is null, so the
  // server's effective threshold is 0 and nothing can ever match. A filter that cannot
  // match is worse than no filter - the person concludes the product has lost their stock.
  // Same ruling as the shelf and zone filters. It stays drawn while it is the reason the
  // list is filtered, so a reader is never stranded inside a filter they cannot turn off.
  const anyThreshold = rows.some((row) => thresholdSource(row) !== null);
  const showLowStockFilter = anyThreshold || lowStock;
  const filteredOut = !!(query || shelfQuery || zoneQuery || lowStock);

  // TYPING IS THE ACT. The filter row is three inputs and two checkboxes with no submit control,
  // and at 390 there is nothing to press: a pharmacist typed a medicine, waited, and the list did
  // not move - which says the medicine is not stocked. Enter still submits for anyone who presses
  // it; nobody should have to learn that they must. The pause keeps three characters from sending
  // three queries, and each submitted value keys its own query, so a late answer for an old value
  // lands in its own entry rather than on top of the list the reader is looking at.
  // One mechanism, not a copy of it: the pause lives in useDebouncedValue, which purchases and
  // the POS already use. Three inputs are three debounced values, and the effect writes each
  // query from its own value, so typing in the name box does not re-issue the shelf and zone
  // queries with values they already had.
  const debouncedSearch = useDebouncedValue(search, SEARCH_PAUSE_MS);
  const debouncedShelf = useDebouncedValue(shelf, SEARCH_PAUSE_MS);
  const debouncedZone = useDebouncedValue(zone, SEARCH_PAUSE_MS);
  useEffect(() => {
    setQuery(debouncedSearch.trim());
  }, [debouncedSearch]);
  useEffect(() => {
    setShelfQuery(debouncedShelf.trim().toUpperCase());
  }, [debouncedShelf]);
  useEffect(() => {
    setZoneQuery(debouncedZone.trim().toUpperCase());
  }, [debouncedZone]);

  return (
    <div className="space-y-6">
      {/* ONE CONTROL PER ACT PER STATE. An empty inventory carries both of its acts in the box
          below (the catalogue import and receiving a purchase), so the header only draws them
          once there is stock to head. */}
      {/* THE PAGE'S OWN ACTS DO NOT DEPEND ON THE LIST HAVING LOADED. They used to be drawn only
          when the list had rows, so a failed list took «إضافة دواء», «استيراد الرفوف» and
          «استلام مخزون» off the screen at the moment a reader most needed a way forward - and
          the empty branch was the only place they reappeared. A request that failed is not a
          reason to remove a control that does not need that request's answer. */}
      {(rows.length > 0 || invQuery.isError) && (
        <div className="flex justify-end gap-2">
          {/* THE LABEL SAID «إضافة دواء» AND THE DESTINATION WAS THE CATALOGUE LIST. Adding a
              drug is the catalogue's act, not stock's - so the destination was right and the
              label was telling the person something untrue about what pressing it does. It now
              says where it goes, and it arrives with the add form already open. The tip's
              permission gate is kept: this is the tip's newer call, and only the label and the
              destination are mine. */}
          {canAdd && (
            // A LINK CANNOT CONTAIN A BUTTON. The anchor wrapped a <Button>, so «أضف دواءً من الكتالوج» was two
            // focusable stops announcing the same words, and check:nested-interactive counted it at both widths.
            // The anchor carries the button's own classes now: same look, same 44px box, one control.
            <Link
              href="/catalog?add=1"
              className={buttonVariants({ variant: 'outline' })}
              data-inventory-add=""
            >
              {t('catalog.add_from_catalog')}
            </Link>
          )}
          {/* The physical stocktake sheet, in bulk. A switchover pharmacy has thousands of
              medicines to place; one at a time is a move nobody finishes. Gated by
              inventory.edit, which is what the route enforces. */}
          {canEdit && (
            <Button variant="outline" onClick={() => setShowShelfImport(true)}>
              {t('inventory.shelf_import_open')}
            </Button>
          )}
          {canReceive && (
            <Button onClick={() => setShowReceive(true)}>{t('inventory.receive')}</Button>
          )}
        </div>
      )}

      <IntegrityBar branchId={branchId} canAdjust={canAdjust} report={driftQuery.data} />

      <form
        className="flex flex-wrap items-center gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          setQuery(search.trim());
          setShelfQuery(shelf.trim().toUpperCase());
          setZoneQuery(zone.trim().toUpperCase());
        }}
      >
        <Input
          className="max-w-sm"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder={t('inventory.search')}
          /* THE SEARCH FIELD'S NAME IS NOT ITS PLACEHOLDER. Every other field on this form was given
             an accessible name and this one was left carrying its whole identity in the placeholder,
             so the moment a pharmacist types, the control announces nothing. Found in the DOM: the
             input had a placeholder and no aria-label and no label element. */
          aria-label={t('inventory.search')}
        />
        {/* A FILTER THAT CANNOT MATCH IS WORSE THAN NO FILTER. The shelf and zone
            filters match branch_inventory.shelf_location; on a branch where no row has
            ever been given a location, both fields can only ever return nothing, and the
            reader concludes the product has lost their shelves. They are drawn only when
            at least one row on this branch actually has a location - the same rule as a
            tile that goes nowhere, applied to a control that can only find nothing. */}
        {anyLocated && (
          <>
            {/* A PLACEHOLDER IS A HINT, NEVER A NAME. These two fields carried their whole identity
            in the placeholder - «المكان (B7)» and «المنطقة (B)» - so the moment anyone typed, the
            field stopped saying what it was, and a screen reader had nothing to announce. The
            label goes inside the box, the way the branch select does on this screen, and the
            placeholder keeps only the example format. */}
            <div className="relative">
              <span
                aria-hidden
                className="pointer-events-none absolute inset-y-0 start-2 flex items-center text-xs font-medium text-ink-muted"
              >
                {t('inventory.shelf')}
              </span>
              <Input
                className="w-32 tabular-nums ps-14"
                value={shelf}
                onChange={(e) => setShelf(e.target.value.toUpperCase())}
                placeholder="B7"
                aria-label={t('inventory.shelf')}
                maxLength={10}
              />
            </div>
            <Button
              type="button"
              variant="outline"
              className="min-h-11"
              disabled={shelf.trim() === ''}
              onClick={() => setShelfOpen(true)}
            >
              {t('inventory.shelf_contents')}
            </Button>
            <div className="relative">
              <span
                aria-hidden
                className="pointer-events-none absolute inset-y-0 start-2 flex items-center text-xs font-medium text-ink-muted"
              >
                {t('inventory.zone')}
              </span>
              <Input
                className="w-28 tabular-nums ps-16"
                value={zone}
                onChange={(e) => setZone(e.target.value.toUpperCase().slice(0, 1))}
                placeholder="B"
                aria-label={t('inventory.zone')}
                maxLength={1}
              />
            </div>
          </>
        )}
        {/* THE FILTER AND THE BADGE ARE THE SAME THRESHOLD, so the label names neither field:
            it says the alert threshold, which is whichever of the two the row has. The old
            wording named the reorder point alone, which is the field most rows leave empty. */}
        {/* THE ROW IS THE TARGET, AND SO IS THE TEXT IN IT. A filter measured as 150x22 was
            measured on its text box, not on the label around it: the label is 44 tall and the
            words inside it were 22, so a person aiming at the words had 22 pixels of height to
            hit. The span carries the floor too, which costs nothing when the label already has
            it and keeps the target honest under any measurement that reads the text node. */}
        {showLowStockFilter && (
          <label className="flex min-h-11 cursor-pointer items-center gap-2 text-sm text-ink">
            <input
              type="checkbox"
              checked={lowStock}
              onChange={(e) => setLowStock(e.target.checked)}
            />
            <span className="flex min-h-11 items-center">{t('inventory.low_stock_only')}</span>
          </label>
        )}
        {/* Sorting by location sorts on the same empty dimension, so it goes with the
            filters rather than staying as a control that reorders nothing. */}
        {anyLocated && (
          <label className="flex min-h-11 cursor-pointer items-center gap-2 text-sm text-ink">
            <input
              type="checkbox"
              checked={sort === 'location'}
              onChange={(e) => setSort(e.target.checked ? 'location' : 'stock')}
            />
            <span className="flex min-h-11 items-center">{t('inventory.sort_location')}</span>
          </label>
        )}
      </form>
      {/* ABSENCE IS ONE FACT WITH ONE STATEMENT. Rows with no threshold cannot match the filter,
          so while it is on the screen says how many it is holding back instead of letting them
          disappear without a word. */}
      {lowStock && excludedByFilter > 0 && (
        <p className="text-xs tabular-nums text-ink-muted">
          {t('inventory.filter_excluded_no_threshold')} {excludedByFilter}
        </p>
      )}
      {/* A LIST THAT IS A PAGE OF A LONGER SHELF SAYS SO. The API caps a page at 100 and counts
          the whole set; without this line a pharmacist reads the hundredth row as the end of
          their stock. The count is the server's own number, never the length of what was drawn. */}
      {!invQuery.isLoading && !invQuery.isError && inventoryTotal > 0 && (
        <p className="text-xs tabular-nums text-ink-muted" data-inventory-count>
          {t('inventory.showing_count')
            .replace('{shown}', String(rows.length))
            .replace('{total}', String(inventoryTotal))}
        </p>
      )}
      {/* THE WAY TO SEE THE REST. Without it the count line is an apology rather than a control. */}
      {!invQuery.isLoading && !invQuery.isError && rows.length < inventoryTotal && (
        <div>
          <Button
            variant="outline"
            size="sm"
            className="min-h-11"
            onClick={() => setPages((p) => p + 1)}
            disabled={invQuery.isFetching}
            data-inventory-load-more
          >
            {t('inventory.load_more')}
          </Button>
        </div>
      )}

      <Card>
        <CardContent className="pt-6">
          {/* THE THREE STATES EVERY LIST OWES ITS READER, and the failure one is NOT the empty
              one. This list had a loading branch and an empty branch and no error branch at all,
              so a 500 from /api/v1/inventory left `data` undefined, `rows` empty, and the card
              printed «لا توجد أصناف في المخزون بعد» - the empty-pharmacy sentence - over a request
              that had failed. Measured by check:shell-under-500 on 2026-12-19: the failed render
              and the genuinely empty render were the SAME 223 characters, so a pharmacist could
              not tell a broken connection from an empty shelf, and the header's write controls
              vanished with the list because they were drawn only when it had rows.
              QueryState is the primitive every other list screen in this app already uses
              (catalog, customers, receivables, finance, tills); this page had its own pair of
              branches instead, which is exactly how it ended up without the third one. */}
          <QueryState
            isLoading={invQuery.isLoading}
            isError={invQuery.isError}
            onRetry={() => void invQuery.refetch()}
            errorText={formatLoadErrorMessage(
              invQuery.error,
              t('inventory.list_subject'),
              t('common.load_failed'),
            )}
            retryLabel={t('common.retry')}
            isEmpty={rows.length === 0}
            emptyText={filteredOut ? t('inventory.empty_filtered') : t('inventory.empty_title')}
            emptyDescription={
              filteredOut ? t('inventory.empty_filtered_desc') : t('inventory.empty_desc')
            }
            emptyAction={
              filteredOut ? (
                // The sentence tells the reader to remove the filters and, until now, gave them
                // nothing to remove them with: a screen instructing an act it cannot perform. The
                // control is in the box, and it clears every filter this list has rather than the
                // one the sentence happens to mention.
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setSearch('');
                    setQuery('');
                    setShelf('');
                    setShelfQuery('');
                    setZone('');
                    setZoneQuery('');
                    setLowStock(false);
                  }}
                >
                  {t('inventory.clear_filters')}
                </Button>
              ) : (
                // With no filter the list is CREATABLE, and the box carries the acts: stock
                // arrives here by importing the catalogue or by receiving a purchase, and both
                // of those are controls this page can reach, so both are drawn in the box.
                <div className="flex flex-wrap items-center justify-center gap-2">
                  {/* Same shape as the header's link: the anchor is the control. */}
                  <Link
                    href="/catalog"
                    className={buttonVariants({ variant: 'outline', size: 'sm' })}
                  >
                    {t('catalog.add')}
                  </Link>
                  {canReceive && (
                    <Button size="sm" onClick={() => setShowReceive(true)}>
                      {t('inventory.receive')}
                    </Button>
                  )}
                </div>
              )
            }
          >
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-xs text-ink-muted">
                  <th className="p-2 text-start">{t('inventory.medication')}</th>
                  <th className="p-2 text-start max-sm:hidden">
                    {t('inventory.on_hand')} ({t('catalog.unit_box')})
                  </th>
                  {/* THE HEADER COVERS BOTH FIELDS THE COLUMN CAN SHOW. The cells below name
                      the field that produced the threshold on that row - the reorder point when
                      the pharmacy set one, the minimum level otherwise - so a header reading
                      "reorder point" would misname half of them. */}
                  {/* THE BATCH CODE IS A COLUMN, NOT A PANEL AND NOT A TOOLTIP. «في المخزون المفروض
                      كود التشغيلة يكون ظاهر دائما» - it lived only in the batches modal, which is the
                      state he was objecting to. No `max-sm:hidden`: a fact that disappears at one
                      width fails "always" exactly as a tooltip does. */}
                  <th className="p-2 text-start">{t('inventory.batch_number')}</th>
                  <th className="p-2 text-start max-sm:hidden">{t('inventory.alert_threshold')}</th>
                  <th className="p-2 text-start max-sm:hidden">{t('inventory.shelf')}</th>
                  {/* THE PRICE COLUMN SAYS WHICH PRICE. The cells print `selling_price`, and the
                      header said only «السعر» - so a reader could not tell a retail figure from a
                      cost one, while the expiry tab two tabs away labels its own «القيمة (بسعر الشراء)».
                      The figure is the pharmacy's selling price and it is the same number for every
                      role, which is why a viewer sees it and never sees cost. */}
                  <th className="p-2 text-start max-sm:hidden">{t('inventory.selling_price')}</th>
                  <th className="p-2 text-start max-sm:hidden">{t('inventory.actions')}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r: InventoryRow) => (
                  <tr key={r.medication_id} className="border-b border-border/60">
                    <td className="p-2 font-medium text-ink">
                      {r.trade_name_ar ?? r.trade_name}
                      {/* ZERO IS NOT LOW. The API's low_stock flag is a threshold with no floor case,
                          so a line at zero wore the same warning badge as a line that will run out
                          next week - and the pharmacist scanning this column could not tell "order
                          more soon" from "you cannot sell this today". Depleted is its own state,
                          in the danger tone, and it is decided from the quantity rather than from
                          the flag, because the flag does not know the difference. */}
                      {/* THE ROW SHOWS BOTH NUMBERS, NOT ONE NUMBER AND A DOUBT. The server sends the
                          cache figure, the batch truth and whether they disagree; the screen drew
                          none of the last two, so a row could show a quantity the counter could not
                          sell a single unit of and say nothing about it. Both figures are drawn with
                          the truth second and named, because a reader told only that a number is
                          doubtful still has to go and find the real one. It sits under the name and
                          not in the quantity cell, because that cell is hidden below sm and a marker
                          that disappears at 390 fails the same way a tooltip does. */}
                      {r.stock_disagrees ? (
                        <span className="mt-1 block text-2xs text-warning-ink">
                          {/* ALL THREE WHEN ALL THREE DIFFER. The row has the width and the reader
                              needs the difference, not a summary of it: what the ledger recorded, what
                              is physically on the shelf, and what may actually be dispensed - with the
                              last one named as the figure that governs. */}
                          {Number(r.sellable_quantity) === Number(r.on_hand_quantity)
                            ? t('inventory.stock_disagrees', {
                                cached: fmt(r.cached_quantity),
                                truth: fmt(r.on_hand_quantity),
                              })
                            : t('inventory.stock_disagrees_three', {
                                cached: fmt(r.cached_quantity),
                                onHand: fmt(r.on_hand_quantity),
                                sellable: fmt(r.sellable_quantity),
                              })}
                        </span>
                      ) : null}
                      {Number(r.cached_quantity) <= 0 ? (
                        <Badge tone="danger" className="ms-2">
                          {t('inventory.status_depleted')}
                        </Badge>
                      ) : r.low_stock ? (
                        <Badge tone="warning" className="ms-2">
                          {t('inventory.low')}
                        </Badge>
                      ) : null}

                      {/* THE PHONE KEEPS EVERY VALUE, in one column: below sm the four value cells are
                          hidden and their contents live here, the way the catalogue's rows already do. */}
                      {/* ONE CONVENTION FOR SEPARATING FACTS, the same middot the actions line below
                          uses. The reorder point used an em dash for "no limit", which sat where the
                          separators sit and read as a divider rather than as a missing value. */}
                      <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs tabular-nums text-ink-muted sm:hidden">
                        <span className="after:ms-2 after:text-ink-faint after:content-['·'] last:after:content-none">
                          {t('inventory.on_hand')} {fmt(r.cached_quantity)} {t('catalog.unit_box')}
                        </span>
                        <span className="after:ms-2 after:text-ink-faint after:content-['·'] last:after:content-none">
                          {/* THE HEADER IS NOT ON THE PHONE. A bare number here would have no name
                              at all, which is the defect this column just lost - so the card prints
                              the one name the column uses, and prints the unset label alone. */}
                          {thresholdSource(r)
                            ? `${t('inventory.alert_threshold')} ${thresholdLabel(r)}`
                            : thresholdLabel(r)}
                        </span>
                        <span className="after:ms-2 after:text-ink-faint after:content-['·'] last:after:content-none">
                          {r.shelf_location ?? t('inventory.no_location')}
                        </span>
                        <span className="after:ms-2 after:text-ink-faint after:content-['·'] last:after:content-none">
                          {/* THE MONEY CARRIES ITS OWN NAME, like every other fact on this line.
                              «المتوفر 3» and «اطلب عند 30» name themselves and the price did not, so on a
                              phone the only number with a currency was the only one a reader had to
                              guess the meaning of - and cost and retail are both plausible there. */}
                          {t('inventory.selling_price')}{' '}
                          {r.selling_price !== null
                            ? formatMoney(r.selling_price, currencyCode)
                            : t('inventory.reorder_unset')}
                        </span>
                      </span>
                      <span className="mt-2 flex sm:hidden">
                        <InventoryRowActions
                          phone
                          row={r}
                          canEdit={canEdit}
                          canAddShortage={canAddShortage}
                          onSettings={() => setSettingsFor(r)}
                          onAddShortage={async () => {
                            try {
                              await createShortage({
                                branchId,
                                kind: 'pharmacy',
                                source: 'manual',
                                medicationId: r.medication_id,
                              });
                              toast.success(t('shortages.added'));
                            } catch (e) {
                              onErr(e);
                            }
                          }}
                          onBatches={() =>
                            setBatchesFor({
                              id: r.medication_id,
                              name: r.trade_name_ar ?? r.trade_name,
                            })
                          }
                        />
                      </span>
                    </td>
                    <td className="p-2 text-start">
                      {/* NO BATCH IS SAID, NOT LEFT BLANK. A blank cell reads as "this product has no
                          batch"; the truth is "we did not record one", and a column that is sometimes
                          empty teaches the reader to stop looking at it. */}
                      {r.batch_code ? (
                        // A CODE THAT BREAKS AT ITS HYPHEN IS TWO TOKENS. At 390 «BN-2412-A» wrapped
                        // to «BN-» / «2412-A», which is a code a pharmacist cannot read back to the
                        // box without joining it by eye.
                        <Ltr className="whitespace-nowrap tabular-nums">{r.batch_code}</Ltr>
                      ) : (
                        <span className="text-ink-muted">{t('inventory.no_batch')}</span>
                      )}
                    </td>
                    {/* THE COLUMN CARRIES THE FIGURE THAT GOVERNS. It printed the cached quantity while
                        the amber line under the name said the dispensed figure was different - so the
                        number in the place a person looks was the one the screen knew was wrong, and
                        the correction was the smallest text on the row. The batch truth governs
                        because it is what the counter can hand over; the line still states both
                        numbers, so the discrepancy is explained rather than hidden. */}
                    <td className="p-2 tabular-nums text-ink max-sm:hidden">
                      {/* «المتوفر» IS WHAT CAN BE SOLD, NOT WHAT IS ON THE SHELF. `on_hand_quantity`
                          counts expired lots; `sellable_quantity` is what the till can dispense, and
                          they are equal until a product has expired stock - which is the case this
                          column exists for. Printing the on-hand figure under a header that says
                          «المتوفر» is the same defect as the home tile that counted expired units as
                          sellable. */}
                      {fmt(r.stock_disagrees ? r.sellable_quantity : r.cached_quantity)}
                    </td>
                    <td className="p-2 tabular-nums text-ink-muted max-sm:hidden">
                      {thresholdLabel(r)}
                    </td>
                    <td className="p-2 text-ink-muted max-sm:hidden">
                      {r.shelf_location ? (
                        <Badge tone="neutral" className="tabular-nums">
                          {r.shelf_location}
                        </Badge>
                      ) : (
                        <span className="text-xs text-ink-faint">{t('inventory.no_location')}</span>
                      )}
                    </td>
                    <td className="p-2 tabular-nums text-ink max-sm:hidden">
                      {r.selling_price !== null ? formatMoney(r.selling_price, currencyCode) : '—'}
                    </td>
                    {/* ONE SET OF ACTIONS, TWO PLACEMENTS. As a flex table cell the three buttons
                        stacked into a column at 390 and squeezed the drug name into a vertical
                        ribbon; below sm they are drawn under the name instead, where the phone
                        already keeps the values. */}
                    <td className="hidden p-2 align-top sm:table-cell">
                      <InventoryRowActions
                        row={r}
                        canEdit={canEdit}
                        canAddShortage={canAddShortage}
                        onSettings={() => setSettingsFor(r)}
                        onAddShortage={async () => {
                          try {
                            await createShortage({
                              branchId,
                              kind: 'pharmacy',
                              source: 'manual',
                              medicationId: r.medication_id,
                            });
                            toast.success(t('shortages.added'));
                          } catch (e) {
                            onErr(e);
                          }
                        }}
                        onBatches={() =>
                          setBatchesFor({
                            id: r.medication_id,
                            name: r.trade_name_ar ?? r.trade_name,
                          })
                        }
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </QueryState>
        </CardContent>
      </Card>

      {showReceive && (
        <ReceiveModal
          branchId={branchId}
          currencyCode={currencyCode}
          canEdit={canEdit}
          onClose={() => setShowReceive(false)}
        />
      )}
      <ShelfImportModal open={showShelfImport} onClose={() => setShowShelfImport(false)} />
      {shelfOpen && (
        <ShelfContentsModal
          branchId={branchId}
          shelf={shelf.trim()}
          onClose={() => setShelfOpen(false)}
        />
      )}
      {batchesFor && (
        <BatchesModal
          branchId={branchId}
          currencyCode={currencyCode}
          medicationId={batchesFor.id}
          medName={batchesFor.name}
          canAdjust={canAdjust}
          canEditPrice={canReceive && canSeeCost}
          canSeeCost={canSeeCost}
          onClose={() => setBatchesFor(null)}
        />
      )}
      {settingsFor && (
        <StockSettingsModal
          branchId={branchId}
          row={settingsFor}
          onClose={() => setSettingsFor(null)}
        />
      )}
    </div>
  );
}

// tidy up trailing zeros on the wire values (they arrive as e.g. "120.000")
function fmt(n: string): string {
  const num = Number(n);
  return Number.isFinite(num) ? String(num) : n;
}

/**
 * WHICH FIELD PRODUCED THE VERDICT.
 *
 * The low-stock flag is ONE threshold on the server: reorder_point when it is
 * set, else min_stock_level (inventory_service.LOW_STOCK_THRESHOLD_SQL, which
 * the alerts engine imports too). Zero means "not set" on both fields, because
 * the server's COALESCE(NULLIF(x, 0), ...) treats it that way.
 *
 * The row used to print «حد إعادة الطلب غير محدد» on every line whose reorder
 * point was empty while the badge beside it was quietly comparing against the
 * minimum level - a label naming a different field than the one the control
 * acts on, which is worse than a dead control because the control was working
 * and the sentence denied it. So the row names the field that actually
 * produced the threshold: the trigger when the pharmacy set one, the floor
 * otherwise, and "not set" only when neither exists.
 */
function thresholdSource(row: InventoryRow): { field: 'trigger' | 'floor'; value: number } | null {
  const reorder = row.reorder_point === null ? 0 : Number(row.reorder_point);
  if (Number.isFinite(reorder) && reorder > 0) return { field: 'trigger', value: reorder };
  const floor = row.min_stock_level === null ? 0 : Number(row.min_stock_level);
  if (Number.isFinite(floor) && floor > 0) return { field: 'floor', value: floor };
  return null;
}

function thresholdLabel(row: InventoryRow): string {
  const source = thresholdSource(row);
  if (!source) return t('inventory.reorder_unset');
  // ONE FIELD, ONE NAME. The column header already says what the number is, and the cell used to
  // print a different noun per row - «اطلب عند 30» where the row carries a reorder point and
  // «مخزون الأمان 12» where it carries a floor - so one column read as two fields. The distinction
  // still matters and belongs where there is room for it: the row's settings form names both fields
  // and says which one produced this number.
  return fmt(String(source.value));
}

// THE UNIT-COST FORMATTER LIVES IN lib/format NOW: it was a second Intl.NumberFormat in this page -
// the same decision in a second place, and the place where the non-breaking space between figure and
// unit is the first thing to be lost.

// Smallest-unit equivalent of one unit of the selected packaging level.
function packagingFactor(levels: PackagingLevel[], unitId: string): number {
  const selectedLevel = levels.find((p) => p.id === unitId);
  if (!selectedLevel) return 1;
  return levels
    .filter((p) => p.level > selectedLevel.level)
    .reduce((acc, p) => acc * Number(p.qty_in_parent ?? 1), 1);
}

// ------------------------------ integrity bar ------------------------------

function IntegrityBar({
  branchId,
  canAdjust,
  report,
}: {
  branchId: string;
  canAdjust: boolean;
  report?: { ok: boolean };
}) {
  const qc = useQueryClient();
  const rebuild = useMutation({
    mutationFn: () => rebuildCache(branchId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['drift', branchId] });
      qc.invalidateQueries({ queryKey: ['inventory', branchId] });
      toast.success(t('inventory.rebuilt_ok'));
    },
    onError: onErr,
  });
  if (!report) return null;
  return (
    <div className="flex items-center gap-3 text-sm">
      <span className="text-ink-muted">{t('inventory.integrity')}:</span>
      {report.ok ? (
        <Badge tone="success">{t('inventory.drift_ok')}</Badge>
      ) : (
        <>
          <Badge tone="danger">{t('inventory.drift_found')}</Badge>
          {canAdjust && (
            <Button size="sm" variant="outline" onClick={() => rebuild.mutate()}>
              {t('inventory.rebuild')}
            </Button>
          )}
        </>
      )}
    </div>
  );
}

// ------------------------------ batches modal ------------------------------

function BatchesModal({
  branchId,
  currencyCode,
  medicationId,
  medName,
  canAdjust,
  canEditPrice,
  canSeeCost,
  onClose,
}: {
  branchId: string;
  currencyCode: string;
  medicationId: string;
  medName: string;
  canAdjust: boolean;
  canEditPrice: boolean;
  canSeeCost: boolean;
  onClose: () => void;
}) {
  const batchesQuery = useQuery({
    queryKey: ['batches', branchId, medicationId],
    queryFn: () => listBatches(branchId, { medicationId }),
  });
  const medQuery = useQuery({
    queryKey: ['medication', medicationId],
    queryFn: () => getMedication(medicationId),
  });
  const [action, setAction] = useState<{
    batch: Batch;
    kind: 'adjust' | 'quarantine' | 'release' | 'price' | 'hold_release';
  } | null>(null);
  // THE RECALL QUESTION. A batch row can be traced forward to the receipts that carried it, by its LOT
  // number - which is what a recall notice says, and one lot can arrive in two deliveries.
  const [traceLotNumber, setTraceLotNumber] = useState<string | null>(null);

  const batches = batchesQuery.data ?? [];
  const levels = medQuery.data?.packaging ?? [];
  const hasActions = canAdjust || canEditPrice;
  return (
    <Modal
      open
      onClose={onClose}
      title={`${t('inventory.batches')} — ${medName}`}
      className="sheet-max-h max-w-5xl overflow-y-auto"
    >
      {/* THE PRICE A BATCH SOLD FOR IS A SNAPSHOT; THE PRICE IT SELLS FOR IS LIVE. The till
          charges medication_packaging.selling_price; the drawer's price and margin come from
          receipt_price_checks, which the database freezes at receipt ("evidence of what the
          operator was shown, not a working copy of a price"). Two batches therefore showed
          19.50 and 25.00 with no way to tell which one the till would charge today. */}
      {(() => {
        const live = levels.find((l) => l.is_default_sale) ?? levels.find((l) => l.is_sellable);
        return live?.selling_price ? (
          <p className="mb-3 text-xs tabular-nums text-ink-muted">
            {t('inventory.current_sell_price')}{' '}
            <span className="font-medium text-ink">
              {formatMoney(live.selling_price, currencyCode)}
            </span>
          </p>
        ) : null;
      })()}
      {batchesQuery.isLoading ? (
        <div className="flex justify-center py-8">
          <Spinner />
        </div>
      ) : batches.length === 0 ? (
        <p className="py-6 text-center text-sm text-ink-muted">—</p>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border text-xs text-ink-muted">
              <th className="p-2 text-start">{t('inventory.batch_number')}</th>
              <th className="p-2 text-start">{t('inventory.expiry')}</th>
              <th className="p-2 text-start">{t('inventory.quantity')}</th>
              {/* A VALUE NEVER BREAKS INSIDE ITSELF, and at 390 six value columns left every one of
                  them doing exactly that: the batch number broke at its hyphen into EXP- / FIX-1, the
                  date into 2026- / 11-18, the cost between its amount and its currency. The cost
                  columns are the desk's question, not the shelf's - the person opening this drawer on
                  a phone is asking which batch, until when, how many, and is it usable - so they come
                  off below sm, the same way the reports and shortages tables drop a column at 390. */}
              {canSeeCost && (
                <th className="p-2 text-start max-sm:hidden">{t('inventory.purchase_price')}</th>
              )}
              {/* THE MARGIN NEEDS ITS BASIS ON THE SAME ROW. Two batches of one drug showed 60.0%
                  and 58.0% against a sell price of 25.00 while the first showed 53.8% against
                  19.50, and the drawer had no sell price column at all - so the reader had a
                  percentage whose basis was nowhere on the screen. */}
              {canSeeCost && (
                <th className="p-2 text-start max-sm:hidden">{t('inventory.sell_price')}</th>
              )}
              {canSeeCost && (
                <th className="p-2 text-start max-sm:hidden">{t('inventory.margin')}</th>
              )}
              <th className="p-2 text-start max-sm:hidden">{t('inventory.status')}</th>
              {hasActions && <th className="p-2 text-start"></th>}
            </tr>
          </thead>
          <tbody>
            {batches.map((b) => {
              const batchActs: {
                kind: 'adjust' | 'quarantine' | 'release' | 'price' | 'hold_release';
                label: string;
                variant: 'outline' | 'ghost';
              }[] = [];
              if (canEditPrice) {
                batchActs.push({
                  kind: 'price',
                  label: t('inventory.edit_purchase_price'),
                  variant: 'outline',
                });
              }
              if (canAdjust) {
                batchActs.push({
                  kind: 'adjust',
                  label: t('inventory.adjust'),
                  variant: 'outline',
                });
                if (b.status === 'active') {
                  batchActs.push({
                    kind: 'quarantine',
                    label: t('inventory.quarantine'),
                    variant: 'ghost',
                  });
                } else if (b.status === 'quarantined') {
                  batchActs.push({
                    kind: 'release',
                    label: t('inventory.release'),
                    variant: 'ghost',
                  });
                }
                // HELD UNITS ARE A DECISION, NOT A STATE. A customer return lands inside the
                // lot it was sold from and is held there until somebody inspects it; the batch
                // stays `active` and its quantity does not move, so nothing above this line
                // offers the act that releases them. Shown only when the lot actually holds
                // units - a button that cannot do anything is not drawn.
                if (Number(b.held_quantity) > 0) {
                  batchActs.push({
                    kind: 'hold_release',
                    label: t('inventory.release_hold'),
                    variant: 'outline',
                  });
                }
              }
              return (
                <tr key={b.id} className="border-b border-border/60">
                  <td className="whitespace-nowrap p-2 font-mono text-ink">
                    <Ltr>{b.batch_number}</Ltr>
                    {/* THE WAY OUT OF THE SHELF AND INTO THE RECORD. Every other control on this row is
                        about the box that is here; this one asks where the sold boxes went. */}
                    <button
                      type="button"
                      data-inv-trace=""
                      onClick={() => setTraceLotNumber(b.batch_number)}
                      className="mt-1 block min-h-11 font-sans text-xs font-semibold text-primary-700 underline-offset-2 hover:underline sm:min-h-0"
                    >
                      {t('inventory.trace_sales')}
                    </button>
                    {/* THE STATE STAYS WITH THE NUMBER when the sheet is 390 wide. Four value
                      columns plus a menu overflowed the sheet and the menu was clipped to a
                      sliver at the edge - drawn and unreachable. The state is not a column of
                      its own at that width; it sits under the batch it describes. */}
                    <span className="mt-1 block font-sans sm:hidden">
                      <Badge tone={STATUS_TONE[b.status] ?? 'neutral'}>
                        {statusLabel(b.status)}
                      </Badge>
                    </span>
                  </td>
                  <td className="whitespace-nowrap p-2 tabular-nums text-ink-muted">
                    <Ltr>{formatDate(b.expiry_date)}</Ltr>
                  </td>
                  <td className="whitespace-nowrap p-2 tabular-nums text-ink">
                    {fmt(b.quantity)}
                    {/* 120 in the row and 96 on the shelf is a wrong number unless the row says
                      why. Held units sit inside this quantity and are not sellable. */}
                    {Number(b.held_quantity) > 0 && (
                      <span className="mt-1 block font-sans text-xs text-warning-ink">
                        {t('inventory.held_units', { count: fmt(b.held_quantity) })}
                      </span>
                    )}
                  </td>
                  {canSeeCost && (
                    <td className="whitespace-nowrap p-2 tabular-nums text-ink max-sm:hidden">
                      {formatUnitCost(b.purchase_price, currencyCode)}
                    </td>
                  )}
                  {canSeeCost && (
                    <td className="whitespace-nowrap p-2 tabular-nums text-ink max-sm:hidden">
                      {b.price_check?.selling_price
                        ? formatMoney(b.price_check.selling_price, currencyCode)
                        : '—'}
                    </td>
                  )}
                  {canSeeCost && (
                    <td className="whitespace-nowrap p-2 tabular-nums max-sm:hidden">
                      <span className="text-ink">
                        {b.price_check?.margin_percent == null
                          ? '—'
                          : formatPercent(b.price_check.margin_percent, 1)}
                      </span>
                      {b.price_check?.verdict === 'above_approved' && (
                        <Badge tone="danger" className="ms-2">
                          {t('inventory.price_above')}
                        </Badge>
                      )}
                      {b.price_check?.verdict === 'below_approved' && (
                        <Badge tone="warning" className="ms-2">
                          {t('inventory.price_below')}
                        </Badge>
                      )}
                    </td>
                  )}
                  <td className="p-2 max-sm:hidden">
                    <Badge tone={STATUS_TONE[b.status] ?? 'neutral'}>{statusLabel(b.status)}</Badge>
                  </td>
                  {hasActions && (
                    /* ONE ⋯ PER BATCH AT 390. Three pills in a fourth column of a 390 sheet were
                     clipped to slivers at the sheet's edge: تعديل سعر الشراء, تسوية and حجز were
                     drawn and unreachable, which is the one thing a state may not do. The acts
                     are the same three; only the control changes shape with the room. */
                    <td className="p-2">
                      {/* ONE LINE OF ACTS. With the sell price column added the actions wrapped,
                        so «حجر» sat under «تسوية» on some rows and not others and the row heights
                        disagreed. The sheet is wider and the acts stay on one line. */}
                      <span className="hidden flex-nowrap items-center gap-2 sm:flex">
                        {batchActs.map((act) => (
                          <Button
                            key={act.kind}
                            size="sm"
                            variant={act.variant}
                            onClick={() => setAction({ batch: b, kind: act.kind })}
                          >
                            {act.label}
                          </Button>
                        ))}
                      </span>
                      <span className="sm:hidden">
                        {batchActs.length > 0 && (
                          <Popover
                            label={t('common.more')}
                            role="menu"
                            align="end"
                            trigger={
                              <Button size="sm" variant="ghost" aria-label={t('common.more')}>
                                ⋯
                              </Button>
                            }
                          >
                            <div className="flex min-w-48 flex-col items-stretch">
                              {batchActs.map((act) => (
                                <button
                                  key={act.kind}
                                  type="button"
                                  role="menuitem"
                                  onClick={() => setAction({ batch: b, kind: act.kind })}
                                  className="whitespace-nowrap rounded-[var(--radius-sm)] px-3 py-2 text-start text-sm text-ink hover:bg-surface-2"
                                >
                                  {act.label}
                                </button>
                              ))}
                            </div>
                          </Popover>
                        )}
                      </span>
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {/* THE COLUMN ADDS UP TO MORE THAN THE ROW IT CAME FROM, and the screen said nothing.
          The list's المتوفر counts active batches only; this drawer lists every batch, so 61 on
          the row and 86 in the drawer were both true and read as a contradiction. One line says
          which units are in the total and which are outside it. */}
      {!batchesQuery.isLoading && batches.length > 0 && (
        <p className="mt-3 text-xs tabular-nums text-ink-muted">
          {(() => {
            // AVAILABLE FOR SALE means available. A held unit sits inside an active lot and
            // cannot be sold, so counting the raw quantity here said 170 available while the
            // row above it said 24 held - the summary contradicting the line it summarises.
            const active = batches
              .filter((b) => b.status === 'active')
              .reduce((sum, b) => sum + Number(b.quantity || 0) - Number(b.held_quantity || 0), 0);
            const excluded = batches
              .filter((b) => b.status !== 'active')
              .reduce((sum, b) => sum + Number(b.quantity || 0), 0);
            const excludedStates = [
              ...new Set(
                batches.filter((b) => b.status !== 'active').map((b) => statusLabel(b.status)),
              ),
            ].join(' + ');
            return excluded > 0
              ? `${t('inventory.available_for_sale')} ${fmt(String(active))} · ${t('inventory.excluded_units')} ${fmt(String(excluded))} (${excludedStates})`
              : `${t('inventory.available_for_sale')} ${fmt(String(active))}`;
          })()}
        </p>
      )}
      {traceLotNumber && (
        <BatchTracePanel
          branchId={branchId}
          lotNumber={traceLotNumber}
          onClose={() => setTraceLotNumber(null)}
        />
      )}

      {action && (
        <BatchActionModal
          branchId={branchId}
          batch={action.batch}
          kind={action.kind}
          levels={levels}
          onClose={() => setAction(null)}
        />
      )}
    </Modal>
  );
}

function BatchActionModal({
  branchId,
  batch,
  kind,
  levels,
  onClose,
}: {
  branchId: string;
  batch: Batch;
  kind: 'adjust' | 'quarantine' | 'release' | 'price' | 'hold_release';
  levels: PackagingLevel[];
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [delta, setDelta] = useState('');
  const [reason, setReason] = useState('');
  // ONE CRITERION FOR THE DEEPEST LEVEL. The label printed `deepestName` (sorted by `level`) while
  // this took the LAST ARRAY ELEMENT, so on a list the API did not sort the dialog named one unit and
  // recorded the receipt against another.
  const [unitId, setUnitId] = useState(() => deepestLevel(levels)?.id ?? '');
  const [newPrice, setNewPrice] = useState(() => fmt(batch.purchase_price));

  // The decision starts at the whole hold: the pharmacist inspects the lot and releases what
  // passed. Typing a number that is already known is a chance to type it wrong.
  useEffect(() => {
    if (kind === 'hold_release') setDelta(String(Number(batch.held_quantity)));
  }, [kind, batch.held_quantity]);

  useEffect(() => {
    if (kind !== 'price') return;
    const factor = packagingFactor(levels, unitId);
    // A FORM VALUE, NOT A RENDER: the field is edited and sent back, so it must be a bare decimal
    // with no grouping - which is why this is arithmetic to four places rather than formatAmount.
    // (The number in the input is then formatted for reading wherever it is displayed.)
    setNewPrice(String(Math.round(Number(batch.purchase_price) * factor * 10000) / 10000));
  }, [kind, unitId, levels, batch.purchase_price]);

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['batches', branchId] });
    qc.invalidateQueries({ queryKey: ['inventory', branchId] });
    qc.invalidateQueries({ queryKey: ['batch-report', branchId] });
    qc.invalidateQueries({ queryKey: ['expiry-alerts', branchId] });
    qc.invalidateQueries({ queryKey: ['drift', branchId] });
  };

  const mut = useMutation({
    mutationFn: () => {
      if (kind === 'adjust') return adjustBatch(batch.id, delta, reason);
      if (kind === 'price') {
        return updateBatchPurchasePrice(batch.id, {
          purchase_price: newPrice.trim(),
          packaging_id: unitId || null,
          reason: reason.trim(),
        });
      }
      if (kind === 'quarantine') return setBatchStatus(batch.id, 'quarantined', reason);
      if (kind === 'hold_release') return releaseBatchHold(batch.id, delta, reason);
      return setBatchStatus(batch.id, 'active', reason);
    },
    onSuccess: () => {
      invalidate();
      toast.success(
        t(
          kind === 'adjust'
            ? 'inventory.adjusted_ok'
            : kind === 'price'
              ? 'inventory.purchase_price_updated'
              : kind === 'hold_release'
                ? 'inventory.released_ok'
                : 'inventory.status_changed',
        ),
      );
      onClose();
    },
    onError: onErr,
  });

  const title =
    kind === 'adjust'
      ? t('inventory.adjust_title')
      : kind === 'price'
        ? t('inventory.edit_purchase_price')
        : kind === 'quarantine'
          ? t('inventory.quarantine')
          : kind === 'hold_release'
            ? t('inventory.release_hold')
            : t('inventory.release');

  const selectedLevel = levels.find((p) => p.id === unitId);

  return (
    <Modal open onClose={onClose} title={`${title} — ${batch.batch_number}`}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (kind === 'adjust' && (!delta || !reason.trim())) return;
          if (kind === 'hold_release' && (!delta || Number(delta) <= 0 || !reason.trim())) return;
          if (
            kind === 'price' &&
            (newPrice.trim() === '' ||
              !Number.isFinite(Number(newPrice)) ||
              Number(newPrice) < 0 ||
              !reason.trim())
          )
            return;
          mut.mutate();
        }}
      >
        {kind === 'adjust' && (
          <>
            <Field label={t('inventory.adjust_delta')} required>
              {(control) => (
                <Input
                  {...control}
                  inputMode="decimal"
                  value={delta}
                  onChange={(e) => setDelta(e.target.value)}
                  placeholder="-5"
                  autoFocus
                />
              )}
            </Field>
            <Field label={t('inventory.reason')} hint={t('inventory.reason_required')} required>
              {(control) => (
                <Input {...control} value={reason} onChange={(e) => setReason(e.target.value)} />
              )}
            </Field>
          </>
        )}
        {kind === 'price' && (
          <>
            {levels.length > 0 && (
              <Field label={t('inventory.receive_unit')}>
                {(control) => (
                  <Select {...control} value={unitId} onChange={(e) => setUnitId(e.target.value)}>
                    {levels.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name_ar}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
            )}
            <Field
              label={`${t('inventory.purchase_price')}${selectedLevel ? ` (${selectedLevel.name_ar})` : ''}`}
              required
            >
              {(control) => (
                <Input
                  {...control}
                  inputMode="decimal"
                  value={newPrice}
                  onChange={(e) => setNewPrice(e.target.value)}
                  autoFocus
                />
              )}
            </Field>
            <Field label={t('inventory.reason')} hint={t('inventory.price_reason_hint')} required>
              {(control) => (
                <Input {...control} value={reason} onChange={(e) => setReason(e.target.value)} />
              )}
            </Field>
          </>
        )}
        {kind === 'hold_release' && (
          <>
            {/* The pharmacist is deciding about stock, so the form says what the act does in
                stock terms: these units become sellable, the batch's physical quantity does not
                change, and the decision is recorded with a name and a reason. */}
            <p className="rounded-[var(--radius-md)] bg-surface-2 p-3 text-sm text-ink-muted">
              {t('inventory.release_hold_hint', { held: fmt(batch.held_quantity) })}
            </p>
            <Field label={t('inventory.release_hold_qty')} required>
              {(control) => (
                <Input
                  {...control}
                  inputMode="decimal"
                  value={delta}
                  onChange={(e) => setDelta(e.target.value)}
                  autoFocus
                />
              )}
            </Field>
            <Field label={t('inventory.reason')} hint={t('inventory.reason_required')} required>
              {(control) => (
                <Input {...control} value={reason} onChange={(e) => setReason(e.target.value)} />
              )}
            </Field>
          </>
        )}
        {(kind === 'quarantine' || kind === 'release') && (
          <Field label={t('inventory.reason')}>
            {(control) => (
              <Input
                {...control}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                autoFocus
              />
            )}
          </Field>
        )}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onClose}>
            {t('users.cancel')}
          </Button>
          <Button
            type="submit"
            variant={kind === 'quarantine' ? 'danger' : 'primary'}
            disabled={mut.isPending}
          >
            {title}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

// ------------------------------ stock settings modal ------------------------------

// ---------------------------- shelf contents ----------------------------
// THE LIST FILTERS BY SHELF AND RETURNS MEDICINES. A person standing at A1 asks a different
// question: which batches are here, expiring when, how many. The shelf lives on the medicine's
// inventory row and a batch carries no shelf, so the honest answer is "batches of the medicines
// recorded on this slot" - and the panel says that in words rather than implying a precision the
// data does not have.
function ShelfContentsModal({
  branchId,
  shelf,
  onClose,
}: {
  branchId: string;
  shelf: string;
  onClose: () => void;
}) {
  const contents = useQuery({
    queryKey: ['shelf-contents', branchId, shelf],
    queryFn: () => shelfContents(branchId, shelf),
  });
  const rows = contents.data?.rows ?? [];
  return (
    <Modal open onClose={onClose} title={`${t('inventory.shelf_contents')} — ${shelf}`}>
      <p className="mb-3 text-xs text-ink-muted">{t('inventory.shelf_contents_basis')}</p>
      {contents.isLoading && <p className="text-sm text-ink-muted">{t('common.loading')}</p>}
      {contents.isError && (
        <p role="alert" className="text-sm font-medium text-danger">
          {t('inventory.shelf_contents_failed')}
        </p>
      )}
      {!contents.isLoading && !contents.isError && rows.length === 0 && (
        <p className="text-sm text-ink-muted">{t('inventory.shelf_contents_empty')}</p>
      )}
      {/* THE PAYLOAD SENDS THE ENUM; THE SCREEN SHOWS THE PRODUCT'S WORD. The first cut printed
          `expired` and `active` in an Arabic column while the row badge behind the dialog already said
          «منتهي» - the schema leaking into a pharmacist's screen. statusLabelFor is the same function the
          badge uses, so the two can never drift. */}
      {rows.length > 0 && (
        <ul className="max-h-80 space-y-2 overflow-y-auto sm:hidden">
          {rows.map((r: ShelfContentRow) => (
            <li
              key={`${r.medication_id}-${r.batch_id ?? 'none'}-card`}
              className="rounded-md border border-border p-2"
            >
              <p className="text-sm font-medium">{r.trade_name_ar ?? r.trade_name}</p>
              <p className="mt-1 flex flex-wrap gap-x-2 gap-y-1 text-xs tabular-nums text-ink-muted">
                <span>
                  {t('inventory.batch_number')} {r.batch_number ?? t('inventory.reorder_unset')}
                </span>
                <span aria-hidden="true">·</span>
                <span>
                  {t('inventory.expiry')}{' '}
                  {r.expiry_date ? (
                    <Ltr>{formatDate(r.expiry_date)}</Ltr>
                  ) : (
                    t('inventory.reorder_unset')
                  )}
                </span>
                <span aria-hidden="true">·</span>
                <span>
                  {r.quantity === null
                    ? t('inventory.reorder_unset')
                    : `${fmt(r.quantity)} ${t('catalog.unit_box')}`}
                </span>
                <span aria-hidden="true">·</span>
                <span>{r.status ? statusLabel(r.status) : t('inventory.reorder_unset')}</span>
              </p>
            </li>
          ))}
        </ul>
      )}
      {rows.length > 0 && (
        <div className="hidden max-h-80 overflow-y-auto sm:block">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-xs text-ink-muted">
                <th className="p-2 text-start">{t('inventory.medication')}</th>
                <th className="p-2 text-start">{t('inventory.batch_number')}</th>
                <th className="p-2 text-start">{t('inventory.expiry')}</th>
                <th className="p-2 text-start">{t('inventory.quantity')}</th>
                <th className="p-2 text-start">{t('inventory.status')}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r: ShelfContentRow) => (
                <tr
                  key={`${r.medication_id}-${r.batch_id ?? 'none'}`}
                  className="border-t border-border"
                >
                  <td className="p-2">{r.trade_name_ar ?? r.trade_name}</td>
                  <td className="p-2 tabular-nums">
                    {r.batch_number ?? t('inventory.reorder_unset')}
                  </td>
                  <td className="p-2 tabular-nums">
                    {r.expiry_date ? (
                      <Ltr>{formatDate(r.expiry_date)}</Ltr>
                    ) : (
                      t('inventory.reorder_unset')
                    )}
                  </td>
                  <td className="p-2 tabular-nums">
                    {r.quantity === null
                      ? t('inventory.reorder_unset')
                      : `${fmt(r.quantity)} ${t('catalog.unit_box')}`}
                  </td>
                  <td className="p-2 whitespace-nowrap">
                    {r.status ? statusLabel(r.status) : t('inventory.reorder_unset')}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Modal>
  );
}

function StockSettingsModal({
  branchId,
  row,
  onClose,
}: {
  branchId: string;
  row: InventoryRow;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  // A QUANTITY IS A COUNT, NOT A DECIMAL COLUMN. The wire sends 100.000 and the box printed it
  // as typed, so a pharmacist editing a threshold saw three decimals they never entered. Same
  // rule as the shortage quantity: format the value for what it is, not for how it is stored.
  const [reorder, setReorder] = useState(row.reorder_point === null ? '' : fmt(row.reorder_point));
  const [min, setMin] = useState(row.min_stock_level === null ? '' : fmt(row.min_stock_level));
  // NO CEILING FIELD. A ceiling cannot sit below the effective trigger (the write path refuses
  // that pair, E-STK-006), so with that rule in place the ceiling and the reorder point encode the
  // same decision: "order up to the trigger" is "order up to the ceiling". A second number would
  // be a second way to say one thing, and a pharmacist who fills it in learns the product asks for
  // something it does not use. The column, the API field and the refusal all stay: the API can be
  // called without this form, and dropping a column is a migration with its own risk for no gain.
  const [shelf, setShelf] = useState(row.shelf_location ?? '');

  const mut = useMutation({
    mutationFn: () =>
      updateStockSettings({
        branch_id: branchId,
        medication_id: row.medication_id,
        reorder_point: reorder.trim() === '' ? null : reorder.trim(),
        min_stock_level: min.trim() === '' ? null : min.trim(),
        // shelf_location is the ONLY field with explicit-clear semantics
        // server-side (the _UNSET sentinel) — send it only when actually
        // touched, so a routine save can never wipe an untouched slot.
        ...(shelf.trim() !== (row.shelf_location ?? '')
          ? { shelf_location: shelf.trim() === '' ? null : shelf.trim() }
          : {}),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['inventory', branchId] });
      // THE HISTORY KEY IS NOT UNDER ['inventory']. Saving a shelf change and watching the
      // block keep the old list is the same lie as a stale count: the move just happened and
      // the screen says it did not.
      qc.invalidateQueries({ queryKey: ['shelf-history', branchId, row.medication_id] });
      toast.success(t('inventory.settings_saved_ok'));
      onClose();
    },
    onError: onErr,
  });

  // THE ROW ONLY EVER SHOWS WHERE THE BOX IS NOW. A slot that moves with no name and
  // no date attached is a slot two people argue about at the shelf, so the moves come
  // back with the form that makes them: read from the audit rows the two writers
  // already record, never from a second table that could drift from them.
  // BOUNDED, THEN DISCLOSED. A slot with thirty moves in a fixed-height dialog either
  // scrolls, or pushes the save button off the bottom, or grows past the viewport at 390.
  // Three are shown; the rest open in place inside a capped scroll box, so the buttons
  // never move and the full list is still one tap away.
  const [allMoves, setAllMoves] = useState(false);
  const shelfMoves = useQuery({
    queryKey: ['shelf-history', branchId, row.medication_id],
    queryFn: () => shelfHistory(branchId, row.medication_id),
  });

  return (
    <Modal
      open
      onClose={onClose}
      title={`${t('inventory.stock_settings')} — ${row.trade_name_ar ?? row.trade_name}`}
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          mut.mutate();
        }}
      >
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {/* THE TWO FIELDS ARE DIFFERENT THINGS and the form used to draw them as two bare
              boxes side by side, which is how the whole confusion started: the reorder point is
              the trigger to order (it covers the distributor's lead time, so it sits above the
              floor), the minimum level is the quantity stock never drops below. */}
          {/* NO NUMERIC PLACEHOLDERS ON THE TWO THRESHOLDS. A grey 10 in the value's own position,
              font and colour reads as a stored number - a reviewer read one as data and reported a
              contradiction that was not in the record. In a form whose whole purpose is that
              numbers mean something, an example that impersonates a value is worse than an empty
              box. The shelf keeps its example because "A-3" cannot be mistaken for a quantity. */}
          <Field label={t('inventory.reorder_point')} hint={t('inventory.reorder_hint')}>
            {(control) => (
              <Input
                {...control}
                inputMode="decimal"
                value={reorder}
                onChange={(e) => setReorder(e.target.value)}
              />
            )}
          </Field>
          {/* THE TWO NUMBERS IMPLY A THIRD AND THE FORM NEVER SAID IT. Trigger 100 with 61 on
              hand means order 39; a form that shows the trigger and the floor but not the
              quantity between them leaves the reader to do the subtraction at the counter. */}
          {(() => {
            const trigger = Number(reorder);
            const onHand = Number(row.cached_quantity);
            if (!Number.isFinite(trigger) || trigger <= 0) return null;
            // The same rule the shortage query applies (lib/stock-suggestion.ts): the trigger sets
            // the quantity, the ceiling caps it. One definition per runtime, both pinned by tests.
            const order = suggestedOrder(trigger, onHand);
            return (
              <p className="text-xs tabular-nums text-ink-muted">
                {t('inventory.order_quantity')}{' '}
                <span className={order > 0 ? 'font-medium text-ink' : 'font-medium text-ink-faint'}>
                  {fmt(String(order))}
                </span>{' '}
                {/* A SUBTRACTION IS NOT A RANGE. «(30 − 0)» in an RTL paragraph is reordered to
                  «(0 – 30)», and a seat read it as a range with a cap at 30 - the product's own
                  sentence «كمية الطلب المقترحة 30 (0 – 30)» means trigger minus on hand, and it
                  was being read as a bound. Same rule as the signed days-left value and the ISO
                  dates: a value that must read as written gets its own LTR run. */}
                <span dir="ltr" className="inline-block text-ink-faint">
                  ({fmt(String(trigger))} − {fmt(String(onHand))})
                </span>
              </p>
            );
          })()}
          <Field label={t('inventory.min_stock')} hint={t('inventory.min_stock_hint')}>
            {(control) => (
              <Input
                {...control}
                inputMode="decimal"
                value={min}
                onChange={(e) => setMin(e.target.value)}
              />
            )}
          </Field>
          <Field label={t('inventory.shelf')}>
            {(control) => (
              <Input
                {...control}
                value={shelf}
                onChange={(e) => setShelf(e.target.value)}
                placeholder="A-3"
              />
            )}
          </Field>
        </div>
        {shelfMoves.isError && (
          // A FAILED READ IS NOT A SLOT THAT NEVER MOVED. Rendering nothing here would put the
          // two states in the same clothes, and the quiet one is the one that misleads.
          <p className="text-xs text-ink-muted" role="status">
            {t('inventory.shelf_history_failed')}
          </p>
        )}
        {shelfMoves.data && shelfMoves.data.length > 0 && (
          <div
            data-inv-shelf-history=""
            className="rounded-md border border-border bg-surface-2 p-3 text-xs text-ink-muted"
          >
            <p className="mb-1 font-medium text-ink">{t('inventory.shelf_history')}</p>
            <ul className={allMoves ? 'max-h-40 space-y-1 overflow-y-auto' : 'space-y-1'}>
              {(allMoves ? shelfMoves.data : shelfMoves.data.slice(0, 3)).map((m) => (
                <li key={`${m.created_at}-${m.shelf_new ?? ''}`}>
                  {t('inventory.shelf_move')
                    .replace('{from}', m.shelf_old ?? t('inventory.no_location'))
                    .replace('{to}', m.shelf_new ?? t('inventory.no_location'))
                    .replace('{who}', m.actor_username ?? '—')
                    .replace('{when}', formatDate(m.created_at))}
                </li>
              ))}
            </ul>
            {shelfMoves.data.length > 3 && (
              <button
                type="button"
                data-inv-shelf-history-toggle=""
                className="mt-2 inline-flex min-h-11 min-w-11 items-center justify-center px-2 text-xs font-medium text-primary-700 underline underline-offset-2"
                aria-expanded={allMoves}
                onClick={() => setAllMoves((v) => !v)}
              >
                {allMoves
                  ? t('inventory.shelf_moves_less')
                  : t('inventory.shelf_moves_all').replace('{n}', String(shelfMoves.data.length))}
              </button>
            )}
          </div>
        )}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onClose}>
            {t('users.cancel')}
          </Button>
          <Button type="submit" disabled={mut.isPending}>
            {t('inventory.save')}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

// ---------------------------- price check panel ----------------------------
// Shown when the receipt recorded a gap. Selling ABOVE the approved price is a
// legal exposure in Egypt, so it is stated as such and rendered as a blocking
// red panel; selling below is the pharmacy's own margin call and stays amber.
function PriceCheckPanel({
  check,
  currencyCode,
  onDone,
}: {
  check: ReceiptPriceCheck;
  currencyCode: string;
  onDone: () => void;
}) {
  const above = check.verdict === 'above_approved';
  const gap = check.gap_egp === null ? null : Number(check.gap_egp);
  const margin = check.margin_percent;
  return (
    <div className="space-y-4">
      <div
        className={`rounded-[var(--radius-md)] p-4 ${
          above
            ? 'bg-danger-soft text-danger-ink ring-1 ring-danger-border'
            : 'bg-warning-soft text-warning-ink ring-1 ring-warning-border'
        }`}
      >
        <p className="text-sm font-semibold">
          {above
            ? t('inventory.price_check_above', {
                gap: gap === null ? '—' : formatAmount(Math.abs(gap)),
              })
            : t('inventory.price_check_below', {
                gap: gap === null ? '—' : formatAmount(Math.abs(gap)),
              })}
        </p>
        {above && <p className="mt-1 text-xs">{t('inventory.price_check_above_note')}</p>}
      </div>

      <dl className="grid grid-cols-2 gap-2 text-sm">
        {/* Cost rows are absent, not dashed, for a caller without the financial permission:
            a zero cost would be a lie and a dash invites a support call. */}
        {margin !== null && (
          <>
            <dt className="text-ink-muted">{t('inventory.price_check_margin')}</dt>
            <dd className="numeric text-end font-medium text-ink">{formatPercent(margin, 1)}</dd>
          </>
        )}
        {check.cost_per_sale_unit !== null && (
          <>
            <dt className="text-ink-muted">{t('inventory.purchase_price')}</dt>
            <dd className="numeric text-end text-ink">
              {formatMoney(check.cost_per_sale_unit, currencyCode)}
            </dd>
          </>
        )}
        <dt className="text-ink-muted">{t('inventory.selling_price')}</dt>
        <dd className="numeric text-end text-ink">
          {formatMoney(check.selling_price, currencyCode)}
        </dd>
        <dt className="text-ink-muted">{t('inventory.price_check_basis')}</dt>
        <dd className="text-end text-ink">
          {t(
            check.verdict_basis === 'file'
              ? 'inventory.price_check_basis_file'
              : 'inventory.price_check_basis_observed',
          )}
        </dd>
      </dl>

      {check.corroboration === 'contradicts' && (
        <p className="rounded-[var(--radius-md)] bg-danger-soft p-3 text-xs text-danger-ink ring-1 ring-danger-border">
          {t('inventory.price_check_contradicts')}
        </p>
      )}
      {check.corroborated && (
        <p className="rounded-[var(--radius-md)] bg-success-soft p-3 text-xs text-success-ink ring-1 ring-success-border">
          {t('inventory.price_check_confirmed')}
        </p>
      )}

      <div className="flex justify-end border-t border-border pt-4">
        <Button type="button" onClick={onDone}>
          {t('common.close')}
        </Button>
      </div>
    </div>
  );
}

// ------------------------------ receive modal ------------------------------

function ReceiveModal({
  branchId,
  currencyCode,
  canEdit,
  onClose,
}: {
  branchId: string;
  currencyCode: string;
  canEdit: boolean;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [scan, setScan] = useState('');
  const [med, setMed] = useState<MedOption | null>(null);
  const [term, setTerm] = useState('');
  const [batchNumber, setBatchNumber] = useState('');
  const [expiry, setExpiry] = useState('');
  const [quantity, setQuantity] = useState('');
  const [price, setPrice] = useState('');
  const [sellingPrice, setSellingPrice] = useState('');
  // Optional: the public price printed on the supplier's invoice. It is the
  // receipt's second witness of the approved price, so it is never required.
  const [publicPrice, setPublicPrice] = useState('');
  // A recorded gap keeps the modal open on its result panel: the warning must
  // be seen, and a closed form cannot be submitted twice by accident.
  const [priceCheck, setPriceCheck] = useState<ReceiptPriceCheck | null>(null);
  // Packaging level the quantity/price are expressed in; defaults to the
  // DEEPEST level (= the historical smallest-unit entry). The server converts
  // to the smallest unit for the batch ledger.
  const [unitId, setUnitId] = useState('');
  const [supplierId, setSupplierId] = useState('');
  // Shelf slot for first receipt: set only when the slot is NULL (never clears).
  const [recvShelf, setRecvShelf] = useState('');
  // A SHELF YOU CANNOT SKIP IS A SHELF SOMEONE TYPES «X» INTO. Receiving is the one moment the
  // slot is known - the box is in the person's hands and the code is on the label - so the field
  // is required here, and the bypass is a box somebody ticks rather than a blank they leave. A
  // row with no shelf stays visible on the list as «بلا مكان», which is the number to chase.
  const [noShelf, setNoShelf] = useState(false);
  // P2-M3 (C2): captured 2D pack serials + their GTIN (EDA track & trace).
  const [serials, setSerials] = useState<string[]>([]);
  const [gtin, setGtin] = useState<string | null>(null);
  const [newSupplier, setNewSupplier] = useState('');
  const [addingSupplier, setAddingSupplier] = useState(false);

  // Keyboard chain: a receive is reachable without a mouse: scan → batch →
  // expiry → qty → price → submit. Refs give each step a focus target; every
  // field stays an ordinary input for mouse users.
  const scanRef = useRef<HTMLInputElement>(null);
  const medTermRef = useRef<HTMLInputElement>(null);
  const batchRef = useRef<HTMLInputElement>(null);
  const expiryBoxRef = useRef<HTMLDivElement>(null);
  const qtyRef = useRef<HTMLInputElement>(null);
  const priceRef = useRef<HTMLInputElement>(null);
  const [medIdx, setMedIdx] = useState(0);
  const focusExpiry = () => expiryBoxRef.current?.querySelector('input')?.focus();

  useEffect(() => {
    scanRef.current?.focus();
  }, []);

  // The picker used to fire one request per keystroke; 250 ms keeps typing
  // smooth on a shop connection without a felt delay.
  const debouncedTerm = useDebouncedValue(term, 250);

  const suppliersQuery = useQuery({ queryKey: ['suppliers'], queryFn: listSuppliers });
  const searchQuery = useQuery({
    queryKey: ['med-search', debouncedTerm],
    queryFn: () => searchMedications(debouncedTerm),
    enabled: debouncedTerm.trim().length >= 2,
  });
  const levelsQuery = useQuery({
    queryKey: ['medication', med?.id],
    queryFn: () => getMedication(med!.id),
    enabled: !!med,
  });
  const levels = levelsQuery.data?.packaging ?? [];
  const selectedLevel = levels.find((p) => p.id === unitId);
  const factor = packagingFactor(levels, unitId);
  const deepestName = deepestLevel(levels)?.name_ar ?? '';

  // Re-pick the unit whenever the medication changes (deepest by default).
  useEffect(() => {
    const nextLevels = levelsQuery.data?.packaging ?? [];
    setUnitId(deepestLevel(nextLevels)?.id ?? '');
  }, [med?.id, levelsQuery.data]);

  // Sync the selling-price field to the selected packaging level's current price.
  useEffect(() => {
    if (!med) {
      setSellingPrice('');
      return;
    }
    const lvl = (levelsQuery.data?.packaging ?? []).find((p) => p.id === unitId);
    setSellingPrice(lvl ? lvl.selling_price : '');
  }, [med, unitId, levelsQuery.data]);

  // A scan resolving to a DIFFERENT medication than the manually picked one
  // asks before replacing (data safety: a wrong-med receive is far worse than
  // a lost scan). Same-med / no-pick cases apply fields directly.
  const [pendingReplace, setPendingReplace] = useState<Gs1Parse | null>(null);

  // THE FORM BELONGS TO ONE MEDICINE, so a scan for another one replaces its facts rather than
  // adding to them. `applyScanForReplacement` clears the previous medicine's batch, expiry,
  // quantity, cost, GTIN and serials before applying the new pack's - the clearing is a pure
  // function with its own tests (`gs1-replace.ts`), because a fix that clears five of the six is
  // the same defect with a smaller window.
  const applyParsed = (data: Gs1Parse, opts?: { replaceMedicine?: boolean }) => {
    const current: ReceiveFields = {
      batchNumber,
      expiry,
      quantity,
      purchasePrice: price,
      gtin,
      serials,
    };
    const next = opts?.replaceMedicine
      ? applyScanForReplacement(current, data)
      : applyScan(current, data);
    if (next.batchNumber !== batchNumber) setBatchNumber(next.batchNumber);
    if (next.expiry !== expiry) setExpiry(next.expiry);
    if (next.quantity !== quantity) setQuantity(next.quantity);
    if (next.purchasePrice !== price) setPrice(next.purchasePrice);
    if (next.gtin !== gtin) setGtin(next.gtin);
    if (next.serials !== serials) setSerials(next.serials);
    if (data.medication) {
      setMed({
        id: data.medication.id,
        trade_name: data.medication.trade_name,
        trade_name_ar: data.medication.trade_name_ar,
      });
    }
  };

  const parseMut = useMutation({
    mutationFn: () => parseGs1(scan.trim()),
    onSuccess: (data) => {
      if (data.medication && med && data.medication.id !== med.id) {
        setPendingReplace(data); // ask before clobbering a manual pick
      } else {
        applyParsed(data);
        if (!data.medication) toast.info(t('inventory.scan_unknown'));
      }
      setScan(''); // ready for the next pack scan
      // Jump past whatever the label already supplied: a 2D pack that carries
      // batch and expiry lands the cursor straight on quantity.
      const hasBatch = !!(data.batch_number ?? batchNumber.trim());
      const hasExpiry = !!(data.expiry_date ?? expiry);
      if (!hasBatch) batchRef.current?.focus();
      else if (!hasExpiry) focusExpiry();
      else qtyRef.current?.focus();
    },
    onError: onErr,
  });

  const addSupplierMut = useMutation({
    mutationFn: () => createSupplier(newSupplier.trim()),
    onSuccess: (s) => {
      setAddingSupplier(false);
      setNewSupplier('');
      setSupplierId(s.id);
      qc.invalidateQueries({ queryKey: ['suppliers'] });
      toast.success(t('inventory.supplier_added'));
    },
    onError: onErr,
  });

  const receiveMut = useMutation({
    mutationFn: () => {
      const trimmedSelling = sellingPrice.trim();
      // The server prices exactly the SELECTED level and rejects a selling price sent
      // without one, so it is only ever sent together with a chosen level.
      const shouldUpdateSelling =
        canEdit &&
        !!selectedLevel &&
        trimmedSelling !== '' &&
        Number(trimmedSelling) !== Number(selectedLevel.selling_price);
      return receiveStock({
        branch_id: branchId,
        medication_id: med!.id,
        batch_number: batchNumber.trim(),
        expiry_date: expiry,
        quantity: quantity.trim(),
        purchase_price: price.trim(),
        ...(shouldUpdateSelling ? { selling_price: trimmedSelling } : {}),
        ...(publicPrice.trim() !== '' ? { public_price: publicPrice.trim() } : {}),
        packaging_id: unitId || null,
        supplier_id: supplierId || null,
        shelf_location: recvShelf.trim() === '' ? null : recvShelf.trim().toUpperCase(),
        ...(gtin ? { gtin } : {}),
        ...(serials.length > 0 ? { serials } : {}),
      });
    },
    onSuccess: (batch) => {
      // A RECEIPT CHANGES WHAT THE OTHER TWO TABS REPORT. `inventory`, `batches` and `drift` were
      // invalidated and the expiry and batch-report tabs were not, so a successful receipt left the
      // two screens that report on what was received showing the answer from before it - the
      // integrity-bar defect in a quieter form: a stale number presented as a current one.
      qc.invalidateQueries({ queryKey: ['inventory', branchId] });
      qc.invalidateQueries({ queryKey: ['batches', branchId] });
      qc.invalidateQueries({ queryKey: ['drift', branchId] });
      qc.invalidateQueries({ queryKey: ['expiry-alerts', branchId] });
      qc.invalidateQueries({ queryKey: ['batch-report', branchId] });
      if (med?.id) qc.invalidateQueries({ queryKey: ['medication', med.id] });
      qc.invalidateQueries({ queryKey: ['medications'] });
      const check = batch.price_check ?? null;
      if (check && (check.verdict === 'above_approved' || check.verdict === 'below_approved')) {
        setPriceCheck(check);
        return;
      }
      toast.success(t('inventory.received_ok'));
      onClose();
    },
    onError: onErr,
  });

  const sellingValid =
    sellingPrice.trim() === '' ||
    (Number.isFinite(Number(sellingPrice)) && Number(sellingPrice) >= 0);
  const ready =
    med &&
    batchNumber.trim() &&
    expiry &&
    Number.isFinite(Number(quantity)) &&
    Number(quantity) > 0 &&
    price !== '' &&
    Number.isFinite(Number(price)) &&
    Number(price) >= 0 &&
    sellingValid &&
    // Required at the one moment it is known, with a ticked bypass rather than a silent blank.
    (recvShelf.trim() !== '' || noShelf);
  const suppliers = suppliersQuery.data ?? [];

  // THE COMMON CASE IS ONE KEYSTROKE, NOT A BLANK. A medicine that already has a shelf keeps it:
  // the slot is a property of the medicine in this model, so re-receiving the same medicine must
  // not ask the person to remember what the list already knows.
  const existingShelfQuery = useQuery({
    queryKey: ['inventory-shelf', branchId, med?.id ?? ''],
    queryFn: () => listInventory(branchId, { search: med?.trade_name_ar ?? med?.trade_name ?? '' }),
    enabled: !!med && recvShelf.trim() === '' && !noShelf,
  });
  useEffect(() => {
    const hit = (existingShelfQuery.data ?? []).find(
      (r: InventoryRow) => r.medication_id === med?.id,
    );
    const slot = (hit?.shelf_location ?? '').trim();
    if (slot) setRecvShelf(slot);
  }, [existingShelfQuery.data, med?.id]);
  const results = searchQuery.data ?? [];

  if (priceCheck) {
    return (
      <Modal
        open
        onClose={onClose}
        title={t('inventory.price_check_title')}
        className="sheet-max-h max-w-lg overflow-y-auto"
      >
        <PriceCheckPanel check={priceCheck} currencyCode={currencyCode} onDone={onClose} />
      </Modal>
    );
  }

  return (
    <Modal
      data-dialog-inventory-receive
      open
      onClose={onClose}
      title={t('inventory.receive_title')}
      className="sheet-max-h max-w-2xl overflow-y-auto"
    >
      <form
        className="space-y-5"
        onSubmit={(e) => {
          e.preventDefault();
          if (ready) receiveMut.mutate();
        }}
      >
        {/* GS1 scan → prefill */}
        <div className="space-y-1.5 rounded-[var(--radius-md)] bg-primary-50/60 p-3">
          <Label className="text-xs">{t('inventory.scan_gs1')}</Label>
          <Input
            aria-label={t('inventory.scan_gs1')}
            ref={scanRef}
            className="font-mono"
            value={scan}
            placeholder={t('inventory.scan_placeholder')}
            onChange={(e) => setScan(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault();
                if (scan.trim()) parseMut.mutate();
              }
            }}
          />
          <p className="text-xs text-ink-muted">{t('inventory.scan_hint')}</p>
          {serials.length > 0 && (
            <div className="space-y-1 pt-1">
              <p className="text-xs font-medium text-ink-muted">
                {t('inventory.captured_serials')}: {serials.length}
              </p>
              <div className="flex flex-wrap gap-1.5">
                {serials.map((s) => (
                  <span
                    key={s}
                    className="inline-flex items-center gap-1 rounded-full bg-panel px-2 py-0.5 font-mono text-xs text-ink ring-1 ring-border"
                  >
                    <Ltr>{s}</Ltr>
                    <button
                      type="button"
                      className="text-ink-faint hover:text-danger"
                      aria-label={t('inventory.remove_serial')}
                      onClick={() => setSerials((prev) => prev.filter((x) => x !== s))}
                    >
                      ✕
                    </button>
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Medication picker */}
        <div className="space-y-1.5">
          <Label>{t('inventory.medication')}</Label>
          {med ? (
            <div className="flex items-center justify-between rounded-[var(--radius-md)] border border-border px-3 py-2 text-sm">
              <span className="font-medium">{med.trade_name_ar ?? med.trade_name}</span>
              <button
                type="button"
                className="text-xs text-primary-600 hover:underline"
                onClick={() => setMed(null)}
              >
                {t('catalog.edit')}
              </button>
            </div>
          ) : (
            <>
              <Input
                ref={medTermRef}
                value={term}
                onChange={(e) => {
                  setTerm(e.target.value);
                  setMedIdx(0);
                }}
                placeholder={t('inventory.pick_medication')}
                onKeyDown={(e) => {
                  if (results.length === 0) return;
                  if (e.key === 'ArrowDown') {
                    e.preventDefault();
                    setMedIdx((i) => Math.min(i + 1, results.length - 1));
                  } else if (e.key === 'ArrowUp') {
                    e.preventDefault();
                    setMedIdx((i) => Math.max(i - 1, 0));
                  } else if (e.key === 'Enter') {
                    e.preventDefault();
                    const picked = results[medIdx];
                    if (picked) {
                      setMed(picked);
                      setTerm('');
                      batchRef.current?.focus();
                    }
                  } else if (e.key === 'Escape') {
                    setTerm('');
                  }
                }}
              />
              {results.length > 0 && (
                <div className="max-h-40 overflow-y-auto rounded-[var(--radius-md)] border border-border">
                  {results.map((m, i) => (
                    <button
                      key={m.id}
                      type="button"
                      // Tab skips the list: arrows and Enter drive it, so the
                      // keyboard reaches batch/expiry/qty instead of tabbing
                      // through every hit.
                      tabIndex={-1}
                      className={`block w-full px-3 py-2 text-start text-sm ${
                        i === medIdx ? 'bg-primary-50 text-primary-700' : 'hover:bg-primary-50'
                      }`}
                      onMouseEnter={() => setMedIdx(i)}
                      onClick={() => {
                        setMed(m);
                        setTerm('');
                        batchRef.current?.focus();
                      }}
                    >
                      {m.trade_name_ar ?? m.trade_name}
                    </button>
                  ))}
                </div>
              )}
              {term.trim().length >= 2 && results.length === 0 && !searchQuery.isLoading && (
                <div className="rounded-[var(--radius-md)] border border-dashed border-border p-3 text-center text-xs text-ink-muted">
                  <p>{t('inventory.med_not_found')}</p>
                  <Link
                    href="/catalog"
                    className="mt-1.5 inline-block font-semibold text-primary-600 hover:underline"
                    target="_blank"
                  >
                    + {t('catalog.add')}
                  </Link>
                </div>
              )}
            </>
          )}
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label={t('inventory.batch_number')} required>
            {(control) => (
              <Input
                {...control}
                ref={batchRef}
                value={batchNumber}
                onChange={(e) => setBatchNumber(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    focusExpiry();
                  }
                }}
              />
            )}
          </Field>
          {/* The box ref stays outside the Field: the keyboard chain focuses the
              first input inside it, and a Field renders a label before its
              control, so the wrapper is what the chain walks. */}
          <div ref={expiryBoxRef}>
            <Field label={t('inventory.expiry')} required>
              {(control) => (
                <DateInput
                  {...control}
                  value={expiry}
                  onChange={(e) => setExpiry(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      qtyRef.current?.focus();
                    }
                  }}
                />
              )}
            </Field>
          </div>
          <Field label={t('inventory.quantity')} required>
            {(control) => (
              <>
                <Input
                  {...control}
                  ref={qtyRef}
                  inputMode="decimal"
                  value={quantity}
                  onChange={(e) => setQuantity(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      priceRef.current?.focus();
                    }
                  }}
                />
                {levels.length > 0 && (
                  <>
                    <Select
                      value={unitId}
                      aria-label={t('inventory.receive_unit')}
                      onChange={(e) => setUnitId(e.target.value)}
                    >
                      {levels.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name_ar}
                        </option>
                      ))}
                    </Select>
                    {Number(quantity) > 0 && factor > 1 && (
                      <p className="numeric text-xs text-ink-muted">
                        = {formatQty(Number(quantity) * factor)} {deepestName}
                      </p>
                    )}
                  </>
                )}
              </>
            )}
          </Field>
          <Field
            label={`${t('inventory.purchase_price')}${selectedLevel ? ` (${selectedLevel.name_ar})` : ''}`}
            required
          >
            {(control) => (
              <Input
                {...control}
                ref={priceRef}
                inputMode="decimal"
                value={price}
                onChange={(e) => setPrice(e.target.value)}
                onKeyDown={(e) => {
                  // Enter on the last required field commits: selling price,
                  // shelf and supplier are optional, so a plain receive is
                  // scan → qty → price → Enter with no mouse at all.
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    if (ready && !receiveMut.isPending) receiveMut.mutate();
                  }
                }}
              />
            )}
          </Field>
          {canEdit && selectedLevel && (
            <Field
              label={`${t('inventory.selling_price')}${selectedLevel ? ` (${selectedLevel.name_ar})` : ''}`}
              hint={t('inventory.selling_price_hint')}
            >
              {(control) => (
                <Input
                  {...control}
                  inputMode="decimal"
                  value={sellingPrice}
                  onChange={(e) => setSellingPrice(e.target.value)}
                />
              )}
            </Field>
          )}
          <Field label={t('inventory.public_price')} hint={t('inventory.public_price_hint')}>
            {(control) => (
              <Input
                {...control}
                inputMode="decimal"
                value={publicPrice}
                onChange={(e) => setPublicPrice(e.target.value)}
                placeholder={t('inventory.public_price_optional')}
              />
            )}
          </Field>
          <Field label={t('inventory.shelf')} hint={t('inventory.shelf_receive_hint')}>
            {(control) => (
              <>
                <Input
                  {...control}
                  className="tabular-nums"
                  value={recvShelf}
                  onChange={(e) => setRecvShelf(e.target.value.toUpperCase())}
                  placeholder={t('inventory.shelf_placeholder')}
                  maxLength={10}
                  disabled={noShelf}
                />
                {/* THE BYPASS IS A BOX, NOT A BLANK. Required with no way past is a field people
                    type «X» into; required with a ticked bypass leaves a row that says «بلا مكان»
                    on the list, which is a number somebody can chase. */}
                <label className="mt-1 flex min-h-11 cursor-pointer items-center gap-2 text-xs text-ink-muted">
                  <input
                    type="checkbox"
                    checked={noShelf}
                    onChange={(e) => {
                      setNoShelf(e.target.checked);
                      if (e.target.checked) setRecvShelf('');
                    }}
                  />
                  <span className="flex min-h-11 items-center">{t('inventory.no_shelf_yet')}</span>
                </label>
              </>
            )}
          </Field>
        </div>

        {/* Supplier (optional) */}
        <div className="space-y-1.5">
          <Label>{t('inventory.supplier')}</Label>
          {addingSupplier ? (
            <div className="flex items-end gap-2">
              <Input
                value={newSupplier}
                onChange={(e) => setNewSupplier(e.target.value)}
                placeholder={t('inventory.supplier_name')}
                aria-label={t('inventory.supplier_name')}
                autoFocus
              />
              <Button
                type="button"
                size="sm"
                onClick={() => newSupplier.trim() && addSupplierMut.mutate()}
                disabled={addSupplierMut.isPending}
              >
                {t('users.create')}
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => setAddingSupplier(false)}
              >
                {t('users.cancel')}
              </Button>
            </div>
          ) : (
            <div className="flex items-center gap-2">
              <Select
                className="flex-1"
                value={supplierId}
                onChange={(e) => setSupplierId(e.target.value)}
              >
                <option value="">{t('inventory.no_supplier')}</option>
                {suppliers.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </Select>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-11"
                onClick={() => setAddingSupplier(true)}
              >
                {t('inventory.add_supplier')}
              </Button>
            </div>
          )}
        </div>

        {/* THE ACTIONS STAY AT THE PANEL'S EDGE, NOT AT THE END OF THE SCROLLED BODY. The panel's
            own composition keeps the title and the actions put while the body moves, and on this
            dialog the actions were the last thing in the body: at 390 the dialog opens with its
            submit below the fold and the fade at the content edge reads as the end of the form,
            so the last step had to be discovered. Sticky, with the panel's own surface behind it. */}
        <div
          data-dialog-actions
          className="sticky bottom-0 z-10 -mx-6 -mb-6 flex flex-col-reverse gap-2 border-t border-border bg-panel px-6 pb-6 pt-4 sm:flex-row sm:justify-end"
        >
          <Button type="button" variant="outline" onClick={onClose}>
            {t('users.cancel')}
          </Button>
          {/* THE SENTENCE BELONGS TO THE BUTTON IT EXPLAINS, so it is inside the primary's own
              column: under the disabled submit and above «إلغاء» at phone width, and under the
              submit at desktop - never a caption for the pair. A reason that sits furthest from
              the control it explains is a reason a person has to match up. */}
          <div className="flex flex-col gap-1">
            <Button
              type="submit"
              disabled={!ready || !batchNumber.trim() || !expiry || receiveMut.isPending}
            >
              {t('inventory.receive')}
            </Button>
            {(!ready || !batchNumber.trim() || !expiry) && (
              <p className="text-xs text-ink-muted" role="status">
                {t('inventory.receive_needs').replace(
                  '{fields}',
                  [
                    !med && t('inventory.medication'),
                    !batchNumber.trim() && t('inventory.batch_number'),
                    !expiry && t('inventory.expiry'),
                    !(Number(quantity) > 0) && t('inventory.quantity'),
                    (price === '' || !Number.isFinite(Number(price))) &&
                      t('inventory.purchase_price'),
                    // The shelf gates the submit now, so it belongs in the sentence that says what
                    // would enable it - a required field missing from the reason is a field the
                    // reader has to find by trial.
                    recvShelf.trim() === '' && !noShelf && t('inventory.shelf'),
                  ]
                    .filter(Boolean)
                    .join('، '),
                )}
              </p>
            )}
          </div>
        </div>
      </form>

      <ConfirmDialog
        open={pendingReplace !== null}
        onClose={() => setPendingReplace(null)}
        onConfirm={() => {
          // CONFIRMED REPLACEMENT. The confirmation promised the medicine would be replaced, so the
          // facts that belonged to the old one go with it - a receipt recorded against the previous
          // medicine's batch and expiry is stock moved onto the wrong lot.
          if (pendingReplace) applyParsed(pendingReplace, { replaceMedicine: true });
          setPendingReplace(null);
        }}
        title={t('inventory.scan_replace_title')}
        message={t('inventory.scan_replace_body')
          .replace(
            '{new}',
            pendingReplace?.medication?.trade_name_ar ??
              pendingReplace?.medication?.trade_name ??
              '',
          )
          .replace('{current}', med?.trade_name_ar ?? med?.trade_name ?? '')}
        confirmLabel={t('inventory.scan_replace_confirm')}
        cancelLabel={t('users.cancel')}
      />
    </Modal>
  );
}

// ------------------------------ expiry alerts (P2-M4) ------------------------------

const SEV_TONE: Record<string, 'danger' | 'warning'> = {
  danger: 'danger',
  critical: 'danger',
  warning: 'warning',
};

/**
 * HOW LONG, IN WORDS. `days_left` is a signed integer and the tab printed it raw: «-19» in a column
 * headed «الأيام المتبقية», which reads as "remaining minus nineteen" and makes the reader work out
 * that the batch is nineteen days late. On the screen whose purpose is "this is late and here is how
 * late", that arithmetic is the defect. Zero is its own sentence because "باقي 0 يوم" is not how a
 * person says it.
 */
function daysLeftText(days: number): string {
  if (days < 0) return t('inventory.overdue_days').replace('{n}', fmt(String(Math.abs(days))));
  if (days === 0) return t('inventory.expires_today');
  return t('inventory.days_remaining').replace('{n}', fmt(String(days)));
}

function ExpiryAlertsTab({
  branchId,
  canAdjust,
  canAddShortage,
  canSeeCost,
  currencyCode,
  windowKey,
  onClearWindow,
}: {
  branchId: string;
  canAdjust: boolean;
  canAddShortage: boolean;
  canSeeCost: boolean;
  currencyCode: string;
  /** Which half of the expiry job this arrival asked for, if either. */
  windowKey: 'expired' | 'expiring' | null;
  onClearWindow: () => void;
}) {
  const qc = useQueryClient();
  const alertsQuery = useQuery({
    queryKey: ['expiry-alerts', branchId],
    queryFn: () => getExpiryAlerts(branchId),
    enabled: !!branchId,
  });
  const [confirmSweep, setConfirmSweep] = useState(false);
  const sweep = useMutation({
    // The POST answers 202 with a run id; the count arrives when the run reaches a terminal state,
    // so the screen waits for the answer instead of inventing one from a response that has none.
    mutationFn: async () => {
      const started = await runExpirySweep();
      return awaitExpirySweep(started.run_id);
    },
    onSuccess: (run) => {
      qc.invalidateQueries({ queryKey: ['expiry-alerts', branchId] });
      qc.invalidateQueries({ queryKey: ['inventory', branchId] });
      qc.invalidateQueries({ queryKey: ['batches', branchId] });
      qc.invalidateQueries({ queryKey: ['batch-report', branchId] });
      qc.invalidateQueries({ queryKey: ['drift', branchId] });
      if (run.state === 'finished') {
        toast.success(`${t('inventory.swept_ok')} (${run.swept ?? 0})`);
      } else {
        // "interrupted" is an answer, not a failure: the run stopped being driven. Saying so is
        // better than a spinner that never resolves or a success for work nobody finished.
        toast.error(t('inventory.swept_interrupted'));
      }
    },
    onError: onErr,
  });

  if (alertsQuery.isLoading) {
    return (
      <div className="flex justify-center py-8">
        <Spinner />
      </div>
    );
  }
  const data = alertsQuery.data;
  if (!data) return null;
  // One window shows one job. 'expiring' is every bucket that has not expired yet,
  // because "within three months" is the union of the 30/60/90 buckets and the
  // number on the tile is the count of exactly that union.
  const visibleBuckets = visibleAlertBuckets(windowKey);
  // THE COUNT THE EMPTY STATE TESTS IS THE WINDOW'S OWN. It used `data.totals.count`, the branch's
  // total across every bucket, so selecting «منتهي» on a day when nothing had expired but something
  // expires in thirty days drew an empty tab: the total was not zero, so the map ran and every
  // visible bucket was empty. A window with nothing in it has to say so.
  const windowCount = windowAlertCount(data.buckets, windowKey);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-ink-muted">
          {t('inventory.expiry_as_of')}:{' '}
          <Ltr>
            <span className="tabular-nums">{data.as_of}</span>
          </Ltr>
        </p>
        {/* THE TAB STATES ITS COUNTING RULE. The batches tab next door counts batches whose STATUS is
            expired, and this card counted batches that are past date AND still active - two populations
            under one word, so two people comparing the tabs disagreed and both were reading the same
            screen. The populations are now the same set (past date, swept or not) and the rule is
            written down anyway, because the next person to change the query will need it. */}
        <p className="basis-full text-xs text-ink-muted">
          {t('inventory.expiry_rule')}
          {canSeeCost ? ` ${t('inventory.rule_value_at_cost')}` : ''}
        </p>
        {/* WHEN THE SWEEP LAST RAN, FOR EVERYONE WHO READS THE NUMBER IT MOVES. This line used to
            sit inside `canAdjust`, beside the button that runs the sweep, so only a user who could
            press the button could see when the cadence last ran - and the person who notices a
            stock figure drop is usually the cashier, who cannot press it. A quantity that falls
            with no visible cause is reported as a bug or, worse, not reported: the whole point of
            the line is that a number dropping at a time nobody chose reads as the product working.
            The button stays behind the permission; the fact does not. With no record it says so. */}
        <div className="flex items-center gap-3">
          <span className="text-xs text-ink-muted">
            {data.last_sweep_at
              ? t('inventory.last_sweep').replace('{date}', formatDate(data.last_sweep_at))
              : t('inventory.no_sweep_record')}
          </span>
          {canAdjust && (
            <>
              <Button
                variant="outline"
                size="sm"
                onClick={() => setConfirmSweep(true)}
                disabled={sweep.isPending}
              >
                {t('inventory.run_sweep')}
              </Button>
              <ConfirmDialog
                data-dialog-inventory-expiry-sweep
                open={confirmSweep}
                onClose={() => setConfirmSweep(false)}
                onConfirm={() => {
                  sweep.mutate();
                  setConfirmSweep(false);
                }}
                pending={sweep.isPending}
                title={t('inventory.run_sweep')}
                message={t('confirm.expiry_sweep.body')}
                confirmLabel={t('inventory.run_sweep')}
                cancelLabel={t('users.cancel')}
              />
            </>
          )}
        </div>
      </div>

      {windowKey !== null && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-ink-muted">
            {t(windowKey === 'expired' ? 'inventory.window_expired' : 'inventory.window_expiring')}:{' '}
            <span className="tabular-nums text-ink">{windowCount}</span>
          </span>
          <button type="button" onClick={onClearWindow} className="text-primary-600 underline">
            {t('inventory.window_show_all')}
          </button>
        </div>
      )}

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {visibleBuckets.map((key) => {
          const bucket = data.buckets[key];
          return (
            <Card key={key}>
              <CardContent className="space-y-2 pt-5">
                <div className="text-xs text-ink-muted">{t(`inventory.bucket_${key}`)}</div>
                <div className="text-2xl font-semibold tabular-nums text-ink">{bucket.count}</div>
                {/* A BADGE IS A CLAIM THAT THERE IS SOMETHING HERE, and a zero in the attention
                    colour says "look" and then shows nothing. Same rule as the home counters: at
                    zero the tile states the count and stops. The value line goes with it - a
                    currency amount of 0.00 beside an empty bucket is a second claim about nothing. */}
                {bucket.count > 0 && (
                  <>
                    {/* A PILL STATING A STATE HAS TO SAY IT IS A STATE. «حرج» beside a date window and a money
                       value reads as a third figure; the word is the bucket's severity, and the label in front of
                       it is what makes that reachable without a legend.
                       THIS WAS WRITTEN AS A BARE BLOCK COMMENT INSIDE A FRAGMENT, so JSX rendered the
                       sentence as text in all four window cards at both widths and both themes: a
                       developer's note printed on a pharmacist's screen, where the card's own facts should be. */}
                    <div className="flex items-center gap-1">
                      <span className="text-xs text-ink-muted">{t('inventory.status')}:</span>
                      <Badge tone={SEV_TONE[bucket.severity] ?? 'neutral'} className="text-sm">
                        {t(`inventory.severity_${bucket.severity}`)}
                      </Badge>
                    </div>
                    {canSeeCost && (
                      <div className="text-xs text-ink-muted">
                        {t('inventory.value')}:{' '}
                        <span className="tabular-nums">
                          {formatMoney(bucket.total_value, currencyCode)}
                        </span>
                      </div>
                    )}
                  </>
                )}
              </CardContent>
            </Card>
          );
        })}
      </div>

      {windowCount === 0 ? (
        <p className="py-6 text-center text-sm text-ink-muted">{t('inventory.no_alerts')}</p>
      ) : (
        visibleBuckets.map((key) => {
          const bucket = data.buckets[key];
          if (bucket.count === 0) return null;
          return (
            <Card key={key}>
              <CardContent className="pt-6">
                <div className="mb-3 flex items-center gap-2">
                  <h2 className="text-sm font-semibold text-ink">{t(`inventory.bucket_${key}`)}</h2>
                  <Badge tone={SEV_TONE[bucket.severity] ?? 'neutral'}>{bucket.count}</Badge>
                </div>
                {/* THE ROW'S ONLY ACT WAS OFF THE SCREEN. At 390 the seven-column
                    table pushed «أضف للنواقص» to x -113, outside the viewport, on
                    the one screen where a person is dealing with a batch that is
                    already past its date. The stock tab answered 390 with cards and
                    this tab kept the table. Below sm the row is a card and carries
                    every fact the table carried. */}
                <table className="hidden w-full text-sm sm:table">
                  <thead>
                    <tr className="border-b border-border text-xs text-ink-muted">
                      <th className="p-2 text-start">{t('inventory.medication')}</th>
                      <th className="p-2 text-start">{t('inventory.batch_number')}</th>
                      <th className="p-2 text-start">{t('inventory.expiry')}</th>
                      <th className="p-2 text-start">{t('inventory.time_to_expiry')}</th>
                      <th className="p-2 text-start">{t('inventory.quantity')}</th>
                      {canSeeCost && <th className="p-2 text-start">{t('inventory.value')}</th>}
                      {/* The batch rows carry a button in this column and the
                          head had nothing over it: six headings, seven cells.
                          Found by check-table-shape.mjs, the check written for
                          the catalogue's stray spacer heading. */}
                      <th className="p-2 text-start">{t('catalog.actions')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {bucket.batches.map((b) => (
                      <tr key={b.batch_id} className="border-b border-border/60">
                        <td className="p-2 font-medium text-ink">
                          {b.trade_name_ar ?? b.trade_name}
                        </td>
                        <td className="p-2 font-mono text-ink-muted">
                          <Ltr>{b.batch_number}</Ltr>
                          {/* WHICH OF THESE IS STILL ON THE SHELF. This tab counts past-date batches
                              whether or not the sweep ran, so the row has to say which ones somebody
                              has already pulled and which are still physically there - the difference
                              between stock to destroy and stock to remove. The drawer says it in
                              these words; the row says the same words. */}
                          <Badge
                            tone={b.status === 'active' ? 'neutral' : 'warning'}
                            className="ms-2 whitespace-nowrap"
                          >
                            {b.status === 'active'
                              ? t('inventory.on_shelf')
                              : t('inventory.pulled')}
                          </Badge>
                        </td>
                        <td className="p-2 tabular-nums text-ink-muted">
                          {/* THE DATE READS AS THE API WROTE IT. The batch number beside it was
                              already wrapped in Ltr and the date was not, so the same ISO string
                              rendered as 2026-11-30 in the batches drawer and as 30-11-2026 here -
                              two shapes for one fact on one screen, and the second only correct by
                              the accident of bidi reordering. Same rule as the signed number two
                              cells below: a value that must read as written gets Ltr. */}
                          <Ltr>{formatDate(b.expiry_date)}</Ltr>
                        </td>
                        {/* A VALUE NEVER BREAKS INSIDE ITSELF, and a sign is part of the value.
                            The string is "-45" and it renders "45-" in an RTL cell: the bidi
                            algorithm moves the minus to the end, where it reads as a range or a
                            stray hyphen. Ltr is the system's own answer for a number that must
                            read as written. */}
                        {/* A NEGATIVE NUMBER WHERE A PHRASE BELONGS. «-19» makes a pharmacist do
                            arithmetic on the one screen whose whole purpose is "this is late, and
                            here is how late". The value says it in words; the tone carries the rest. */}
                        <td className="p-2 text-ink-muted">{daysLeftText(b.days_left)}</td>
                        <td className="p-2 tabular-nums text-ink">{fmt(b.quantity)}</td>
                        {/* THE VALUE NAMES ITS BASIS AND CARRIES ITS CURRENCY. The figure is
                            SUM(quantity * purchase_price) - a cost, not a selling value - and the
                            tab printed it bare while the list printed ج.م beside every price. */}
                        {canSeeCost && (
                          <td className="whitespace-nowrap p-2 tabular-nums text-ink">
                            {formatMoney(b.value, currencyCode)}
                          </td>
                        )}
                        <td className="p-2">
                          {/* THE SAME GATE AS THE STOCK TABLE. This button had none, so a viewer
                              who cannot add to the shortage list was offered the act and the API
                              refused it - a control that fails, drawn. `canAddShortage` is the
                              server's own rule: `inventory.edit` OR `sales.create`. */}
                          {canAddShortage && (
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={async () => {
                                try {
                                  await createShortage({
                                    branchId,
                                    kind: 'pharmacy',
                                    source: 'manual',
                                    medicationId: b.medication_id,
                                    notes: `${t('shortages.from_expiry')} ${b.expiry_date}`,
                                  });
                                  toast.success(t('shortages.added'));
                                } catch (e) {
                                  onErr(e);
                                }
                              }}
                            >
                              {t('shortages.add_to_list')}
                            </Button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>

                <ul className="space-y-2 sm:hidden">
                  {bucket.batches.map((b) => (
                    <li key={b.batch_id} className="rounded-md border border-border/60 p-3 text-sm">
                      <div className="flex items-start justify-between gap-2">
                        <span className="font-medium text-ink">
                          {b.trade_name_ar ?? b.trade_name}
                        </span>
                        <span className="flex items-center gap-2">
                          <span className="font-mono text-xs text-ink-muted">
                            <Ltr>{b.batch_number}</Ltr>
                          </span>
                          {/* A CHIP THAT BREAKS READS AS TWO FACTS. «على الرف» wrapped to «على» over
                              «الرف» on a card whose name was long; the chip must read at a glance, so
                              it never wraps and the name beside it is the thing that gives way. */}
                          <Badge
                            tone={b.status === 'active' ? 'neutral' : 'warning'}
                            className="whitespace-nowrap"
                          >
                            {b.status === 'active'
                              ? t('inventory.on_shelf')
                              : t('inventory.pulled')}
                          </Badge>
                        </span>
                      </div>
                      <dl className="mt-2 grid grid-cols-3 gap-2 text-xs text-ink-muted">
                        <div>
                          <dt>{t('inventory.expiry')}</dt>
                          <dd className="tabular-nums text-ink">
                            <Ltr>{formatDate(b.expiry_date)}</Ltr>
                          </dd>
                        </div>
                        <div>
                          <dt>{t('inventory.time_to_expiry')}</dt>
                          <dd className="text-ink">{daysLeftText(b.days_left)}</dd>
                        </div>
                        <div>
                          <dt>{t('inventory.quantity')}</dt>
                          <dd className="tabular-nums text-ink">{fmt(b.quantity)}</dd>
                        </div>
                      </dl>
                      {canSeeCost && (
                        <div className="mt-2 text-xs text-ink-muted">
                          {t('inventory.value')}:{' '}
                          <span className="tabular-nums text-ink">
                            {formatMoney(b.value, currencyCode)}
                          </span>
                        </div>
                      )}
                      {canAddShortage && (
                        <Button
                          size="sm"
                          variant="ghost"
                          className="mt-2 w-full min-h-11"
                          onClick={async () => {
                            try {
                              await createShortage({
                                branchId,
                                medicationId: b.medication_id,
                                kind: 'pharmacy',
                                source: 'manual',
                                notes: `${t('shortages.from_expiry')} ${b.expiry_date}`,
                              });
                              toast.success(t('shortages.added'));
                            } catch (e) {
                              onErr(e);
                            }
                          }}
                        >
                          {t('shortages.add_to_list')}
                        </Button>
                      )}
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          );
        })
      )}
    </div>
  );
}

// ------------------------------ batch report (P2-M4) ------------------------------

const REPORT_STATUSES: BatchStatus[] = ['active', 'quarantined', 'expired', 'recalled', 'depleted'];

function BatchReportTab({
  branchId,
  canSeeCost,
  currencyCode,
}: {
  branchId: string;
  canSeeCost: boolean;
  currencyCode: string;
}) {
  const reportQuery = useQuery({
    queryKey: ['batch-report', branchId],
    queryFn: () => getBatchReport(branchId),
    enabled: !!branchId,
  });
  if (reportQuery.isLoading) {
    return (
      <div className="flex justify-center py-8">
        <Spinner />
      </div>
    );
  }
  // AN ERROR IS NOT AN EMPTY TAB. This returned `null` whenever the report had no data, so a
  // failed request and a branch with nothing to report rendered the same thing: the tab strip and
  // then blank space. Measured on the Batches tab: tables 0, rows 0, page text ending at the strip.
  // A pharmacist reads that as "I have no batches", which is a different and much worse fact than
  // "the report did not load". The tab now says which, and offers the retry.
  if (reportQuery.isError) {
    return (
      <div className="flex flex-col items-center gap-3 py-8">
        {/* THE TAB'S FAILED READ KEEPS THE PAGE'S NAME. A tab renders inside whatever the shell
            gives it, and the shell guarantees nothing about headings, so this return carries its
            own rather than assuming the strip above it has one. */}
        <h1 className="text-2xl font-bold text-ink">{t('inventory.title')}</h1>
        <p className="text-sm text-danger" role="alert">
          {formatApiErrorMessage(reportQuery.error)}
        </p>
        <Button variant="outline" className="h-11" onClick={() => void reportQuery.refetch()}>
          {t('common.retry')}
        </Button>
      </div>
    );
  }
  const data = reportQuery.data;
  if (!data) {
    return (
      <p className="py-8 text-center text-sm text-ink-muted" role="status">
        {t('inventory.report_empty')}
      </p>
    );
  }

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        {canSeeCost && (
          <KpiCard
            label={t('inventory.sellable_value')}
            value={formatMoney(data.sellable_value, currencyCode)}
            tone="success"
          />
        )}
        {/* THE CARD NAMED ONE BUCKET AND REPORTED THREE. The API's locked_value is
            quarantined + expired + recalled (inventory_service._LOCKED_STATUSES), and the
            label said «محجوز» - quarantined - while the table three lines below showed the
            quarantined row at 0.00 and the 465.00 belonging to the expired row. A reader had
            two numbers for one word. The label now says what it sums, and the card states
            the sum it is made of. */}
        {canSeeCost && (
          <KpiCard
            label={t('inventory.locked_value')}
            value={formatMoney(data.locked_value, currencyCode)}
            tone="danger"
            sub={t('inventory.locked_value_sub')}
          />
        )}
        <KpiCard
          label={t('inventory.total_batches')}
          value={String(data.totals?.batch_count ?? 0)}
          tone="neutral"
        />
      </div>
      {/* A TOTAL WITH NO SCOPE IS A NUMBER YOU CANNOT USE. These figures cover every batch in
          the branch for every drug, not the drug whose row was open. */}
      <p className="-mt-3 text-xs text-ink-muted">{t('inventory.report_scope')}</p>
      <p className="-mt-3 text-xs text-ink-muted">
        {t('inventory.batches_rule')}
        {canSeeCost ? ` ${t('inventory.rule_value_at_cost')}` : ''}
      </p>

      <Card>
        <CardContent className="pt-6">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-xs text-ink-muted">
                <th className="p-2 text-start">{t('inventory.report_status')}</th>
                <th className="p-2 text-start">{t('inventory.report_count')}</th>
                <th className="p-2 text-start">{t('inventory.report_qty')}</th>
                {canSeeCost && (
                  <th className="p-2 text-start">
                    {t('inventory.report_value')} ({currencySymbol(currencyCode)})
                  </th>
                )}
              </tr>
            </thead>
            <tbody>
              {REPORT_STATUSES.map((s) => {
                const row = data.by_status[s];
                return (
                  <tr key={s} className="border-b border-border/60">
                    <td className="p-2">
                      <Badge tone={STATUS_TONE[s] ?? 'neutral'}>{statusLabel(s)}</Badge>
                    </td>
                    <td className="p-2 tabular-nums text-ink">{row.count}</td>
                    <td className="p-2 tabular-nums text-ink">{fmt(row.total_quantity)}</td>
                    {canSeeCost && (
                      <td className="p-2 tabular-nums text-ink">{formatAmount(row.total_value)}</td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </CardContent>
      </Card>
    </div>
  );
}

function KpiCard({
  label,
  value,
  tone,
  sub,
}: {
  label: string;
  value: string;
  tone: 'success' | 'danger' | 'neutral';
  /** What the number is made of, when it is a sum of things the reader can see separately
   *  further down the same screen. A card that shows a total and no composition asks the
   *  reader to trust arithmetic they cannot check. */
  sub?: string;
}) {
  const color =
    tone === 'success' ? 'text-success-ink' : tone === 'danger' ? 'text-danger' : 'text-ink';
  return (
    <Card>
      <CardContent className="space-y-1 pt-5">
        <div className="text-xs text-ink-muted">{label}</div>
        <div className={'text-2xl font-semibold tabular-nums ' + color}>{value}</div>
        {sub && <div className="text-xs text-ink-faint">{sub}</div>}
      </CardContent>
    </Card>
  );
}

/**
 * The three things a stock row can do, drawn once and placed twice: in its own cell on a wide
 * screen, and under the drug name on a phone where a table has no room for a fourth column.
 */
function InventoryRowActions({
  canEdit,
  canAddShortage,
  onSettings,
  onAddShortage,
  onBatches,
  phone = false,
}: {
  row: InventoryRow;
  canEdit: boolean;
  canAddShortage: boolean;
  onSettings: () => void;
  onAddShortage: () => void | Promise<void>;
  onBatches: () => void;
  /** Phone placement: three text actions in one line, so they read as one group on one record.
   *  Buttons of mixed weight wrapping onto separate lines read as three unrelated things. */
  phone?: boolean;
}) {
  if (phone) {
    // ONE PRIMARY ACTION PLUS A MENU, ruled on the measurement rather than on a preference:
    // three pills wrapped their own labels to two lines, and the row cost 136px - about 5,400px
    // of extra scroll across 87 rows. The labels are right and the space is wrong, so the labels
    // stay whole and the CONTROL changes shape. A label that cannot fit its control is a control
    // that is the wrong shape; wrapping it is what turned a 62px problem into a 5,400px one.
    //
    // The primary is the act the person in front of this list reaches for: for an editor the
    // row's own settings, because that is the write this list exists to support; for a reader
    // the batches, because it is the only act they have and the one that explains the numbers.
    // One primary per state, chosen by what the state offers, never by permission alone.
    // THE BATCH SHEET GETS A HOOK, BECAUSE IT IS THE ONLY WAY INTO THE TRACE PANEL AND A MENU IS A
    // BLIND SPOT FOR EVERY CAPTURE. The harness driver clicks one selector; a state that has to open a
    // menu and then click the item it reveals cannot be written, so the panel behind this item could
    // never be photographed. The hook says which action this is, not where it is drawn.
    const primary: { label: string; onClick: () => void; hook?: string } = canEdit
      ? { label: t('inventory.stock_settings'), onClick: onSettings }
      : { label: t('inventory.view_batches'), onClick: onBatches, hook: 'data-inv-batches-open' };
    const rest: { label: string; onClick: () => void; hook?: string }[] = [];
    // THE SHORTAGE ITEM ASKS THE SERVER'S QUESTION, NOT `canEdit`. `POST /shortages` accepts
    // `inventory.edit` OR `sales.create`, so a cashier who may add to the list was not shown the
    // act on this path while the expiry tab showed it to everyone. One predicate for both.
    if (canAddShortage) {
      rest.push({ label: t('shortages.add_to_list'), onClick: () => void onAddShortage() });
    }
    if (canEdit) {
      rest.push({
        label: t('inventory.view_batches'),
        onClick: onBatches,
        hook: 'data-inv-batches-open',
      });
    }
    return (
      <span className="flex items-center gap-2">
        {/* 44 AT THE PHONE. The owner's floor is a finger's, and these two are the only controls on
            a row a thumb has to hit; at `size="sm"` they measured 36. The desktop composition keeps
            36 because a mouse is not a finger and the row height there was measured against a
            5,400px scroll cost. */}
        <Button
          size="sm"
          variant="outline"
          className="min-h-11"
          onClick={primary.onClick}
          {...(primary.hook ? { 'data-inv-batches-open': '' } : {})}
        >
          {primary.label}
        </Button>
        {rest.length > 0 && (
          <Popover
            label={t('common.more')}
            role="menu"
            align="end"
            trigger={
              <Button size="sm" variant="ghost" className="min-h-11">
                {t('common.more')}
              </Button>
            }
          >
            <div className="flex min-w-48 flex-col items-stretch">
              {rest.map((it) => (
                <button
                  key={it.label}
                  type="button"
                  role="menuitem"
                  onClick={it.onClick}
                  {...(it.hook ? { 'data-inv-batches-open': '' } : {})}
                  className="min-h-11 whitespace-nowrap rounded-[var(--radius-sm)] px-3 py-2 text-start text-sm text-ink hover:bg-surface-2"
                >
                  {it.label}
                </button>
              ))}
            </div>
          </Popover>
        )}
      </span>
    );
  }
  return (
    <div className="flex flex-wrap items-center justify-end gap-1">
      {/* THE FLOOR IS SCOPE D BY THE POINTER, NOT BY THE WIDTH. «a mouse is the pointer at 1440» was a
          reason about a device, and a 1440 window on a touch laptop or a landscape tablet has a thumb
          on it. min-h-11 everywhere, and the 36 the desktop row was measured at only where the pointer
          is fine - so the reason becomes a rule the browser can check instead of a claim about who is
          sitting there. */}
      {canEdit && (
        <Button
          size="sm"
          variant="outline"
          className="min-h-11 precise:min-h-9"
          onClick={onSettings}
        >
          {t('inventory.stock_settings')}
        </Button>
      )}
      {canEdit && (
        <Button
          size="sm"
          variant="ghost"
          className="min-h-11 precise:min-h-9"
          onClick={() => void onAddShortage()}
        >
          {t('shortages.add_to_list')}
        </Button>
      )}
      {/* THE SAME HOOK ON THE COMPOSITION THAT DRAWS AT THE WIDER ARMS. The row has two action
          compositions - a menu above the fold and this flat one - and a hook on one of them is a hook a
          state finds at some widths and not others. */}
      <Button
        size="sm"
        variant="ghost"
        className="min-h-11 precise:min-h-9"
        onClick={onBatches}
        data-inv-batches-open=""
      >
        {t('inventory.view_batches')}
      </Button>
    </div>
  );
}

/**
 * WHERE THE SOLD UNITS WENT.
 *
 * A recall notice names a LOT, not an internal id, and one lot can arrive in two deliveries - so the
 * answer lists the batches it resolved before it lists the receipts. The header states the fact about
 * people that the record actually supports: a walk-in sale carries no customer, so the panel counts the
 * receipts that cannot name anyone rather than drawing an empty column and letting the reader conclude
 * the screen is broken.
 */
export function BatchTracePanel({
  branchId,
  lotNumber,
  onClose,
}: {
  branchId: string;
  lotNumber: string;
  onClose: () => void;
}) {
  const trace = useQuery({
    queryKey: ['lot-trace', branchId, lotNumber],
    queryFn: () => traceLot(branchId, lotNumber),
    retry: false,
  });
  const data = trace.data;
  return (
    // THE LOT NUMBER IS ONE TOKEN. As a plain string the title broke after the hyphen at 390
    // («LOT-» / «2291»), and the harness's own bidi check caught it: the token's x positions jump from
    // 114 to 309 with `sameLine: false`. An identifier split in half is two identifiers.
    <Modal
      data-dialog-inventory-lot-trace
      open
      onClose={onClose}
      title={
        <>
          {t('inventory.trace_title')}{' '}
          {/* THE SEPARATOR TRAVELS WITH THE VALUE, the way a unit travels with its money. With only the
              number wrapped, the dash stayed behind at the end of the previous line at 390 and read as a
              broken dash; the pair now moves as one. */}
          <span className="whitespace-nowrap">
            — <Ltr>{lotNumber}</Ltr>
          </span>
        </>
      }
    >
      {trace.isPending && <p className="p-2 text-sm text-ink-muted">{t('common.loading')}</p>}
      {trace.isError && (
        <p className="p-2 text-sm font-medium text-danger-ink" role="alert">
          {t('inventory.trace_none')}
        </p>
      )}
      {data &&
        (() => {
          // THE PANEL'S PAYLOAD, DECIDED ONCE. LotTrace declares `totals`, `batches` and `invoices` as always
          // present, so these are not guards against records the panel expects to be missing: they are the one
          // place that decides what the panel says when the server leaves a field out anyway - an older API on
          // a pharmacy's own server omits the counts, and a trace with no receipts reads «هذه التشغيلة لم تُبع
          // منها أي وحدة بعد», which is the true sentence for a lot nothing was sold from. Destructured into
          // locals so the decision is visible here rather than buried in five chains, and so check:nested-reads
          // has nothing to count in this panel.
          const { invoices: traceInvoiceCount, walk_in: traceWalkInCount } = data.totals ?? {
            invoices: 0,
            walk_in: 0,
          };
          const traceBatches = data.batches ?? [];
          const traceInvoices = data.invoices ?? [];
          return (
            <div className="space-y-3" data-inv-trace-panel="">
              <p className="text-sm text-ink" data-inv-trace-header="">
                {traceWalkInCount > 0
                  ? t('inventory.trace_header', {
                      invoices: String(traceInvoiceCount),
                      walk_in: String(traceWalkInCount),
                    })
                  : t('inventory.trace_header_all_named', {
                      invoices: String(traceInvoiceCount),
                    })}
              </p>
              {traceBatches.length > 1 && (
                <div>
                  <h3 className="mb-1 text-xs font-semibold text-ink-muted">
                    {t('inventory.trace_batches')}
                  </h3>
                  <ul className="space-y-1" data-inv-trace-batches="">
                    {traceBatches.map((b) => (
                      <li key={b.id} className="flex items-center justify-between gap-2 text-sm">
                        <Ltr className="font-mono">{b.batch_number}</Ltr>
                        <span className="text-ink-muted">
                          {b.expiry_date ? formatDate(b.expiry_date) : '—'} ·{' '}
                          {statusLabel(b.status)} · {fmt(b.on_hand)}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {traceInvoices.length === 0 ? (
                <p className="text-sm text-ink-muted">{t('inventory.trace_none_sales')}</p>
              ) : (
                <ul className="space-y-2" data-inv-trace-invoices="">
                  {traceInvoices.map((i) => (
                    <li
                      key={i.invoice_id}
                      data-inv-trace-invoice=""
                      className="rounded-[var(--radius-md)] border border-border p-2 text-sm"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <Ltr className="font-mono">{i.invoice_number}</Ltr>
                        <span className="tabular-nums text-ink-muted">
                          {formatDateTime(i.sold_at)}
                        </span>
                      </div>
                      <div className="mt-1 flex items-center justify-between gap-2">
                        <span className="text-ink">
                          {i.customer_name ?? t('inventory.trace_walk_in')}
                        </span>
                        <span className="tabular-nums text-ink">
                          {t('inventory.trace_qty')} {fmt(i.quantity)}
                        </span>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          );
        })()}
      {/* THE PANEL'S WAY OUT IS VISIBLE, NOT ONLY ESCAPE AND THE BACKDROP. check:dialog-reach refused
        two rows here rather than scoring a panel with nothing to press - "the panel has no control and no
        declared action bar" - and it was right: a pharmacist who opens a lot trace at 320 had Escape and
        a tap outside, neither of which is a control anyone can see. This is the action, declared where the
        gate looks for it, so the row is judged rather than refused. */}
      <div data-dialog-actions className="flex justify-end border-t border-border pt-3">
        <Button type="button" variant="outline" onClick={onClose}>
          {t('common.close')}
        </Button>
      </div>
    </Modal>
  );
}
