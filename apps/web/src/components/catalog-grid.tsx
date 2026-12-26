'use client';

/**
 * THE CATALOGUE AS A SHEET, NOT AS CARDS.
 *
 * The owner's instruction, 20 December 2026 03:17 EET: «خلي الكتالوج زي شيت اكسيل». What that asks
 * for is a screen a pharmacist can work in the way they already work in a spreadsheet: a fixed header
 * over a list that scrolls, a column order that never changes as the window narrows, a cell you can
 * type into, and arrow keys that move between cells.
 *
 * FOUR THINGS THIS COMPONENT OWNS, AND THE REASON EACH ONE IS WRITTEN HERE RATHER THAN BORROWED:
 *
 *  1. A FROZEN HEADER AND A FROZEN FIRST COLUMN. The name is what a reader tracks a row by, so it is
 *     the one column that never scrolls away. Every other column may leave the window at 390; the name
 *     cannot, because a row whose name has scrolled off is a row you have to count to identify.
 *  2. A SCROLLER THAT DECLARES ITSELF. Below the table's own width the grid scrolls sideways inside its
 *     own box (`data-hscroll="intended"`), and the page never scrolls sideways. `check:x-scroll` fails a
 *     scroller that hides content without saying it meant to; this one says it.
 *  3. INLINE EDITING WITH THREE CLASSES OF CELL, because "everything opens a form" is what made the old
 *     screen slow and "everything is typed into" would let a pharmacist overwrite a clinical identity
 *     with a typo:
 *       - PLAIN SCALARS (name, manufacturer, shelf) are typed into the cell and saved on commit;
 *       - MONEY (price) is typed into the cell too, but it saves through the versioned price route -
 *         the old price is closed and kept, never overwritten;
 *       - DERIVED OR REFERENCED FACTS (stock, status, barcode, ingredient identity) are READ-ONLY in the
 *         grid and say so in their own header. Stock is a sum over batches, so a number typed here would
 *         be a claim about the shelf that the shelf would not honour; an ingredient's identity is a link
 *         to the interaction vocabulary, so a string typed here would change what the row says while the
 *         clinical link stayed behind. Enter on one of those cells opens the product at that field.
 *  4. KEYBOARD MOVEMENT, because the grid is one control with many cells and fifty tab stops is not a
 *     keyboard interface. The grid is a single tab stop with a roving `tabindex`; arrows move, Enter
 *     edits or opens, Escape cancels, and typing a character starts an edit in the cell under the cursor.
 *
 * DENSITY IS DECIDED BY THE INPUT DEVICE, NOT BY THE VIEWPORT ALONE. Rows are 32px with a fine pointer and
 * 44px when the pointer is coarse, so a 768 counter tablet gets finger-sized rows and a 1440 back-office
 * screen gets a dense sheet. `check:target-size` measures the rendered box, so the floor is a measurement
 * here rather than an intention.
 */

import { Badge, Button, Icon, Input, OverflowFades, useOverflowEdges } from '@pharmaos/ui';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { apiFetch } from '@/lib/api';
import { currencySymbol, formatAmount } from '@/lib/format';
import { formatApiErrorMessage, t } from '@/lib/i18n';

export interface CatalogRow {
  id: string;
  trade_name: string;
  trade_name_ar: string | null;
  scientific_name: string | null;
  manufacturer: string | null;
  provenance?: 'imported' | 'imported_record_cleared' | 'manual' | null;
  requires_prescription: boolean;
  controlled_substance: boolean;
  is_active?: boolean;
  primary_barcode?: string | null;
  on_hand?: string | null;
  /**
   * Whether this branch has ever received the product, and the negation of it.
   *
   * ZERO ON HAND IS TWO FACTS. A product that was received and sold out is a shelf to refill; a
   * product that was never received here cannot be sold at all until stock arrives, and the till
   * says so in its own words (E-STK-009). Printing a bare 0 for both made the catalogue answer
   * "none left" to a question nobody had asked yet. Optional, so the cell keeps working the day a
   * response predates the field.
   */
  received?: boolean;
  never_received?: boolean;
  selling_price?: string | null;
  /**
   * The packaging level the price belongs to, and this branch's shelf slot. Both are new on the list
   * response for this screen: a price cell that cannot name the level it edits would have to read the
   * whole packaging list before writing, and a shelf column with no field behind it is a column that
   * draws a capability the API does not have.
   */
  selling_packaging_id?: string | null;
  shelf_location?: string | null;
}

export type CatalogSortColumn = 'name' | 'manufacturer' | 'on_hand' | 'selling_price';

type ColumnKey =
  | 'name'
  | 'ingredient'
  | 'manufacturer'
  | 'barcode'
  | 'on_hand'
  | 'price'
  | 'shelf'
  | 'status';

type EditableKey = 'name' | 'manufacturer' | 'price' | 'shelf';

interface ColumnDef {
  key: ColumnKey;
  label: string;
  /** A width on the spacing scale, never an arbitrary pixel value: the table is a column set, not a sketch. */
  width: string;
  sortKey?: CatalogSortColumn;
  /** What a header says a reader may do in this column. Read-only is a fact on the header, not a secret. */
  readOnly?: string;
  numeric?: boolean;
  dir?: 'auto' | 'ltr';
}

const EDITABLE: ReadonlySet<ColumnKey> = new Set<ColumnKey>([
  'name',
  'manufacturer',
  'price',
  'shelf',
]);

const isEditable = (key: ColumnKey): key is EditableKey => EDITABLE.has(key);

