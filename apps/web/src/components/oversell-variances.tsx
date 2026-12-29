'use client';

/**
 * Oversold stock - the reader for `oversell_variances` (20261218000100).
 *
 * A sale may dispense more than the shelf records when a cashier acknowledges it: the stock map
 * was wrong and the shelf was right. The difference is a VARIANCE - not a debt and not a
 * backorder - and this is the screen somebody opens to go and count.
 *
 * THREE NUMBERS, AND THE SCREEN KEEPS THEM APART:
 *   المباع          what the line sold, all of it, including what the shelf did not have.
 *   الفرق           the shortfall the sale recorded. FROZEN: a variance row is evidence of a
 *                   past sale, so a later return does not rewrite it.
 *   المُعاد          what customers have since handed back against the unbatched part.
 *   المتبقي         the difference. This is the number that still needs a physical count, and
 *                   a screen that showed only the frozen shortfall would keep reporting units
 *                   that have already come back.
 *
 * THERE IS NO COUNT-BEFORE COLUMN, by decision. The stock row goes to zero and never negative,
 * so there is no negative to reconcile against and nothing to correct the count TO. The
 * shortfall is what says a count is needed; the correction is physical.
 *
 * MONEY IS OPTIONAL, NOT ZERO. The payload omits cost and value for a reader without the
 * financial permission, so the columns are rendered from what arrived rather than from a
 * permission this screen would have to re-implement. A row whose cost is unknown everywhere
 * (unit_cost_source 'none') prints a dash with the reason, never 0.00 - a zero that means
 * "nobody recorded a cost" reads as a free unit.
 *
 * Back-office, so Modern Standard Arabic rather than the counter's Egyptian: this is a document
 * somebody reads and acts on, not a screen somebody talks to.
 */

import {
  Card,
  CardContent,
  DataTable,
  type DataTableColumn,
  EmptyState,
  Input,
  Label,
  Spinner,
} from '@pharmaos/ui';
import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';

import { DateInput } from '@/components/date-input';
import { getOversellVariances, type OversellLine } from '@/lib/api';
import { formatCount, formatDateTime, formatMoney, formatQty } from '@/lib/format';
import { t } from '@/lib/i18n';

const PAGE = 25;

function DrugName({ row }: { row: OversellLine }) {
  return <span className="font-medium text-ink">{row.trade_name_ar ?? row.trade_name}</span>;
}

/** A quantity, isolated so an RTL line cannot reorder its sign or its decimals. */
function Qty({ value, tone }: { value: string; tone?: 'danger' | 'muted' }) {
  const cls =
    tone === 'danger'
      ? 'tabular-nums font-semibold text-danger-ink'
      : tone === 'muted'
        ? 'tabular-nums text-ink-muted'
        : 'tabular-nums text-ink';
  return (
    <span dir="ltr" className={`inline-block ${cls}`}>
      {formatQty(value)}
    </span>
  );
}

/** The frozen value of a row. A row with no known cost anywhere prints a dash and says why. */
function Value({ row, currency }: { row: OversellLine; currency: string }) {
  if (row.outstanding_value === undefined || row.outstanding_value === null) return null;
  if (row.unit_cost_source === 'none') {
    return (
      <span className="text-ink-muted" title={t('variances.cost_none_hint')}>
        {t('variances.cost_none')}
      </span>
    );
  }
  return (
    <span dir="ltr" className="inline-block tabular-nums text-ink">
      {formatMoney(row.outstanding_value, currency)}
    </span>
  );
}

