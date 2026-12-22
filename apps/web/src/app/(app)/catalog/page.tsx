'use client';

import {
  Button,
  Card,
  CardContent,
  Input,
  Label,
  PageHeader,
  QueryState,
  SearchField,
  Select,
} from '@pharmaos/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useRef, useState } from 'react';

import { CatalogGrid } from '@/components/catalog-grid';
import { CatalogImportModal } from '@/components/catalog-import-modal';
import { BranchReadFailedInline } from '@/components/branch-read-failed';
import { counted, ITEMS, RESULTS } from '@/lib/arabic-count';
import { MedicationEditor } from '@/components/medication-editor';
import { QueryError } from '@/components/query-error';
import {
  apiFetch,
  apiFetchWithMeta,
  catalogExportUrl,
  listInventoryBranches,
  listUnits,
  type ApiMeta,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { formatCount } from '@/lib/format';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { toast } from '@/lib/toast-store';
import { useSelectedBranch } from '@/lib/use-selected-branch';

interface Med {
  id: string;
  trade_name: string;
  trade_name_ar: string | null;
  scientific_name: string | null;
  // WHERE THIS ROW CAME FROM, ALREADY IN THE RESPONSE. The list endpoint has returned `provenance`
  // since it was written - "imported", "imported_record_cleared" or "manual", derived from
  // import_job_id and source_row - and this screen ignored it while the app did not even type it.
  // A pharmacist asking "where did this come from" is asking about the row they are looking at.
  provenance?: 'imported' | 'imported_record_cleared' | 'manual' | null;
  manufacturer: string | null;
  requires_prescription: boolean;
  controlled_substance: boolean;
  /**
   * Not sent by GET /catalog/medications today: the handler selects Medication
   * columns only (apps/api/src/pharmaos_api/services/catalog_service.py,
   * _base_query), and the single-medication route is the one that joins
   * packaging and barcodes. They are optional here so the column appears the
   * day the list response carries them, and never renders empty until then -
   * a column nothing fills looks like a capability and is a hole.
   */
  primary_barcode?: string | null;
  on_hand?: string | null;
  /**
   * Zero on hand is two facts: received and sold out, or never received into this branch at all.
   * The list response carries both flags; they are optional here so a response that predates them
   * renders as it did rather than inventing an answer.
   */
  received?: boolean;
  never_received?: boolean;
  selling_price?: string | null;
  /**
   * The level the price belongs to, and this branch's shelf slot. The sheet's price cell writes a new
   * price version against the level it read the price from, and its shelf cell writes the slot the
   * inventory settings route already owns - so neither cell has to guess which record it is editing.
   */
  selling_packaging_id?: string | null;
  shelf_location?: string | null;
}

/**
 * The order of the list is a column on the screen, so the order lives in the column heading.
 *
 * The list used to be ordered by the ENGLISH trade name while the first column a pharmacist reads
 * is the Arabic one, so the order was of something the reader could not see: the rows looked
 * shuffled and every abandoned search for "it isn't there" was this.
 *
 * The heading and its control belong to the table, so they are DataTable's `sort` prop now rather
 * than a component written in this page. The primitive owns the heading; this page states the order
 * and the words.
 */
type SortColumn = 'name' | 'manufacturer' | 'on_hand' | 'selling_price';

/**
 * WHAT THE FORM ASKS FOR, AND WHY IT ASKS FOR TWO MORE THINGS.
 *
 * A product created here used to arrive unsellable: the till answered «لم تُعدّ مستويات تغليف لهذا
 * الدواء» because packaging is a second screen, and a product with packaging but no batch answered
 * E-STK-001 «الكمية غير كافية» for stock nobody had ever received. So the form asks for the one
 * price and the one barcode that make the product pickable at the till, and sends them in the same
 * request the product is created in.
 *
 * IT DOES NOT ASK FOR A QUANTITY OR A BATCH, on purpose. Stock is a fact about a delivery, not a
 * field on a product form; a number typed here would be quantity nobody received, and the first
 * stocktake would find it missing.
 */
const EMPTY = {
  trade_name: '',
  trade_name_ar: '',
  scientific_name: '',
  manufacturer: '',
  selling_price: '',
  barcode: '',
  // NO DEFAULT UNIT, AND THAT IS A DECISION. The unit decides what the price MEANS: 75.00 per
  // علبة and 75.00 per شريط are different products to the till and to the tax document. A default
  // would make the wrong unit the quiet majority, and the app has no per-branch usage data to pick
  // a "most used" one honestly. A create is rare; one deliberate choice costs less than a product
  // priced by the wrong thing.
  unit_id: '',
};

export default function CatalogPage() {
  const qc = useQueryClient();
  const canAdd = useAuth((s) => s.hasPermission('inventory.add'));
  const canEdit = useAuth((s) => s.hasPermission('inventory.edit'));
  // استيراد/تصدير الكاتلوج — مالك النظام فقط (catalog.import / catalog.export)
  const canImport = useAuth((s) => s.hasPermission('catalog.import'));
  const canExport = useAuth((s) => s.hasPermission('catalog.export'));
  const [search, setSearch] = useState('');
  const [query, setQuery] = useState('');
  // The list's order: the Arabic trade name ascending, which is the column the
  // reader scans. Held here rather than in the URL because this page has no
  // route state, and reset to page 1 on every change (a new order is a new list).
  const [sort, setSort] = useState<SortColumn>('name');
  const [direction, setDirection] = useState<'asc' | 'desc'>('asc');
  const [showForm, setShowForm] = useState(false);
  // A PERSON WHO PRESSED «أضف دواءً من الكتالوج» ON THE STOCK SCREEN CAME HERE TO ADD ONE.
  // Landing on a list and asking them to find the button again is the label being wrong
  // twice: once on the other screen, once on arrival. ?add=1 opens the form they came for.
  useEffect(() => {
    if (typeof window === 'undefined') return;
    if (new URLSearchParams(window.location.search).get('add') === '1') setShowForm(true);
  }, []);
  const [form, setForm] = useState(EMPTY);
  const [editId, setEditId] = useState<string | null>(null);
  const [showImport, setShowImport] = useState(false);
  const [exportBranch, setExportBranch] = useState(''); // '' = pure catalog
  // What the sheet is actually showing, reported by the sheet. The footer used to say "all results" on a
  // frame with five rows and a filter note above them, and the footer is the line a pharmacist reads last.
  const [sheetCount, setSheetCount] = useState<{ visible: number; loaded: number } | null>(null);
  // WHAT THE SHEET REPORTS IS A FACT, NOT A FRESH VALUE EVERY TIME IT IS SAID.
  // This was an inline arrow, and the grid reports it from an effect that lists the callback in
  // its dependencies: every render of this page handed the grid a new function, the effect ran
  // again, and this line allocated a new object into state. React compares state with Object.is,
  // so a fresh object never matches the previous one, the page re-rendered, and the next render
  // handed over another new function - a render loop with no fixed point. It began on the first
  // render, before any data arrived (zero rows, zero visible), and it never threw and never timed
  // out: it simply held the thread. That is why the catalog's three test files could not print a
  // single test name and why a per-test deadline could never fire - a deadline is a timer, and a
  // thread inside a render loop does not run timers.
  // Two halves are needed and both are here: a stable callback, and an update that keeps the
  // previous object when neither number changed, so React can bail out.
  const onVisibleCountChange = useCallback((visible: number, loaded: number) => {
    setSheetCount((current) =>
      current !== null && current.visible === visible && current.loaded === loaded
        ? current
        : { visible, loaded },
    );
  }, []);
  // Pagination without an API change: request PAGE_SIZE+1 and treat the extra
  // row as a hasMore signal (the endpoint supports skip/limit+meta, but the
  // shared apiFetch only surfaces `data`).
  const PAGE_SIZE = 50;
  const [page, setPage] = useState(0);
  // The phone menu is a <details>: it opens without JavaScript and closes on a
  // second tap. A menu that stays open when you tap elsewhere reads as broken
  // even when every item in it works, so it gets the dismissal the dialogs have.
  const menuRef = useRef<HTMLDetailsElement | null>(null);
  useEffect(() => {
    const close = () => {
      const menu = menuRef.current;
      if (menu?.open) menu.open = false;
    };
    const onPointerDown = (event: PointerEvent) => {
      const menu = menuRef.current;
      if (!menu?.open) return;
      if (event.target instanceof Node && menu.contains(event.target)) return;
      close();
    };
    // Escape as well as a tap outside, matching the dialogs: this is a Windows
    // product whose point of sale is keyboard-driven - F3, F4, F6 and Delete are
    // in its footer - so a control that cannot be closed from the keyboard is the
    // one place in the app where the keyboard stops working.
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') close();
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, []);

  // Branches load for every role now, not only for the exporter: the list is
  // scoped to one branch because "how many do we have" is always a question
  // about one branch, and the stock column is useless without it.
  const branchesQuery = useQuery({ queryKey: ['inv-branches'], queryFn: listInventoryBranches });
  const exportBranches = branchesQuery.data ?? [];
  // The remembered branch, resolved the same way the POS resolves it: the one
  // the user last chose on this device, while it is still one they may use.
  const { branchId, selectBranch } = useSelectedBranch(exportBranches);
  // THE PRICE COLUMN'S CURRENCY COMES FROM THE BRANCH, not from the code or the copy.
  const branchCurrency =
    exportBranches.find((branch) => branch.id === branchId)?.currency_code ??
    exportBranches[0]?.currency_code ??
    '';

  const medsQuery = useQuery({
    queryKey: ['medications', query, page, branchId, sort, direction],
    // The envelope, not just the rows: the footer reports the Arabic-name
    // coverage that came back with this very response.
    queryFn: async () =>
      apiFetchWithMeta<Med[]>(
        `/api/v1/medications?limit=${PAGE_SIZE + 1}&skip=${page * PAGE_SIZE}${
          query ? `&search=${encodeURIComponent(query)}` : ''
        }${branchId ? `&branch_id=${encodeURIComponent(branchId)}` : ''}${
          // The order is sent only when it applies: the API ignores it under a
          // search, and asking for something that will be ignored makes the
          // request describe a screen that is not the one being shown.
          query ? '' : `&sort=${sort}&direction=${direction}`
        }`,
      ),
  });
  const fetched = medsQuery.data?.data ?? [];
  const meta: ApiMeta = medsQuery.data?.meta ?? {};
  const meds = fetched.slice(0, PAGE_SIZE);
  // THE SHEET'S COLUMNS DO NOT COME AND GO WITH THE DATA. The old table dropped a column whose
  // every cell was empty, which meant the catalogue's shape depended on what was in it: a pharmacy
  // with no priced products saw a table without a price column and had no way to know the column
  // existed. A sheet has the same columns every time it is opened; an empty cell says «غير مسجّل»
  // in words, which is a fact about that product rather than a missing column.
  const hasMore = fetched.length > PAGE_SIZE;

  // One click sorts ascending, the next reverses it, and the first click on a new
  // column starts from the top of that column. No column carries a hidden
  // "most useful end": a reader who has to learn that price opens descending and
  // stock opens ascending is being asked to remember a rule the screen does not
  // state. Ascending first is the one rule that needs no explanation.
  const onSort = (column: SortColumn) => {
    setPage(0);
    if (column === sort) {
      setDirection((d) => (d === 'asc' ? 'desc' : 'asc'));
    } else {
      setSort(column);
      setDirection('asc');
    }
  };

  // The units a packaging level can name. The editor reads the same list for the same reason: one
  // source for "what a unit is", so a level created here and one created there agree.
  const unitsQuery = useQuery({
    queryKey: ['units'],
    queryFn: listUnits,
    enabled: showForm,
  });
  const units = unitsQuery.data ?? [];

  const createMut = useMutation({
    mutationFn: () => {
      const price = form.selling_price.trim();
      const barcode = form.barcode.trim();
      const unit = units.find((u) => u.id === form.unit_id);
      return apiFetch<Med>('/api/v1/medications', {
        method: 'POST',
        body: JSON.stringify({
          trade_name: form.trade_name,
          trade_name_ar: form.trade_name_ar,
          scientific_name: form.scientific_name,
          manufacturer: form.manufacturer,
          // The packaging level IS what makes a product sellable: without it the till answers
          // «لم تُعدّ مستويات تغليف لهذا الدواء». Sent only when a price was given, and the price
          // cannot be given without the unit it is a price OF.
          ...(price !== '' && unit !== undefined
            ? {
                packaging: {
                  level: 1,
                  unit_id: unit.id,
                  name_ar: unit.name_ar,
                  qty_in_parent: null,
                  selling_price: price,
                  is_sellable: true,
                  is_default_sale: true,
                },
              }
            : {}),
          // A plain string: the service types the barcode itself (EAN13) and attaches it to the
          // level the till sells by default. Its type is not the client's to choose.
          ...(barcode !== '' ? { barcode } : {}),
        }),
      });
    },
    // THE PRODUCT IS NOT SELLABLE UNTIL IT HAS A PACKAGING LEVEL, AND THE SCREEN THAT ADDS
    // ONE IS A DIFFERENT SCREEN. The till says so in words - «لم تُعدّ مستويات تغليف لهذا
    // الدواء. أضفها من الكتالوج أولاً» - which meant a pharmacist created a product, walked
    // to the till, was sent back, and had to find the row again. The editor opens on the row
    // the create just returned, so "add what I stock" is one flow instead of two screens and
    // a hunt. A product with no level cannot be sold, so this is the next step, not a detour.
    onSuccess: (med) => {
      setShowForm(false);
      setForm(EMPTY);
      toast.success(t('catalog.created_ok'));
      qc.invalidateQueries({ queryKey: ['medications'] });
      setEditId(med.id);
    },
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });

  // The three task controls, written once and placed twice: in the header on a
  // desktop, and inside one menu on a phone. Three buttons in a row at the top
  // of a 390 screen pushed the first drug to 446px down the page, and adding a
  // drug is a rare create - by actions.md it trails, and a menu is how it trails
  // on a phone.
  const exportSelect = canExport ? (
    <span className="flex min-w-0 items-center gap-2">
      {/* THE CONTROL SAYS WHAT IT SCOPES. It sat unlabelled beside a table printing quantities,
          and its first option read «كتالوج فقط (بدون كميات)» - which reads as a column choice
          above a table full of quantities. It chooses a BRANCH for the export, so it is labelled
          as one and the all-branches option says what it includes. */}
      <Label className="shrink-0 text-xs">{t('catalog.export_branch')}</Label>
      <Select
        className="w-full min-w-0 sm:w-52"
        value={exportBranch}
        onChange={(e) => setExportBranch(e.target.value)}
        aria-label={t('catalog.export_branch')}
      >
        <option value="">{t('catalog.export_all')}</option>
        {exportBranches.map((b) => (
          <option key={b.id} value={b.id}>
            {b.name}
          </option>
        ))}
      </Select>
    </span>
  ) : null;
  const exportLink = canExport ? (
    <a
      href={catalogExportUrl(exportBranch || undefined)}
      className={
        // MEASURED ON SET12: 68x40 at 768 and up in both themes, beside «استيراد» 73x44 and
        // «تحديث» 44x44 - the anchor's own py-2. It takes the control height at every width.
        'inline-flex h-11 items-center whitespace-nowrap rounded-md border border-border-control bg-panel px-3 text-center text-sm font-medium shadow-xs ' +
        'text-primary-600 hover:bg-primary-50'
      }
    >
      {t('catalog.export')} ↓
    </a>
  ) : null;
  const importButton = canImport ? (
    <Button variant="outline" className="max-lg:h-11" onClick={() => setShowImport(true)}>
      {t('catalog.import')}
    </Button>
  ) : null;
  // A BUTTON LABEL DOES NOT BREAK. At 768 «إضافة دواء» wrapped to two lines inside its 44px
  // button and «تصدير ↓» put the arrow alone on the second line, while both were single-line at
  // 1024 and 1440. The toolbar wraps as a row instead; a control keeps its words.
  const addButton = canAdd ? (
    <Button className="whitespace-nowrap" onClick={() => setShowForm((v) => !v)}>
      {showForm ? t('users.cancel') : t('catalog.add')}
    </Button>
  ) : null;

  return (
    <div className="mx-auto max-w-content space-y-3 sm:space-y-6">
      <PageHeader
        title={t('catalog.title')}
        actions={
          <>
            {/* Desktop: the branch beside the title, the tasks at the end. */}
            {/* THE ACTION ROW WRAPS, THE CONTROLS DO NOT. `whitespace-nowrap` stopped «إضافة دواء»
                breaking and started it leaving the viewport at 768 - ink x0-57 of a 90px control,
                with no overflow declared so nothing reached the rest of it. The row wraps now. */}
            <div className="hidden flex-wrap items-center gap-2 sm:flex">
              {/* The same control the POS uses, for the same reason: every
                  number on this screen that is not the drug itself belongs to
                  one branch. */}
              <Label className="text-xs">{t('inventory.branch')}</Label>
              <Select
                className="w-44"
                value={branchId}
                onChange={(e) => selectBranch(e.target.value)}
                aria-label={t('inventory.branch')}
              >
                {exportBranches.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </Select>
              {exportSelect}
              {exportLink}
              {importButton}
              {addButton}
            </div>
            {/* Phone: one control. Opening it is a deliberate act, which is what
                a rare create should cost. */}
            <details ref={menuRef} className="relative sm:hidden" data-catalog-menu="">
              <summary className="flex h-[var(--control-h-md)] cursor-pointer list-none items-center rounded-[var(--radius-md)] border border-border px-3 text-sm font-medium text-ink">
                {t('common.more')}
              </summary>
              <div className="absolute end-0 z-20 mt-2 flex w-64 flex-col gap-2 rounded-md border border-border bg-surface p-2 shadow-lg">
                {exportSelect}
                {exportLink}
                {importButton}
                {addButton}
              </div>
            </details>
          </>
        }
      />
      {/* «أنشئ فرعًا أولًا» IS THE EMPTY SENTENCE, and it was printed for a failed read too: the
          one instruction on the screen told a pharmacy with branches to create another one. */}
      {branchesQuery.isError && (
        <BranchReadFailedInline
          error={branchesQuery.error}
          onRetry={() => void branchesQuery.refetch()}
        />
      )}
      {canExport && !branchesQuery.isError && exportBranches.length === 0 && (
        <p className="text-xs text-ink-muted">{t('catalog.export_no_branch')}</p>
      )}

      {/* Arabic search — Enter submits; same normalization applied server-side.
          On a phone the branch rides beside it: search is the primary act on this
          screen and it comes first, and the branch is a context control that does
          not earn a line of its own. */}
      {/* THE FIELD IS AS WIDE AS ITS JOB. At 1440 it was 1216px: a drug name or a barcode is
          not 1216px of text, and a field wider than the content it will ever hold stops reading
          as a field and starts reading as a table with nothing in it - which is why it looked
          unlabelled even with its hint on screen at 4.76:1. The field takes the scale's form step
          (28rem) rather than a measured 480: it is still about four times the longest drug name in
          the catalogue, and the row ends there because this page has no filter
          that belongs beside a search: the branch, the export and the create action all live in
          the header above, where they belong to the whole screen rather than to one query. */}
      {/* THE SEARCH IS THE THING A PHARMACIST TOUCHES EVERY SALE; THE BRANCH IS A SETTING.
          Measured on set12 at 320: the field's box was 110px and the input inside it 40px, because
          the branch chip shared the row - so the placeholder read «اسم أ» mid-word and a typed
          query could not be read back. At 360 and below the branch drops to its own line and the
          field takes the row. */}
      {/* THE FIELD TAKES THE ROW'S WIDTH, NOT THE VIEWPORT'S. Measured on set14 at 320: the row's own
          box was x62-334 in a 320px frame and the field inside it was x-17-334 - the field ran off both
          edges, its focus ring's top and bottom strokes crossing the whole frame with no vertical stroke
          visible at either edge. `flex-1` in a column container sets flex-basis on the height and leaves
          the width to whatever stretch decides, which is not a width; below sm the field now says its
          width outright, and the row does too. */}
      <div className="flex w-full min-w-0 flex-wrap items-center gap-2 max-[360px]:flex-col max-[360px]:items-stretch">
        <div className="min-w-0 max-[360px]:w-full max-[360px]:flex-none flex-1 sm:max-w-md">
          <SearchField
            mode="submit"
            value={search}
            onChange={setSearch}
            onSubmit={() => {
              setQuery(search.trim());
              setPage(0);
            }}
            placeholder={t('catalog.search_short')}
            label={t('catalog.search')}
            autoFocus
          />
        </div>
        {/* THE CONTROL SAYS WHAT IT IS, in the room it already has. At 390 this select sat
            beside the search with its name in the aria-label and nowhere on the screen: a person
            saw "صيدلية النور" in a box and had to infer that the box was the branch. A label above
            it would cost a row on the screen with the least room, so the word goes inside the
            control and the branch name truncates instead of the label. */}
        {/* THE BRANCH GIVES WAY, NOT THE SEARCH. Measured at 320: the chip was `shrink-0` at
            w-40 and the search field took all the squeeze, so the placeholder - the only words
            telling a person what the field is for - rendered «اسم أ» instead of «اسم أو باركود».
            The chip now shrinks to a floor and truncates its own name; the field keeps its hint. */}
        {/* THE CHIP SAYS THE BRANCH, NOT ITS CATEGORY. Measured on set11 at 390 and 320: the
            control's ink read «الفرع · صيدلية» - the decorative label took the room and the branch
            name lost its own, cut at the first word with no ellipsis, so the filter that decides
            whose stock and whose prices are on the screen read as the word "pharmacy". The label
            leaves at phone widths (the aria-label still names the control to a screen reader) and
            the name gets the space, with an ellipsis when it still does not fit. */}
        <div className="relative w-40 shrink max-[360px]:w-full sm:hidden">
          <Select
            className="w-full text-ellipsis text-xs"
            value={branchId}
            onChange={(e) => selectBranch(e.target.value)}
            aria-label={t('inventory.branch')}
          >
            {exportBranches.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </Select>
        </div>
      </div>
      {/* THE KEYS EXIST AT EVERY WIDTH. At 390 the table renders the name column
          and the action column; the company, stock and price headings are
          display:none, so their sort buttons are 0x0 and nothing on the screen
          can order by them - while the contract makes four columns sortable.
          The headings keep their own carets above sm; below it the keys live in
          this control, which offers the same four and the direction. Disabled
          during a search for the same reason the headings are: a search is
          ordered by match quality, and a control that does nothing is worse than
          one that says so. */}
      {/* THE REASON ONLY WHERE IT APPLIES. This sentence explains why the order
          is off during a search, and it was printed above an empty result as well -
          on a screen with nothing on it but a sentence saying nothing matched, the
          second sentence explained the order of no rows. It is drawn only when
          there is a table to order. */}
      {query && meds.length > 0 ? (
        <p className="text-xs text-ink-muted" data-catalog-sort-note="">
          {t('catalog.sort_off_search')}
        </p>
      ) : null}

      {showForm && (
        <Card>
          <CardContent className="pt-3 sm:pt-6">
            <form
              className="grid grid-cols-1 gap-4 sm:grid-cols-2"
              onSubmit={(e) => {
                e.preventDefault();
                createMut.mutate();
              }}
            >
              {(
                [
                  ['trade_name', t('catalog.trade_name'), true],
                  ['trade_name_ar', t('catalog.trade_name_ar'), false],
                  ['scientific_name', t('catalog.scientific_name'), false],
                  ['manufacturer', t('catalog.manufacturer'), false],
                  ['selling_price', t('catalog.new_selling_price'), false],
                  ['barcode', t('catalog.barcode'), false],
                ] as const
              ).map(([key, label, required]) => (
                <div key={key} className="flex flex-col gap-1.5">
                  <Label>{label}</Label>
                  <Input
                    aria-label={label}
                    value={form[key]}
                    required={required}
                    onChange={(e) => setForm({ ...form, [key]: e.target.value })}
                  />
                </div>
              ))}
              <div className="flex flex-col gap-1.5">
                <Label>{t('catalog.new_unit')}</Label>
                <Select
                  aria-label={t('catalog.new_unit')}
                  value={form.unit_id}
                  disabled={unitsQuery.isError}
                  onChange={(e) => setForm({ ...form, unit_id: e.target.value })}
                >
                  <option value="">{t('catalog.new_unit_choose')}</option>
                  {units.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.name_ar}
                    </option>
                  ))}
                </Select>
                {/* THE FAILURE BRANCH THIS FIELD DID NOT HAVE. Without it a failed units read
                    renders an empty picker with «اختر الوحدة» above it - a failed read wearing the
                    empty state's instruction, on the one field a new item cannot be saved without.
                    The sentence is the live region, so a screen reader hears the fact. */}
                {unitsQuery.isError && (
                  <p role="alert" className="text-xs text-danger">
                    {t('catalog.units_read_failed')}
                  </p>
                )}
              </div>
              <div className="flex items-end">
                <Button
                  type="submit"
                  disabled={
                    createMut.isPending || (form.selling_price.trim() !== '' && !form.unit_id)
                  }
                >
                  {createMut.isPending ? t('users.creating') : t('users.create')}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardContent className="pt-3 sm:pt-6">
          {medsQuery.isError ? (
            // THE SUBJECT, NOT THE SENTENCE. The primitive owns the words and this screen owns the noun,
            // so a failed catalogue list says which list failed and cannot drift from the other screens.
            <QueryError
              error={medsQuery.error}
              onRetry={() => void medsQuery.refetch()}
              subject={t('catalog.list')}
            />
          ) : (
            <QueryState
              isLoading={medsQuery.isLoading}
              isError={medsQuery.isError}
              // Unused on this screen now that the failure branch is QueryError with a subject; the primitive
              // still requires the pair, and a caller that passed nothing would render an empty red sentence.
              errorText=""
              retryLabel={t('common.retry')}
              onRetry={() => void medsQuery.refetch()}
              // THE ERROR SENTENCE HAS TO NAME WHAT FAILED, IN WORDS THIS READER CAN ACT ON.
              // Measured on the round-one error frame: the generic system copy told a pharmacist
              // to "make sure the pharmacy program is running on this device" - a sentence written
              // for a desktop install, shown in a browser, about a device they are already using.
              // A specific API code still speaks for itself; the generic one is replaced with a
              // sentence about the list that failed and the act that retries it.
              isEmpty={meds.length === 0}
              // AN EMPTY RESULT AND AN EMPTY SET ARE DIFFERENT SCREENS. This box used to say one
              // thing - "لا نتائج لهذا البحث" - whether the catalogue held nothing or the search
              // matched nothing. Those are opposite facts about the user's own data: one says the
              // pharmacy has no catalogue, the other says the catalogue is full and the term was
              // wrong. The screen knows which one it is because it holds the term.
              //
              // The act differs with the fact, and offering the wrong one costs money: a create
              // control under a mistyped search is how a duplicate of the drug being looked for
              // gets added.
              emptyText={query ? t('catalog.empty_search') : t('catalog.empty_catalogue')}
              emptyAction={
                query ? (
                  // The sentence names clearing the search, so the control that clears it is in
                  // the box with it.
                  <Button
                    variant="outline"
                    size="sm"
                    className="max-lg:h-11"
                    onClick={() => {
                      setSearch('');
                      setQuery('');
                      setPage(0);
                    }}
                  >
                    {t('catalog.clear_search')}
                  </Button>
                ) : canAdd ? (
                  <Button onClick={() => setShowForm(true)}>{t('catalog.add')}</Button>
                ) : undefined
              }
            >
              {/* How much of the catalogue has an Arabic name, and how much does
                not. The counts come back with the rows, from the same filter
                that produced them, so this line cannot describe a different
                set of drugs than the table under it. */}
              {/* COVERAGE, NOT A COUNT. It read "1 باسم عربي · 0 بلا اسم عربي" - two numbers side by
                side above a table, which the eye takes for the number of rows under it. It is a
                data-completeness fact about the catalogue, not a count of what is on screen, and
                two different statements should not share one line and one shape. One sentence
                now, and it says what it is. */}
              {meta.arabic && meta.total ? (
                <p className="mb-2 text-xs text-ink-muted" data-catalog-coverage="">
                  {/* C3-3, from the score: the noun was hand-written accusative, so the
                    commonest state on the screen read «1 من 1 صنفاً» - the 11-to-99 form
                    applied to a count of one. lib/arabic-count owns the bands; a numeral
                    next to an Arabic noun is never written by hand here. Oblique because
                    the noun follows «من أصل». */}
                  {t('catalog.arabic_coverage', {
                    with: formatCount(meta.arabic.with_name),
                    total: counted(meta.total, ITEMS, 'ar', 'oblique'),
                  })}
                </p>
              ) : null}
              <CatalogGrid
                rows={meds}
                onVisibleCountChange={onVisibleCountChange}
                sort={{
                  column: sort,
                  direction,
                  // The order is a column on the screen and its header is the control; false while a
                  // search is active, because a search is ordered by how well each row matched.
                  sortable: !query,
                  onSort,
                }}
                canEdit={canEdit}
                branchId={branchId}
                currency={branchCurrency}
                totalInCatalogue={meta.total ?? null}
                onOpenRow={(id) => setEditId(id)}
                onSaved={() => void qc.invalidateQueries({ queryKey: ['medications'] })}
              />
            </QueryState>
          )}
          {/* NO FOOTER OVER AN EMPTY LIST. The empty state already says the search matched
              nothing and that clearing it shows the catalogue; a second sentence under it
              ("no results to show, try a broader search") and two disabled page controls said
              the same thing again in a different voice. One condition, stated once - and there
              is nothing to page when there are no rows. */}
          {meds.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-2 pt-3 text-sm text-ink-muted">
              {/* P1.6, round one, from the baseline frame: this line said "showing the first
                50 results" on a screen holding one. A product stating a false number in its
                own voice is worse than an awkward sentence, because a pharmacist cannot
                tell whether the page is showing everything or a fraction of it. It states
                the real number now, and it says something different when there is nothing
                to show. */}
              {/* ONE SENTENCE, AND ONLY ONE THAT CAN BE TRUE. This line used to
                open with `meds.length === 0 ? showing_none : ...`, inside a block
                that only renders when meds.length > 0 - so the "nothing to show"
                sentence was unreachable, and a reader of the source would have
                believed an empty list had a footer when the frame shows it does
                not. The empty case is the QueryState's sentence, above the table,
                which is where it belongs: there is nothing to page when there are
                no rows. Removed rather than kept as a branch that cannot run. */}
              <span className="min-w-0" data-catalog-count="">
                {sheetCount && sheetCount.visible !== sheetCount.loaded
                  ? t('catalog.showing_filtered')
                      .replace('{shown}', String(sheetCount.visible))
                      .replace('{loaded}', String(sheetCount.loaded))
                  : hasMore
                    ? t('catalog.showing_page')
                        .replace('{from}', String(page * PAGE_SIZE + 1))
                        .replace('{to}', String(page * PAGE_SIZE + meds.length))
                    : t('catalog.showing_all').replace('{n}', counted(meds.length, RESULTS))}
              </span>
              {/* NO PAGER ON A SINGLE PAGE. Measured on the one-result search: two buttons
                whose only disabled cue was a text colour at 0.6 opacity, with border and fill
                at full weight - a pharmacist taps «التالي» and nothing happens. When there is
                nothing to page, the control that pages does not exist. */}
              {(page > 0 || hasMore) && (
                <span className="flex gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    className="max-lg:h-11"
                    disabled={page === 0 || medsQuery.isLoading}
                    onClick={() => setPage((pg) => Math.max(0, pg - 1))}
                  >
                    {t('catalog.prev')}
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    className="max-lg:h-11"
                    disabled={!hasMore || medsQuery.isLoading}
                    onClick={() => setPage((pg) => pg + 1)}
                  >
                    {t('catalog.next')}
                  </Button>
                </span>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      {editId && <MedicationEditor medId={editId} open onClose={() => setEditId(null)} />}
      {canImport && <CatalogImportModal open={showImport} onClose={() => setShowImport(false)} />}
    </div>
  );
}
