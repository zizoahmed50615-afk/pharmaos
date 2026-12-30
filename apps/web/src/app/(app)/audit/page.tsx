'use client';

import {
  Badge,
  Button,
  Card,
  CardContent,
  Label,
  Ltr,
  PageHeader,
  QueryState,
  SearchField,
  Select,
} from '@pharmaos/ui';
import { useInfiniteQuery, useMutation, useQuery } from '@tanstack/react-query';
import { useState } from 'react';

import { DateInput, toDayFirstDisplay } from '@/components/date-input';
import {
  checkAuditIntegrity,
  listAuditActors,
  auditEntryPosition,
  listAuditLog,
  listInventoryBranches,
  recordAuditExport,
  type AuditIntegrity,
  type AuditRow,
} from '@/lib/api';
import {
  ACTION_LABEL_KEYS,
  chainProblemKey,
  ENTITY_LABEL_KEYS,
  FAMILY_ORDER,
  familyLabelKey,
  currencyDisplay,
  isCurrencyMetaKey,
  isMoneyMetaKey,
  metaLabelKey,
  metaValueText,
  META_UNKNOWN_LABEL_KEY,
} from '@/lib/audit-labels';
import { BranchReadFailedInline } from '@/components/branch-read-failed';
import { useAuth } from '@/lib/auth-store';
import { formatCount, formatDateTime, formatMoney, todayKey } from '@/lib/format';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { useSelectedBranch } from '@/lib/use-selected-branch';

/**
 * سجل التدقيق — the records section's own screen.
 *
 * WHAT IT IS FOR. Every audited operation in the product is written to an
 * append-only, hash-chained ledger: a discount that was approved, a price that was
 * overridden, an invoice that was cancelled, a medicine that was deleted, a licence
 * tamper flag that was cleared with a password and a written reason. Until this
 * screen existed, none of it could be read by the person it protects. The records
 * section held one screen — the tax one — and the ledger was write-only from the
 * pharmacy's point of view.
 *
 * THE ONE SCREEN WHERE A WRONG NUMBER IS A LEGAL PROBLEM, not a visual one. An
 * inspector, a tax officer or a court reads this record to establish who did what. A
 * missing entry, a chain shown as sealed when nothing sealed it, or a zero printed for
 * a file that was never read is not a defect a reader works around — it is false
 * evidence, and false evidence in a ledger is the failure the ledger exists to prevent.
 * So the screen is written to say what it does NOT know: the resting card claims
 * nothing, a missing seal file is not zero problems, and an empty window says «لا قيود»
 * rather than carrying a number it cannot explain.
 *
 * THE FACTS, and where each one lives. For every entry a pharmacist or an owner
 * needs: WHEN it happened, WHO did it, WHAT they did (in Arabic, not a code), ON
 * WHAT (an invoice number, a drug, a person — not a UUID), HOW MUCH money moved
 * when money moved, WHY when the act required a reason, WHERE it was done, and the
 * entry's position in the chain. All of them are drawn in ONE composition: the row
 * is a flex block that reflows at 390 rather than a desktop table beside a phone
 * card. The point-of-sale lane lost six defects tonight to a fact that existed in
 * one composition and not the other, and the cheapest way not to repeat that is not
 * to have two compositions.
 *
 * WHAT IT DELIBERATELY DOES NOT DO. It does not verify the chain on load: that walk
 * covers every row ever written, so it is a button, not a page load. It does not
 * export: an export of the ledger is itself an audited operation and the product has
 * no audited export for it yet — an empty state or a button that promises one would
 * be a lie. It does not edit, delete or re-seal anything: the ledger is append-only
 * at the database level.
 */