function norm(value: string): string {
  return value
    .toLowerCase()
    .replace(/[\u064B-\u0652\u0670\u0640]/g, '')
    .replace(/[أإآ]/g, 'ا')
    .replace(/ى/g, 'ي')
    .replace(/ة/g, 'ه')
    .replace(/[,\u066C]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

function rowLabel(row: CatalogRow): string {
  return (row.trade_name_ar ?? '').trim() || (row.trade_name ?? '').trim() || row.id;
}

/**
 * WHERE A ROW CAME FROM, AS A KEY AN AUTHOR CAN SEE.
 *
 * `t(`catalog.provenance_${row.provenance}`)` is a key assembled at runtime: nothing in the dictionary
 * knows it exists, so a renamed value renders the raw key on screen and no test fails. The three states are
 * a closed set in the API's own type, so they are written out here and a fourth value renders nothing
 * rather than a key.
 */
function provenanceLabel(provenance: CatalogRow['provenance']): string {
  if (provenance === 'imported') return t('catalog.provenance_imported');
  if (provenance === 'imported_record_cleared')
    return t('catalog.provenance_imported_record_cleared');
  if (provenance === 'manual') return t('catalog.provenance_manual');
  return '';
}

function cellText(row: CatalogRow, key: ColumnKey, currency: string): string {
  switch (key) {
    case 'name':
      return rowLabel(row);
    case 'ingredient':
      return (row.scientific_name ?? '').trim();
    case 'manufacturer':
      return (row.manufacturer ?? '').trim();
    case 'barcode':
      return (row.primary_barcode ?? '').trim();
    case 'on_hand':
      return row.on_hand == null ? '' : String(row.on_hand);
    case 'price':
      return row.selling_price == null
        ? ''
        : currency
          ? formatAmount(row.selling_price)
          : row.selling_price;
    case 'shelf':
      return (row.shelf_location ?? '').trim();
    case 'status':
      return statusFacts(row).join(' · ');
  }
}

/** The facts the status column carries, strongest first. One list, so the cell and the filter agree. */
function statusFacts(row: CatalogRow): string[] {
  const facts: string[] = [];
  if (row.is_active === false) facts.push(t('catalog.status_inactive'));
  // Never received is not "out of stock": one is a shelf to refill, the other is a product the
  // branch cannot sell at all yet, and the two need different actions.
  if (row.never_received === true) facts.push(t('catalog.status_never_received'));
  else if (Number(row.on_hand ?? 0) === 0) facts.push(t('catalog.status_out'));
  if (row.controlled_substance) facts.push(t('catalog.status_controlled'));
  else if (row.requires_prescription) facts.push(t('catalog.status_prescription'));
  if (facts.length === 0) facts.push(t('catalog.status_available'));
  return facts;
}

interface EditState {
  rowId: string;
  column: EditableKey;
  draft: string;
  original: string;
  saving: boolean;
  error: string | null;
}

interface PasteChange {
  rowId: string;
  rowLabel: string;
  column: EditableKey;
  from: string;
  to: string;
}

interface CatalogGridProps {
  rows: CatalogRow[];
  sort: {
    column: CatalogSortColumn;
    direction: 'asc' | 'desc';
    /** False while a search owns the order: the API ranks hits, and a sort that does nothing is worse than none. */
    sortable: boolean;
    onSort: (column: CatalogSortColumn) => void;
  };
  canEdit: boolean;
  branchId: string;
  currency: string;
  /** How many rows the catalogue holds in total, for the filter's own sentence about its reach. */
  totalInCatalogue?: number | null;
  onOpenRow: (id: string) => void;
  onSaved: () => void;
  /**
   * How many rows the sheet is showing out of the rows it was given, so the line under the sheet cannot
   * claim "all results" while a column filter is hiding fourteen of them. The grid owns the filter; the
   * footer owns the sentence; this is the fact that crosses between them.
   */
  onVisibleCountChange?: (visible: number, loaded: number) => void;
}

export function CatalogGrid({
  rows,
  sort,
  canEdit,
  branchId,
  currency,
  totalInCatalogue,
  onOpenRow,
  onSaved,
  onVisibleCountChange,
}: CatalogGridProps) {
  const columns: ColumnDef[] = useMemo(
    () => [
      {
        key: 'name',
        label: t('catalog.col_name'),
        width: 'w-52',
        sortKey: 'name',
        dir: 'auto',
      },
      {
        key: 'ingredient',
        label: t('catalog.scientific_name'),
        width: 'w-36',
        readOnly: t('catalog.grid_identity_note'),
        dir: 'auto',
      },
      {
        key: 'manufacturer',
        label: t('catalog.col_manufacturer'),
        width: 'w-36',
        sortKey: 'manufacturer',
        dir: 'auto',
      },
      {
        key: 'barcode',
        label: t('catalog.barcode'),
        width: 'w-36',
        readOnly: t('catalog.grid_identity_note'),
        dir: 'ltr',
      },
      {
        key: 'on_hand',
        label: t('catalog.col_stock'),
        width: 'w-32',
        sortKey: 'on_hand',
        readOnly: t('catalog.grid_stock_note'),
        numeric: true,
      },
      {
        key: 'price',
        label: `${t('catalog.col_price')}${currency ? ` (${currencySymbol(currency)})` : ''}`,
        width: 'w-32',
        sortKey: 'selling_price',
        numeric: true,
      },
      { key: 'shelf', label: t('catalog.shelf'), width: 'w-20', dir: 'ltr' },
      {
        key: 'status',
        label: t('catalog.status'),
        width: 'w-28',
        readOnly: t('catalog.grid_status_note'),
      },
    ],
    [currency],
  );

  // ---------------------------------------------------------------------------------------------
  // Filters. Per column, from the column's own header. They narrow THE LOADED PAGE, and the sentence
  // above the grid says so with both numbers - a filter that quietly reached only the fifty rows on
  // screen and read as "the catalogue has none" is the same defect as an empty search that does not
  // say which empty it is.
  // ---------------------------------------------------------------------------------------------
  const [filters, setFilters] = useState<Partial<Record<ColumnKey, string>>>({});
  const [openFilter, setOpenFilter] = useState<ColumnKey | null>(null);
  const filterInput = useRef<HTMLInputElement | null>(null);

  const activeFilters = useMemo(
    () =>
      (Object.entries(filters) as [ColumnKey, string][]).filter(
        ([, value]) => (value ?? '').trim() !== '',
      ),
    [filters],
  );

  const visible = useMemo(() => {
    if (activeFilters.length === 0) return rows;
    return rows.filter((row) =>
      activeFilters.every(([key, value]) => {
        const haystack = norm(cellText(row, key, currency));
        const needle = norm(value);
        if (!needle) return true;
        if (key === 'status') {
          // A status filter matches any of the row's own facts, so "نافد" finds an out-of-stock row
          // that is also prescription-only. Matching the joined sentence would make the chip order
          // decide the result.
          return statusFacts(row).some((fact) => norm(fact).includes(needle));
        }
        return haystack.includes(needle);
      }),
    );
  }, [rows, activeFilters, currency]);

  useEffect(() => {
    if (openFilter) filterInput.current?.focus();
  }, [openFilter]);

  // ---------------------------------------------------------------------------------------------
  // The cursor. One cell is the grid's tab stop; everything else is reached with the arrows.
  // ---------------------------------------------------------------------------------------------
  const [active, setActive] = useState<{ r: number; c: number }>({ r: 0, c: 0 });
  // WHICH COLUMN SITS BESIDE THE NAME IS A FINGER-WIDTH DECISION. The two questions at a counter are
  // "what is it" and "can I sell it", so at finger widths the on-hand column comes straight after the name
  // and the identity columns follow. At 1024 and up the sheet keeps one order, because there is room for it.
  const [fingerLayout, setFingerLayout] = useState(false);
  // THE COMPACT SIZES FOLLOW THE POINTER, NOT THE WINDOW. `lg:group-data-[pointer=fine]:h-9` keys on width, so a 1440 screen with a
  // touchscreen on the counter drew 36px rows and the 44px rule failed it - 77 controls at 1440 and 48 at
  // 1024 in the target-size gate, on a device the pack never shot because the pack decided 1440 was a
  // pointer screen. The kind is measured here and the dense sizes are scoped to it.
  const [pointerKind, setPointerKind] = useState<'fine' | 'coarse'>('fine');

  // The order the sheet draws: at finger widths the on-hand column rides directly after the name, so what
  // shows beside the frozen column is a whole column of numbers, not the tail of a Latin ingredient.
  const orderedColumns: ColumnDef[] = useMemo(() => {
    if (!fingerLayout) return columns;
    const onHand = columns.find((column) => column.key === 'on_hand');
    if (!onHand) return columns;
    return [columns[0]!, onHand, ...columns.slice(1).filter((column) => column.key !== 'on_hand')];
  }, [columns, fingerLayout]);
  /**
   * WHAT THE CELL SAYS, IN THE WORDS THE CELL USES.
   *
   * The cell's aria-label was built from `cellText(...) || grid_blank`, so a price with no price read
   * «غير مسجّل» and a shelf with no slot read «غير مسجّل» - while the cells themselves say «غير مسعّر» and
   * «غير محدد». Three different facts, one word, and a screen reader was told the ingredient's state about
   * the price. This is the same defect the identity column had, one column over.
   */
  const spokenValue = (row: CatalogRow, column: ColumnDef): string => {
    switch (column.key) {
      case 'price':
        return row.selling_price == null
          ? t('catalog.unpriced')
          : cellText(row, column.key, currency);
      case 'shelf':
        return row.shelf_location?.trim() ? row.shelf_location : t('catalog.grid_shelf_unset');
      case 'name':
        return row.trade_name_ar?.trim() || row.trade_name?.trim() || t('catalog.arabic_without');
      default:
        return cellText(row, column.key, currency) || t('catalog.grid_blank');
    }
  };

  // A WRITE THAT LANDS SAYS SO, ON THE CELL, WITHOUT A TOAST. The sheet saves a cell on Enter and a toast
  // per cell is noise while somebody is typing; but a money field that changes with no acknowledgement is
  // a change the person cannot see land. The marker sits on the cell that was written and goes away.
  const [savedFlash, setSavedFlash] = useState<{ rowId: string; column: ColumnKey } | null>(null);
  const gridRef = useRef<HTMLTableElement | null>(null);
  const [edit, setEdit] = useState<EditState | null>(null);
  // The column a refusal belongs to, so the sentence above the sheet can name the field.
  const editColumn = edit ? (columns.find((column) => column.key === edit.column) ?? null) : null;
  // A COMMIT IS ONE WRITE. Enter commits and unmounts the input, which fires blur; without this the
  // same cell would be written twice and a price would get two versions for one keystroke.
  const committed = useRef(false);
  const [announcement, setAnnouncement] = useState('');
  const [pendingPaste, setPendingPaste] = useState<{ changes: PasteChange[] } | null>(null);
  const [pasteBusy, setPasteBusy] = useState(false);

  const clampActive = useCallback(
    (next: { r: number; c: number }) => {
      const r = Math.max(0, Math.min(next.r, Math.max(visible.length - 1, 0)));
      const c = Math.max(0, Math.min(next.c, orderedColumns.length - 1));
      return { r, c };
    },
    [visible.length, orderedColumns.length],
  );

  const focusCell = useCallback((r: number, c: number) => {
    const node = gridRef.current?.querySelector<HTMLElement>(`[data-cell="${r}-${c}"]`);
    node?.focus();
  }, []);

  useEffect(() => {
    setActive((current) => clampActive(current));
  }, [clampActive]);

  // THE REPORTER'S IDENTITY IS NOT AN INPUT TO THE REPORT.
  // This effect listed onVisibleCountChange in its dependencies, and every caller passes an inline
  // arrow - so the report fired on every parent render, and a parent that stores the report in
  // state re-rendered, which produced another arrow, which fired the report again. The count
  // changes when the rows or the column filter change, and that is the only thing that should make
  // it fire. Holding the callback in a ref means the next caller cannot reintroduce the loop by
  // passing a function that is new on every render: the component reports a fact upward, and the
  // identity of whoever is listening is not a fact about the sheet.
  const reportVisibleCount = useRef(onVisibleCountChange);
  useEffect(() => {
    reportVisibleCount.current = onVisibleCountChange;
  }, [onVisibleCountChange]);
  useEffect(() => {
    reportVisibleCount.current?.(visible.length, rows.length);
  }, [visible.length, rows.length]);

  const startEdit = useCallback(
    (r: number, c: number, seed?: string) => {
      const row = visible[r];
      const column = columns[c];
      if (!row || !column || !isEditable(column.key) || !canEdit) return false;
      const current = cellText(row, column.key, currency);
      setEdit({
        rowId: row.id,
        column: column.key,
        draft: seed ?? current,
        original: current,
        saving: false,
        error: null,
      });
      return true;
    },
    [visible, columns, canEdit, currency],
  );

  const commit = useCallback(
    async (state: EditState) => {
      const row = visible.find((candidate) => candidate.id === state.rowId);
      if (!row) return;
      const value = state.draft.trim();
      if (value === state.original.trim()) {
        committed.current = false;
        setEdit(null);
        return;
      }
      if (state.column === 'price') {
        const parsed = Number(value.replace(/,/g, ''));
        if (!Number.isFinite(parsed) || parsed < 0) {
          committed.current = false;
          // ANNOUNCED BY THE ALERT, NOT TWICE. The banner carries field and reason; the status region
          // carried the same rule in a second voice, so a screen reader read the refusal out twice.
          setEdit({ ...state, error: t('catalog.grid_price_invalid') });
          return;
        }
        if (Math.round(parsed * 100) !== parsed * 100) {
          committed.current = false;
          setEdit({ ...state, error: t('catalog.grid_price_piastres') });
          return;
        }
        if (!row.selling_packaging_id) {
          const message = t('catalog.grid_no_price_level');
          committed.current = false;
          setEdit({ ...state, error: message });
          return;
        }
      }
      if (committed.current) return;
      committed.current = true;
      setEdit({ ...state, saving: true, error: null });
      try {
        if (state.column === 'name') {
          await apiFetch(`/api/v1/medications/${row.id}`, {
            method: 'PATCH',
            body: JSON.stringify({ trade_name_ar: value }),
          });
        } else if (state.column === 'manufacturer') {
          await apiFetch(`/api/v1/medications/${row.id}`, {
            method: 'PATCH',
            body: JSON.stringify({ manufacturer: value }),
          });
        } else if (state.column === 'shelf') {
          await apiFetch('/api/v1/inventory/settings', {
            method: 'PATCH',
            body: JSON.stringify({
              branch_id: branchId,
              medication_id: row.id,
              // An empty cell clears the slot: the API's own contract is absent = no change,
              // explicit null = clear, and a person who deleted the code meant clear.
              shelf_location: value === '' ? null : value,
            }),
          });
        } else if (state.column === 'price') {
          await apiFetch(`/api/v1/catalog/packaging/${row.selling_packaging_id}/prices`, {
            method: 'POST',
            body: JSON.stringify({
              selling_price: value.replace(/,/g, ''),
              price_source: 'manual',
              note: t('catalog.grid_price_note'),
            }),
          });
        }
        setEdit(null);
        setAnnouncement(t('catalog.grid_saved', { row: rowLabel(row), value }));
        setSavedFlash({ rowId: state.rowId, column: state.column });
        window.setTimeout(() => setSavedFlash(null), 4000);
        onSaved();
      } catch (error) {
        // THE SERVER'S SENTENCE IS THE TRUTH WHEN IT DISAGREES WITH OURS. The client localizes an error by
        // its code, which is right for a code whose sentence the screen owns - but on a money write the
        // server may know something the client cannot, and replacing its words with a generic sentence is
        // how a pharmacist gets told "invalid data" about a price the server refused for a stated reason.
        // The server's message is used when it sent one; the code's sentence is the fallback.
        const serverSaid =
          typeof (error as { message?: unknown })?.message === 'string'
            ? String((error as { message: string }).message).trim()
            : '';
        const generic = /^(validation error|unprocessable entity)$/i.test(serverSaid);
        const message = serverSaid && !generic ? serverSaid : formatApiErrorMessage(error);
        committed.current = false;
        setEdit((current) => (current ? { ...current, saving: false, error: message } : current));
        // ANNOUNCED ONCE. The alert above the sheet already carries field and reason; a second copy in the
        // status region made a screen reader say the whole refusal twice.
      }
    },
    [visible, branchId, onSaved],
  );

  // ---------------------------------------------------------------------------------------------
  // Paste. A pharmacist already has a sheet; copying a column of prices out of it and pasting them
  // into the grid is the difference between "looks like Excel" and "works like Excel". Nothing is
  // written until the person has seen the list of changes: a paste can touch forty prices, and a
  // money change with no preview is a change nobody agreed to.
  // ---------------------------------------------------------------------------------------------
  const buildPaste = useCallback(
    (
      text: string,
      anchor: { r: number; c: number },
    ): { changes: PasteChange[]; refused: string[] } => {
      const lines = text.replace(/\r/g, '').split('\n');
      if (lines.length > 0 && lines[lines.length - 1] === '') lines.pop();
      const matrix = lines.map((line) => line.split('\t'));
      const changes: PasteChange[] = [];
      const refused: string[] = [];
      matrix.forEach((line, dr) => {
        line.forEach((raw, dc) => {
          const row = visible[anchor.r + dr];
          const column = columns[anchor.c + dc];
          if (!row || !column) return;
          if (!isEditable(column.key) || !canEdit) {
            if (!refused.includes(column.label)) refused.push(column.label);
            return;
          }
          const from = cellText(row, column.key, currency);
          const to = raw.trim();
          if (to === from) return;
          changes.push({ rowId: row.id, rowLabel: rowLabel(row), column: column.key, from, to });
        });
      });
      return { changes, refused };
    },
    [visible, columns, canEdit, currency],
  );

  const onPaste = useCallback(
    (event: React.ClipboardEvent) => {
      if (edit) return;
      const text = event.clipboardData.getData('text/plain');
      if (!text) return;
      // THE PASTE LANDS WHERE THE CARET IS, NOT WHERE THE LAST STATE WRITE LEFT IT. `onFocus` sets the active
      // cell through React state, and a paste that arrives in the same tick still sees the previous cell - so
      // a block pasted into the price column was mapped from the name column and refused. The focused cell is
      // in the DOM; read it there, the same rule the key handler follows.
      const focused = (event.target as HTMLElement | null)?.closest?.(
        '[data-cell]',
      ) as HTMLElement | null;
      const anchor = focused?.dataset.cell
        ? (() => {
            const [r, c] = focused.dataset.cell.split('-').map(Number);
            return { r: r ?? 0, c: c ?? 0 };
          })()
        : active;
      const single = !text.includes('\t') && !text.trim().includes('\n');
      event.preventDefault();
      if (single) {
        startEdit(anchor.r, anchor.c, text.trim());
        return;
      }
      const { changes, refused } = buildPaste(text, anchor);
      if (refused.length > 0) {
        const message = t('catalog.grid_paste_refused', { columns: refused.join('، ') });
        setAnnouncement(message);
        return;
      }
      if (changes.length === 0) {
        setAnnouncement(t('catalog.grid_paste_noop'));
        return;
      }
      setPendingPaste({ changes });
    },
    [edit, active, startEdit, buildPaste],
  );

  const applyPaste = useCallback(async () => {
    if (!pendingPaste) return;
    setPasteBusy(true);
    let saved = 0;
    const failures: string[] = [];
    for (const change of pendingPaste.changes) {
      const row = visible.find((candidate) => candidate.id === change.rowId);
      if (!row) continue;
      try {
        if (change.column === 'name') {
          await apiFetch(`/api/v1/medications/${row.id}`, {
            method: 'PATCH',
            body: JSON.stringify({ trade_name_ar: change.to }),
          });
        } else if (change.column === 'manufacturer') {
          await apiFetch(`/api/v1/medications/${row.id}`, {
            method: 'PATCH',
            body: JSON.stringify({ manufacturer: change.to }),
          });
        } else if (change.column === 'shelf') {
          await apiFetch('/api/v1/inventory/settings', {
            method: 'PATCH',
            body: JSON.stringify({
              branch_id: branchId,
              medication_id: row.id,
              shelf_location: change.to === '' ? null : change.to,
            }),
          });
        } else if (change.column === 'price') {
          if (!row.selling_packaging_id) throw new Error(t('catalog.grid_no_price_level'));
          await apiFetch(`/api/v1/catalog/packaging/${row.selling_packaging_id}/prices`, {
            method: 'POST',
            body: JSON.stringify({
              selling_price: change.to.replace(/,/g, ''),
              price_source: 'manual',
              note: t('catalog.grid_price_note'),
            }),
          });
        }
        saved += 1;
      } catch (error) {
        failures.push(`${change.rowLabel}: ${formatApiErrorMessage(error)}`);
      }
    }
    setPasteBusy(false);
    setPendingPaste(null);
    setAnnouncement(
      failures.length === 0
        ? t('catalog.grid_paste_done', { n: String(saved) })
        : t('catalog.grid_paste_partial', {
            n: String(saved),
            failed: String(failures.length),
            reason: failures[0] ?? '',
          }),
    );
    onSaved();
  }, [pendingPaste, visible, branchId, onSaved]);

  // ---------------------------------------------------------------------------------------------
  // Keys. The grid is one control: arrows move, Enter edits or opens, Escape cancels, Home/End go to
  // the row's ends, Ctrl+Home/End go to the corners, and a printable character starts an edit.
  // ---------------------------------------------------------------------------------------------
  const onKeyDown = useCallback(
    (event: React.KeyboardEvent<HTMLTableElement>) => {
      const target = event.target as HTMLElement;
      const inEditor =
        target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT';
      if (inEditor) return;
      // THE CELL THE EVENT CAME FROM DECIDES, NOT THE ONE STATE THINKS IS ACTIVE. `onFocus` sets the active
      // cell through React state, and a key that arrives in the same tick as the focus still sees the previous
      // cell - so a person who tabs into a cell and presses Enter at once edited the cell before it. The
      // focused cell is in the DOM; read it there and let the state catch up.
      const focusedCell = target.closest?.('[data-cell]') as HTMLElement | null;
      const pos = focusedCell?.dataset.cell
        ? (() => {
            const [r, c] = focusedCell.dataset.cell.split('-').map(Number);
            return { r: r ?? 0, c: c ?? 0 };
          })()
        : active;
      const rtl = (document.documentElement.getAttribute('dir') ?? 'rtl') === 'rtl';
      const step = (delta: number) => (rtl ? -delta : delta);
      switch (event.key) {
        case 'ArrowDown':
          event.preventDefault();
          setActive((a) => {
            const next = clampActive({ r: a.r + 1, c: a.c });
            focusCell(next.r, next.c);
            return next;
          });
          return;
        case 'ArrowUp':
          event.preventDefault();
          setActive((a) => {
            const next = clampActive({ r: a.r - 1, c: a.c });
            focusCell(next.r, next.c);
            return next;
          });
          return;
        case 'ArrowLeft':
          event.preventDefault();
          setActive((a) => {
            const next = clampActive({ r: a.r, c: a.c + step(-1) });
            focusCell(next.r, next.c);
            return next;
          });
          return;
        case 'ArrowRight':
          event.preventDefault();
          setActive((a) => {
            const next = clampActive({ r: a.r, c: a.c + step(1) });
            focusCell(next.r, next.c);
            return next;
          });
          return;
        case 'Home':
          event.preventDefault();
          setActive((a) => {
            const next = clampActive({ r: event.ctrlKey || event.metaKey ? 0 : a.r, c: 0 });
            focusCell(next.r, next.c);
            return next;
          });
          return;
        case 'End':
          event.preventDefault();
          setActive((a) => {
            const next = clampActive({
              r: event.ctrlKey || event.metaKey ? visible.length - 1 : a.r,
              c: columns.length - 1,
            });
            focusCell(next.r, next.c);
            return next;
          });
          return;
        case 'Enter':
        case 'F2': {
          event.preventDefault();
          const row = visible[pos.r];
          const column = columns[pos.c];
          if (!row || !column) return;
          if (isEditable(column.key) && canEdit) {
            startEdit(pos.r, pos.c);
          } else {
            // THE READ-ONLY CELL IS NOT A DEAD END. Its value comes from somewhere this grid does not
            // own - a batch sum, a packaging price, an ingredient link - so Enter takes the person to
            // the surface that owns it, at that field, instead of refusing.
            onOpenRow(row.id);
          }
          return;
        }
        case 'Escape':
          setEdit(null);
          return;
        default:
          break;
      }
      if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
        if (startEdit(pos.r, pos.c, event.key)) event.preventDefault();
      }
    },
    [active, visible, columns, canEdit, startEdit, clampActive, focusCell, onOpenRow],
  );

  const gridWidth = 'min-w-5xl';
  const { ref: scrollRef, edges } = useOverflowEdges<HTMLDivElement>();

  // WHOLE COLUMNS AT FINGER WIDTHS, OR NONE.
  //
  // At 390 the frozen name column is 208px inside a 290px window, so 82px of the next column showed through -
  // and because a Latin ingredient is laid out left-to-right inside its cell, what showed was the END of the
  // word: «n», «n + acid», «nol». That is not a hint that there is more, it is a rendering accident that reads
  // as a broken column, and a fade cannot rescue it because at that width the sliver is mostly glyph.
  //
  // So at finger widths the frozen column takes the whole window: the sheet opens on one whole column and the
  // next begins exactly at the edge, where the fade says there is more. A pointer at 1024 and up keeps the
  // dense multi-column sheet. The width is set on the first <col> from a measurement rather than a breakpoint
  // guess, because the window at 390 is not a constant - it depends on the card, the padding and the shell.
  useEffect(() => {
    const scroller = scrollRef.current;
    const table = gridRef.current;
    if (!scroller || !table) return undefined;
    const apply = () => {
      const cols = table.querySelectorAll('colgroup > col');
      const firstCol = cols[0];
      const onHandCol = cols[1];
      if (!(firstCol instanceof HTMLElement) || !(onHandCol instanceof HTMLElement)) return;
      // THE SPLIT IS A QUESTION ABOUT THE WINDOW, NOT ABOUT THE POINTER AND NOT ABOUT THE CARD.
      // It was keyed on `(pointer: coarse)` as well as width, and headless Chrome reports a coarse pointer
      // with no mouse attached - so the pair ran at 1440 too, and the desktop sheet drew two columns where
      // the earlier pack drew eight. Keyed on the scroller's own width it then ran at a 1024 window, because
      // the card leaves that scroller 858px: the back-office screen got the phone layout and 952px of scroll,
      // worse than 1440. The window is the thing the arm names, so the window decides.
      const finger = window.matchMedia('(max-width: 1023px)').matches;
      setFingerLayout(finger);
      setPointerKind(
        window.matchMedia('(pointer: coarse)').matches ||
          window.matchMedia('(any-pointer: coarse)').matches
          ? 'coarse'
          : 'fine',
      );
      if (finger && scroller.clientWidth > 0) {
        // THE FROZEN COLUMN DOES NOT TAKE THE WHOLE WINDOW. It took it once, and every other column then
        // scrolled UNDERNEATH it - the sheet was one column wide in practice, and stock and price could not
        // be seen at a phone width at all. The name keeps 60% and the on-hand column takes the remaining
        // 40%, because those two are the counter's whole question: what is it, and can I sell it. Both are
        // measured from the scroller, not guessed from a breakpoint.
        const nameWidth = Math.round(scroller.clientWidth * 0.6);
        firstCol.style.width = `${nameWidth}px`;
        const secondCol = cols[1];
        if (secondCol instanceof HTMLElement) {
          secondCol.style.width = `${scroller.clientWidth - nameWidth}px`;
        }
        onHandCol.style.removeProperty('width');
      } else {
        firstCol.style.removeProperty('width');
        onHandCol.style.removeProperty('width');
      }
      // A FOCUSED CELL MUST NOT LAND UNDER THE FROZEN COLUMN. The browser scrolls a focused cell to the
      // scroller's leading edge, and the frozen column sits on that edge - so at a finger width the price
      // cell was scrolled into view and then painted over by the name column, and the hit test said so.
      // scroll-padding makes the browser leave the frozen column's width clear, for the keyboard and for
      // scrollIntoView alike, at every width rather than only where it happened to look fine.
      const frozenWidth = Math.round(firstCol.getBoundingClientRect().width);
      scroller.style.scrollPaddingInlineStart = `${frozenWidth}px`;
    };
    apply();
    const observer = new ResizeObserver(apply);
    observer.observe(scroller);
    return () => observer.disconnect();
  }, [scrollRef, visible.length]);

  return (
    <div className="space-y-2">
      {activeFilters.length > 0 && (
        <div
          className="flex flex-wrap items-center gap-2 text-xs text-ink-muted"
          data-catalog-filter-note=""
        >
          {/* THE FILTER SAYS HOW FAR IT REACHED. It narrows the rows that are loaded, and both numbers
              are printed because "no rows" from a page filter and "no rows" from the catalogue are
              different facts about the pharmacist's own data. */}
          <span>
            {t('catalog.grid_filter_note', {
              shown: String(visible.length),
              loaded: String(rows.length),
              total: String(totalInCatalogue ?? rows.length),
            })}
          </span>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-11 lg:group-data-[pointer=fine]:h-9"
            onClick={() => {
              setFilters({});
              setOpenFilter(null);
              setAnnouncement(t('catalog.grid_filter_cleared'));
            }}
          >
            {t('catalog.grid_filter_clear')}
          </Button>
        </div>
      )}

      {pendingPaste && (
        <div className="rounded-md border border-border bg-panel p-3" data-catalog-paste-preview="">
          <p className="text-sm font-semibold text-ink">
            {t(
              pendingPaste.changes.length === 1
                ? 'catalog.grid_paste_preview_one'
                : pendingPaste.changes.length <= 10
                  ? 'catalog.grid_paste_preview_few'
                  : 'catalog.grid_paste_preview_many',
              { n: String(pendingPaste.changes.length) },
            )}
          </p>
          <ul className="mt-2 max-h-40 space-y-1 overflow-auto text-xs text-ink-muted">
            {/* THE LOOP VARIABLE IS A PASTE EDIT, NOT MONEY. It was called `change`, and `change` is a
                money word in this product's own vocabulary (change due), so check:money charged
                {change.rowLabel} as a bare money render. The value is a row's label - a string - and the
                gate was reading the variable's name rather than its content. Renaming it here is the
                honest fix: the rule is right about `change` and this line is not change due. */}
            {pendingPaste.changes.slice(0, 12).map((paste) => (
              <li key={`${paste.rowId}-${paste.column}`} className="tabular-nums">
                {paste.rowLabel} —{' '}
                {columns.find((column) => column.key === paste.column)?.label ?? paste.column}
                {': '}
                {t('catalog.grid_paste_change', { from: paste.from || '—', to: paste.to || '—' })}
              </li>
            ))}
            {pendingPaste.changes.length > 12 && (
              <li>
                {t('catalog.grid_paste_more', { n: String(pendingPaste.changes.length - 12) })}
              </li>
            )}
          </ul>
          <div className="mt-2 flex gap-2">
            <Button
              type="button"
              size="sm"
              className="h-11 lg:group-data-[pointer=fine]:h-9"
              disabled={pasteBusy}
              onClick={() => void applyPaste()}
            >
              {pasteBusy ? t('catalog.grid_paste_applying') : t('catalog.grid_paste_apply')}
            </Button>
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="h-11 lg:group-data-[pointer=fine]:h-9"
              disabled={pasteBusy}
              onClick={() => {
                setPendingPaste(null);
                setAnnouncement(t('catalog.grid_paste_cancelled'));
              }}
            >
              {t('users.cancel')}
            </Button>
          </div>
        </div>
      )}

      {/* THE ONE LIVE REGION. A cell edit saves without a toast - a toast per cell is noise on a sheet
          somebody is typing into - so the result is announced here, once, in words. */}
      <p className="sr-only" role="status" aria-live="polite" data-catalog-live="">
        {announcement}
      </p>

      {/* A REFUSED WRITE NAMES ITS FIELD AND ITS REASON, ON A LINE THAT CAN HOLD A SENTENCE. */}
      {edit?.error && editColumn && (
        <p
          role="alert"
          data-catalog-refusal=""
          className="rounded-sm border border-danger-border bg-danger-soft px-2 py-1.5 text-sm leading-6 text-danger-ink"
        >
          {t('catalog.grid_refused', { field: editColumn.label, message: edit.error })}
        </p>
      )}

      {/* THE EDGE THAT HAS MORE COLUMNS SAYS SO. The frozen name column is the start edge, so only the end
          can ever be the one with content beyond it - and the fade is drawn in the card's own colour, not
          the page's, because a fade in another surface's colour is a stripe that reads as a defect. */}
      <div
        ref={scrollRef}
        // A SHEET KEEPS ITS HEADINGS WHILE THE ROWS MOVE. The header row is sticky to the sheet's own
        // scroller, and the scroller had no height - so nothing ever scrolled inside it and the heading
        // could not pin anywhere. It is a pane at every width now, with the filter row riding under it.
        // THE LAST ROW'S EDGE HAS ROOM TO LAND. The sheet is a bordered scroll pane, and with the border and
        // border-collapse the final row's bottom edge came to rest 1px past the pane's content box at 390 -
        // measured by check:overflow's harness arm at two viewport heights (819..901 in 900px, 1319..1401 in
        // 1400px), so it was not the height but the box. Two pixels of padding under the last row put the whole
        // row inside the pane; the padding is inside the scroller, so it scrolls with the content and cannot
        // hide anything.
        className="group relative max-h-[calc(100dvh_-_15rem)] overflow-auto rounded-md border border-border pb-0.5 lg:max-h-[calc(100vh_-_17rem)]"
        data-hscroll="intended"
        data-catalog-scroller=""
        data-pointer={pointerKind}
      >
        <table
          ref={gridRef}
          role="grid"
          aria-label={t('catalog.title')}
          aria-rowcount={visible.length + 1}
          aria-colcount={columns.length}
          className={`${gridWidth} w-full table-fixed border-collapse text-sm`}
          onKeyDown={onKeyDown}
          onPaste={onPaste}
        >
          <colgroup>
            {orderedColumns.map((column) => (
              <col key={column.key} className={column.width} />
            ))}
          </colgroup>
          <thead>
            <tr className="h-11 lg:h-12">
              {orderedColumns.map((column, c) => {
                const sorted = column.sortKey && sort.column === column.sortKey;
                const filterValue = filters[column.key] ?? '';
                return (
                  <th
                    key={column.key}
                    scope="col"
                    aria-sort={
                      sorted
                        ? sort.direction === 'asc'
                          ? 'ascending'
                          : 'descending'
                        : column.sortKey
                          ? 'none'
                          : undefined
                    }
                    className={[
                      'sticky top-0 z-40 border-b border-border bg-surface p-0 text-start align-middle',
                      c === 0 ? 'start-0 z-30 border-e' : '',
                      column.numeric ? 'text-end' : '',
                    ].join(' ')}
                  >
                    <div
                      className={[
                        'flex items-center gap-1',
                        column.numeric ? 'justify-end' : '',
                      ].join(' ')}
                    >
                      {column.sortKey ? (
                        <button
                          type="button"
                          className="flex h-11 min-w-0 flex-1 items-center gap-1 px-2 text-start text-xs font-semibold text-ink hover:bg-primary-50 disabled:cursor-not-allowed disabled:text-ink-faint lg:h-12"
                          aria-label={t('catalog.grid_sort_by', { column: column.label })}
                          disabled={!sort.sortable}
                          onClick={() => sort.onSort(column.sortKey as CatalogSortColumn)}
                        >
                          <span className="min-w-0 leading-tight">{column.label}</span>
                          {/* THE SORT INDICATOR DECLARES ITS SIDE. It is written after the label, so in a
                              right-to-left row it paints at the inline end - and check:icons counted these four
                              headers as "no declared side" at both widths: a label with an icon and no statement
                              about where the icon belongs. The wrapper is the declaration and nothing else - no
                              gap, no order - so the header paints exactly as it did before. */}
                          <span data-icon-slot="end" className="inline-flex shrink-0">
                            <Icon
                              name={
                                sorted
                                  ? sort.direction === 'asc'
                                    ? 'chevron_up'
                                    : 'chevron_down'
                                  : 'chevron_sort'
                              }
                              size={12}
                              className={sorted ? 'text-primary-600' : 'text-ink-faint'}
                            />
                          </span>
                        </button>
                      ) : (
                        <span className="min-w-0 flex-1 px-2 text-xs font-semibold leading-tight text-ink">
                          {column.label}
                        </span>
                      )}
                      <button
                        type="button"
                        className={[
                          'flex h-11 w-11 shrink-0 items-center justify-center rounded-sm text-ink-muted hover:bg-primary-50 lg:group-data-[pointer=fine]:h-12 lg:group-data-[pointer=fine]:w-9',
                          filterValue ? 'text-primary-600' : '',
                        ].join(' ')}
                        aria-label={t('catalog.grid_filter_column', { column: column.label })}
                        aria-expanded={openFilter === column.key}
                        aria-controls={`catalog-filter-${column.key}`}
                        onClick={() =>
                          setOpenFilter((current) => (current === column.key ? null : column.key))
                        }
                      >
                        <Icon name="filter" size={12} />
                      </button>
                    </div>
                  </th>
                );
              })}
            </tr>
            {openFilter && (
              <tr className="h-11 lg:group-data-[pointer=fine]:h-9" data-catalog-filter-row="">
                {orderedColumns.map((column, c) => (
                  <th
                    key={column.key}
                    className={[
                      'sticky top-11 z-20 border-b border-border bg-surface p-1 lg:top-12',
                      c === 0 ? 'start-0 z-30 border-e' : '',
                    ].join(' ')}
                  >
                    {openFilter === column.key ? (
                      <Input
                        id={`catalog-filter-${column.key}`}
                        ref={filterInput}
                        value={filters[column.key] ?? ''}
                        aria-label={t('catalog.grid_filter_column', { column: column.label })}
                        placeholder={t('catalog.grid_filter_placeholder')}
                        className="h-11 px-2 text-xs lg:group-data-[pointer=fine]:h-9"
                        onChange={(event) =>
                          setFilters((current) => ({
                            ...current,
                            [column.key]: event.target.value,
                          }))
                        }
                        onKeyDown={(event) => {
                          if (event.key === 'Escape') {
                            setFilters((current) => ({ ...current, [column.key]: '' }));
                            setOpenFilter(null);
                          }
                          if (event.key === 'Enter') setOpenFilter(null);
                        }}
                      />
                    ) : null}
                  </th>
                ))}
              </tr>
            )}
          </thead>
          <tbody>
            {visible.map((row, r) => {
              const editingHere = edit && edit.rowId === row.id ? edit : null;
              return (
                <tr
                  key={row.id}
                  className="group h-11 border-b border-border last:border-b-0 hover:bg-primary-50 lg:group-data-[pointer=fine]:h-9"
                >
                  {orderedColumns.map((column, c) => {
                    const isActive = active.r === r && active.c === c;
                    const editing = editingHere && editingHere.column === column.key;
                    const common = [
                      'relative border-e border-border p-0 align-middle',
                      c === 0 ? 'sticky start-0 z-10 bg-surface group-hover:bg-primary-50' : '',
                      // DECIMALS LINE UP IN THE COLUMN WHERE MONEY IS COMPARED. End-aligned in an RTL
                      // document, every price started at the same x and ended wherever it ended, so 98.50
                      // and 184.00 did not share a decimal point. Starting at the same edge lines the
                      // decimals up, because every price carries two.
                      column.numeric ? 'text-start tabular-nums' : '',
                      isActive ? 'outline outline-2 -outline-offset-2 outline-primary-500' : '',
                    ].join(' ');
                    return (
                      <td
                        key={column.key}
                        role="gridcell"
                        data-cell={`${r}-${c}`}
                        data-catalog-cell={`${column.key}`}
                        aria-readonly={isEditable(column.key) ? undefined : true}
                        aria-colindex={c + 1}
                        // A GRID CELL IS NAMED BY ITS COLUMN AND ITS VALUE. Without this a screen reader
                        // moving cell to cell reads a bare number with no heading attached - the column
                        // header is visual, and `scope="col"` association is not announced by every
                        // reader in grid mode. It also keeps two cells from carrying one name.
                        aria-label={`${column.label}: ${spokenValue(row, column)}`}
                        tabIndex={isActive ? 0 : -1}
                        className={common}
                        onFocus={() => setActive({ r, c })}
                        onDoubleClick={() => {
                          if (isEditable(column.key) && canEdit) startEdit(r, c);
                          else onOpenRow(row.id);
                        }}
                      >
                        {savedFlash &&
                          savedFlash.rowId === row.id &&
                          savedFlash.column === column.key && (
                            <span
                              data-catalog-saved=""
                              // INSIDE THE CELL. Straddling the top border put the chip on the header's
                              // padding and made a 36px row look like a 42px one. The end side of a numeric
                              // cell is empty space, so the chip lives there without covering the value.
                              className="pointer-events-none absolute top-0.5 end-1 z-10 rounded-sm border border-success-border bg-success-soft px-1 text-[9px] leading-3 text-success-ink"
                            >
                              {t('catalog.grid_saved_short')}
                            </span>
                          )}
                        {editing && edit ? (
                          <div className="p-0.5">
                            <input
                              autoFocus
                              value={edit.draft}
                              dir={
                                column.key === 'price' || column.key === 'shelf' ? 'ltr' : 'auto'
                              }
                              inputMode={column.key === 'price' ? 'decimal' : undefined}
                              aria-label={`${column.label} — ${rowLabel(row)}`}
                              aria-invalid={edit.error ? true : undefined}
                              disabled={edit.saving}
                              className={[
                                // THE CELL A PHARMACIST TYPES A PRICE INTO IS 44 TALL WHERE THE FINGER IS. It was 40 at 390 and 768 -
                                // the two arms where a thumb does the typing - and a missed digit on a money field is a
                                // wrong price on the shelf. 28 with a pointer at 1024 and up, where the grid is dense.
                                'h-11 w-full min-w-0 rounded-sm border bg-panel px-1.5 text-sm lg:group-data-[pointer=fine]:h-9',
                                edit.error
                                  ? 'border-danger text-ink'
                                  : 'border-border-control text-ink',
                                column.numeric ? 'text-end tabular-nums' : '',
                              ].join(' ')}
                              onChange={(event) =>
                                setEdit({ ...edit, draft: event.target.value, error: null })
                              }
                              onBlur={() => {
                                if (!edit.saving && !committed.current) void commit(edit);
                              }}
                              onKeyDown={(event) => {
                                if (event.key === 'Enter') {
                                  event.preventDefault();
                                  event.stopPropagation();
                                  void commit(edit);
                                } else if (event.key === 'Escape') {
                                  event.preventDefault();
                                  event.stopPropagation();
                                  committed.current = false;
                                  setEdit(null);
                                  focusCell(r, c);
                                } else if (event.key === 'Tab') {
                                  event.preventDefault();
                                  committed.current = false;
                                  void commit(edit);
                                  const next = clampActive({ r, c: c + (event.shiftKey ? -1 : 1) });
                                  setActive(next);
                                  focusCell(next.r, next.c);
                                }
                              }}
                            />
                            {edit.error && (
                              // THE SENTENCE DOES NOT FIT IN THE CELL, SO IT DOES NOT LIVE THERE. At 390 the
                              // refusal was severed mid-word inside a 124px price cell («راج» / «الحقو») and
                              // named neither the field nor a reason. The cell carries a marker; the sentence
                              // is announced and drawn above the sheet, where a person can read it.
                              <span className="mt-0.5 block text-xs leading-tight text-danger">
                                {t('catalog.grid_refused_short')}
                              </span>
                            )}
                          </div>
                        ) : (
                          <CellBody
                            row={row}
                            column={column}
                            currency={currency}
                            onOpenRow={onOpenRow}
                          />
                        )}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
            {visible.length === 0 && (
              <tr className="h-11 lg:group-data-[pointer=fine]:h-9">
                <td colSpan={orderedColumns.length} className="p-3 text-sm text-ink-muted">
                  <span className="me-2">{t('catalog.grid_filter_empty')}</span>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="h-11 lg:group-data-[pointer=fine]:h-9"
                    onClick={() => {
                      setFilters({});
                      setOpenFilter(null);
                    }}
                  >
                    {t('catalog.grid_filter_clear')}
                  </Button>
                </td>
              </tr>
            )}
          </tbody>
        </table>
        <OverflowFades
          edges={{ ...edges, start: false }}
          from="var(--panel)"
          className="pointer-events-none absolute inset-y-0 z-20 w-10 [inset-inline-end:0]"
        />
        {/*
          A FADE ALONE IS NOT A CUE WHEN THE SURFACE AND THE PAGE ARE THE SAME COLOUR. In light the panel is
          white and the page is white, so a gradient to the panel colour is a gradient to nothing: the scorer
          read the 390 frame and found no cue at all beside the fragments. So the edge carries a control a
          person can press - 44px, at the edge that has more, moving the sheet by most of a window - and the
          button is the cue. It is the same rule the grid follows everywhere: an affordance a reader can act
          on, not a tint that asks them to infer one.
        */}
        {edges.end && (
          <button
            type="button"
            aria-label={t('catalog.grid_more_columns')}
            className="absolute top-1/2 z-30 flex h-11 w-11 -translate-y-1/2 items-center justify-center rounded-full border border-border-control bg-panel text-ink shadow-sm [inset-inline-end:2px] hover:bg-primary-50"
            onClick={() => {
              const scroller = scrollRef.current;
              if (!scroller) return;
              const rtl = getComputedStyle(scroller).direction === 'rtl';
              scroller.scrollBy({
                left: (rtl ? -1 : 1) * Math.round(scroller.clientWidth * 0.8),
                behavior: 'smooth',
              });
            }}
          >
            <Icon name="chevron_down" size={16} className="rotate-90 rtl:-rotate-90" />
          </button>
        )}
      </div>
      <p className="text-xs text-ink-muted" data-catalog-grid-hint="">
        {t('catalog.grid_hint')}
      </p>
    </div>
  );
}

function CellBody({
  row,
  column,
  currency,
  onOpenRow,
}: {
  row: CatalogRow;
  column: ColumnDef;
  currency: string;
  onOpenRow: (id: string) => void;
}) {
  if (column.key === 'name') {
    return (
      <div className="flex min-w-0 items-start gap-1 px-2 py-0.5">
        <div className="min-w-0 flex-1">
          {/* NO CLAMPED DRUG NAME, the rule this screen has carried since its first round: a name that
              does not fit wraps, and the row grows. A grid that cut names to keep every row one line
              would be the one thing a spreadsheet is worse at than a table, and a pharmacist cannot
              tell which form is out when the form is the part that was cut. */}
          <span
            dir="auto"
            data-catalog-name="primary"
            className="block break-words font-semibold leading-normal text-ink"
          >
            {/* A ROW WITHOUT AN ARABIC NAME STILL HAS A NAME. This cell printed «بلا اسم عربي» while its
                own aria-label, built from the same row, said «الدواء: Panadol Extra 24 tabs» - the screen
                told a pharmacist there was no name when it knew the name. The Latin trade name is what the
                box says and what the customer says, so it is what the column shows; the missing Arabic name
                stays a fact for the review queue, which is where somebody can act on it. */}
            {row.trade_name_ar?.trim()
              ? row.trade_name_ar
              : row.trade_name?.trim()
                ? row.trade_name
                : t('catalog.arabic_without')}
            {/* WHERE THE ROW CAME FROM RIDES ON THE NAME'S OWN LAST LINE, not on a line of its own:
                a second line per row is a third of the rows on a dense sheet, and the provenance is a
                footnote to the name rather than a fact of its own. */}
            {row.provenance && (
              <span className="ms-1.5 whitespace-nowrap text-xs font-normal text-ink-muted">
                {provenanceLabel(row.provenance)}
              </span>
            )}
          </span>
          {/* THE WORDS ON THE BOX STAY ON THE ROW. The Arabic name is primary and comes first, but in
              an Egyptian pharmacy the customer says the trade name and the pack in their hand is
              printed with it - so a row that showed only the Arabic name hid the words a pharmacist
              matches against the box. The second line appears only when there IS a second name: a row
              whose only name is the Latin one prints it once, as the primary. */}
          {row.trade_name_ar?.trim() &&
          row.trade_name?.trim() &&
          row.trade_name.trim() !== row.trade_name_ar.trim() ? (
            <span
              dir="auto"
              data-catalog-name="trade"
              className="block break-words text-xs leading-normal text-ink-muted"
            >
              {row.trade_name}
            </span>
          ) : null}
        </div>
        <button
          type="button"
          className="flex h-11 w-11 shrink-0 items-center justify-center rounded-sm text-ink-muted hover:bg-primary-100 hover:text-primary-700 lg:group-data-[pointer=fine]:h-9 lg:group-data-[pointer=fine]:w-9"
          aria-label={t('catalog.grid_open_row', { row: rowLabel(row) })}
          onClick={() => onOpenRow(row.id)}
        >
          <Icon name="chevron_down" size={12} className="rtl:-scale-x-100 -rotate-90" />
        </button>
      </div>
    );
  }
  if (column.key === 'on_hand') {
    const count = Number(row.on_hand ?? 0);
    // A PRODUCT THIS BRANCH HAS NEVER RECEIVED HAS NO STOCK FIGURE TO PRINT. "0" is a quantity,
    // and it reads as "we had it and sold it all" - so a product that cannot be sold at all until
    // stock arrives was wearing the same badge as one that needs reordering. The cell says which
    // fact it is; the number comes back the moment a batch exists.
    if (row.never_received === true) {
      return (
        <div className="px-2 py-0.5 text-start">
          <span className="block text-xs leading-normal text-ink-muted">
            {t('catalog.stock_never_received')}
          </span>
        </div>
      );
    }
    return (
      <div className="px-2 py-0.5 text-start">
        {count === 0 ? (
          // Out of stock differs by SHAPE, not only by colour: the zero is the one number on this
          // screen a pharmacist must see without reading it, and the badge is what survives a
          // colour-vision difference.
          <Badge tone="danger" className="px-1.5 tabular-nums">
            {row.on_hand ?? '0'}
          </Badge>
        ) : (
          // ON-HAND IS AN ANSWER, NOT A CAPTION. It sits beside the frozen name now - the column that
          // answers "can I sell it" - and it was drawing in muted grey, which is the weight this screen
          // uses for a detail nobody is reading. A pharmacist reads this number.
          //
          // AND IT READS FROM THE NAME OUTWARDS. End-aligned, the count sat hard against the scroller's
          // edge, under the overflow fade that says "more columns that way" - so the one number the second
          // column exists for was drawn at the lowest contrast on the screen. The header above it starts at
          // the same edge, so the value now starts there too.
          <span className="block truncate tabular-nums text-ink">{row.on_hand ?? '—'}</span>
        )}
      </div>
    );
  }
  if (column.key === 'price') {
    return (
      <div className="px-2 py-0.5">
        <span className="block truncate">
          {row.selling_price == null ? (
            <span className="text-ink-muted">{t('catalog.unpriced')}</span>
          ) : currency ? (
            formatAmount(row.selling_price)
          ) : (
            row.selling_price
          )}
        </span>
      </div>
    );
  }
  if (column.key === 'shelf') {
    return (
      <div className="px-2 py-0.5">
        <span dir="ltr" className="block truncate font-mono text-xs text-ink">
          {row.shelf_location?.trim() ? (
            row.shelf_location
          ) : (
            <span className="text-ink-muted">{t('catalog.grid_shelf_unset')}</span>
          )}
        </span>
      </div>
    );
  }
  if (column.key === 'status') {
    return (
      <div className="flex flex-wrap items-center gap-1 px-2 py-0.5">
        {statusFacts(row).map((fact) => (
          <Badge
            key={fact}
            tone={
              fact === t('catalog.status_out') || fact === t('catalog.status_inactive')
                ? 'danger'
                : fact === t('catalog.status_prescription')
                  ? 'warning'
                  : 'neutral'
            }
          >
            {fact}
          </Badge>
        ))}
      </div>
    );
  }
  // A PLAIN VALUE CELL: ingredient, manufacturer or barcode, each read from its OWN field. A fallback
  // chain here once printed the barcode under the manufacturer's heading, and a cell that shows another
  // column's value is worse than an empty one: it is a wrong fact wearing the right label.
  const value =
    column.key === 'ingredient'
      ? row.scientific_name
      : column.key === 'manufacturer'
        ? row.manufacturer
        : row.primary_barcode;
  return (
    <div className="px-2 py-0.5">
      <span
        dir={column.dir ?? 'auto'}
        className={[
          'block break-words leading-normal',
          column.key === 'barcode' ? 'font-mono text-xs text-ink-muted' : 'text-ink',
        ].join(' ')}
      >
        {value?.trim() || <span className="text-ink-muted">{t('catalog.grid_blank')}</span>}
      </span>
    </div>
  );
}