function Filters({
  from,
  to,
  drug,
  onFrom,
  onTo,
  onDrug,
  onApply,
  onClear,
  dirty,
}: {
  from: string;
  to: string;
  drug: string;
  onFrom: (v: string) => void;
  onTo: (v: string) => void;
  onDrug: (v: string) => void;
  onApply: () => void;
  onClear: () => void;
  dirty: boolean;
}) {
  return (
    <form
      className="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-end"
      onSubmit={(e) => {
        e.preventDefault();
        onApply();
      }}
    >
      <div className="grid grid-cols-2 gap-3 sm:flex sm:items-end">
        <div className="space-y-1">
          <Label htmlFor="ov-from" className="text-xs">
            {t('variances.filter_from')}
          </Label>
          <DateInput
            id="ov-from"
            aria-label={t('variances.filter_from')}
            value={from}
            onChange={(e) => onFrom(e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor="ov-to" className="text-xs">
            {t('variances.filter_to')}
          </Label>
          <DateInput
            id="ov-to"
            aria-label={t('variances.filter_to')}
            value={to}
            onChange={(e) => onTo(e.target.value)}
          />
        </div>
      </div>
      <div className="space-y-1 sm:w-64">
        <Label htmlFor="ov-drug" className="text-xs">
          {t('variances.filter_drug')}
        </Label>
        <Input
          id="ov-drug"
          aria-label={t('variances.filter_drug')}
          value={drug}
          placeholder={t('variances.filter_drug_placeholder')}
          onChange={(e) => onDrug(e.target.value)}
        />
      </div>
      <div className="flex items-center gap-2">
        <button
          type="submit"
          className="min-h-11 rounded-[var(--radius-md)] bg-primary-600 px-4 text-sm font-medium text-[var(--on-primary)]"
        >
          {t('variances.filter_apply')}
        </button>
        <button
          type="button"
          onClick={onClear}
          disabled={!dirty}
          className="min-h-11 rounded-[var(--radius-md)] border border-border px-4 text-sm text-ink disabled:cursor-not-allowed disabled:border-0 disabled:bg-[var(--surface)] disabled:text-ink-muted"
        >
          {t('variances.filter_reset')}
        </button>
      </div>
    </form>
  );
}

function Summary({
  data,
  currency,
  uncostedUnits,
  uncostedIsSetWide,
  coversAll,
}: {
  data: {
    line_count: number;
    shortfall_quantity: string;
    returned_quantity: string;
    outstanding_quantity: string;
    outstanding_value?: string | null;
  };
  uncostedUnits: number;
  uncostedIsSetWide: boolean;
  coversAll: boolean;
  currency: string;
}) {
  return (
    <div
      data-ov-summary
      data-ov-summary-outstanding={data.outstanding_quantity}
      data-ov-summary-value={data.outstanding_value ?? ''}
      data-ov-covers-all={coversAll ? 'true' : 'false'}
      className="flex flex-col items-start gap-1 text-sm text-ink-muted sm:flex-row sm:flex-wrap sm:items-baseline sm:gap-x-4"
    >
      {/* ONE COUNT PER bdi, AND THE COMMA TRAILS ITS OWN LINE. At 390 the summary wrapped and three
          lines began with «،» - the separator that belongs to the count above it - which reads as a
          list that starts mid-sentence. Each count is now isolated and the punctuation moved to the end
          of the fragment it belongs to, so a wrap can only break between counts. */}
      <bdi className="text-ink">
        {t('variances.summary', {
          count: formatCount(data.line_count),
          shortfall: formatQty(data.shortfall_quantity),
        })}
      </bdi>
      <bdi>{t('variances.summary_returned', { returned: formatQty(data.returned_quantity) })}</bdi>
      <bdi className="font-semibold text-ink">
        {t('variances.summary_outstanding', { outstanding: formatQty(data.outstanding_quantity) })}
      </bdi>
      {data.outstanding_value !== undefined && data.outstanding_value !== null && (
        <bdi>
          {t('variances.summary_value', {
            value: formatMoney(data.outstanding_value, currency),
          })}
          {/* THE TOTAL PRICES ONLY THE ROWS THAT CARRY A COST. «المتبقي: 90» counts all 26 rows;
              «695.50» prices the 18 that have a recorded cost, and the eight «بلا تكلفة» rows are only
              visible by scrolling. A total that silently excludes a third of its units is the same
              family as a total that reconciles with nothing, one step quieter. When the page holds the
              whole set the count is exact; when it does not, the sentence says so without a number
              rather than quoting one it cannot see. */}
          {/* THE TRIGGER IS "IS THIS PAGE THE WHOLE SET", NOT "IS THERE AN UNPRICED ROW HERE".
              Page two of a set prints the same set-wide total as page one, and page two's single row
              happened to be priced, so the qualifier vanished on the page that most needs it. A
              set-wide figure on a page that is not the set always says so; the count is added only
              when the page can actually count the unpriced rows.
              REVERTED 2026-12-19 17:56 on the round's own verdict: narrowing this trigger to
              "the page holds an unpriced row" left page two printing a set-wide total with no
              caveat at all, because the unpriced rows were not on that page. The scope of the
              caveat must equal the scope of the total; that is the next round, on its own. */}
          {uncostedUnits > 0 && (
            <span data-ov-uncosted className="text-ink-muted">
              {' '}
              {uncostedIsSetWide || coversAll
                ? t('variances.summary_value_uncosted', { units: formatQty(uncostedUnits) })
                : t('variances.summary_value_uncosted_partial')}
            </span>
          )}
        </bdi>
      )}
      <span className="text-xs">{t('variances.units_note')}</span>
    </div>
  );
}

function RowTable({
  rows,
  showMoney,
  currency,
}: {
  rows: OversellLine[];
  showMoney: boolean;
  currency: string;
}) {
  // THE HEADINGS BELONG TO THE PRIMITIVE. Nine hand-written `<th>` in this file were nine headings
  // that owned their own weight, sticky band and border, and the header row they made could drift out
  // of step with the body it labelled (check:primitives and check:tables were both red on them). The
  // columns are data now: the primitive owns the geometry and the band, and this screen owns only what
  // a cell says.
  const columns: DataTableColumn<OversellLine>[] = [
    {
      key: 'date',
      header: t('variances.col_date'),
      width: 'w-1/5',
      cellClassName: 'whitespace-nowrap text-ink-muted',
      cell: (row) => formatDateTime(row.acknowledged_at),
    },
    {
      key: 'invoice',
      header: t('variances.col_invoice'),
      width: 'w-1/6',
      cellClassName: 'whitespace-nowrap',
      cell: (row) => (
        <span dir="ltr" className="tabular-nums text-ink">
          {row.invoice_number}
        </span>
      ),
    },
    {
      key: 'drug',
      header: t('variances.col_drug'),
      // The row's own figures, on the row, for the harness's arithmetic assertion: a frame that asserts
      // it rendered but not that its numbers add up leaves the arithmetic to a seat every round.
      cell: (row) => (
        <>
          <span
            className="sr-only"
            data-ov-facts
            data-out={row.outstanding}
            data-value={row.outstanding_value ?? ''}
            data-cost={row.unit_cost_source}
            data-unit-cost={row.unit_cost ?? ''}
          />
          <DrugName row={row} />
        </>
      ),
    },
    {
      key: 'sold',
      header: t('variances.col_sold'),
      width: 'w-16',
      align: 'end',
      cell: (row) => <Qty value={row.quantity_sold} />,
    },
    {
      key: 'shortfall',
      header: t('variances.col_shortfall'),
      width: 'w-16',
      align: 'end',
      cell: (row) => <Qty value={row.shortfall} tone="danger" />,
    },
    {
      key: 'returned',
      header: t('variances.col_returned'),
      width: 'w-16',
      align: 'end',
      cell: (row) => <Qty value={row.shortfall_returned} tone="muted" />,
    },
    {
      key: 'outstanding',
      header: t('variances.col_outstanding'),
      width: 'w-16',
      align: 'end',
      cell: (row) => <Qty value={row.outstanding} />,
    },
    ...(showMoney
      ? [
          {
            key: 'value',
            header: t('variances.col_value'),
            width: 'w-24',
            align: 'end' as const,
            cell: (row: OversellLine) => <Value row={row} currency={currency} />,
          },
        ]
      : []),
    {
      key: 'cashier',
      header: t('variances.col_cashier'),
      width: 'w-20',
      cell: (row) => row.acknowledged_by ?? '—',
    },
  ];
  // THE TABLE STARTS WHERE IT CAN FIT. At md the nine columns were fixed-layout and the
  // medicine column - the only one with no declared width - took the remainder, which at
  // 768 is zero: the name rendered as a one-character column and every row grew to half a
  // thousand pixels tall, while the numeric columns kept their pixels. Nine columns need
  // about 900px before any of them is legible, so between 768 and 1023 the cards carry the
  // record instead of a table that cannot hold it. lg, not md, is the width the table was
  // drawn for.
  return (
    <div className="hidden overflow-x-auto lg:block">
      <DataTable
        columns={columns}
        rows={rows}
        rowKey={(row) => row.variance_id}
        stickyHeader={false}
        className="text-sm"
      />
    </div>
  );
}

function RowCards({
  rows,
  showMoney,
  currency,
}: {
  rows: OversellLine[];
  showMoney: boolean;
  currency: string;
}) {
  return (
    <ul className="space-y-3 lg:hidden">
      {rows.map((row) => (
        <li
          key={row.variance_id}
          data-ov-card={row.variance_id}
          data-ov-out={row.outstanding}
          data-ov-value={row.outstanding_value ?? ''}
          data-ov-cost={row.unit_cost_source}
          data-ov-unit-cost={row.unit_cost ?? ''}
          className="rounded-[var(--radius-md)] border border-border p-3"
        >
          <div className="flex items-start justify-between gap-3">
            <DrugName row={row} />
            <span dir="ltr" className="shrink-0 tabular-nums text-xs text-ink-muted">
              {row.invoice_number}
            </span>
          </div>
          <p className="mt-0.5 text-xs text-ink-muted">{formatDateTime(row.acknowledged_at)}</p>
          <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
            <dt className="text-ink-muted">{t('variances.col_sold')}</dt>
            <dd>
              <Qty value={row.quantity_sold} />
            </dd>
            <dt className="text-ink-muted">{t('variances.col_shortfall')}</dt>
            <dd>
              <Qty value={row.shortfall} tone="danger" />
            </dd>
            <dt className="text-ink-muted">{t('variances.col_returned')}</dt>
            <dd>
              <Qty value={row.shortfall_returned} tone="muted" />
            </dd>
            <dt className="text-ink-muted">{t('variances.col_outstanding')}</dt>
            <dd>
              <Qty value={row.outstanding} />
            </dd>
            {showMoney && (
              <>
                <dt className="text-ink-muted">{t('variances.col_value')}</dt>
                <dd>
                  <Value row={row} currency={currency} />
                </dd>
              </>
            )}
            <dt className="text-ink-muted">{t('variances.col_cashier')}</dt>
            <dd className="text-ink">{row.acknowledged_by ?? '—'}</dd>
          </dl>
        </li>
      ))}
    </ul>
  );
}

export function OversellVariances({
  branchId,
  currencyCode,
}: {
  branchId: string;
  currencyCode: string;
}) {
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [drug, setDrug] = useState('');
  const [applied, setApplied] = useState<{ from: string; to: string; drug: string }>({
    from: '',
    to: '',
    drug: '',
  });
  const [skip, setSkip] = useState(0);
  // Narrow screens open on the figures; the filter form is one tap away.
  const [filtersOpen, setFiltersOpen] = useState(false);
  const activeFilters = [applied.from, applied.to, applied.drug].filter(Boolean).length;

  const query = useQuery({
    queryKey: ['oversell-variances', branchId, applied, skip],
    queryFn: () =>
      getOversellVariances({
        branchId,
        dateFrom: applied.from || undefined,
        dateTo: applied.to || undefined,
        q: applied.drug || undefined,
        skip,
        limit: PAGE,
      }),
    enabled: !!branchId,
  });

  const dirty = from !== applied.from || to !== applied.to || drug !== applied.drug;
  const data = query.data;
  const rows = data?.items ?? [];
  const total = data?.line_count ?? 0;
  // Money is present in the payload only for a caller who may see it, so the columns follow
  // what arrived. Nothing here re-implements the permission.
  const showMoney = data?.outstanding_value !== undefined && data?.outstanding_value !== null;
  // Units outside the money total because nobody recorded a cost for their line. The API counts
  // them over the set the total covers; the page count is the fallback for a payload that predates
  // that field, and it is only the whole truth when the page IS the set.
  const setWideUncosted = data?.uncosted_units;
  const uncostedUnits =
    setWideUncosted !== undefined && setWideUncosted !== null
      ? Number(setWideUncosted)
      : rows
          .filter((row) => row.unit_cost_source === 'none')
          .reduce((n, row) => n + Number(row.outstanding), 0);
  const uncostedIsSetWide = setWideUncosted !== undefined && setWideUncosted !== null;

  return (
    <div className="space-y-4">
      {/* NO HEADING HERE (OV-F1). The tab strip names this section 70px above, and neither of the other
          two compliance tabs repeats its own label inside the panel. At 390 the copy plus this sentence
          pushed the first row below the fold: a repeated name with a cost and no benefit. The intro stays,
          because it says what a row means rather than what the page is called. */}
      <p className="max-w-prose text-sm text-ink-muted">{t('variances.intro')}</p>

      {/* THE NARROW SCREEN OPENS ON FIGURES, NOT ON CONTROLS. At 390 the filter card filled the first
          screen, so the summary - the first thing the reader came for - sat at y 979 of an 844 viewport
          and the screen read as a form. Below sm the card is now one line that says what it is and opens
          on demand; from sm up it is open as before. */}
      <button
        type="button"
        data-ov-filters-toggle
        aria-expanded={filtersOpen}
        aria-controls="ov-filters"
        onClick={() => setFiltersOpen((open) => !open)}
        className="flex min-h-11 w-full items-center justify-between rounded-[var(--radius-md)] border border-border px-4 text-sm text-ink sm:hidden"
      >
        <span>{t('variances.filters_toggle')}</span>
        <span className="text-xs text-ink-muted">
          {activeFilters > 0 ? t('variances.filters_active', { count: String(activeFilters) }) : ''}
        </span>
      </button>
      <div id="ov-filters" className={filtersOpen ? '' : 'hidden sm:block'}>
        <Card>
          <CardContent className="pt-6">
            <Filters
              from={from}
              to={to}
              drug={drug}
              onFrom={setFrom}
              onTo={setTo}
              onDrug={setDrug}
              dirty={dirty}
              onApply={() => {
                setSkip(0);
                setApplied({ from, to, drug });
              }}
              onClear={() => {
                setFrom('');
                setTo('');
                setDrug('');
                setSkip(0);
                setApplied({ from: '', to: '', drug: '' });
              }}
            />
          </CardContent>
        </Card>
      </div>

      {query.isLoading ? (
        <div
          data-ov-loading
          role="status"
          aria-live="polite"
          className="flex flex-col items-center gap-2 py-10"
        >
          <Spinner aria-hidden="true" />
          <p className="text-sm text-ink-muted">{t('variances.loading')}</p>
        </div>
      ) : query.isError ? (
        <Card>
          <CardContent className="flex flex-col gap-3 pt-6 sm:flex-row sm:items-center sm:justify-start sm:gap-4">
            <p data-ov-error role="status" aria-live="polite" className="text-sm text-danger-ink">
              {t('variances.load_error')}
            </p>
            <button
              type="button"
              onClick={() => void query.refetch()}
              className="min-h-11 shrink-0 rounded-[var(--radius-md)] border border-border px-4 text-sm text-ink"
            >
              {t('variances.retry')}
            </button>
          </CardContent>
        </Card>
      ) : data && total === 0 ? (
        <Card>
          <CardContent className="pt-6">
            <div data-ov-empty role="status" aria-live="polite">
              <EmptyState
                compact
                title={t('variances.empty')}
                description={t('variances.empty_hint')}
              />
            </div>
          </CardContent>
        </Card>
      ) : data ? (
        <Card>
          <CardContent className="space-y-3 pt-6">
            <Summary
              data={data}
              currency={currencyCode}
              uncostedUnits={uncostedUnits}
              uncostedIsSetWide={uncostedIsSetWide}
              coversAll={rows.length === total}
            />
            {/* THE BOUNDARY IS EXPLAINED WHERE IT IS MET, NOT AT THE END OF THE LIST. This sentence
                used to sit after the cards, so on a phone a reader met twenty-five rows with no value
                column and no reason for it, and the reason was 5,123px below the figure it explained.
                The absence is first seen beside the summary, so the sentence lives there. */}
            {!showMoney && (
              <p data-ov-money-hidden className="text-xs text-ink-muted">
                {t('variances.money_hidden')}
              </p>
            )}
            <RowTable rows={rows} showMoney={showMoney} currency={currencyCode} />
            <RowCards rows={rows} showMoney={showMoney} currency={currencyCode} />
            <p className="text-xs text-ink-muted">{t('variances.zero_note')}</p>
            {/* A NEGATIVE OUTSTANDING IS A DIFFERENT FACT FROM A NEGATIVE BALANCE, and until a seat read
                the frame the screen had only the balance sentence to offer: «الرصيد يُنزل إلى صفر ولا يصبح
                سالبًا» sitting under a row whose المتبقي is -1 reads as a denial of the figure above it.
                The row cannot be produced by the API (returned > shortfall is a 409), but a reader of a
                frame cannot know that, so when the figure is present the screen says what it means. */}
            {rows.some((row) => Number(row.outstanding) < 0) && (
              <p data-ov-negative-note className="text-xs text-danger-ink">
                {t('variances.negative_outstanding_note')}
              </p>
            )}
            {total > PAGE && (
              <div data-ov-pager className="flex items-center justify-between pt-1">
                <button
                  type="button"
                  onClick={() => setSkip(Math.max(0, skip - PAGE))}
                  disabled={skip === 0}
                  className="min-h-11 rounded-[var(--radius-md)] border border-border px-4 text-sm text-ink disabled:cursor-not-allowed disabled:border-0 disabled:bg-[var(--surface)] disabled:text-ink-muted"
                >
                  {t('variances.prev')}
                </button>
                {/* The range is two numbers and a word, not "1–25 / 26": in an RTL line the
                    slash and the digits reorder, and the frame read "26 / 25–1". */}
                <span className="text-xs tabular-nums text-ink-muted">
                  {/* THE RANGE IS THE ROWS ON THE PAGE, NOT THE PAGE-SIZE CONSTANT. `skip + PAGE` was
                      right only while every page was full: a last page of one row still said "to 25",
                      and a caller that asked for a larger page got a range that contradicted the rows
                      under it. `rows.length` is what the page actually holds. */}
                  {t('variances.range', {
                    from: formatCount(skip + 1),
                    to: formatCount(Math.min(skip + rows.length, total)),
                    total: formatCount(total),
                  })}
                </span>
                <button
                  type="button"
                  onClick={() => setSkip(skip + rows.length)}
                  disabled={skip + rows.length >= total}
                  className="min-h-11 rounded-[var(--radius-md)] border border-border px-4 text-sm text-ink disabled:cursor-not-allowed disabled:border-0 disabled:bg-[var(--surface)] disabled:text-ink-muted"
                >
                  {t('variances.next')}
                </button>
              </div>
            )}
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