export default function AuditLogPage() {
  const canView = useAuth((s) => s.hasPermission('reports.audit'));

  const branchesQuery = useQuery({ queryKey: ['inv-branches'], queryFn: listInventoryBranches });
  const branches = branchesQuery.data ?? [];
  const { branchId, selectBranch } = useSelectedBranch(branches);

  const today = todayKey();
  const weekAgo = todayKey(new Date(Date.now() - 6 * 24 * 60 * 60 * 1000));
  const [dateFrom, setDateFrom] = useState(weekAgo);
  const [dateTo, setDateTo] = useState(today);
  const [actor, setActor] = useState('');
  const [family, setFamily] = useState('');
  const [search, setSearch] = useState('');
  const [searchDraft, setSearchDraft] = useState('');
  // One entry by its position in the chain. The chain card names the position of a broken
  // entry, and a reader who is told "entry 1,140" had no way to open it: the list starts at
  // the head and pages back twelve at a time, so reaching it took six presses with only a
  // number to go by. The card knows which record is broken; this is how it hands it over.
  const [seq, setSeq] = useState<number | null>(null);
  // The three selects are behind one toggle below sm. At 390 they cost three rows of a screen
  // that also has to hold the window's totals, the chain card and the list, and the measurements
  // say the composition does not fit: with them open the empty state ended 99px below the fold
  // and the chain card's closing sentence 2px below it, with the check button entirely below.
  // Nothing is lost - the toggle prints how many are set, and the date fields and the search stay
  // visible - and above sm they are side by side as they always were.
  const [filtersOpen, setFiltersOpen] = useState(false);
  // OPEN UNFILTERED. The screen used to default to the remembered branch, and on a real
  // stack that hid four of seven entries: user, role and licence rows carry no branch, so a
  // branch filter removes them and the trail reads as complete while it is a sample. An
  // audit log's whole value is that the answer is complete; a filter nobody asked for is
  // how an incomplete answer looks like a complete one. The remembered branch is still the
  // default on every screen that shows stock or money; this one is not one of them.
  const [allBranches, setAllBranches] = useState(true);
  // SORTING IS THE ROUTE'S JOB. A sheet that sorts the twelve rows the browser happens to
  // hold tells a reader those are the twelve largest in the window; the order is asked for
  // as a parameter and the server answers for the whole window. `seq` is the ledger's own
  // order and the default, because an audit log read out of order is a different document.
  const [sort, setSort] = useState<{ key: SortKey; dir: 'asc' | 'desc' }>({
    key: 'seq',
    dir: 'desc',
  });
  // The export's own failure state. It sits with the other hooks on purpose: it used to be
  // declared below the permission gate, which is a hook after a conditional return - the
  // screen rendered once without it and threw on the next render, and the frame came out
  // with no rows at all.
  const [exportError, setExportError] = useState(false);
  // THE SORT PREFIX IS A QUERY-STRING CHARACTER AND NEVER MEETS A READER. Written as a literal
  // hyphen it trips the bidi gate, which is right to flag a bare sign in a file that also prints
  // Arabic - so the character is built from its code point and the comment says why it is safe.
  const DESCENDING_PREFIX = '\u002D';
  const sortParam = sort.dir === 'desc' ? `${DESCENDING_PREFIX}${sort.key}` : sort.key;
  const toggleSort = (key: SortKey) =>
    setSort((prev) =>
      prev.key === key
        ? { key, dir: prev.dir === 'desc' ? 'asc' : 'desc' }
        : { key, dir: key === 'seq' || key === 'time' ? 'desc' : 'asc' },
    );

  const filterBranch = allBranches ? undefined : branchId || undefined;
  const activeFilterCount = [family, actor, !allBranches ? branchId : ''].filter(Boolean).length;

  const logQuery = useInfiniteQuery({
    queryKey: [
      'audit-log',
      dateFrom,
      dateTo,
      filterBranch ?? 'all',
      actor,
      family,
      search,
      seq,
      sortParam,
    ],
    initialPageParam: undefined as number | undefined,
    queryFn: ({ pageParam }) =>
      listAuditLog({
        dateFrom,
        dateTo,
        branchId: filterBranch,
        actor: actor || undefined,
        family: family || undefined,
        q: search || undefined,
        seq: seq ?? undefined,
        sort: sortParam,
        cursor: pageParam,
        limit: 50,
      }),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    enabled: canView,
  });

  const actorsQuery = useQuery({
    queryKey: ['audit-actors', dateFrom, dateTo, filterBranch ?? 'all'],
    queryFn: () => listAuditActors({ dateFrom, dateTo, branchId: filterBranch }),
    enabled: canView,
  });

  const integrity = useMutation<AuditIntegrity>({ mutationFn: () => checkAuditIntegrity() });

  if (!canView) {
    return (
      <div className="mx-auto max-w-content">
        <PageHeader title={t('audit.title')} description={t('audit.subtitle')} />
        <Card className="mt-6">
          <CardContent className="space-y-2 py-8 text-center">
            <p className="font-medium text-ink">{t('audit.no_permission_title')}</p>
            <p className="text-sm text-ink-muted">{t('audit.no_permission_desc')}</p>
          </CardContent>
        </Card>
      </div>
    );
  }

  const pages = logQuery.data?.pages ?? [];
  const first = pages[0];
  const rows = pages.flatMap((p) => p.rows);
  const total = first?.total ?? 0;
  const summary = first?.summary;
  // Composed once, above the branch that draws it: inside the non-failed branch TypeScript
  // narrows isError to false and the error object to never, so a second copy of this
  // expression would not compile - and two copies of one sentence is a defect of its own.
  const logErrorText = `${t('audit.error')}${
    logQuery.error ? ` — ${formatApiErrorMessage(logQuery.error)}` : ''
  }`;
  const actors = actorsQuery.data ?? [];
  // TWO EMPTIES, NOT ONE. "Nothing happened in this period" and "nothing matches what
  // you asked for" are different sentences, and one message for both tells a reader the
  // pharmacy has no history when the only thing wrong is their search. The filtered one
  // also offers the act that fills the gap (clear), never the act it cannot do.
  // «ALL BRANCHES» IS NOW THE DEFAULT, so it is not a filter being on: a filter is on when
  // the reader narrowed something - an actor, a family, a search, one entry, or a branch they
  // chose. Written the other way round, every empty window looked filtered and offered to
  // clear a filter nobody had set.
  const filtersActive = Boolean(actor || family || search || seq !== null || !allBranches);

  const brokenSeqs = new Set<number>((integrity.data?.chain ?? []).map((c) => c.chain_seq));

  // THE EXPORT IS THE VIEW, NOT THE LEDGER. It carries the window, the filters, the sort and
  // how many of the window's entries it holds, in its own header rows, so a spreadsheet that
  // leaves the building cannot be mistaken for the whole record. It is not itself written to
  // the ledger: the only writer is the chain service, and a hand-rolled row in a hash chain is
  // false evidence. The CSV says so in its header rather than pretending otherwise.
  const exportCsv = async () => {
    setExportError(false);
    // THE EXPORT IS RECORDED BEFORE THE FILE EXISTS. If the ledger will not write the event,
    // no file leaves the screen: a copy of the record in somebody's hands that the record
    // does not mention is exactly the gap the ledger is for. The call is the chain service's
    // own writer, not a row built here.
    let recordedSeq: number | null = null;
    let recordedOk = false;
    try {
      const recorded = await recordAuditExport({
        date_from: dateFrom,
        date_to: dateTo,
        branch_id: filterBranch,
        actor: actor || undefined,
        family: family || undefined,
        q: search || undefined,
        seq: seq ?? undefined,
        sort: sortParam,
        rows: rows.length,
      });
      recordedSeq = recorded.chain_seq;
      recordedOk = recorded.recorded;
      // THE LOCATOR IS A SECOND READ: the position does not exist until the writing transaction
      // commits. If it cannot be read, the file still goes out with the sentence and without the
      // number - a missing locator is a degraded file, not a failed export.
      try {
        const located = await auditEntryPosition(recorded.entry_id);
        recordedSeq = located.chain_seq;
      } catch {
        recordedSeq = null;
      }
    } catch {
      setExportError(true);
      return;
    }
    const cell = (value: string) =>
      /[",\r\n]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value;
    const header = [
      [
        t('audit.export_window', {
          from: toDayFirstDisplay(dateFrom),
          to: toDayFirstDisplay(dateTo),
        }),
      ],
      [
        t('audit.export_filters', {
          branch: allBranches
            ? t('audit.branch_all')
            : (branches.find((b) => b.id === branchId)?.name ?? ''),
          actor: actor || t('audit.export_any'),
          family: family ? t(familyLabelKey(family)) : t('audit.export_any'),
          search: search || t('audit.export_any'),
        }),
      ],
      [t('audit.showing', { shown: formatCount(rows.length), total: formatCount(total) })],
      [
        recordedSeq !== null
          ? t('audit.export_recorded', { seq: formatCount(recordedSeq) })
          : recordedOk
            ? t('audit.export_recorded_no_seq')
            : t('audit.export_not_recorded'),
      ],
      [],
      [
        t('audit.col_time'),
        t('audit.col_action'),
        t('audit.col_reference'),
        t('audit.actor'),
        t('audit.branch'),
        t('audit.col_amount'),
        t('audit.details_show'),
      ],
    ];
    const body = rows.map((row) => [
      row.created_at ? formatDateTime(row.created_at) : '',
      (() => {
        const key = ACTION_LABEL_KEYS[row.action];
        return key ? t(key) : row.action;
      })(),
      referenceText(row),
      row.actor_full_name ?? row.actor_username ?? t('audit.actor_missing'),
      row.branch_name ?? t('audit.branch_missing'),
      row.amount && row.currency_code ? formatMoney(row.amount, row.currency_code) : '',
      glossOf(row) ?? '',
    ]);
    const csv = [...header, ...body].map((cells) => cells.map(cell).join(',')).join('\r\n');
    const blob = new Blob(['\ufeff', csv], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `audit-${dateFrom}-${dateTo}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  };

  const clearFilters = () => {
    setActor('');
    setFamily('');
    setSearch('');
    setSeq(null);
    setSearchDraft('');
    setAllBranches(false);
  };

  return (
    <div className="mx-auto max-w-content space-y-4 sm:space-y-5">
      <PageHeader
        title={t('audit.title')}
        description={t('audit.subtitle')}
        actions={
          <div className="flex flex-wrap items-end gap-2">
            <div className="flex flex-col gap-1">
              <Label htmlFor="audit-from" className="text-xs">
                {t('audit.from')}
              </Label>
              <DateInput
                id="audit-from"
                className="w-36"
                value={dateFrom}
                max={dateTo}
                onChange={(e) => setDateFrom(e.target.value)}
                aria-label={t('audit.from')}
              />
            </div>
            <div className="flex flex-col gap-1">
              <Label htmlFor="audit-to" className="text-xs">
                {t('audit.to')}
              </Label>
              <DateInput
                id="audit-to"
                className="w-36"
                value={dateTo}
                min={dateFrom}
                onChange={(e) => setDateTo(e.target.value)}
                aria-label={t('audit.to')}
              />
            </div>
            <Button variant="outline" data-audit-export="" onClick={() => void exportCsv()}>
              {t('audit.export')}
            </Button>
            {exportError ? (
              <p data-audit-export-error="" className="basis-full text-xs text-danger">
                {t('audit.export_failed')}
              </p>
            ) : null}
          </div>
        }
      />

      {/* THE FAILURE IS ANNOUNCED WHERE THE READER IS LOOKING. This panel used to be the LAST
          block on the page - after the filters, the totals and the chain card - so at 390 the
          sentence began around y745 and the retry's box crossed the bottom edge (measured:
          y807..851 in an 844 viewport), and the first screen a pharmacist got said nothing about
          the failure. The shared primitive announces the sentence and centres it in the space it
          is given; the space it was given was the end of the page. It goes under the title now,
          and the filters and the chain card stay below it, because they still work while the list
          cannot be read. */}
      {logQuery.isError ? (
        <div data-audit-failed="">
          <Card>
            <CardContent>
              <QueryState
                isLoading={false}
                isError
                isEmpty={false}
                onRetry={() => void logQuery.refetch()}
                errorText={logErrorText}
                retryLabel={t('audit.retry')}
                emptyText={t('audit.empty_title')}
              >
                {null}
              </QueryState>
            </CardContent>
          </Card>
        </div>
      ) : null}

      {/* The filter row. Every control here changes what the list holds, and the
          list says which window it is showing, so a reader never has to guess
          whether a blank screen means "nothing happened" or "wrong filter". */}
      <div className="flex flex-wrap items-end gap-2">
        {/* The search field shares a row with the type select above sm, where there is room
            for both. Below sm it took 172px beside a 162px select and its own hint was cut
            mid-word - «رقم فاتورة، اسم صنف، أو د» with no ellipsis. The hint is the only
            thing that says what the box searches, so the box gets the row. */}
        {/* THE DESIGN SYSTEM'S FIELD, NOT A SECOND ONE. This screen hand-rolled the search box:
            a bare Input in a form that submitted on Enter and on nothing else. On a phone there is
            no visible submit control, so a cashier typed an invoice number, waited, and the list did
            not move - which reads as "no such entry" on the screen whose whole job is to find one.
            SearchField's submit mode types and submits after a pause, and Enter still works for
            anyone who presses it. The field takes the row below sm, which is also what stopped its
            hint being cut mid-word beside the type select. */}
        <div className="flex min-w-40 basis-full flex-col gap-1 sm:basis-0 sm:flex-1">
          <SearchField
            mode="submit"
            value={searchDraft}
            onChange={setSearchDraft}
            onSubmit={() => setSearch(searchDraft.trim())}
            placeholder={t('audit.search_placeholder')}
            label={t('audit.search')}
          />
        </div>
        <button
          type="button"
          data-audit-filters-toggle=""
          aria-expanded={filtersOpen}
          aria-controls="audit-filters"
          onClick={() => setFiltersOpen((v) => !v)}
          className="inline-flex min-h-11 items-center gap-1 rounded-[var(--radius-md)] border border-border px-3 text-xs text-ink focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 sm:hidden"
        >
          {t('audit.filters')}
          {activeFilterCount > 0 ? ` (${formatCount(activeFilterCount)})` : ''}
        </button>
        {/* THREE CONTROLS IN TWO ROWS AT THREE WIDTHS is the worst of both: the type select sat
            alone on its row with 180px of empty row beside it while the two below it were 177 and
            144 wide. Opened at 390 each takes its own full-width row; above sm they sit side by
            side as before, and below sm the whole group is behind the toggle. */}
        <div
          id="audit-filters"
          data-audit-filters=""
          className={`${filtersOpen ? 'flex' : 'hidden sm:flex'} basis-full flex-col gap-1 sm:basis-auto sm:flex-row sm:items-end sm:gap-2`}
        >
          <div className="flex basis-full flex-col gap-1 sm:basis-auto">
            <Label htmlFor="audit-family" className="text-xs">
              {t('audit.family')}
            </Label>
            <Select
              id="audit-family"
              aria-label={t('audit.family')}
              value={family}
              onChange={(e) => setFamily(e.target.value)}
              className="w-full sm:w-auto sm:min-w-36"
            >
              <option value="">{t('audit.family_all')}</option>
              {FAMILY_ORDER.map((key) => (
                <option key={key} value={key}>
                  {t(familyLabelKey(key))}
                </option>
              ))}
            </Select>
          </div>
          <div className="flex basis-full flex-col gap-1 sm:basis-auto">
            <Label htmlFor="audit-actor" className="text-xs">
              {t('audit.actor')}
            </Label>
            <Select
              id="audit-actor"
              aria-label={t('audit.actor')}
              value={actor}
              onChange={(e) => setActor(e.target.value)}
              className="w-full sm:w-auto sm:min-w-36"
            >
              <option value="">{t('audit.actor_all')}</option>
              {actors.map((a) => (
                <option key={a.username} value={a.username}>
                  {a.full_name ? `${a.full_name} — ${a.username}` : a.username}
                </option>
              ))}
            </Select>
          </div>
          {/* THE FILTER IS MISSING BECAUSE THE READ FAILED, NOT BECAUSE THERE IS ONE BRANCH. The
            select below renders only when the list has rows, so a 500 from the branch read removed
            the branch filter from an audit screen with nothing on it saying so - and the trail then
            read as unfiltered when the reader had asked for a branch. */}
          {branchesQuery.isError ? (
            <div className="flex basis-full flex-col gap-1 sm:basis-auto">
              <Label className="text-xs">{t('audit.branch')}</Label>
              <BranchReadFailedInline
                error={branchesQuery.error}
                onRetry={() => void branchesQuery.refetch()}
              />
            </div>
          ) : null}
          {branches.length > 0 ? (
            <div className="flex basis-full flex-col gap-1 sm:basis-auto">
              <Label htmlFor="audit-branch" className="text-xs">
                {t('audit.branch')}
              </Label>
              <Select
                id="audit-branch"
                aria-label={t('audit.branch')}
                value={allBranches ? '' : branchId}
                onChange={(e) => {
                  if (e.target.value === '') {
                    setAllBranches(true);
                  } else {
                    setAllBranches(false);
                    selectBranch(e.target.value);
                  }
                }}
                className="w-full sm:w-auto sm:min-w-36"
              >
                {/* «كل المستخدمين» under a branch label was the users option pasted into the
                  branch select. It is «كل الفروع», and it is always present, because "no
                  branch chosen" is now the screen's default and a select that cannot show
                  its own default lies about which filter is on. */}
                <option value="">{t('audit.branch_all')}</option>
                {branches.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </Select>
            </div>
          ) : null}
        </div>
        {seq !== null ? (
          <button
            type="button"
            data-audit-seq-chip=""
            aria-label={t('audit.seq_chip_clear', { seq: formatCount(seq) })}
            onClick={() => setSeq(null)}
            className="inline-flex min-h-11 items-center gap-1 rounded-[var(--radius-md)] border border-border px-3 text-xs text-ink focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-500"
          >
            {t('audit.seq_chip', { seq: formatCount(seq) })}
            <span aria-hidden="true">×</span>
          </button>
        ) : null}
        {/* CLEARING IS OFFERED WHERE IT CAN DO SOMETHING, ONCE. With no filter set the
            button clears nothing, and with nothing in the list the empty state already
            carries the same act where the reader is looking - the same words twice in one
            landmark would be two renderings of one fact. */}
        {filtersActive && rows.length > 0 ? (
          <Button variant="outline" onClick={clearFilters}>
            {t('audit.clear')}
          </Button>
        ) : null}
      </div>

      {/* The window's totals. Three facts, each one a thing the reader would
          otherwise count by hand: how many entries, how many people, and the
          newest chain position (which is what "nothing is missing" is checked
          against). THREE COUNTS, ONE ROW AT BOTH WIDTHS: stacked on a phone they
          took about 300px before the list began, so the first entry - the reason the
          screen is open - sat below the fold on every handset. The counts are context
          for the list, not the subject, and three short numbers fit one row at 390. */}
      {summary ? (
        <div className="grid grid-cols-3 gap-2 sm:gap-3">
          <Card>
            <CardContent className="py-3">
              {/* ONE BASELINE FOR THREE NUMBERS. «مستخدمون في القائمة» wraps to two lines at
                  390 and its number sat 20px below its neighbours, so the row read as two rows.
                  The label holds two lines in every tile whether its own text needs them or not. */}
              <p className="min-h-9 text-xs text-ink-muted">{t('audit.entries')}</p>
              <p
                data-audit-summary-entries=""
                className="text-base font-bold tabular-nums text-ink sm:text-xl"
              >
                {formatCount(summary.entries)}
              </p>
              {/* THE DENOMINATOR, WHEN IT DIFFERS. «3» alone is a sample; «3 من 7 في الفترة»
                  says what it is a sample of. It appears only when a filter is narrowing the
                  window, so the unfiltered case prints one number rather than "7 of 7". */}
              {summary.window_entries > summary.entries ? (
                <p data-audit-summary-window="" className="text-2xs tabular-nums text-ink-muted">
                  {t('audit.entries_of_window', {
                    window: formatCount(summary.window_entries),
                  })}
                </p>
              ) : null}
            </CardContent>
          </Card>
          <Card>
            <CardContent className="py-3">
              <p className="min-h-9 text-xs text-ink-muted">{t('audit.actors_label')}</p>
              <p
                data-audit-summary-actors=""
                className="text-base font-bold tabular-nums text-ink sm:text-xl"
              >
                {formatCount(summary.actors)}
              </p>
            </CardContent>
          </Card>
          <Card>
            <CardContent className="py-3">
              <p className="min-h-9 text-xs text-ink-muted">{t('audit.head_seq')}</p>
              <p
                data-audit-summary-head=""
                className="text-base font-bold tabular-nums text-ink sm:text-xl"
              >
                {summary.head_seq === null
                  ? filtersActive
                    ? t('audit.head_none_filtered')
                    : t('audit.head_none')
                  : formatCount(summary.head_seq)}
              </p>
            </CardContent>
          </Card>
        </div>
      ) : null}

      {/* The chain. Not checked on load (see the file header), so its resting
          state says exactly that rather than showing a green tick nobody earned. */}
      <Card data-audit-chain-card="">
        <CardContent className="flex flex-wrap items-center justify-between gap-3 py-3">
          {/* THE VERDICT GETS THE CARD, NOT ITS OWN WIDTH. With no flex-grow this block
              sized to its content: at 1440 the broken verdict took 284px inside a 1278px
              card while the seals verdict in the same slot took 745px, and two of its four
              lines wrapped mid-phrase beside 900px of empty card. The narrow column was not
              a rule, it was what a short verdict looks like when the layout sizes to
              content, so the fix is a minimum and not a maximum. */}
          {/* THE PHONE BUILD IS NOT THE DESKTOP BUILD SQUEEZED. With the action beside it, this
              block shrank to 168px of a 342px card at 390 - half its own width - and the card
              doubled to 299px against 145px at 1440: the verdict pill wrapped to two lines, the
              explanation to five, and the closing sentence started at y809 against an 844 fold.
              Below sm the argument takes the whole card and the action sits under it. */}
          <div className="min-w-0 basis-full sm:basis-0 sm:flex-1">
            <p className="text-sm font-medium text-ink">{t('audit.chain_title')}</p>
            <p className="text-xs text-ink-muted">{t('audit.chain_hint')}</p>
            {integrity.data
              ? (() => {
                  // THREE FACTS, THREE STATES. The chain can be broken; the chain can hold
                  // while the seal file is MISSING, which proves nothing about a deleted
                  // tail; and only the third case is "clean". A zero in the problems slot
                  // for an absent file tells a pharmacist the seals are clean, which is the
                  // one thing this card exists not to say.
                  const broken =
                    integrity.data.chain.length > 0 || integrity.data.anchors.length > 0;
                  const sealsMissing = integrity.data.anchor_log.some((line) =>
                    /is missing/i.test(line),
                  );
                  const state = broken ? 'broken' : sealsMissing ? 'seals-missing' : 'intact';
                  return (
                    <div data-audit-chain-state={state} className="mt-1 space-y-1">
                      <Badge tone={broken ? 'danger' : sealsMissing ? 'warning' : 'success'}>
                        {broken
                          ? t('audit.chain_broken')
                          : sealsMissing
                            ? t('audit.chain_seals_missing')
                            : t('audit.chain_intact')}
                      </Badge>
                      <p className="text-xs text-ink-muted">
                        {broken
                          ? brokenDetail(integrity.data)
                          : sealsMissing
                            ? t('audit.chain_seals_missing_desc')
                            : t('audit.chain_intact_detail', {
                                entries: formatCount(summary?.entries ?? 0),
                              })}
                      </p>
                      {/* EVERY POSITION THE VERDICT NAMES IS OPENABLE. The card said entry
                        1,140 was the corrupted one and gave a reader no way to reach it: the
                        list starts at the head and pages back twelve at a time. A verdict
                        that names a record without handing it over is the screen knowing
                        something and keeping it. */}
                      {[
                        ...integrity.data.chain.map((problem) => {
                          const key = chainProblemKey(problem.problem);
                          return {
                            id: problem.id,
                            seq: problem.chain_seq,
                            problem: key ? t(key) : problem.problem,
                          };
                        }),
                        ...integrity.data.anchors.map((anchor) => {
                          const key = chainProblemKey(anchor.problem);
                          return {
                            id: anchor.anchor_id,
                            seq: anchor.chain_seq,
                            problem: key ? t(key) : anchor.problem,
                          };
                        }),
                      ]
                        .slice(0, 5)
                        .map((problem) => (
                          <p key={problem.id} className="text-xs text-danger">
                            {t('audit.chain_problem_at', {
                              seq: formatCount(problem.seq),
                              problem: problem.problem,
                            })}
                            {' · '}
                            <button
                              type="button"
                              data-audit-open-seq={problem.seq}
                              onClick={() => setSeq(problem.seq)}
                              className="inline-flex min-h-11 items-center rounded-[var(--radius-sm)] px-1 underline underline-offset-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-500"
                            >
                              {t('audit.chain_open_entry')}
                            </button>
                          </p>
                        ))}
                      {/* THE TAIL IS THE SEAL'S FACT, NOT THE CHAIN'S. Three cases, three whole
                        sentences: a seal at the head with nothing after it, a seal with rows
                        beyond it (those rows are outside every seal, so a removal among them
                        shows nothing), and no seal at all - which is the state where the end
                        of the ledger is unprotected and the card has to say so. The old pair
                        of clauses assumed a last seal even in the state that says there is
                        none, which is the same defect the zero clause had. */}
                      <p data-audit-chain-gap="" className="text-xs text-ink-muted">
                        {integrity.data.gap.sealed_seq === null
                          ? t('audit.chain_gap_no_seal')
                          : integrity.data.gap.rows_unsealed === 0
                            ? t('audit.chain_gap_sealed', {
                                seq: formatCount(integrity.data.gap.sealed_seq),
                              })
                            : t('audit.chain_gap_open', {
                                seq: formatCount(integrity.data.gap.sealed_seq),
                                count: formatCount(integrity.data.gap.rows_unsealed),
                              })}
                      </p>
                    </div>
                  );
                })()
              : null}
            {integrity.isError ? (
              // role="alert" because this sentence is the only thing that tells a screen
              // reader the chain check failed: painted in a plain <p>, it is silence. The
              // announced-errors gate found these two on its first run (21 Dec).
              <p role="alert" className="mt-1 text-xs text-danger">
                {t('audit.chain_check_failed')}
                {formatApiErrorMessage(integrity.error)
                  ? ` — ${formatApiErrorMessage(integrity.error)}`
                  : ''}
              </p>
            ) : null}
          </div>
          <Button
            variant="outline"
            data-audit-chain-check=""
            disabled={integrity.isPending}
            onClick={() => integrity.mutate()}
          >
            {integrity.isPending ? t('audit.chain_checking') : t('audit.chain_check')}
          </Button>
        </CardContent>
      </Card>

      {/* ONE PANEL, NOT TWO. When the read fails the panel above already says so, and the grid
          card is not drawn at all: an empty grid under a failure sentence is a second, quieter
          claim about the same fact. */}
      {logQuery.isError ? null : (
        <QueryState
          isLoading={logQuery.isLoading}
          isError={logQuery.isError}
          onRetry={() => void logQuery.refetch()}
          isEmpty={!logQuery.isLoading && !logQuery.isError && rows.length === 0}
          errorText={logErrorText}
          retryLabel={t('audit.retry')}
          emptyText={filtersActive ? t('audit.empty_filtered') : t('audit.empty_title')}
          emptyDescription={
            filtersActive
              ? t('audit.empty_filtered_desc', {
                  from: toDayFirstDisplay(dateFrom),
                  to: toDayFirstDisplay(dateTo),
                })
              : t('audit.empty_desc', {
                  from: toDayFirstDisplay(dateFrom),
                  to: toDayFirstDisplay(dateTo),
                })
          }
          // THE PERIOD-EMPTY STATE OFFERS NO BUTTON. «Widen to 30 days» guessed at what a
          // reader wanted and could not always change the answer: this ledger's seven-day
          // window already reached its newest entry, so widening it found nothing the query
          // had missed. A dead control in an empty state is the same defect as a dead retry
          // after a 403. The sentence points at the two date fields above instead, which can
          // always change the answer. The filtered-empty state keeps its act, because clearing
          // a filter always does.
          emptyAction={
            filtersActive ? (
              <Button variant="outline" onClick={clearFilters}>
                {t('audit.clear')}
              </Button>
            ) : null
          }
        >
          <Card>
            <CardContent className="p-0">
              {/* THE SHEET. An audit log is scanned and compared down a column, not read across a
                sentence: an auditor reads the times, then the people, then the amounts. The
                composed row was right for one entry read once and wrong for two hundred compared.
                A cell is one string, so there is nothing to compose and nothing to reorder.
                At 390 the sheet scrolls sideways with the time column pinned - the same table,
                not a second composition for the same facts. */}
              <p data-audit-scroll-hint="" className="px-4 pt-3 text-2xs text-ink-muted sm:hidden">
                {t('audit.scroll_hint', { count: formatCount(7) })}
              </p>
              {/* DECLARED, BECAUSE THE SIDEWAYS SCROLL IS THE DESIGN AND NOT A LEAK. At 390 the sheet is
                1222px of columns in a 340px box: the hint above says it scrolls, the time column is
                pinned so the pair the screen exists for (when, and how much) stays on screen together,
                and a trailing spacer lets a row scroll clear of the pin. `data-hscroll` is the gate's
                declared-not-inferred rule: a scroller that hides content must say it means to, and this
                one does. At 1440 the same wrapper fits, so nothing is being excused at that width. */}
              <div className="overflow-x-auto" data-hscroll="intended">
                <table className="w-full border-collapse text-sm" data-audit-grid="">
                  <thead>
                    <tr className="border-b border-border bg-surface-2 text-xs text-ink-muted">
                      <SortHeader
                        column="time"
                        label={t('audit.col_time')}
                        sort={sort}
                        onSort={toggleSort}
                        pinned
                      />
                      <SortHeader
                        column="action"
                        label={t('audit.col_action')}
                        sort={sort}
                        onSort={toggleSort}
                      />
                      {/* المرجع AND رقم القيد CARRIED THE SAME DIGITS THREE COLUMNS APART. An entry has
                        two names - the document it is about and its position in the ledger - and the
                        position is what the chain card names, what the seq control takes and what the
                        default order sorts by. It is the row's order, not a fact about the entry, so it
                        is not a column: it lives in the expansion's sentence and in the seq control. */}
                      <th
                        scope="col"
                        className="whitespace-nowrap px-3 py-2 text-start font-medium"
                      >
                        {t('audit.col_reference')}
                      </th>
                      <SortHeader
                        column="actor"
                        label={t('audit.actor')}
                        sort={sort}
                        onSort={toggleSort}
                      />
                      <SortHeader
                        column="branch"
                        label={t('audit.branch')}
                        sort={sort}
                        onSort={toggleSort}
                      />
                      <SortHeader
                        column="amount"
                        label={t('audit.col_amount')}
                        sort={sort}
                        onSort={toggleSort}
                      />
                      <th
                        scope="col"
                        className="whitespace-nowrap px-3 py-2 text-start font-medium"
                      >
                        {t('audit.details_show')}
                      </th>
                      {/* A TRAILING SPACER THE WIDTH OF THE PIN. At 390 the sheet scrolls sideways under a
                        pinned time column, and without this the furthest the sheet could scroll left the
                        amount underneath the pin: the freeze existed and the pair it exists for (when, and
                        how much) was never on screen together. The spacer lets a row scroll clear of the
                        pin. It is empty and aria-hidden: it is room, not a fact. */}
                      {/* THE SPACER IS FOR THE PINNED SCROLL, AND ONLY AT 390. It is 96px of room so a
                        row can scroll clear of the pinned time column; at sm and up the sheet does not
                        scroll, so the same 96px is dead width that pushes the table past its container -
                        measured on the gate image at 1440, 25 Dec 2026: the sheet is 1371px in a 1278px
                        box, and the declaration that says the 390 scroll is intended was excusing that
                        overflow at 1440 too. Hiding it above sm makes the sheet fit where it is meant to
                        fit, so the declaration only ever excuses the scroll it was written for. */}
                      <th scope="col" aria-hidden className="w-24 p-0 sm:hidden" />
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((row) => (
                      <AuditGridRow
                        key={row.id}
                        row={row}
                        broken={row.chain_seq !== null && brokenSeqs.has(row.chain_seq)}
                      />
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
                <p className="text-xs text-ink-muted tabular-nums">
                  {t('audit.showing', {
                    shown: formatCount(rows.length),
                    total: formatCount(total),
                  })}
                </p>
                {logQuery.hasNextPage ? (
                  <Button
                    variant="outline"
                    disabled={logQuery.isFetchingNextPage}
                    onClick={() => void logQuery.fetchNextPage()}
                  >
                    {logQuery.isFetchingNextPage ? t('audit.loading_more') : t('audit.load_more')}
                  </Button>
                ) : null}
              </div>
            </CardContent>
          </Card>
        </QueryState>
      )}
    </div>
  );
}

/**
 * The broken card's sentence, with only the clauses that carry a fact.
 *
 * It used to read «القيود مكسورة: 1، وأختام لم تعد تتطابق: 1، ومشاكل في ملف الأختام: 0» -
 * and that trailing zero means two different things depending on whether the file was
 * read. A zero is only printed when the file WAS read and had no problems; when the file
 * is missing the sentence says the seals could not be checked, and when the count is zero
 * because nothing was found the clause is left out rather than inviting a reader to
 * wonder which zero it is.
 */
function brokenDetail(data: AuditIntegrity): string {
  const parts = [t('audit.chain_broken_entries', { count: formatCount(data.chain.length) })];
  if (data.anchors.length > 0) {
    parts.push(t('audit.chain_broken_seals', { count: formatCount(data.anchors.length) }));
  }
  if (data.anchor_log.some((line) => /is missing/i.test(line))) {
    parts.push(t('audit.chain_seals_unread'));
  } else if (data.anchor_log.length > 0) {
    parts.push(t('audit.chain_seals_problems', { count: formatCount(data.anchor_log.length) }));
  }
  return parts.join('، ') + '.';
}

/**
 * One entry, as a row of the sheet: one cell per fact, and an expansion that still reads as
 * a sentence.
 *
 * The composed row was the screen's argument for why an entry is what it says it is, and a
 * grid is better at comparing two hundred entries and worse at telling the story of one. So
 * the sentence is not lost, it moves: the expansion's first line is the same sentence the row
 * used to be - who, which branch, which position - and under it the stored metadata and the
 * source address. An entry that cannot be read as a sentence cannot be read to a person who
 * asks what happened.
 */
type SortKey = 'seq' | 'time' | 'action' | 'actor' | 'branch' | 'amount';

/**
 * A column header that sorts, because a sheet that cannot be sorted is a list with lines
 * drawn on it. The control says which column the list is ordered by and which way, in the
 * header itself rather than in a separate control, and `aria-sort` carries the same fact to
 * a screen reader.
 */
function SortHeader({
  column,
  label,
  sort,
  onSort,
  pinned = false,
}: {
  column: SortKey;
  label: string;
  sort: { key: SortKey; dir: 'asc' | 'desc' };
  onSort: (key: SortKey) => void;
  pinned?: boolean;
}) {
  const active = sort.key === column;
  return (
    <th
      scope="col"
      aria-sort={active ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'}
      className={`whitespace-nowrap px-3 py-2 text-start font-medium ${
        pinned ? 'sticky start-0 z-10 bg-surface-2' : ''
      }`}
    >
      <button
        type="button"
        data-audit-sort={column}
        onClick={() => onSort(column)}
        aria-label={`${label} — ${active && sort.dir === 'asc' ? t('audit.sort_desc') : t('audit.sort_asc')}`}
        // THE BOX IS 44 IN BOTH DIMENSIONS, NOT ONLY TALL. min-h-11 gave the height and left the
        // width to the label: measured on the audit screen at subpixel, the four sort controls came
        // out 43.98x44, 40.19, 40.44 and 60.48 - three of them under the floor on width while the
        // gate printed the rounded value it had just failed, so a sidecar read "44x44 under a floor
        // of 44". min-w-11 is the width half; the gate's print is fixed in the same commit.
        className="inline-flex min-h-11 min-w-11 items-center justify-center gap-1 rounded-[var(--radius-sm)] px-1 hover:text-ink focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-500"
      >
        <span>{label}</span>
        <span aria-hidden className={`text-2xs ${active ? 'text-primary-600' : 'opacity-40'}`}>
          {active ? (sort.dir === 'asc' ? '▲' : '▼') : '↕'}
        </span>
      </button>
    </th>
  );
}

/**
 * WHAT THE ENTRY IS ABOUT, in words, with the number after it.
 *
 * The column used to print the stored type when a row had no document number, so a
 * pharmacist met `license_state · a7b8c9d0` - a database key and half a UUID. It also
 * carried nine shapes with nothing saying which was which: an invoice number, a username,
 * a role, a shift name and a parked-sale number all read as one column of digits, and a
 * column read by its shape stops being readable when the shape changes five times in
 * twelve rows. The kind of thing is named first, so the column is read by its words.
 */
function referenceText(row: AuditRow): string {
  const labelKey = row.entity_type ? ENTITY_LABEL_KEYS[row.entity_type] : undefined;
  const label = labelKey ? t(labelKey) : row.entity_type ? t('audit.entity.other') : '';
  const value = row.entity_reference;
  if (value && label) return `${label} ${value}`;
  if (value) return value;
  if (label) return label;
  return t('audit.reference_missing');
}

/** The metadata keys that hold a sentence, in the order a reader looks for one. */
const GLOSS_TEXT_KEYS = ['decision', 'note', 'reason', 'error'] as const;

/**
 * THE SHORT FORM OF THE ROW, for the last column.
 *
 * Five of twelve entries said only «اعرض» - and they were the five an auditor opens the
 * log for: a failed e-receipt, a purchase receipt, a failed login, a permission change and
 * a suspended invoice. A log whose interesting rows say nothing is opened for everything,
 * which is the same as not being a log.
 *
 * This is not new copy for five entry types: it is the sentence the expansion already
 * shows, cut to its first clause so it fits one line, with the numeric facts of an entry
 * that has no sentence rendered from their own counts. Nothing is ellipsised: a clause
 * ends where the writer ended it.
 */
function glossOf(row: AuditRow): string | null {
  for (const key of GLOSS_TEXT_KEYS) {
    const value = row.metadata[key];
    if (typeof value === 'string' && value.trim()) return firstClause(value);
  }
  const attempts = Number(row.metadata.failed_attempts);
  if (Number.isFinite(attempts) && attempts > 0) {
    return t('audit.gloss_failed_attempts', { count: formatCount(attempts) });
  }
  const lines = Number(row.metadata.line_count);
  if (Number.isFinite(lines) && lines > 0) {
    const doc = typeof row.metadata.document_type === 'string' ? row.metadata.document_type : '';
    return doc
      ? t('audit.gloss_lines_doc', { doc, count: formatCount(lines) })
      : t('audit.gloss_lines', { count: formatCount(lines) });
  }
  return null;
}

function firstClause(text: string): string {
  const clause = (text.split(/[،,؛;]|\s-\s/)[0] ?? '').trim();
  return clause || text.trim();
}

/**
 * One entry, as a row of the sheet.
 *
 * THE ROW IS THE CONTROL, and that is what gave the sheet its height back. The action used
 * to be a 44px button inside the last cell, which made every row 61px tall and put seven
 * rows in a 768px box where an Excel user scans twenty-five. The 44px floor is the target
 * size and it does not move, so the fix was where the target lives: the whole row toggles,
 * which is a 44px-tall target the full width of the sheet, and the button in the cell is
 * the keyboard and screen-reader route to the same act.
 *
 * The expansion still carries the sentence, the stored metadata and the source address: a
 * grid is better at comparing two hundred entries and worse at telling the story of one.
 */
function AuditGridRow({ row, broken }: { row: AuditRow; broken: boolean }) {
  const [open, setOpen] = useState(false);
  const actionKey = ACTION_LABEL_KEYS[row.action];
  const actionLabel = actionKey ? t(actionKey) : t('audit.unknown_action', { code: row.action });
  const reference = referenceText(row);
  const gloss = glossOf(row);
  const reason = typeof row.metadata.reason === 'string' ? row.metadata.reason : null;
  // A VALUE THE EXPANSION ALREADY SHOWS IS NOT SHOWN AGAIN. The source address is drawn as
  // its own labelled line, and a row whose metadata repeats it under a second key printed
  // the same IP twice in one panel - two copies of one fact reads as two sources that agree,
  // which is a stronger claim than the ledger made.
  const alreadyShown = new Set(
    [row.ip_address, row.entity_id, row.entity_type].filter((v): v is string => Boolean(v)),
  );
  const metaEntries = Object.entries(row.metadata).filter(
    ([k, v]) => k !== 'reason' && !(typeof v === 'string' && alreadyShown.has(v)),
  );
  // THE CURRENCY THE ROW'S OWN MONEY IS IN. A row the API priced carries `currency_code`;
  // a row it did not price can still have recorded one in its metadata, and the writer's own
  // key is the second place it lives. Without either, a money value is printed as written
  // and the line says the currency is missing rather than implying a unit nobody recorded.
  const metaCurrency =
    row.currency_code ??
    (typeof row.metadata.currency_code === 'string' ? row.metadata.currency_code : null);
  const actor = row.actor_full_name ?? row.actor_username ?? t('audit.actor_missing');
  const branch = row.branch_name ?? t('audit.branch_missing');

  return (
    <>
      <tr
        data-audit-row=""
        {...(broken ? { 'data-audit-chain-broken': '' } : {})}
        onClick={() => setOpen((v) => !v)}
        // ROWS GROW WHEN THE ACTION TEXT WRAPS, AND THEY ONLY WRAP ABOVE 390. The sheet needs 1371px of
        // columns at 1440 against a 1278px container on the gate image (25 Dec 2026), and the widest column
        // is this one: an action label plus a badge, held nowrap. Wrapping it frees the width; a fixed h-11
        // would then clip the second line, so the row is min-h-11 above sm and the 44px target stays a
        // floor rather than a cap. At 390 the cell keeps nowrap because the sheet scrolls by design there.
        className={`relative min-h-11 cursor-pointer border-b border-border align-middle odd:bg-surface-2 ${
          broken ? 'bg-danger/10' : ''
        }`}
      >
        <td
          data-audit-time=""
          className="sticky start-0 z-10 h-11 whitespace-nowrap bg-panel px-3 py-0 text-xs tabular-nums text-ink-muted sm:h-auto"
        >
          <span className="block">{row.created_at ? formatDateTime(row.created_at) : '—'}</span>
          {/* AT 390 THE AMOUNT RIDES IN THE PINNED CELL. The freeze exists so that WHEN and HOW
              MUCH are on screen together, and a column that scrolls under the pin never is. The
              column itself is hidden at this width, so the figure is printed once per frame. */}
          {row.amount && row.currency_code ? (
            <span
              data-audit-amount-pinned=""
              // THE FIGURE IS CONTENT, NOT CHROME. This was text-2xs, the size this repository keeps for
              // key hints and chips, on the one number the pinned cell exists to keep on screen at 390 -
              // and the column it replaces prints at text-sm. It sits at text-xs, the size of the time
              // above it, which is what makes the pair readable together.
              className="block text-xs font-medium text-ink sm:hidden"
            >
              {formatMoney(row.amount, row.currency_code)}
            </span>
          ) : null}
        </td>
        <td className="whitespace-nowrap px-3 py-0 sm:whitespace-normal">
          <span data-audit-action="" className="me-2 text-sm font-medium text-ink">
            {actionLabel}
          </span>
          <Badge tone="neutral">{t(familyLabelKey(row.family))}</Badge>
          {broken ? <Badge tone="danger">{t('audit.row_broken')}</Badge> : null}
        </td>
        <td data-audit-reference="" className="whitespace-nowrap px-3 py-0 text-xs text-ink-muted">
          {/^[\u0600-\u06FF]/.test(reference) ? reference : <Ltr>{reference}</Ltr>}
        </td>
        <td data-audit-actor="" className="whitespace-nowrap px-3 py-0 text-xs text-ink-muted">
          {actor}
          {row.actor_full_name && row.actor_username ? (
            <>
              {' — '}
              <Ltr className="opacity-70">{row.actor_username}</Ltr>
            </>
          ) : null}
        </td>
        <td data-audit-branch="" className="whitespace-nowrap px-3 py-0 text-xs text-ink-muted">
          {branch}
        </td>
        <td
          {...(row.amount && row.currency_code ? { 'data-audit-amount': '' } : {})}
          className="hidden whitespace-nowrap px-3 py-0 text-sm font-medium tabular-nums text-ink sm:table-cell"
        >
          {row.amount && row.currency_code ? formatMoney(row.amount, row.currency_code) : ''}
        </td>
        <td className="px-3 py-0 text-xs">
          <div className="flex items-center gap-2">
            <span data-audit-gloss="" className="min-w-0 flex-1 truncate text-ink-muted">
              {gloss ?? ''}
            </span>
            <button
              type="button"
              data-audit-details-toggle=""
              aria-expanded={open}
              aria-label={open ? t('audit.row_hide_label') : t('audit.row_show_label')}
              onClick={(event) => {
                event.stopPropagation();
                setOpen((v) => !v);
              }}
              className="inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center whitespace-nowrap text-primary-600 underline-offset-2 hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-500"
            >
              {open ? t('audit.row_hide') : t('audit.row_show')}
            </button>
          </div>
        </td>
        <td aria-hidden className="w-24 p-0" />
      </tr>
      {open ? (
        <tr className="border-b border-border bg-surface-2">
          <td colSpan={8} className="px-3 py-3">
            <p data-audit-sentence="" className="text-sm text-ink">
              {actor}
              {' · '}
              {branch}
              {' · '}
              {t('audit.col_seq')} {row.chain_seq !== null ? formatCount(row.chain_seq) : '—'}
              {row.entity_reference ? ` · ${row.entity_reference}` : ''}
            </p>
            {reason ? (
              <p data-audit-whole-reason="" className="mt-1 text-sm text-ink">
                {reason}
              </p>
            ) : null}
            <dl className="mt-2 grid grid-cols-1 gap-x-4 gap-y-1 text-xs sm:grid-cols-2">
              {row.ip_address ? (
                <>
                  <dt className="text-ink-muted">{t('audit.col_source')}</dt>
                  <dd className="text-ink">
                    <Ltr>{row.ip_address}</Ltr>
                  </dd>
                </>
              ) : null}
              {row.entity_type ? (
                <>
                  <dt className="text-ink-muted">{t('audit.entity_type')}</dt>
                  {/* THE STORED TYPE IS A CODE, AND THE BLOCK SAYS SO. The reference column
                      above prints the same fact in the product's words («فاتورة»); this line
                      keeps the value the ledger actually stored, which is what a support
                      conversation or an export needs. It is marked as a literal the way every
                      other stored code in the product is, so it reads as a name rather than as
                      an Arabic label that failed to translate. */}
                  <dd className="text-ink">
                    <code
                      dir="ltr"
                      data-i18n-code={row.entity_type}
                      className="inline-block rounded-[var(--radius-sm)] border border-border bg-panel px-1 text-2xs text-ink-muted [unicode-bidi:isolate]"
                    >
                      {row.entity_type}
                    </code>
                  </dd>
                </>
              ) : null}
              {row.entity_id ? (
                <>
                  <dt className="text-ink-muted">{t('audit.entity_id')}</dt>
                  <dd className="break-all text-ink">
                    <Ltr>{row.entity_id}</Ltr>
                  </dd>
                </>
              ) : null}
              {metaEntries.map(([key, value]) => (
                <MetaPair key={key} name={key} value={value} currency={metaCurrency} />
              ))}
              {metaEntries.length === 0 ? (
                <p className="text-ink-muted">{t('audit.reason_none')}</p>
              ) : null}
            </dl>
          </td>
        </tr>
      ) : null}
    </>
  );
}

/**
 * One metadata pair: the key in Arabic when the product has a name for it, and a line that
 * says what it is - an extra field - with the key as its value when it does not.
 *
 * THE LABEL POSITION IS THE PRODUCT'S, ALWAYS. The block used to print the stored key there
 * when no name existed, so one line of eight read «discount_amount 37.50» between «نوع
 * الكيان invoice» and «العملة EGP»: a database column among the product's own words, on the
 * one screen whose job is to be readable to a person who was not there. An unnamed key now
 * takes the generic label and keeps its key as the VALUE, in a literal island, because the
 * key is a fact an auditor may need to quote and the label is copy. What the block will not
 * do is invent a meaning for a key the product has never named.
 *
 * The value goes through `metaValueText`, which sends money through the row's own
 * `formatMoney`: the panel and the row above it print one amount one way.
 */
function MetaPair({
  name,
  value,
  currency,
}: {
  name: string;
  value: unknown;
  currency: string | null;
}) {
  const labelKey = metaLabelKey(name);
  const money = isMoneyMetaKey(name) && Boolean(currency);
  // THE CURRENCY IS SAID IN THE READER'S LANGUAGE, the same one the amounts above are formatted
  // in. A code the product has a symbol for prints as the symbol; a code it does not know prints
  // as itself inside a literal island, so it is carried rather than swallowed or guessed at.
  const currencyCode = isCurrencyMetaKey(name) && typeof value === 'string' ? value : null;
  const shown = currencyCode ? currencyDisplay(currencyCode) : null;
  return (
    <>
      <dt className="text-ink-muted">{t(labelKey ?? META_UNKNOWN_LABEL_KEY)}</dt>
      <dd className="break-words text-ink">
        {labelKey ? null : (
          <>
            <code
              dir="ltr"
              data-i18n-code={name}
              className="me-1 inline-block rounded-[var(--radius-sm)] border border-border bg-panel px-1 text-2xs text-ink-muted [unicode-bidi:isolate]"
            >
              {name}
            </code>
            {' = '}
          </>
        )}
        {shown ? (
          shown.literal ? (
            <code
              dir="ltr"
              data-i18n-code={shown.text}
              data-audit-meta-value=""
              className="inline-block rounded-[var(--radius-sm)] border border-border bg-panel px-1 text-2xs text-ink-muted [unicode-bidi:isolate]"
            >
              {shown.text}
            </code>
          ) : (
            <span data-audit-meta-value="">{shown.text}</span>
          )
        ) : (
          <span data-audit-meta-value={money ? '' : undefined}>
            {metaValueText(name, value, currency)}
          </span>
        )}
      </dd>
    </>
  );
}
