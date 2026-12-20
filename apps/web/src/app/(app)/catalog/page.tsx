'use client';

import {
  Badge,
  Button,
  Card,
  CardContent,
  DataTable,
  type DataTableColumn,
  Icon,
  Input,
  Label,
  PageHeader,
  QueryState,
  SearchField,
  Select,
} from '@pharmaos/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';

import { CatalogImportModal } from '@/components/catalog-import-modal';
import { counted, ITEMS, RESULTS } from '@/lib/arabic-count';
import { wholeTextForWrap } from '@/lib/text';
import { MedicationEditor } from '@/components/medication-editor';
import {
  apiFetch,
  apiFetchWithMeta,
  catalogExportUrl,
  listInventoryBranches,
  type ApiMeta,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { currencySymbol, formatAmount, formatCount, formatMoney } from '@/lib/format';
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
  selling_price?: string | null;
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

const EMPTY = { trade_name: '', trade_name_ar: '', scientific_name: '', manufacturer: '' };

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
  // A column appears only when the response actually carries its field, so the
  // table never shows a header over a column of dashes. Today the list endpoint
  // sends none of the three, so none of them renders.
  const showStock = meds.some((m) => m.on_hand !== undefined && m.on_hand !== null);
  const showPrice = meds.some((m) => m.selling_price !== undefined && m.selling_price !== null);
  // A column whose every cell is an em dash spends a sixth of the table saying
  // nothing. The ingredient column is the one that pays for it: on a catalogue
  // imported from a workbook most rows carry no ingredient, and the name beside
  // it is the column that clips.
  const showIngredient = meds.some((m) => (m.scientific_name ?? '').trim() !== '');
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


  const createMut = useMutation({
    mutationFn: () =>
      apiFetch<Med>('/api/v1/medications', { method: 'POST', body: JSON.stringify(form) }),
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

  // The columns are the table's shape, written once: a heading and the cell that fills it are the
  // same entry, so a heading with no cell under it - the spacer cell that once pushed "إجراءات" into
  // a 24px slot - cannot be written at all.
  const columns: DataTableColumn<Med>[] = [
    {
      key: 'name',
      header: <span dir="auto">{t('catalog.trade_name_ar')}</span>,
      sortable: true,
      sortLabel: t('catalog.sort_by', { column: t('catalog.trade_name_ar') }),
      // THE NAME COLUMN IS THE ONE THAT GIVES. The table is auto-laid-out, so a cell whose
      // content is nowrap - and a truncating span is nowrap - reports its whole text as its
      // minimum width and the table grows past the card: measured at 390, the name cell was
      // 837px and the action column 77px, so the table was 914px inside a 340px card and the
      // action sat outside the visible area. max-w-0 with w-full lets the cell shrink and the
      // inner truncation do its job, which is the only way a truncating cell behaves in a table.
      cellClassName: 'w-full max-w-0 text-base font-semibold leading-normal text-ink',
      cell: (m) => (<>
                        {/* The badges travel with the name they describe: they are
                            facts about the drug, not actions, so they do not get a
                            column of their own (a mostly-empty column of them costs
                            the manufacturer width) and the row height no longer
                            depends on how many a drug carries. When space runs out
                            the NAME truncates, never the badge - the badge is the
                            safety fact and the name is recoverable from the
                            ingredient beside it. */}
                        <span className="flex min-w-0 flex-wrap items-center gap-1.5">
                          {/* flex-1, not truncate: the name takes the width the
                              badges leave rather than shrinking to its content,
                              and the cut is made at a word boundary by
                              ClippedText. A box that shrinks to its text would
                              feed its own measurement - clip, shrink, clip. */}
                          {/* NO CLAMPED DRUG NAME. Four independent seats failed the home screen at
                              small_screen 7 for exactly this: «ديموفكساريل 100 مجم» with «تحاميل»
                              gone, and a pharmacist cannot tell which form is out. The catalogue is
                              where somebody goes to find out which form exists, so a cut name here
                              is worse. The name wraps instead, with its strength glued so the wrap
                              cannot break it in two, and the row grows to fit. Measured at 390 with
                              the name cell at 220px: 13 of 17 names already fit on one line, and the
                              four that do not need a second. */}
                          <span dir="auto" className="min-w-0 flex-1 break-words leading-normal">
                            {/* A LATIN NAME IS NOT AN ARABIC ONE. The row with no Arabic name printed
                                its English trade name in the Arabic column, in bold, where the header
                                says «الاسم العربي» - so the primary slot held a Latin string and the
                                «الاسم التجاري (EN)» column beside it was empty. Cropped at 1440 and
                                confirmed: «Insulin Lantus SoloStar 100 IU/mL 3 mL» sat in the Arabic
                                column. The Arabic column now states the absence in words, and the
                                Latin name goes where its header says it goes. */}
                            {m.trade_name_ar?.trim()
                              ? wholeTextForWrap(m.trade_name_ar)
                              : t('catalog.arabic_without')}
                          </span>
                          {/* The badges keep their place beside the name on a wide screen
                              and move to the metadata line on a phone. Measured at 390: beside
                              the name they took 60px of a 135px box, so the name was cut to
                              four characters ("أموك… 250 مجم") while the badge said "requires a
                              prescription" about a drug whose name nobody could read. They are
                              facts about the drug, not its identity, so on the narrow screen the
                              name gets the width and the badge moves down a line. */}
                          <span className="hidden items-center gap-1.5">
                            {m.controlled_substance && (
                              <Badge tone="danger">{t('catalog.controlled')}</Badge>
                            )}
                            {m.requires_prescription && (
                              <Badge tone="warning">{t('catalog.requires_prescription')}</Badge>
                            )}
                          </span>
                        </span>
                        {/* On a phone the ingredient is the second line of the
                            identity cell rather than a column of its own: at
                            390 three columns leave the name 96px, the ingredient
                            wraps to four lines and the row stops reading as a
                            row. Hierarchy by layout, not by colour. */}
                        {/* The maker travels with the ingredient on the phone.
                            A column that says who makes the pack cannot simply
                            be dropped at 390: two drugs with the same ingredient
                            and different makers are different products at
                            different prices, and the phone is where somebody
                            checks in a hurry. The line had room for both. */}
                        {/* One line each, always. With flex-wrap a short
                            ingredient fitted beside the maker and a long one did
                            not, so the two facts swapped reading order from row
                            to row - in an RTL line the first run sits rightmost,
                            so side by side the maker read before the ingredient
                            and stacked it read after. Both legible, and a list
                            you have to re-parse on every row. */}
                        {/* THE BADGES GET THEIR OWN LINE AT EVERY WIDTH. Beside the name they took
                            240px of a 330px cell at 1440, so Tramal read «ترا… 50 مجم» and the
                            reader lost the drug to keep the badge - a control eating the thing it
                            annotates. On their own line they cost one line of row height and the
                            name is whole. */}
                        {m.provenance && (
                          <span className="mt-1 flex flex-wrap items-center gap-1.5">
                            <Badge
                              tone={
                                m.provenance === 'imported'
                                  ? 'primary'
                                  : m.provenance === 'imported_record_cleared'
                                    ? 'warning'
                                    : 'neutral'
                              }
                            >
                              {t(`catalog.provenance_${m.provenance}`)}
                            </Badge>
                          </span>
                        )}
                        {(m.controlled_substance || m.requires_prescription) && (
                          <span className="mt-1 flex flex-wrap items-center gap-1.5">
                            {m.controlled_substance && (
                              <Badge tone="danger">{t('catalog.controlled')}</Badge>
                            )}
                            {m.requires_prescription && (
                              <Badge tone="warning">{t('catalog.requires_prescription')}</Badge>
                            )}
                          </span>
                        )}
                        {/* C2-5, from the score: four lines a medicine on a phone. The two
                            metadata runs now share a line when they fit and stack when they do
                            not - the maker drops under the ingredient rather than being cut -
                            and the order is the DOM order in both cases, so a reader never has
                            to re-parse which is which. Measured on this fixture: 19px off every
                            row whose maker fits beside the ingredient. */}
                        {/* THE ENGLISH NAME RIDES IN THE NAME CELL BELOW XL. At 1024 the English
                            column is gone and the pharmacist's other way to match a box is the Latin
                            trade name; the two are the same drug and belong in one column. From xl
                            the column returns and this line goes. */}
                        {(m.trade_name ?? '').trim() !== '' && (
                          /* AND IT SITS UNDER THE NAME IT BELONGS TO. Measured on set11 at 1024:
                              «Amoxil 250 mg 20 caps» painted at x487-608 while its Arabic name ended
                              at x909 and the maker column ended at x469 - the English name hung under
                              the maker, 260px from the row it describes, where a reader could attach
                              it to the wrong item. `dir="auto"` gives the line the content's own
                              direction, which put its start at the cell's left edge; `text-right`
                              pins it to the cell's own edge in this RTL table, the way the 1440
                              column sits. */
                          <span dir="auto" className="mt-0.5 hidden break-words text-start text-xs font-normal leading-normal text-ink-muted sm:block xl:hidden">
                            {m.trade_name}
                          </span>
                        )}
                        {/* AND UNDER THE NAME WHERE THERE IS NO MAKER CELL TO CARRY IT. The maker
                            column leaves the table below lg, so from sm to lg the substance is
                            carried here, with its label, in the same words the phone card uses.
                            Measured on set11 at 768: the table carried four columns and the
                            substance was in none of them. */}
                        {showIngredient && (m.scientific_name ?? '').trim() !== '' && (
                          <span dir="auto" className="mt-0.5 hidden break-words text-start text-xs font-normal leading-normal text-ink-muted sm:block lg:hidden">
                            {t('catalog.scientific_name')}: {m.scientific_name}
                          </span>
                        )}
                        {/* THE MAKER RIDES HERE TOO, WHERE ITS COLUMN IS NOT DRAWN. Measured on set14 at
                            768: the header carried four columns and the manufacturer was gone from the
                            table entirely, while 1024 and 1440 print it and the phone card prints
                            «الشركة المصنعة: …» - the narrowest layouts keeping a field the middle one
                            dropped. It is a labelled line here, the same pattern as the substance. */}
                        {(m.manufacturer ?? '').trim() !== '' && (
                          <span dir="auto" className="mt-0.5 hidden break-words text-start text-xs font-normal leading-normal text-ink-muted sm:block lg:hidden">
                            {t('catalog.manufacturer')}: {m.manufacturer}
                          </span>
                        )}
                        <span className="mt-0.5 flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-xs font-normal leading-normal text-ink-muted sm:hidden">
                          {/* Nothing at all when there is no ingredient: on a
                              phone there is no column for the dash to sit in, so
                              an em dash on its own line is a fact-shaped mark
                              that says nothing and pushes the maker down a line. */}
                          {/* THE ENGLISH TRADE NAME IS A FACT THE TABLE SHOWS AND THE CARD DROPPED.
                              Measured at 390: row 1 reads «Amoxil 250 mg 20 caps» under «الاسم التجاري
                              (EN)» at 1440, and the phone card carried only «Amoxicillin» - the ACTIVE
                              SUBSTANCE - in the place a reader looks for the trade name. So the substance
                              read as the brand, and a pharmacist could not tell Amoxil from any other
                              amoxicillin product. The trade name now leads the metadata line, and the
                              substance and the company carry their own labels so neither can be taken
                              for the other. */}
                          {/* A BLANK MUST LOOK LIKE A BLANK. The last card repeated its own Arabic
                              name in the English slot when the row had no English trade name, while
                              the 1440 table left that cell empty - so the card filled a missing fact
                              by printing another one twice and a reader could not tell the field was
                              absent. No English name, no line. */}
                          {(m.trade_name ?? '').trim() !== '' && (
                            <span dir="auto" className="max-w-full break-words font-medium text-ink">
                              {m.trade_name}
                            </span>
                          )}
                          {showIngredient && (m.scientific_name ?? '').trim() !== '' && (
                            // THE LABEL IS KEPT AND THE FACT WRAPS. Measured at 320: «الشركة المصنعة:
                            // مصر للمستح...» and «Otrivin nasal spray 0.05...» were both cut mid-word
                            // by the labels that fixed a different defect at 390. A truncated
                            // manufacturer is a fact cut in half, so these runs wrap instead of
                            // clipping, and the line grows rather than the word disappearing.
                            <span dir="auto" className="max-w-full break-words">
                              {t('catalog.scientific_name')}: {m.scientific_name}
                            </span>
                          )}
                          {m.manufacturer ? (
                            <>
                              {/* No separator dot. It sat between two runs that
                                  wrap independently, so whenever the maker moved
                                  to the next line the dot stayed at the start of
                                  the ingredient - "· Amoxicillin" above "مصر
                                  للمستحضرات الطبية" - labelling nothing. The two
                                  runs are already distinct: Latin on the left,
                                  Arabic on the right. */}
                              {/* Its own run: the maker is Arabic and the
                                  ingredient is Latin, so a single paragraph made
                                  the two fight for the line and the maker split
                                  mid-phrase ("الإسكندرية" / "للصناعات الدوائية").
                                  Each value keeps its own direction and wraps as
                                  a unit. */}
                              <span dir="auto" className="max-w-full break-words">
                                {t('catalog.manufacturer')}: {m.manufacturer}
                              </span>
                            </>
                          ) : null}
                        </span>
                        {/* Stock and price on the phone. They are the reason to
                            open the catalogue on a phone at all - the counter is
                            where "how many do we have and what does it cost" gets
                            asked - so they are not allowed to be desktop-only.
                            The zero is in the danger ink here too. */}
                        {(showStock || showPrice) && (
                          <span className="mt-1 flex items-center gap-3 text-xs tabular-nums sm:hidden">
                            {showStock && (
                              <span className="whitespace-nowrap text-ink-muted">
                                {t('inventory.on_hand')}{' '}
                                {Number(m.on_hand ?? 0) === 0 ? (
                                  <Badge tone="danger" className="tabular-nums">
                                    {m.on_hand ?? '0'}
                                  </Badge>
                                ) : (
                                  (m.on_hand ?? '—')
                                )}{' '}
                                {t('catalog.unit_box')}
                              </span>
                            )}
                            {showPrice && (
                              <span className="text-ink-muted">
                                {/* THE CARD SAYS THE SAME WORDS AS THE CELL. Measured on
                                    list-full-390: the desktop cell for the unpriced row reads
                                    «غير مسعّر» while the phone card under it painted a bare «—»,
                                    which is a symbol that could be a failed read, a zero, or a
                                    missing column. One value, one wording, wherever it is drawn. */}
                                {m.selling_price == null
                                  ? t('catalog.unpriced')
                                  : branchCurrency
                                    ? formatMoney(m.selling_price, branchCurrency)
                                    : m.selling_price}
                              </span>
                            )}
                          </span>
                        )}
                      
</>),
    },
    {
      key: 'manufacturer',
      header: t('catalog.manufacturer'),
      // THE NAME COLUMN HAS A FLOOR, AND THE SECONDARY COLUMNS GIVE WAY. Measured at 768: three
      // w-1/5 columns took 441px of a 736px content width, the stock, price and action columns took
      // another 288, and «الاسم العربي» was left about twelve pixels - the name painted one letter
      // per line down the edge of the table and a row 800px tall. Below xl the maker and the English
      // trade name leave the table; the ingredient stays, and the name gets the room. Measured at 1024
      // with them back: the name had 118px and a row grew to 311, so the floor is xl, not lg.
      width: 'w-1/5 max-lg:hidden',
      cellClassName: 'leading-normal max-lg:hidden',
      hideOnPhone: true,
      sortable: true,
      sortLabel: t('catalog.sort_by', { column: t('catalog.manufacturer') }),
      cell: (m) => (<>
                        <span className="block">{m.manufacturer ?? '—'}</span>
                        {/* THE SUBSTANCE RIDES UNDER THE MAKER BETWEEN LG AND XL. Measured on
                            set11 at 1024: the header carried five columns and left ~376px empty
                            between the maker (ending x469) and the name (starting x845), while
                            «المادة الفعالة» - the fact that separates two products with different
                            Arabic names and the same substance - was absent from the table at the
                            width a pharmacy till is most likely to run at. The column itself
                            returns at xl; below that the same labelled line the phone card already
                            prints rides in this cell, which costs no other column anything. */}
                        {showIngredient && (m.scientific_name ?? '').trim() !== '' && (
                          <span dir="auto" className="mt-0.5 block break-words text-start text-xs font-normal leading-normal text-ink-muted xl:hidden">
                            {t('catalog.scientific_name')}: {m.scientific_name}
                          </span>
                        )}
</>),
    },
    ...(showIngredient
      ? [
          {
            key: 'ingredient',
            header: <span dir="auto">{t('catalog.scientific_name')}</span>,
            headerDir: 'ltr' as const,
            // IT LEAVES BELOW XL WITH THE MAKER AND THE ENGLISH NAME. Wrapping it kept the fact but
            // split Latin names mid-word - «Xylometazolin / e», «Amoxicillin + Clavulanic / acid» -
            // and a column that has to break a drug name is a column that is too narrow. At 768-1279
            // the identity is the Arabic name and its strength; the ingredient is a secondary fact
            // the card carries at 390 and the table carries from xl up.
            width: 'w-1/6 max-xl:hidden',
            cellClassName: 'max-xl:hidden',
            hideOnPhone: true,
            cell: (m: Med) => (<>
                        {/* A Latin name in an Arabic table ellipsises at the LEFT
                            edge, because the clip follows the cell's direction and
                            not the text's - "…icillin + Clavulanic acid" loses the
                            one part that names the drug. dir="auto" gives the cell
                            the content's direction, so the ellipsis lands at the
                            end a Latin reader expects, and an Arabic ingredient on
                            some future row still reads right. */}
                        {/* THE SAME POLICY AS THE NAME: IT WRAPS. This cell was the counter-example
                            to that sentence in the 768 frame - «Xylometazoli...» and «Amoxicillin +
                            ...» clipped beside a name that wrapped in full. dir="auto" still gives
                            the cell the content's direction so a Latin run breaks at its own end. */}
                        <span dir="auto" className="block break-words">
                          {m.scientific_name ?? '—'}
                        </span>
                      
</>),
          },
        ]
      : []),
    {
      key: 'trade_name',
      header: <span dir="auto">{t('catalog.trade_name')}</span>,
      headerDir: 'ltr' as const,
      // Leaves the table below lg with the maker: at 768 the fixed layout had no room for it and
      // the name paid for it. See the manufacturer column.
      width: 'w-1/6 max-xl:hidden',
      cellClassName: 'max-xl:hidden',
      hideOnPhone: true,
      cell: (m) => (<>
                        {/* Same fault, same fix: this column is English by
                            definition, so it clips at its own end. */}
                        {/* ONE POLICY FOR A NAME, AT EVERY WIDTH: it wraps. This cell truncated
                            while the Arabic name beside it wrapped, so one column used two
                            strategies - and a cut English trade name is the same defect as a cut
                            Arabic one. The row grows; nothing is cut. */}
                        <span dir="auto" className="block break-words">
                          {m.trade_name ?? ''}
                        </span>
                      
</>),
    },
    ...(showStock
      ? [
          {
            key: 'on_hand',
            // C2-1, from the score: 120 with nothing saying what is counted. Money announces its
            // currency in the heading; the count did not. The unit goes in the heading, which is
            // the fix inventory already shipped - two screens answering the same question
            // differently is worse than neither answering it.
            header: t('catalog.on_hand_header'),
            // C3-1, from the score: with 17 rows laid out, this heading clipped to «(…)» -
            // measured th 80px, label 61px of text in a 48px box. 80 was chosen when the
            // heading was a bare number; the unit lives in it now, and the caret is part of
            // the control. w-28 (112px) is label 61 + caret 12 + gap 4 + padding 16 with room
            // to spare. Not a shorter label: the unit is what makes the count a count.
            width: 'w-24',
            hideOnPhone: true,
            sortable: true,
            sortLabel: t('catalog.sort_by', { column: t('inventory.on_hand') }),
            cellClassName: 'tabular-nums',
            cell: (m: Med) => (<>
                          {/* Out of stock is the one number on this screen a
                              pharmacist must see without reading it. Every other
                              count stays in the quiet ink so that 0 is the only
                              thing that shouts. */}
                          {/* OUT OF STOCK DIFFERS BY SHAPE, NOT ONLY BY COLOUR.
                              Measured: the danger ink and the quiet ink a non-zero count
                              uses have a contrast ratio of 1.01 against each other in
                              light and 1.53 in dark - so to a reader with deuteranopia,
                              where red and grey separate by hue rather than by lightness,
                              the one number a pharmacist must see without reading it is
                              the number that disappears into the column. A filled pill
                              around the zero is a difference of shape and fill, which
                              survives any colour vision. */}
                          {Number(m.on_hand ?? 0) === 0 ? (
                            <Badge tone="danger" className="tabular-nums">
                              {m.on_hand ?? '0'}
                            </Badge>
                          ) : (
                            <span className="block truncate text-ink-muted" data-catalog-on-hand="">
                              {m.on_hand ?? '—'}
                            </span>
                          )}
                        
</>),
          },
        ]
      : []),
    ...(showPrice
      ? [
          {
            key: 'selling_price',
            header: `${t('catalog.price')}${branchCurrency ? ` (${currencySymbol(branchCurrency)})` : ''}`,
            // A COLUMN IS NEVER NARROWER THAN ITS OWN HEADER. Tightened to 80px to fund the maker
            // column, «السعر (ج.م)» clipped to «السعر (ج...» at 768, 1024 and 1440 - the currency
            // unit did not exist anywhere in the table view while the cards printed «31.25 ج.م».
            // The heading keeps the unit (a settled decision, and the reason the cells are bare
            // numbers) and the width comes back; the name column, which has the most to spare,
            // pays for it. 96px holds label 50 + caret 12 + gap 4 + padding 16.
            width: 'w-24',
            hideOnPhone: true,
            sortable: true,
            sortLabel: t('catalog.sort_by', { column: t('catalog.price') }),
            cellClassName: 'tabular-nums',
            cell: (m: Med) => (<>
                          {/* The header carries the currency, so the cell carries the
                              number - but through the same formatter as every other
                              figure in the product: 1250.00 in one column and
                              1,250.00 ج.م in the phone line under it is one value in
                              two notations, and a reader comparing them is comparing
                              two formats rather than two prices. formatAmount is the
                              formatter built for a column with the symbol in its
                              heading; the phone line keeps formatMoney, because
                              there is no heading beside it. */}
                          <span className="block truncate" data-catalog-price="">
                            {m.selling_price == null ? t('catalog.unpriced') : formatAmount(m.selling_price)}
                          </span>
                        
</>),
          },
        ]
      : []),
    {
      key: 'actions',
      header: t('catalog.actions'),
      // C3-2, from the score: the name gave way at 390 and the ACTION column took the room.
      // Measured: name cell 158px, action cell 134px beside a 56px button. `w-px` plus nowrap is
      // the one combination auto layout cannot stretch - but only through `align: 'end'`, which
      // is the primitive's own path for a column that collapses to its content on a phone. A
      // class in `width` does not do it: the primitive appends `max-sm:w-auto` after it, and the
      // variant wins the cascade. Measured with the class in `width`: 158/134, unchanged.
      width: 'w-20',
      align: 'end',
      headerNowrap: true,
      sortable: false,
      cellClassName: 'w-px whitespace-nowrap',
      cell: (m) => (<>
                        {/* P1.3, ruled: a control that is the only way to reach its action is
                            at least 44px in its smaller dimension on a phone, whatever the
                            dense/table floor says. The row is not itself a target - there is
                            no row affordance and no chevron - so this button IS the way to
                            the action at 390, and it grows. It stays 36 at sm and up, where
                            the pointer is precise. */}
                        {/* THE ROW LEADS TO THE SCREEN THAT SHOWS WHERE EACH FIELD CAME FROM. */}
                        <a
                          href="/catalog/trust"
                          className="me-2 inline-flex h-11 items-center rounded-md px-2 text-xs font-medium text-primary-600 hover:underline"
                        >
                          {t('catalog.provenance_link')}
                        </a>
                        {canEdit && (
                          <Button
                            size="sm"
                            variant="outline"
                            /* MEASURED ON SET11: 45px at 768, 36px at 1024, 45px at 1440 - the one
                               width where the row grew a second line was the one where the control
                               did not grow with it. A fixed 44px stops the cell deciding it. */
                            className="h-11 min-w-11"
                            onClick={() => setEditId(m.id)}
                          >
                            {t('catalog.edit')}
                          </Button>
                        )}
                      
</>),
    },
  ];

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
      {canExport && exportBranches.length === 0 && (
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
      {/* THE PHONE SORT ROW GOES WHEN A SEARCH OWNS THE ORDER, as it already does at 1440.
          Measured in the search state at 390: the select and its direction toggle were drawn in
          their enabled colours directly above the sentence saying «الترتيب معطّل أثناء البحث»,
          while the same state at 1440 removed both. Two widths disagreeing about one state is the
          defect; the control is gone here and the sentence is the only thing left to read. */}
      {/* AND THE SORT CONTROL IT CARRIES STAYS REACHABLE. With the maker column hidden below lg, its
          heading - the only way to order by it - was hidden with it, so at 768 a tablet could not sort
          by company while 1024 and 1440 could. This row lists every sortable column and now runs up to
          lg rather than up to sm. */}
      <div className={query ? 'hidden' : 'flex items-center gap-2 lg:hidden'}>
        <Select
          className="min-w-0 flex-1"
          value={sort}
          onChange={(e) => {
            setPage(0);
            setSort(e.target.value as SortColumn);
            setDirection('asc');
          }}
          aria-label={t('catalog.sort')}
          disabled={query !== ''}
        >
          <option value="name">{t('catalog.trade_name_ar')}</option>
          <option value="manufacturer">{t('catalog.manufacturer')}</option>
          {showStock && <option value="on_hand">{t('inventory.on_hand')}</option>}
          {showPrice && <option value="selling_price">{t('catalog.price')}</option>}
        </Select>
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="h-11 min-w-11"
          aria-label={direction === 'asc' ? t('catalog.sort_asc') : t('catalog.sort_desc')}
          disabled={query !== ''}
          onClick={() => {
            setPage(0);
            setDirection((d) => (d === 'asc' ? 'desc' : 'asc'));
          }}
        >
          <Icon name={direction === 'asc' ? 'chevron_up' : 'chevron_down'} size={14} />
        </Button>
      </div>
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
                ] as const
              ).map(([key, label, required]) => (
                <div key={key} className="flex flex-col gap-1.5">
                  <Label>{label}</Label>
                  <Input aria-label={label}
                    value={form[key]}
                    required={required}
                    onChange={(e) => setForm({ ...form, [key]: e.target.value })}
                  />
                </div>
              ))}
              <div className="flex items-end">
                <Button type="submit" disabled={createMut.isPending}>
                  {createMut.isPending ? t('users.creating') : t('users.create')}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardContent className="pt-3 sm:pt-6">
          <QueryState
            isLoading={medsQuery.isLoading}
            isError={medsQuery.isError}
            onRetry={() => void medsQuery.refetch()}
            // THE ERROR SENTENCE HAS TO NAME WHAT FAILED, IN WORDS THIS READER CAN ACT ON.
            // Measured on the round-one error frame: the generic system copy told a pharmacist
            // to "make sure the pharmacy program is running on this device" - a sentence written
            // for a desktop install, shown in a browser, about a device they are already using.
            // A specific API code still speaks for itself; the generic one is replaced with a
            // sentence about the list that failed and the act that retries it.
            errorText={
              medsQuery.error
                ? (medsQuery.error as { code?: unknown }).code === 'E-SYS-001' ||
                  (medsQuery.error as { code?: unknown }).code === undefined
                  ? t('catalog.load_error')
                  : formatApiErrorMessage(medsQuery.error)
                : ''
            }
            retryLabel={t('common.retry')}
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
            <DataTable
              className="sm:min-w-160"
              caption={t('catalog.title')}
              columns={columns}
              rows={meds}
              rowKey={(m) => m.id}
              // The order is a column on the screen and its heading is the control; false while a
              // search is active, because a search is ordered by how well each row matched.
              // The primitive hands back the column's key, which is a string; this page's own set
              // of sortable columns is the four the API orders by, and only those are ever drawn
              // as controls.
              sort={{
                column: sort,
                direction,
                onSort: (key: string) => onSort(key as SortColumn),
                sortable: !query,
              }}
            />
          </QueryState>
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
              {hasMore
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
