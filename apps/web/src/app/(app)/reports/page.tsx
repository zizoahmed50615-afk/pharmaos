'use client';

import { canSeeFinancial } from '@pharmaos/shared';
import {
  Badge,
  Card,
  CardContent,
  EmptyState,
  Label,
  OverflowFades,
  QueryState,
  Select,
  Spinner,
  Tabs,
  useOverflowEdges,
} from '@pharmaos/ui';

import { DayFirstDateInput } from '@/components/date-input';
import { ExportLink } from '@/components/export-link';
import {
  currencySymbol,
  formatAmount,
  formatBucketDate,
  formatChartAmount,
  formatCount,
  formatDate,
  formatMoney,
  formatPercent,
  todayKey,
} from '@/lib/format';
import { useQuery } from '@tanstack/react-query';
import React, { createContext, useContext, useEffect, useMemo, useRef, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';

import {
  type AlertSeverity,
  type CustomerAnalyticsReport,
  type ExpiryBucketKey,
  customerAnalyticsExportUrl,
  getCustomerAnalyticsReport,
  getExpiryWasteReport,
  getInventoryValuationReport,
  getMovementReport,
  getProfitLossReport,
  getSalesReport,
  getStockLevelReport,
  getSupplierPerformanceReport,
  listInventoryBranches,
  type MovementType,
  type ProfitLossReport,
  profitLossExportUrl,
  salesReportExportUrl,
  type SalesReport,
  type StockLevelStatus,
  stockLevelExportUrl,
  type SupplierPerformanceReport,
  supplierPerformanceExportUrl,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { t } from '@/lib/i18n';
import { BranchReadFailed } from '@/components/branch-read-failed';
import { NoBranchState } from '@/components/no-branch-state';

// tidy up trailing zeros on the wire values (they arrive as e.g. "120.000")
/**
 * The currency the figures on this page are shown in.
 *
 * Every money figure the API sends here is a plain decimal string - "24800.00", with no symbol and
 * no grouping - so the formatter supplies both. A cell that renders that string directly shows a
 * number in a notation no other screen in the app uses, and nothing on it says which currency it
 * is. `formatMoney` is the one place that decides how money looks; this context is only how it
 * learns the branch's currency.
 */
const ReportCurrency = createContext<string>('EGP');

/**
 * A KPI label with the currency on it: "القيمة المطلوبة (ج.م)".
 *
 * The symbol goes on the label, not beside the number: at six cards across, an inline symbol wraps
 * to its own line under the figure and reads as a second figure. The card's value stays one number.
 */
function moneyLabel(label: string, currency: string): string {
  return `${label} (${currencySymbol(currency)})`;
}

function useReportCurrency(): string {
  return useContext(ReportCurrency);
}

/**
 * A chart is not a JSX text position, and that is why it escaped every formatting rule.
 *
 * Measured on the sales tab at 1440 (pack reports-range30-desktop-light): the KPI cards read
 * 25,403.40 and the column beside them read 15,750.11 ج.م, while the same card's y axis read
 * 1600 and its x axis read 2026-11-19 - the API's raw figures and raw ISO dates, on a page
 * where every other figure is grouped and every other date is formatted. The money gate
 * cannot see any of it: it reads the text between two tags, and an axis tick is a library
 * config value, so `tickFormatter` is where this class of defect lives. Anything that formats
 * a number inside a chart goes through these three functions and through `formatMoney` in the
 * tooltip, so a chart cannot grow its own notation again.
 */
function moneyTick(value: number | string): string {
  const n = Number(value);
  return Number.isFinite(n) ? formatCount(Math.round(n)) : String(value);
}

/** A bucket label for an axis tick: the API sends an ISO date for every granularity, and the
 *  formatter that knows how to read one lives in lib/format with the rest of them. */
function bucketTick(bucket: string, granularity?: 'day' | 'week' | 'month' | 'year'): string {
  return formatBucketDate(bucket, granularity);
}

/** The tooltip surface from the same tokens as the card it floats over. Recharts draws its own
 *  box otherwise: a 1px #cccccc border, which was the only literal colour left on the page. */
const TOOLTIP_BOX = {
  background: 'var(--panel)',
  border: '1px solid var(--border)',
  borderRadius: 'var(--radius-md)',
  fontSize: 12,
  direction: 'rtl' as const,
  textAlign: 'start' as const,
};
const TOOLTIP_LABEL = { color: 'var(--ink-muted)' };

function fmt(n: string): string {
  const num = Number(n);
  return Number.isFinite(num) ? String(num) : n;
}

function todayIso(): string {
  return todayKey();
}

/**
 * The range the screen opens on: the last 30 days, inclusive of today.
 *
 * It used to open on today..today, which is one bucket, and one bucket is a single dot on a
 * 280px axis: the largest block on the screen communicating nothing, on the screen a manager
 * opens to see how the month is going. Thirty days is the question they came to ask, and the
 * filter still names the exact period so nothing is hidden. The tiles and the chart describe the
 * same window either way - that is the property the fixture fix protected.
 */
function defaultFromIso(days = 30): string {
  const to = new Date();
  const from = new Date(to.getTime() - (days - 1) * 86_400_000);
  return todayKey(from);
}

function supplierTodayIso(): string {
  // Supplier order_date is a local business date. Keep this correction scoped
  // to the affected report until the other report filters are reviewed.
  const today = new Date();
  const month = String(today.getMonth() + 1).padStart(2, '0');
  const day = String(today.getDate()).padStart(2, '0');
  return `${today.getFullYear()}-${month}-${day}`;
}

const STOCK_STATUS_TONE: Record<StockLevelStatus, 'success' | 'warning' | 'danger'> = {
  ok: 'success',
  low_stock: 'warning',
  out_of_stock: 'danger',
};

const MOVEMENT_TYPES: MovementType[] = [
  'purchase_in',
  'sale_out',
  'sale_cancelled',
  'return_in',
  'return_out',
  'adjustment',
  'quarantine',
  'expiry_writeoff',
  'transfer_in',
  'transfer_out',
  'opening_in',
];

// Mirrors /inventory's own ALERT_BUCKETS/SEV_TONE exactly (same bucket order,
// same severity->Badge-tone mapping) — this report reuses expiry_alerts'
// output verbatim, so its bucket presentation should read identically to the
// operational screen the data already appears on.
const ALERT_BUCKETS: ExpiryBucketKey[] = ['expired', 'within_30', 'within_60', 'within_90'];
const SEV_TONE: Record<AlertSeverity, 'danger' | 'warning'> = {
  danger: 'danger',
  critical: 'danger',
  warning: 'warning',
};

type ReportTab = 'sales' | 'inventory' | 'profit' | 'suppliers' | 'customers';

export default function ReportsPage() {
  const canSales = useAuth((s) => s.hasPermission('reports.sales'));
  const canInventory = useAuth((s) => s.hasPermission('reports.inventory'));
  const canFinancial = useAuth((s) => canSeeFinancial(s.user?.role));
  const canExport = useAuth((s) => s.hasPermission('reports.export'));

  const [branchId, setBranchId] = useState('');
  // Tabs the viewer's permission set actually unlocks (sales/customers share
  // reports.sales; profit/suppliers share canSeeFinancial; inventory is the
  // widest tier the pharmacist holds).
  // Memoised, because the array's IDENTITY is a dependency of the effect below: a fresh array on every
  // render made that effect re-run on every render, and with ?tab= in the URL it wrote the URL's tab
  // back over any choice made on screen. Measured on the production route: arrow keys moved focus
  // along the strip and the selection snapped back to المبيعات every time, because setTab('inventory')
  // re-rendered, the effect fired again, and the URL said sales.
  const availableTabs: ReportTab[] = useMemo(
    () => [
      ...(canSales ? (['sales', 'customers'] as const) : []),
      ...(canInventory ? (['inventory'] as const) : []),
      ...(canFinancial ? (['profit', 'suppliers'] as const) : []),
    ],
    [canSales, canInventory, canFinancial],
  );
  const [tab, setTab] = useState<ReportTab>(availableTabs[0] ?? 'inventory');
  // A link can name the report it wants: the home screen's عرض المبيعات tile
  // promises the sales view, and landing on whichever tab happens to be first
  // would make the tile a lie. Read after mount, never during render, so the
  // server and the client agree on the first paint.
  useEffect(() => {
    const wanted = new URLSearchParams(window.location.search).get('tab');
    if (wanted && (availableTabs as string[]).includes(wanted)) setTab(wanted as ReportTab);
  }, [availableTabs]);

  const branchesQuery = useQuery({ queryKey: ['inv-branches'], queryFn: listInventoryBranches });
  // Same as the tab memo above: the identity is what the effect depends on, so it is memoised
  // rather than rebuilt from `data ?? []` on every render.
  const branches = useMemo(() => branchesQuery.data ?? [], [branchesQuery.data]);
  useEffect(() => {
    const first = branches[0];
    if (!branchId && first) setBranchId(first.id);
  }, [branches, branchId]);

  if (branchesQuery.isLoading) {
    return (
      <div className="flex justify-center py-16">
        <Spinner />
      </div>
    );
  }
  if (branchesQuery.isError) {
    // THE SCREEN KEEPS ITS NAME WHEN THE BRANCH READ FAILS. `QueryState` renders the sentence and the
    // retry and nothing else, so without this the failed screen has no title - the state
    // RepBranchError caught it, and the gate's element list did not know `QueryState` was one of these.
    return (
      <div className="mx-auto max-w-6xl space-y-6">
        {/* THE SAME HELP THE CASHIER GIVES, not less of it. This was a bare sentence with a retry
            while the cashier's failed branch read named the branch list, said what the failure means
            and told the reader what to report - so the same failure offered two amounts of help on two
            screens. The shared component carries the sentence and the retry; the title, the meaning and
            the instruction come with it. */}
        <BranchReadFailed
          error={branchesQuery.error}
          onRetry={() => void branchesQuery.refetch()}
          title={t('reports.title')}
          className="mx-auto max-w-md"
        />
      </div>
    );
  }
  if (branches.length === 0) {
    // THE SCREEN KEEPS ITS NAME WHEN IT HAS NO BRANCH. Returning the state on its own left a centred
    // box with no title, and the shell's tab was the only thing naming the page; the heading stays in
    // the frame, the shape the prescriptions page uses on its failed-read path.
    return (
      <div className="mx-auto max-w-6xl space-y-6">
        <h1 className="text-2xl font-bold text-ink">{t('reports.title')}</h1>
        <NoBranchState className="my-8" />
      </div>
    );
  }

  // No report tier at all → actionable unauthorized state (not a blank body).
  if (availableTabs.length === 0) {
    return (
      <div className="mx-auto max-w-md space-y-3 py-16 text-center">
        <p className="text-lg font-semibold text-ink">{t('errors.E-AUTH-002')}</p>
        <p className="text-sm text-ink-muted">{t('require_permission.hint')}</p>
      </div>
    );
  }

  const currency = branches.find((b) => b.id === branchId)?.currency_code ?? 'EGP';

  return (
    <ReportCurrency.Provider value={currency}>
      <div className="mx-auto max-w-6xl space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h1 className="text-2xl font-bold text-ink">{t('reports.title')}</h1>
          <div className="flex items-center gap-2">
            <Label className="text-xs">{t('reports.branch')}</Label>
            <Select
              aria-label={t('reports.branch')}
              value={branchId}
              onChange={(e) => setBranchId(e.target.value)}
            >
              {branches.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </Select>
          </div>
        </div>

        <Tabs
          value={tab}
          onChange={setTab}
          className="tab-strip"
          items={[
            {
              value: 'sales',
              label: t('reports.tab_sales'),
              hidden: !availableTabs.includes('sales'),
            },
            {
              value: 'inventory',
              label: t('reports.tab_inventory'),
              hidden: !availableTabs.includes('inventory'),
            },
            {
              value: 'profit',
              label: t('reports.tab_profit'),
              hidden: !availableTabs.includes('profit'),
            },
            {
              value: 'suppliers',
              label: t('reports.tab_suppliers'),
              hidden: !availableTabs.includes('suppliers'),
            },
            {
              value: 'customers',
              label: t('reports.tab_customers'),
              hidden: !availableTabs.includes('customers'),
            },
          ]}
        />

        {tab === 'sales' && canSales && <SalesTab branchId={branchId} canExport={canExport} />}
        {tab === 'inventory' && canInventory && (
          <InventoryTab branchId={branchId} canExport={canExport} canFinancial={canFinancial} />
        )}
        {tab === 'profit' && canFinancial && (
          <ProfitTab branchId={branchId} canExport={canExport} />
        )}
        {tab === 'suppliers' && canFinancial && (
          <SuppliersTab branchId={branchId} canExport={canExport} />
        )}
        {tab === 'customers' && canSales && (
          <CustomersTab branchId={branchId} canExport={canExport} />
        )}
      </div>
    </ReportCurrency.Provider>
  );
}

function KpiCard({
  label,
  value,
  unit,
  tone,
  fillClass = '',
}: {
  label: string;
  value: string;
  /** The currency, drawn as its own muted span after the label. */
  unit?: string;
  tone?: 'danger';
  /** Grid placement only, for the last tile of a row whose count does not divide by its columns. */
  fillClass?: string;
}) {
  return (
    <Card className={fillClass}>
      <CardContent className="space-y-1 pb-4 pt-4">
        {/* THREE LINES ARE RESERVED WHETHER THE LABEL NEEDS THEM OR NOT, AND THE FIGURE IS ONE SIZE.
            Two lines were reserved before, which was the worst case at 1440 and not at 1024: six across
            there wrapped "صافي المبيعات (شامل الضريبة) (ج.م)" onto a third line, the reservation was
            exceeded, and those two figures sat 18px below the other four - one row of one component with
            two baselines. Three lines covers every label the row carries at every width it is laid out at,
            so the slot cannot be exceeded and all six figures stand on one baseline. The band the third
            line leaves empty at 1024 is the price of a row that cannot go ragged, and it is the same band
            in every tile. */}
        {/* THE UNIT IS ITS OWN SPAN, NOT PART OF THE LABEL STRING. Appended to the text it ends the
            label in two stacked qualifiers - "صافي المبيعات (شامل الضريبة) (ج.م)" - which reads as one
            bracketed phrase trailing into another and costs a whole line of the slot at 1440. As a
            span it sits at the same size in the muted ink and the label keeps one qualifier. */}
        <div className="min-h-10 text-xs text-ink-muted xl:min-h-12">
          {label}
          {/* NO SECOND PARENTHETICAL. Rendered as «(ج.م)» after a label that already ends in one,
              «إجمالي المبيعات (شامل الضريبة) (ج.م)» stacks two bracketed phrases and reads as a
              phrase trailing into another. The unit is its own muted token, joined by a separator. */}
          {unit ? <span className="ms-1 opacity-75">{`· ${unit}`}</span> : null}
        </div>
        {/* THE FIGURE'S SIZE IS A PROPERTY OF THE ARM, NOT OF THE DATA. Measured on the patched tree:
            a twelve-character amount ("2,503,713.00") needs 142px at 24px; the six-across arm gives the
            tile 132px of content at 1440 and about 112px at 1280, and the three-across arm gives about
            250px at 1024. So 24px cannot carry the worst case in the narrow arm, and a rule that steps the
            row down when a figure is long is the rule that failed before (the tax figure was exactly ten
            characters and missed it). One size per arm instead: 24px where three tiles share the row, 18px
            where six do, each measured against the twelve-character case rather than the case in the frame.
            Every tile in a row gets the same size, so the baseline stays one. */}
        <div
          className={
            // 24px where a tile has room (one column below 380, three columns 640-1279), 18px where the
            // row is two across (380-639, 115px of content) or six across (1280 and up, 132px at 1440).
            // Each arm is the twelve-character case measured, not guessed.
            // ONE SIZE, THE LARGER ONE. The old ladder stepped the figure DOWN to 18px at xl so six tiles
            // could fit a twelve-character amount in 135px - measured: 18px at 1440 against 24px at 1024,
            // so the number was smaller on the bigger screen. A seat read the ink heights (15px and 21px)
            // and was right; the row is now four across at xl, where a tile has room for 24px, and the
            // figure no longer shrinks as the window grows.
            // 24px from 430 up, 18px under it: at 390 a tile's content is 117px and a twelve-character
            // amount needs 142px at 24px, measured, so the narrow arm keeps the smaller size. The rule the
            // seats set is about 1440 against 1024, and both of those are 24px now.
            'text-lg font-semibold tabular-nums min-[430px]:text-2xl ' +
            (tone === 'danger' ? 'text-danger' : 'text-ink')
          }
        >
          {value}
        </div>
      </CardContent>
    </Card>
  );
}

// ------------------------------ sales (P3-M1) ------------------------------

/**
 * The empty sentence names the window it is empty for. "No data" over a screen of zeros is
 * indistinguishable from a quiet day, and the reader has to know which period came back empty.
 */
function emptyRangeText(t: (key: string) => string, from: string, to: string): string {
  return t('reports.empty_range_dated')
    .replace('{from}', formatDate(from))
    .replace('{to}', formatDate(to));
}

function SalesTab({ branchId, canExport }: { branchId: string; canExport: boolean }) {
  const [dateFrom, setDateFrom] = useState(defaultFromIso());
  const [dateTo, setDateTo] = useState(todayIso());
  const [granularity, setGranularity] = useState<'day' | 'week' | 'month' | 'year'>('day');

  const rangeIncomplete = !dateFrom || !dateTo;
  const rangeInvalid = !rangeIncomplete && dateFrom > dateTo;
  const canReadRange = !rangeIncomplete && !rangeInvalid;

  const reportQuery = useQuery({
    queryKey: ['sales-report', branchId, dateFrom, dateTo, granularity],
    queryFn: () => getSalesReport({ branchId, dateFrom, dateTo, granularity }),
    enabled: !!branchId && canReadRange,
  });

  return (
    <div className="space-y-6">
      <Card>
        <CardContent className="grid grid-cols-2 items-end gap-3 pt-5 sm:flex sm:flex-wrap">
          <div className="space-y-1.5">
            <Label className="text-xs">{t('reports.date_from')}</Label>
            <DayFirstDateInput
              aria-label={t('reports.date_from')}
              value={dateFrom}
              onValueChange={setDateFrom}
              className="h-11 px-2 text-xs min-[400px]:px-3 min-[400px]:text-sm precise:h-9"
            />
          </div>
          <div className="space-y-1.5">
            <Label className="text-xs">{t('reports.date_to')}</Label>
            <DayFirstDateInput
              aria-label={t('reports.date_to')}
              value={dateTo}
              onValueChange={setDateTo}
              className="h-11 px-2 text-xs min-[400px]:px-3 min-[400px]:text-sm precise:h-9"
            />
          </div>
          {!canReadRange && (
            <p role="alert" className="text-xs font-medium text-danger">
              {t(rangeIncomplete ? 'reports.range_incomplete' : 'reports.range_invalid')}
            </p>
          )}
          <div className="space-y-1.5">
            <Label className="text-xs">{t('reports.granularity')}</Label>
            <Select
              aria-label={t('reports.granularity')}
              className="h-11 px-2 text-xs min-[400px]:px-3 min-[400px]:text-sm precise:h-9"
              value={granularity}
              onChange={(e) => setGranularity(e.target.value as typeof granularity)}
            >
              <option value="day">{t('reports.granularity_day')}</option>
              <option value="week">{t('reports.granularity_week')}</option>
              <option value="month">{t('reports.granularity_month')}</option>
              <option value="year">{t('reports.granularity_year')}</option>
            </Select>
          </div>
          {canExport && canReadRange && (
            <ExportLink
              href={salesReportExportUrl({ branchId, dateFrom, dateTo, granularity })}
              className="col-span-2 ms-auto min-[400px]:col-span-1"
            >
              {t('reports.export_csv')}
            </ExportLink>
          )}
        </CardContent>
      </Card>

      {canReadRange && (
        <QueryState
          isLoading={reportQuery.isLoading}
          isError={reportQuery.isError}
          onRetry={() => void reportQuery.refetch()}
          // A BRANCH THAT SOLD NOTHING MUST NOT SEE SIX ZEROS. The API answers a zeroed report
          // rather than nothing, so `!data` was never true for the empty case and the page drew six
          // 0.00 tiles - indistinguishable from a real quiet day, and the review could not tell the
          // two apart in a frame. No invoices, no gross and no refunds IS the empty state, and the
          // sentence names the period it is empty for.
          isEmpty={!reportQuery.data || isSilentSalesReport(reportQuery.data)}
          emptyText={emptyRangeText(t, dateFrom, dateTo)}
          emptyDescription={t('reports.empty_range_hint')}
          errorText={t('reports.load_sales')}
          retryLabel={t('common.retry')}
        >
          {reportQuery.data ? (
            <SalesReportBody data={reportQuery.data} period={{ from: dateFrom, to: dateTo }} />
          ) : null}
        </QueryState>
      )}
    </div>
  );
}

/**
 * A report with no trade in its window. The API returns the same shape it returns for a busy day,
 * with zeros in it, so emptiness has to be read from the figures rather than from the absence of a
 * body: no invoices, nothing gross, nothing refunded.
 */
function isSilentSalesReport(data: SalesReport): boolean {
  const { summary } = data;
  return (
    summary.invoice_count === 0 &&
    Number(summary.gross_sales) === 0 &&
    Number(summary.refunds_total) === 0
  );
}

function SalesReportBody({
  data,
  period,
}: {
  data: SalesReport;
  /** The window the screen is showing, so an empty region can say which window it is empty for. */
  period: { from: string; to: string };
}) {
  const emptyTitle = emptyRangeText(t, period.from, period.to);
  // The granularity the SERVER bucketed on, not the select's current value: a chart
  // labelled from a request still in flight would describe the wrong window.
  const { summary, trend, by_payment_method, by_refund_method, top_items, granularity } = data;
  const currency = useReportCurrency();
  const chartData = trend.map((p) => ({ bucket: p.bucket, total: Number(p.total) }));
  // THE AXIS ANCHORS BOTH ENDS OF THE RANGE, AND THINS ONLY THE INTERIOR.
  //
  // Recharts thins the labels itself when they collide, and it drops them from whichever end it likes: at
  // 1024 the first tick became 25/11 while the filter card above says the range begins 23/11, so the
  // chart's range and the card's range were two different claims and the leftmost days of the line could
  // not be dated from the picture (seat 3, round 12). `interval="preserveStartEnd"` reads like it does
  // exactly this and does not - measured on the frame, which still started at 02/12 - so the ticks are
  // computed here and the first and last bucket are always among them.
  //
  // The count is the plot's own: a date label is about 46px wide and the gutter is 12px, so a plot W px
  // wide holds about W / 58 labels. The width is measured rather than guessed from the viewport, because
  // the chart sits in a card that is 8 of 12 columns at lg and full width below it.
  const plotRef = useRef<HTMLDivElement | null>(null);
  const [plotWidth, setPlotWidth] = useState(0);
  useEffect(() => {
    const node = plotRef.current;
    if (!node || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect.width ?? 0;
      setPlotWidth(width);
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  const xTicks = (() => {
    const buckets = chartData.map((row) => String(row.bucket));
    if (buckets.length <= 2) return buckets;
    const room = plotWidth > 0 ? Math.max(2, Math.floor((plotWidth - 64) / 58)) : 15;
    if (buckets.length <= room) return buckets;
    const step = Math.ceil((buckets.length - 1) / (room - 1));
    const chosen = buckets.filter((_, index) => index % step === 0);
    // THE LAST BUCKET IS ALWAYS A TICK, and the one before it goes if the two would sit on each other.
    const lastBucket = buckets[buckets.length - 1] ?? '';
    if (chosen[chosen.length - 1] !== lastBucket) {
      const previous = chosen[chosen.length - 1] ?? '';
      if (buckets.length - 1 - buckets.lastIndexOf(previous) < step) chosen.pop();
      chosen.push(lastBucket);
    }
    return chosen;
  })();
  // THE TAX TILE IS THE SAME KIND OF TILE AS THE OTHER FIVE. It printed the unit INSIDE the figure
  // (formatMoney) while the other five print digits and carry the unit on the label, so the row had two
  // conventions and the tax figure was the widest string in it - which is why the one tile with a
  // ten-character figure was the one that overflowed. Digits here, unit on the label, one convention.
  const taxValue =
    summary.tax_rate_status === 'configured'
      ? formatAmount(summary.tax_total)
      : t(
          summary.tax_rate_status === 'exempt'
            ? 'reports.tax_exempt'
            : summary.tax_rate_status === 'not_applicable'
              ? 'reports.tax_not_applicable'
              : 'reports.tax_unread',
        );
  // ONE FIGURE SIZE FOR THE ROW, AND IT IS THE SIZE THE WORST CASE FITS IN.
  //
  // This used to step the row down a notch above ten characters, and the rule was written from the case in
  // front of it: the tax tile's figure is EXACTLY ten characters, missed the step-down, and was drawn a size
  // larger than its five neighbours with the unit inside it, so it overflowed its tile at 1024 while the
  // twelve-character figures beside it fitted. A threshold is only as good as the case it was measured on.
  //
  // So there is no threshold now. The unit lives on the label (see KpiCard), the figure is digits only, and
  // every tile draws it at the same size: 24px, which holds a twelve-character amount ("1,234,567.89", about
  // 138px of tabular digits) inside the narrowest tile at the widest layout (six across at 1440, about 160px
  // of content) and comfortably inside three across at 1024. Measured after the change at both arms; see
  // LANDING-ui-1024.md.

  return (
    <div className="space-y-4">
      {/* THE CHAIN READS IN ORDER. Gross, net and refunds are one subtraction, so they are the first
          three tiles: at three across they are the first row, and at 1440 the six-across row reads
          gross, net, refunds, then the figures that do not compose the net (tax, count, average).
          Refunds used to open the second row, which split the chain across a break. */}
      {/* TWO ROWS OF THREE, ONE WIDTH. Six tiles in four columns left the last one spanning three cells -
          an 862px tile for a 185px label beside a 282px count - and the row before it had already been
          six across at 18px type. Three columns divides six exactly: every tile 378px, no span, no
          hole, and the label keeps one line (326px of usable text against 185px of ink). */}
      <div className="grid grid-cols-1 gap-2 min-[380px]:grid-cols-2 sm:grid-cols-3">
        <KpiCard
          label={t('reports.gross_sales')}
          unit={currencySymbol(currency)}
          value={formatAmount(summary.gross_sales)}
        />
        <KpiCard
          label={t('reports.net_sales')}
          unit={currencySymbol(currency)}
          value={formatAmount(summary.net_sales)}
        />
        <KpiCard
          label={t('reports.refunds_total')}
          unit={currencySymbol(currency)}
          value={formatAmount(summary.refunds_total)}
          // Red is for a figure that needs attention. A day with no refunds is not one, and a
          // zero painted in danger red reads as an alarm about nothing.
          //
          // The tone follows the value THE SCREEN SHOWS, in whole piastres: `Number(x) > 0` on the
          // wire string is true for a sub-cent remainder that `formatAmount` rounds to "0.00", and
          // then the tile reads 0.00 in alarm red - caught in a 390 capture that painted the zero
          // red while the same page at 1440 painted it ink. Rounding first makes the colour and the
          // digits agree, whatever the wire says.
          tone={Math.round(Number(summary.refunds_total) * 100) > 0 ? 'danger' : undefined}
        />
        <KpiCard
          label={t('reports.tax_total')}
          unit={summary.tax_rate_status === 'configured' ? currencySymbol(currency) : undefined}
          value={taxValue}
        />
        {/* ON THE ROW'S AXIS, WITH THE OTHER FIVE. The count used to be centred on the theory that a
            three-digit figure flush to one edge reads as a tile that lost its content. In the frame it
            read as the one tile that belonged to a different row: five figures on one edge and one in
            the middle is a broken axis, and an axis is what a reader scans. A short figure at the start
            edge is a short figure; a figure in the middle of the tile is a layout that changed its mind. */}
        <KpiCard label={t('reports.invoice_count')} value={String(summary.invoice_count)} />
        <KpiCard
          label={t('reports.avg_invoice')}
          unit={currencySymbol(currency)}
          value={formatAmount(summary.avg_invoice)}
        />
      </div>

      {/* THE SHAPE AND THE SPLIT SIDE BY SIDE (review item 2). At 1440 both breakdown tables sat
          entirely below the fold: only their header row reached the frame, behind filters, six
          tiles and a 280px chart. The cash/card/wallet split is what a pharmacist checks against
          the drawer, so it belongs next to the curve that raised the question, not a scroll away.
          Below lg the column stacks back into one, which is the phone. */}
      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-12">
        <Card className="lg:col-span-8">
          <CardContent className="pt-6">
            <h2 className="mb-3 text-sm font-semibold text-ink">
              {moneyLabel(t('reports.trend'), currency)}
            </h2>
            {chartData.length === 0 ? (
              <EmptyState
                compact
                icon="reports"
                title={t('reports.sales_chart_empty')}
                description={
                  summary.refund_count > 0 ? t('reports.sales_chart_refunds_hint') : undefined
                }
              />
            ) : (
              <div ref={plotRef} className="h-64 lg:h-72" dir="ltr">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={chartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                    <XAxis
                      tick={{ fill: 'var(--chart-axis)' }}
                      dataKey="bucket"
                      fontSize={12}
                      stroke="var(--chart-axis)"
                      ticks={xTicks}
                      // A CENTRED LABEL NEEDS ROOM AT BOTH ENDS OF THE SCALE. Anchoring the last tick put
                      // its label half outside the plot, where it was clipped to «22/» - the anchor fixed
                      // one end and broke the other. The padding insets the scale so the first and last
                      // labels have their full width inside the plot area.
                      padding={{ left: 28, right: 28 }}
                      // AND EVERY TICK IN THAT LIST IS DRAWN. Recharts thins an explicit ticks array too
                      // (its default interval is 'preserveEnd'), which is why the first attempt with a
                      // curated list still came out as four labels starting at 03/12: the list was right
                      // and the axis dropped its first two entries. interval={0} draws the list as given.
                      interval={0}
                      tickFormatter={(bucket) => bucketTick(String(bucket), granularity)}
                    />
                    <YAxis
                      tick={{ fill: 'var(--chart-axis)' }}
                      fontSize={12}
                      stroke="var(--chart-axis)"
                      tickFormatter={formatChartAmount}
                      tickMargin={8}
                      width={64}
                    />
                    <Tooltip
                      contentStyle={TOOLTIP_BOX}
                      labelStyle={TOOLTIP_LABEL}
                      labelFormatter={(bucket) => bucketTick(String(bucket), granularity)}
                      formatter={(value) => formatMoney(Number(value), currency)}
                    />
                    <Line
                      type="monotone"
                      dataKey="total"
                      stroke="var(--primary-600)"
                      strokeWidth={2}
                      dot={false}
                      isAnimationActive={false}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            )}
          </CardContent>
        </Card>

        <div className="grid grid-cols-1 gap-6 lg:col-span-4">
          <Card>
            <CardContent className="pt-6">
              <h2 className="mb-3 text-sm font-semibold text-ink">
                {t('reports.by_payment_method')}
              </h2>
              <MethodTable rows={by_payment_method} subject="payments" />
            </CardContent>
          </Card>
          <Card>
            <CardContent className="pt-6">
              <h2 className="mb-3 text-sm font-semibold text-ink">
                {t('reports.by_refund_method')}
              </h2>
              {/* The debt cancelled by a return of an account sale is a ROW of this table
                  (`debt_relief`), not a caption under it: the rows sum to the refunds total
                  above, so the page reconciles on its face. */}
              <MethodTable rows={by_refund_method} subject="refunds" />
            </CardContent>
          </Card>
        </div>
      </div>

      <Card>
        <CardContent className="pt-6">
          <h2 className="mb-3 text-sm font-semibold text-ink">{t('reports.top_items')}</h2>
          {top_items.length === 0 ? (
            <EmptyState
              compact
              icon="reports"
              title={emptyTitle}
              description={t('reports.empty_range_hint')}
            />
          ) : (
            <>
              {/* Same rule as the method split: a medication, its revenue, and the quantity under
                  it. A three-column Arabic table in a 330px card is a horizontal scroll nobody
                  asked for. */}
              <ul className="space-y-2 sm:hidden">
                {top_items.map((row) => (
                  <li
                    key={row.medication_id}
                    className="border-b border-border/60 pb-2 last:border-0 last:pb-0"
                  >
                    <div className="flex items-baseline justify-between gap-3">
                      <span className="text-sm font-medium text-ink">
                        {row.name_ar ?? row.name}
                      </span>
                      <span className="text-sm tabular-nums text-ink">
                        {formatMoney(row.revenue, currency)}
                      </span>
                    </div>
                    <div className="text-xs text-ink-muted">
                      {t('reports.qty_sold')} {fmt(row.qty_smallest)}
                    </div>
                  </li>
                ))}
              </ul>
              <table className="hidden w-full text-sm sm:table">
                <thead>
                  <tr className="border-b border-border text-xs text-ink-muted">
                    <th className="p-2 text-start">{t('reports.medication')}</th>
                    <th className="p-2 text-start">{moneyLabel(t('reports.revenue'), currency)}</th>
                    <th className="p-2 text-start">{t('reports.qty_sold')}</th>
                  </tr>
                </thead>
                <tbody>
                  {top_items.map((row) => (
                    <tr key={row.medication_id} className="border-b border-border/60">
                      <td className="p-2 font-medium text-ink">{row.name_ar ?? row.name}</td>
                      <td className="p-2 tabular-nums text-ink">{formatAmount(row.revenue)}</td>
                      <td className="p-2 tabular-nums text-ink-muted">{fmt(row.qty_smallest)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function MethodTable({
  rows,
  subject,
}: {
  rows: { method: string; count: number; total: string }[];
  /** What the table is a breakdown OF, so an empty one can name the thing that is absent. */
  subject: 'payments' | 'refunds';
}) {
  const currency = useReportCurrency();
  if (rows.length === 0) {
    // AN EMPTY STATE NAMES THE THING THAT IS ABSENT, NOT THE RANGE THAT WAS QUERIED. This card used to
    // read "لا بيانات مسجلة من 19 نوفمبر إلى 18 ديسمبر" beside 204 invoices and zero refunds: false
    // about the page, vague about the card, and "no data recorded" reads as a failed report - the one
    // conclusion a pharmacist must never be led to. The period belongs to the filter line above.
    return (
      <EmptyState
        compact
        icon="reports"
        title={t(subject === 'refunds' ? 'reports.no_refunds' : 'reports.no_payments')}
      />
    );
  }
  return (
    <>
      {/* A phone gets the label and its figure, not three squeezed columns (review items 2 and
          10): method on one line, count under it, the money on the same baseline as the method so
          the column of totals still reads as a column. */}
      <ul className="space-y-2 sm:hidden">
        {rows.map((row) => (
          <li key={row.method} className="border-b border-border/60 pb-2 last:border-0 last:pb-0">
            <div className="flex items-baseline justify-between gap-3">
              <span className="text-sm text-ink">{t(`reports.method_${row.method}`)}</span>
              <span className="text-sm tabular-nums text-ink">
                {formatMoney(row.total, currency)}
              </span>
            </div>
            <div className="text-xs text-ink-muted">
              {t('reports.count')} {row.count}
            </div>
          </li>
        ))}
      </ul>
      {/* TWO TABLES, ONE SET OF COLUMN EDGES. The payment table and the refund table are the same
          breakdown of two different sums, stacked in one column - and with the browser's automatic
          layout each sized its own columns to its own widest cell, so the count column's edge sat
          22px off the table above it (measured 2026-12-22 at 1440: count column 290-348 against
          298-370). Two tables in one card that do not share an edge read as two designs, and the
          reader comparing a count across them is comparing two different things. The geometry is
          declared here, once, and both tables use it: the method column takes what is left, and the
          two figure columns are fixed so they land on the same pixel in both tables. */}
      <table className="hidden w-full table-fixed text-sm sm:table">
        <colgroup>
          <col />
          <col className="w-14" />
          <col className="w-28" />
        </colgroup>
        <thead>
          <tr className="border-b border-border text-xs text-ink-muted">
            <th className="p-2 text-start align-top">{t('reports.method')}</th>
            <th className="p-2 text-start align-top">{t('reports.count')}</th>
            <th className="p-2 text-start align-top">{moneyLabel(t('reports.total'), currency)}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.method} className="border-b border-border/60">
              <td className="p-2 align-top text-ink">{t(`reports.method_${row.method}`)}</td>
              <td className="p-2 align-top tabular-nums text-ink-muted">{row.count}</td>
              <td className="p-2 align-top tabular-nums text-ink">{formatAmount(row.total)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

// ------------------------------ profit & loss (P3-M4) ------------------------------

function ProfitTab({ branchId, canExport }: { branchId: string; canExport: boolean }) {
  const [dateFrom, setDateFrom] = useState(defaultFromIso());
  const [dateTo, setDateTo] = useState(todayIso());
  const [granularity, setGranularity] = useState<'day' | 'week' | 'month' | 'year'>('day');

  const reportQuery = useQuery({
    queryKey: ['profit-loss-report', branchId, dateFrom, dateTo, granularity],
    queryFn: () => getProfitLossReport({ branchId, dateFrom, dateTo, granularity }),
    enabled: !!branchId && dateFrom <= dateTo,
  });

  return (
    <div className="space-y-6">
      <Card>
        <CardContent className="grid grid-cols-2 items-end gap-3 pt-5 sm:flex sm:flex-wrap">
          <div className="space-y-1.5">
            <Label className="text-xs">{t('reports.date_from')}</Label>
            <DayFirstDateInput
              aria-label={t('reports.date_from')}
              value={dateFrom}
              onValueChange={setDateFrom}
              className="h-11 px-2 text-xs min-[400px]:px-3 min-[400px]:text-sm precise:h-9"
            />
          </div>
          <div className="space-y-1.5">
            <Label className="text-xs">{t('reports.date_to')}</Label>
            <DayFirstDateInput
              aria-label={t('reports.date_to')}
              value={dateTo}
              onValueChange={setDateTo}
              className="h-11 px-2 text-xs min-[400px]:px-3 min-[400px]:text-sm precise:h-9"
            />
          </div>
          {dateFrom > dateTo && (
            <p role="alert" className="text-xs font-medium text-danger">
              {t('reports.range_invalid')}
            </p>
          )}
          <div className="space-y-1.5">
            <Label className="text-xs">{t('reports.granularity')}</Label>
            <Select
              aria-label={t('reports.granularity')}
              className="h-11 px-2 text-xs min-[400px]:px-3 min-[400px]:text-sm precise:h-9"
              value={granularity}
              onChange={(e) => setGranularity(e.target.value as typeof granularity)}
            >
              <option value="day">{t('reports.granularity_day')}</option>
              <option value="week">{t('reports.granularity_week')}</option>
              <option value="month">{t('reports.granularity_month')}</option>
              <option value="year">{t('reports.granularity_year')}</option>
            </Select>
          </div>
          {canExport && (
            <ExportLink
              href={profitLossExportUrl({ branchId, dateFrom, dateTo, granularity })}
              className="col-span-2 ms-auto min-[400px]:col-span-1"
            >
              {t('reports.export_csv')}
            </ExportLink>
          )}
        </CardContent>
      </Card>

      <QueryState
        isLoading={reportQuery.isLoading}
        isError={reportQuery.isError}
        onRetry={() => void reportQuery.refetch()}
        isEmpty={!reportQuery.data}
        emptyText={emptyRangeText(t, dateFrom, dateTo)}
        emptyDescription={t('reports.empty_range_hint')}
        errorText={t('reports.load_profit')}
        retryLabel={t('common.retry')}
      >
        {reportQuery.data ? <ProfitReportBody data={reportQuery.data} /> : null}
      </QueryState>
    </div>
  );
}

// Same shape as SalesTab's KPI row: wire money strings render verbatim (EGP,
// tabular-nums); a negative operating line reads in the danger tone.
function ProfitReportBody({ data }: { data: ProfitLossReport }) {
  const { summary, trend, by_category, top_items, by_expense_category, granularity } = data;
  const currency = useReportCurrency();
  const chartData = trend.map((p) => ({
    bucket: p.bucket,
    revenue: Number(p.revenue),
    gross_profit: Number(p.gross_profit),
    expenses: Number(p.expenses),
  }));

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 gap-3 min-[380px]:grid-cols-2 sm:grid-cols-3 xl:grid-cols-4">
        <KpiCard
          label={moneyLabel(t('reports.pl_revenue'), currency)}
          value={formatAmount(summary.net_revenue)}
        />
        <KpiCard
          label={moneyLabel(t('reports.pl_cogs'), currency)}
          value={formatAmount(summary.net_cogs)}
        />
        <KpiCard
          label={moneyLabel(t('reports.pl_gross_profit'), currency)}
          value={
            summary.gross_margin_percent !== null
              ? `${formatAmount(summary.gross_profit)} (${formatPercent(summary.gross_margin_percent)})`
              : formatAmount(summary.gross_profit)
          }
        />
        <KpiCard
          label={moneyLabel(t('reports.pl_expenses'), currency)}
          value={formatAmount(summary.expenses_total)}
          tone="danger"
        />
        {/* Two figures the handler already computed and the model never declared, so nobody
            could read them: what left the shelf without selling, and the drawer differences
            that are subtracted from operating profit. Without them the screen shows a profit
            the owner cannot explain from the lines above it. */}
        <KpiCard
          label={moneyLabel(t('reports.pl_stock_loss'), currency)}
          value={formatAmount(summary.stock_loss)}
          tone="danger"
        />
        {summary.cash_difference_sessions > 0 && summary.cash_differences !== undefined ? (
          <KpiCard
            label={moneyLabel(t('reports.pl_cash_difference'), currency)}
            value={formatAmount(summary.cash_differences)}
            tone="danger"
          />
        ) : null}
        <KpiCard
          label={moneyLabel(t('reports.pl_operating_profit'), currency)}
          value={formatAmount(summary.operating_profit)}
          tone={Number(summary.operating_profit) < 0 ? 'danger' : undefined}
        />
        <KpiCard label={t('reports.invoice_count')} value={String(summary.invoice_count)} />
      </div>

      <Card>
        <CardContent className="pt-6">
          <h2 className="mb-3 text-sm font-semibold text-ink">
            {moneyLabel(t('reports.pl_trend'), currency)}
          </h2>
          {chartData.length === 0 ? (
            <EmptyState
              compact
              icon="reports"
              title={t('reports.empty_range')}
              description={t('reports.empty_range_hint')}
            />
          ) : (
            <div className="h-64" dir="ltr">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={chartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                  <XAxis
                    tick={{ fill: 'var(--chart-axis)' }}
                    dataKey="bucket"
                    fontSize={12}
                    stroke="var(--chart-axis)"
                    tickFormatter={(bucket) => bucketTick(String(bucket), granularity)}
                  />
                  <YAxis
                    tick={{ fill: 'var(--chart-axis)' }}
                    fontSize={12}
                    stroke="var(--chart-axis)"
                    tickFormatter={moneyTick}
                    tickMargin={8}
                    width={64}
                  />
                  <Tooltip
                    contentStyle={TOOLTIP_BOX}
                    labelStyle={TOOLTIP_LABEL}
                    labelFormatter={(bucket) => bucketTick(String(bucket), granularity)}
                    formatter={(value) => formatMoney(Number(value), currency)}
                  />
                  <Legend />
                  <Bar dataKey="revenue" name={t('reports.pl_revenue')} fill="var(--primary-600)" />
                  <Bar dataKey="expenses" name={t('reports.pl_expenses')} fill="var(--warning)" />
                  <Line
                    type="monotone"
                    dataKey="gross_profit"
                    name={t('reports.pl_gross_profit')}
                    stroke="var(--chart-series)"
                    strokeWidth={2}
                    dot={false}
                  />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          )}
        </CardContent>
      </Card>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardContent className="pt-6">
            <h2 className="mb-3 text-sm font-semibold text-ink">{t('reports.pl_by_category')}</h2>
            {by_category.length === 0 ? (
              <EmptyState
                compact
                icon="reports"
                title={t('reports.empty_range')}
                description={t('reports.empty_range_hint')}
              />
            ) : (
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border text-xs text-ink-muted">
                    <th className="p-2 text-start">{t('reports.pl_category')}</th>
                    <th className="p-2 text-start">
                      {moneyLabel(t('reports.pl_profit'), currency)}
                    </th>
                    <th className="p-2 text-start">{t('reports.pl_margin')}</th>
                  </tr>
                </thead>
                <tbody>
                  {by_category.map((row) => (
                    <tr
                      key={row.category_id ?? 'uncategorized'}
                      className="border-b border-border/60"
                    >
                      <td className="p-2 font-medium text-ink">
                        {row.name_ar ?? t('reports.pl_uncategorized')}
                      </td>
                      <td className="p-2 tabular-nums text-ink">{formatAmount(row.profit)}</td>
                      <td className="p-2 tabular-nums text-ink-muted">
                        {formatPercent(row.margin_percent)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardContent className="pt-6">
            <h2 className="mb-3 text-sm font-semibold text-ink">
              {t('reports.pl_expense_categories')}
            </h2>
            {by_expense_category.length === 0 ? (
              <p className="py-4 text-center text-sm text-ink-muted">
                {t('reports.pl_no_expenses')}
              </p>
            ) : (
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border text-xs text-ink-muted">
                    <th className="p-2 text-start">{t('reports.pl_category')}</th>
                    <th className="p-2 text-start">{moneyLabel(t('reports.total'), currency)}</th>
                  </tr>
                </thead>
                <tbody>
                  {by_expense_category.map((row) => (
                    <tr key={row.expense_category_id} className="border-b border-border/60">
                      <td className="p-2 font-medium text-ink">{row.name_ar}</td>
                      <td className="p-2 tabular-nums text-ink">{formatAmount(row.total)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardContent className="pt-6">
          <h2 className="mb-3 text-sm font-semibold text-ink">{t('reports.pl_top_items')}</h2>
          {top_items.length === 0 ? (
            <EmptyState
              compact
              icon="reports"
              title={t('reports.empty_range')}
              description={t('reports.empty_range_hint')}
            />
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-xs text-ink-muted">
                  <th className="p-2 text-start">{t('reports.medication')}</th>
                  <th className="p-2 text-start">{moneyLabel(t('reports.revenue'), currency)}</th>
                  <th className="p-2 text-start">{moneyLabel(t('reports.pl_cogs'), currency)}</th>
                  <th className="p-2 text-start">{moneyLabel(t('reports.pl_profit'), currency)}</th>
                  <th className="p-2 text-start">{t('reports.pl_margin')}</th>
                </tr>
              </thead>
              <tbody>
                {top_items.map((row) => (
                  <tr key={row.medication_id} className="border-b border-border/60">
                    <td className="p-2 font-medium text-ink">
                      {row.name_ar ?? row.name ?? t('reports.pl_uncategorized')}
                    </td>
                    <td className="p-2 tabular-nums text-ink">{formatAmount(row.revenue)}</td>
                    <td className="p-2 tabular-nums text-ink-muted">{formatAmount(row.cogs)}</td>
                    <td className="p-2 tabular-nums text-ink">{formatAmount(row.profit)}</td>
                    <td className="p-2 tabular-nums text-ink-muted">
                      {formatPercent(row.margin_percent)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

// ------------------------------ suppliers (P3-M5) ------------------------------

function SuppliersTab({ branchId, canExport }: { branchId: string; canExport: boolean }) {
  const [dateFrom, setDateFrom] = useState(supplierTodayIso());
  const [dateTo, setDateTo] = useState(supplierTodayIso());
  const reportQuery = useQuery({
    queryKey: ['supplier-performance-report', branchId, dateFrom, dateTo],
    queryFn: () => getSupplierPerformanceReport({ branchId, dateFrom, dateTo }),
    enabled: !!branchId && dateFrom <= dateTo,
  });

  return (
    <div className="space-y-6">
      <Card>
        <CardContent className="grid grid-cols-2 items-end gap-3 pt-5 sm:flex sm:flex-wrap">
          <div className="space-y-1.5">
            <Label className="text-xs">{t('reports.date_from')}</Label>
            <DayFirstDateInput
              aria-label={t('reports.date_from')}
              value={dateFrom}
              onValueChange={setDateFrom}
              className="h-11 px-2 text-xs min-[400px]:px-3 min-[400px]:text-sm precise:h-9"
            />
          </div>
          <div className="space-y-1.5">
            <Label className="text-xs">{t('reports.date_to')}</Label>
            <DayFirstDateInput
              aria-label={t('reports.date_to')}
              value={dateTo}
              onValueChange={setDateTo}
              className="h-11 px-2 text-xs min-[400px]:px-3 min-[400px]:text-sm precise:h-9"
            />
          </div>
          {dateFrom > dateTo && (
            <p role="alert" className="text-xs font-medium text-danger">
              {t('reports.range_invalid')}
            </p>
          )}
          {canExport && (
            <ExportLink
              href={supplierPerformanceExportUrl({ branchId, dateFrom, dateTo })}
              className="col-span-2 ms-auto min-[400px]:col-span-1"
            >
              {t('reports.export_csv')}
            </ExportLink>
          )}
        </CardContent>
      </Card>

      <QueryState
        isLoading={reportQuery.isLoading}
        isError={reportQuery.isError}
        onRetry={() => void reportQuery.refetch()}
        isEmpty={!reportQuery.data}
        emptyText={emptyRangeText(t, dateFrom, dateTo)}
        emptyDescription={t('reports.empty_range_hint')}
        errorText={t('reports.load_suppliers')}
        retryLabel={t('common.retry')}
      >
        {reportQuery.data ? <SuppliersReportBody data={reportQuery.data} /> : null}
      </QueryState>
    </div>
  );
}

function SuppliersReportBody({ data }: { data: SupplierPerformanceReport }) {
  const { summary, suppliers } = data;
  const currency = useReportCurrency();
  const chartData = suppliers.slice(0, 8).map((s) => ({
    name: s.name,
    ordered: Number(s.ordered_value),
    received: Number(s.received_value),
  }));

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 gap-3 min-[380px]:grid-cols-2 sm:grid-cols-3 xl:grid-cols-6">
        <KpiCard label={t('reports.supplier_count')} value={String(summary.supplier_count)} />
        <KpiCard label={t('reports.sup_po_count')} value={String(summary.po_count)} />
        <KpiCard
          label={moneyLabel(t('reports.sup_ordered_value'), currency)}
          value={formatAmount(summary.total_ordered_value)}
        />
        <KpiCard
          label={t('reports.sup_fill_rate')}
          value={formatPercent(summary.fill_rate_percent)}
        />
        <KpiCard
          label={t('reports.sup_full_supply')}
          value={formatPercent(summary.full_supply_rate_percent)}
        />
        <KpiCard label={t('reports.sup_lead_time')} value={summary.avg_lead_time_days ?? '—'} />
      </div>

      {chartData.length > 0 && (
        <Card>
          <CardContent className="pt-6">
            <h2 className="mb-3 text-sm font-semibold text-ink">
              {moneyLabel(t('reports.sup_chart'), currency)}
            </h2>
            <div className="h-64" dir="ltr">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                  <XAxis
                    tick={{ fill: 'var(--chart-axis)' }}
                    dataKey="name"
                    fontSize={11}
                    stroke="var(--chart-axis)"
                  />
                  <YAxis
                    tick={{ fill: 'var(--chart-axis)' }}
                    fontSize={12}
                    stroke="var(--chart-axis)"
                    tickFormatter={moneyTick}
                    tickMargin={8}
                    width={64}
                  />
                  <Tooltip
                    contentStyle={TOOLTIP_BOX}
                    labelStyle={TOOLTIP_LABEL}
                    formatter={(value) => formatMoney(Number(value), currency)}
                  />
                  <Legend />
                  <Bar
                    dataKey="ordered"
                    name={t('reports.sup_chart_ordered')}
                    fill="var(--primary-600)"
                  />
                  <Bar
                    dataKey="received"
                    name={t('reports.sup_chart_received')}
                    fill="var(--chart-series)"
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardContent className="pt-6">
          {suppliers.length === 0 ? (
            <EmptyState
              compact
              icon="reports"
              title={t('reports.empty_range')}
              description={t('reports.empty_range_hint')}
            />
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-xs text-ink-muted">
                  <th className="p-2 text-start">{t('reports.supplier')}</th>
                  <th className="p-2 text-start">{t('reports.sup_po_count')}</th>
                  <th className="p-2 text-start">
                    {moneyLabel(t('reports.sup_ordered_value'), currency)}
                  </th>
                  <th className="p-2 text-start">
                    {moneyLabel(t('reports.sup_received_value'), currency)}
                  </th>
                  <th className="p-2 text-start">{t('reports.sup_fill_rate')}</th>
                  <th className="p-2 text-start">{t('reports.sup_full_supply')}</th>
                  <th className="p-2 text-start">{t('reports.sup_lead_time')}</th>
                </tr>
              </thead>
              <tbody>
                {suppliers.map((row) => (
                  <tr key={row.supplier_id} className="border-b border-border/60">
                    <td className="p-2 font-medium text-ink">{row.name}</td>
                    <td className="p-2 tabular-nums text-ink-muted">{row.po_count}</td>
                    <td className="p-2 tabular-nums text-ink">{formatAmount(row.ordered_value)}</td>
                    <td className="p-2 tabular-nums text-ink-muted">
                      {formatAmount(row.received_value)}
                    </td>
                    <td className="p-2 tabular-nums text-ink">
                      {formatPercent(row.fill_rate_percent)}
                    </td>
                    <td className="p-2 tabular-nums text-ink">
                      {formatPercent(row.full_supply_rate_percent)}
                    </td>
                    <td className="p-2 tabular-nums text-ink-muted">
                      {row.avg_lead_time_days ?? '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

// ------------------------------ customers (P3-M5) ------------------------------

function CustomersTab({ branchId, canExport }: { branchId: string; canExport: boolean }) {
  const [dateFrom, setDateFrom] = useState(defaultFromIso());
  const [dateTo, setDateTo] = useState(todayIso());
  const reportQuery = useQuery({
    queryKey: ['customer-analytics-report', branchId, dateFrom, dateTo],
    queryFn: () => getCustomerAnalyticsReport({ branchId, dateFrom, dateTo, topLimit: 20 }),
    enabled: !!branchId && dateFrom <= dateTo,
  });

  return (
    <div className="space-y-6">
      <Card>
        <CardContent className="grid grid-cols-2 items-end gap-3 pt-5 sm:flex sm:flex-wrap">
          <div className="space-y-1.5">
            <Label className="text-xs">{t('reports.date_from')}</Label>
            <DayFirstDateInput
              aria-label={t('reports.date_from')}
              value={dateFrom}
              onValueChange={setDateFrom}
              className="h-11 px-2 text-xs min-[400px]:px-3 min-[400px]:text-sm precise:h-9"
            />
          </div>
          <div className="space-y-1.5">
            <Label className="text-xs">{t('reports.date_to')}</Label>
            <DayFirstDateInput
              aria-label={t('reports.date_to')}
              value={dateTo}
              onValueChange={setDateTo}
              className="h-11 px-2 text-xs min-[400px]:px-3 min-[400px]:text-sm precise:h-9"
            />
          </div>
          {dateFrom > dateTo && (
            <p role="alert" className="text-xs font-medium text-danger">
              {t('reports.range_invalid')}
            </p>
          )}
          {canExport && (
            <ExportLink
              href={customerAnalyticsExportUrl({ branchId, dateFrom, dateTo })}
              className="col-span-2 ms-auto min-[400px]:col-span-1"
            >
              {t('reports.export_csv')}
            </ExportLink>
          )}
        </CardContent>
      </Card>

      <QueryState
        isLoading={reportQuery.isLoading}
        isError={reportQuery.isError}
        onRetry={() => void reportQuery.refetch()}
        isEmpty={!reportQuery.data}
        emptyText={emptyRangeText(t, dateFrom, dateTo)}
        emptyDescription={t('reports.empty_range_hint')}
        errorText={t('reports.load_customers')}
        retryLabel={t('common.retry')}
      >
        {reportQuery.data ? <CustomersReportBody data={reportQuery.data} /> : null}
      </QueryState>
    </div>
  );
}

function CustomersReportBody({ data }: { data: CustomerAnalyticsReport }) {
  const { summary, customers } = data;
  const currency = useReportCurrency();
  const chartData = customers
    .slice(0, 8)
    .map((c) => ({ name: c.name ?? c.customer_id.slice(0, 8), net: Number(c.net_spend) }));

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <KpiCard label={t('reports.cust_active')} value={String(summary.customer_count)} />
        <KpiCard
          label={moneyLabel(t('reports.cust_gross_spend'), currency)}
          value={formatAmount(summary.gross_spend)}
        />
        <KpiCard
          label={moneyLabel(t('reports.cust_net_spend'), currency)}
          value={formatAmount(summary.net_spend)}
        />
        <KpiCard
          label={moneyLabel(t('reports.cust_avg_spend'), currency)}
          value={
            summary.avg_spend_per_customer === null
              ? '—'
              : formatAmount(summary.avg_spend_per_customer)
          }
        />
      </div>

      <Card>
        <CardContent className="pt-6">
          <h2 className="mb-1 text-sm font-semibold text-ink">{t('reports.cust_top')}</h2>
          <p className="mb-3 text-xs text-ink-muted">{t('reports.rfm_note')}</p>
          {customers.length === 0 ? (
            <p className="py-4 text-center text-sm text-ink-muted">{t('reports.no_customers')}</p>
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-xs text-ink-muted">
                  <th className="p-2 text-start">{t('reports.customer')}</th>
                  <th className="p-2 text-start">{t('reports.cust_invoices')}</th>
                  <th className="p-2 text-start">{t('reports.cust_refunds')}</th>
                  <th className="p-2 text-start">
                    {moneyLabel(t('reports.cust_net_spend'), currency)}
                  </th>
                  <th className="p-2 text-start">{t('reports.cust_last_purchase')}</th>
                  <th className="p-2 text-start">{t('reports.cust_recency')}</th>
                  <th className="p-2 text-start">{t('reports.cust_loyalty')}</th>
                </tr>
              </thead>
              <tbody>
                {customers.map((row) => (
                  <tr key={row.customer_id} className="border-b border-border/60">
                    <td className="p-2 font-medium text-ink">
                      {row.name ?? '—'}
                      {row.phone && (
                        <span className="ms-2 text-xs text-ink-muted">{row.phone}</span>
                      )}
                    </td>
                    <td className="p-2 tabular-nums text-ink-muted">{row.invoice_count}</td>
                    <td className="p-2 tabular-nums text-ink-muted">
                      {row.refund_count > 0 ? row.refund_count : '—'}
                    </td>
                    <td className="p-2 tabular-nums text-ink">{formatAmount(row.net_spend)}</td>
                    <td className="p-2 tabular-nums text-ink-muted">
                      {row.last_purchase ? formatDate(row.last_purchase) : '—'}
                    </td>
                    <td className="p-2 tabular-nums text-ink-muted">{row.recency_days ?? '—'}</td>
                    <td className="p-2 tabular-nums text-ink">{row.loyalty_points}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </CardContent>
      </Card>

      {chartData.length > 0 && (
        <Card>
          <CardContent className="pt-6">
            <h2 className="mb-3 text-sm font-semibold text-ink">
              {moneyLabel(t('reports.cust_net_spend'), currency)}
            </h2>
            <div className="h-64" dir="ltr">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                  <XAxis
                    tick={{ fill: 'var(--chart-axis)' }}
                    dataKey="name"
                    fontSize={11}
                    stroke="var(--chart-axis)"
                  />
                  <YAxis
                    tick={{ fill: 'var(--chart-axis)' }}
                    fontSize={12}
                    stroke="var(--chart-axis)"
                    tickFormatter={moneyTick}
                    tickMargin={8}
                    width={64}
                  />
                  <Tooltip
                    contentStyle={TOOLTIP_BOX}
                    labelStyle={TOOLTIP_LABEL}
                    formatter={(value) => formatMoney(Number(value), currency)}
                  />
                  <Bar dataKey="net" fill="var(--primary-600)" />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

// ------------------------------ inventory (P3-M2) ------------------------------

function InventoryTab({
  branchId,
  canExport,
  canFinancial,
}: {
  branchId: string;
  canExport: boolean;
  canFinancial: boolean;
}) {
  const [sub, setSub] = useState<'stock' | 'valuation' | 'movement' | 'expiry'>('stock');
  return (
    <div className="space-y-4">
      <Tabs
        value={sub}
        onChange={setSub}
        className="tab-strip"
        items={[
          { value: 'stock', label: t('reports.inv_tab_stock_level') },
          // D53: the valuation report IS cost (quantity x purchase price), so its
          // tab is not offered to a role the API would answer 403 to.
          { value: 'valuation', label: t('reports.inv_tab_valuation'), hidden: !canFinancial },
          { value: 'movement', label: t('reports.inv_tab_movement') },
          { value: 'expiry', label: t('reports.tab_expiry_waste') },
        ]}
      />
      {sub === 'stock' && <StockLevelSubTab branchId={branchId} canExport={canExport} />}
      {sub === 'valuation' && canFinancial && <ValuationSubTab branchId={branchId} />}
      {sub === 'movement' && <MovementSubTab branchId={branchId} />}
      {sub === 'expiry' && <ExpiryWasteSubTab branchId={branchId} canFinancial={canFinancial} />}
    </div>
  );
}

function StockLevelSubTab({ branchId, canExport }: { branchId: string; canExport: boolean }) {
  const [lowStockOnly, setLowStockOnly] = useState(false);
  const query = useQuery({
    queryKey: ['stock-level-report', branchId, lowStockOnly],
    queryFn: () => getStockLevelReport({ branchId, lowStockOnly, limit: 100 }),
    enabled: !!branchId,
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {/* THE ROW IS THE TARGET, and it was 123x22: a checkbox and a word on one 22px line. The box inside is
            the glyph; the row is what a thumb hits, so the row takes the product's own floor (min-h-11) and the
            word stays where it was. */}
        <label className="flex min-h-11 items-center gap-2 text-sm text-ink">
          <input
            type="checkbox"
            checked={lowStockOnly}
            onChange={(e) => setLowStockOnly(e.target.checked)}
          />
          {t('reports.low_stock_only')}
        </label>
        {canExport && (
          <ExportLink
            href={stockLevelExportUrl({ branchId, lowStockOnly })}
            className="col-span-2 min-[400px]:col-span-1"
          >
            {t('reports.export_csv')}
          </ExportLink>
        )}
      </div>

      <QueryState
        isLoading={query.isLoading}
        isError={query.isError}
        onRetry={() => void query.refetch()}
        isEmpty={!query.data}
        emptyText={t('reports.empty_range')}
        emptyDescription={t('reports.empty_range_hint')}
        errorText={t('reports.load_stock_level')}
        retryLabel={t('common.retry')}
      >
        {query.data ? (
          <>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <KpiCard
                label={t('reports.total_skus')}
                value={String(query.data.summary.total_skus)}
              />
              <KpiCard
                label={t('reports.low_stock_count')}
                value={String(query.data.summary.low_stock_count)}
              />
              <KpiCard
                label={t('reports.out_of_stock_count')}
                value={String(query.data.summary.out_of_stock_count)}
                tone="danger"
              />
            </div>
            <Card>
              <CardContent className="pt-6">
                {query.data.items.length === 0 ? (
                  <p className="py-4 text-center text-sm text-ink-muted">
                    {t('reports.empty_range')}
                  </p>
                ) : (
                  /* A VALUE NEVER BREAKS INSIDE ITSELF. At 390 the drug name broke inside its own
                   number - "٥" on one line and "٠" on the next, two numbers where there was one -
                   because the column was narrower than the name and the browser had nowhere else
                   to break. The cells do not wrap and the table scrolls sideways instead, which is
                   the pattern the suppliers table already uses at this width. */
                  <HorizontalScroll>
                    <table className="w-full text-sm whitespace-nowrap">
                      <thead>
                        <tr className="border-b border-border text-xs text-ink-muted">
                          <th className="p-2 text-start">{t('reports.medication')}</th>
                          <th className="p-2 text-start">{t('reports.on_hand')}</th>
                          {/* The reorder point is the one column this tab can live without at 390:
                          on-hand and status are what the tab is for. Hiding it keeps the name
                          whole and keeps the status on screen instead of behind a scroll. */}
                          <th className="p-2 text-start max-sm:hidden">
                            {t('reports.reorder_point')}
                          </th>
                          <th className="p-2 text-start">{t('inventory.status')}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {query.data.items.map((row) => (
                          <tr key={row.medication_id} className="border-b border-border/60">
                            <td className="p-2 font-medium text-ink">
                              {row.trade_name_ar ?? row.trade_name}
                              {/* THE REORDER POINT AT 390. Its own cell is hidden below sm, so without this
                                  line the figure a desktop reader sees beside the stock level disappears on
                                  a phone - the failure the inventory table's phone line exists to prevent,
                                  in the same shape: the value with its own name in front of it, because a
                                  bare number beside the on-hand figure reads as another quantity. */}
                              <span className="mt-1 block text-xs tabular-nums text-ink-muted sm:hidden">
                                {t('reports.reorder_point')}{' '}
                                {row.reorder_point ? fmt(row.reorder_point) : '—'}
                              </span>
                            </td>
                            <td className="p-2 tabular-nums text-ink">
                              {fmt(row.cached_quantity)}
                            </td>
                            <td className="p-2 tabular-nums text-ink-muted max-sm:hidden">
                              {row.reorder_point ? fmt(row.reorder_point) : '—'}
                            </td>
                            <td className="p-2">
                              <Badge tone={STOCK_STATUS_TONE[row.status]}>
                                {t(`reports.status_${row.status}`)}
                              </Badge>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </HorizontalScroll>
                )}
              </CardContent>
            </Card>
          </>
        ) : null}
      </QueryState>
    </div>
  );
}

function ValuationSubTab({ branchId }: { branchId: string }) {
  const currency = useReportCurrency();
  const query = useQuery({
    queryKey: ['valuation-report', branchId],
    queryFn: () => getInventoryValuationReport({ branchId, limit: 100 }),
    enabled: !!branchId,
  });

  // A FAILED VALUATION READ USED TO RENDER NOTHING. The panel returned null when its query had no
  // data, and a 500 has no data - so a proxy failing this one endpoint left the strip, then a blank
  // panel: no error, no retry, no message. To the person reading it that says "there is nothing to
  // value", which is the one sentence a failed request must never say. It goes through QueryState,
  // which is where every other tab on this page already answers the same question.
  const data = query.data;

  return (
    <QueryState
      isLoading={query.isLoading}
      isError={query.isError}
      onRetry={() => void query.refetch()}
      isEmpty={!data}
      emptyText={t('reports.empty_range')}
      emptyDescription={t('reports.empty_range_hint')}
      errorText={t('reports.load_valuation')}
      retryLabel={t('common.retry')}
    >
      {data ? (
        <div className="space-y-6">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <KpiCard
              label={moneyLabel(t('reports.sellable_value'), currency)}
              value={formatAmount(data.totals.sellable_value)}
            />
            <KpiCard
              label={moneyLabel(t('reports.locked_value'), currency)}
              value={formatAmount(data.totals.locked_value)}
              tone="danger"
            />
          </div>
          <Card>
            <CardContent className="pt-6">
              {data.items.length === 0 ? (
                <EmptyState
                  compact
                  icon="reports"
                  title={t('reports.empty_range')}
                  description={t('reports.empty_range_hint')}
                />
              ) : (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border text-xs text-ink-muted">
                      <th className="p-2 text-start">{t('reports.medication')}</th>
                      <th className="p-2 text-start">{t('reports.quantity')}</th>
                      <th className="p-2 text-start">{moneyLabel(t('reports.value'), currency)}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((row) => (
                      <tr key={row.medication_id} className="border-b border-border/60">
                        <td className="p-2 font-medium text-ink">
                          {row.trade_name_ar ?? row.trade_name}
                        </td>
                        <td className="p-2 tabular-nums text-ink-muted">{fmt(row.quantity)}</td>
                        <td className="p-2 tabular-nums text-ink">{formatAmount(row.value)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </CardContent>
          </Card>
        </div>
      ) : null}
    </QueryState>
  );
}

function MovementSubTab({ branchId }: { branchId: string }) {
  const [dateFrom, setDateFrom] = useState(defaultFromIso());
  const [dateTo, setDateTo] = useState(todayIso());
  const query = useQuery({
    queryKey: ['movement-report', branchId, dateFrom, dateTo],
    queryFn: () => getMovementReport({ branchId, dateFrom, dateTo }),
    enabled: !!branchId && dateFrom <= dateTo,
  });

  return (
    <div className="space-y-6">
      <Card>
        <CardContent className="grid grid-cols-2 items-end gap-3 pt-5 sm:flex sm:flex-wrap">
          <div className="space-y-1.5">
            <Label className="text-xs">{t('reports.date_from')}</Label>
            <DayFirstDateInput
              aria-label={t('reports.date_from')}
              value={dateFrom}
              onValueChange={setDateFrom}
              className="h-11 px-2 text-xs min-[400px]:px-3 min-[400px]:text-sm precise:h-9"
            />
          </div>
          <div className="space-y-1.5">
            <Label className="text-xs">{t('reports.date_to')}</Label>
            <DayFirstDateInput
              aria-label={t('reports.date_to')}
              value={dateTo}
              onValueChange={setDateTo}
              className="h-11 px-2 text-xs min-[400px]:px-3 min-[400px]:text-sm precise:h-9"
            />
          </div>
          {dateFrom > dateTo && (
            <p role="alert" className="text-xs font-medium text-danger">
              {t('reports.range_invalid')}
            </p>
          )}
        </CardContent>
      </Card>

      <QueryState
        isLoading={query.isLoading}
        isError={query.isError}
        onRetry={() => void query.refetch()}
        isEmpty={!query.data}
        emptyText={emptyRangeText(t, dateFrom, dateTo)}
        emptyDescription={t('reports.empty_range_hint')}
        errorText={t('reports.load_movement')}
        retryLabel={t('common.retry')}
      >
        {query.data ? (
          <>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <KpiCard
                label={t('reports.total_movements')}
                value={String(query.data.total_movements)}
              />
            </div>

            <Card>
              <CardContent className="pt-6">
                <h2 className="mb-3 text-sm font-semibold text-ink">{t('reports.by_type')}</h2>
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border text-xs text-ink-muted">
                      <th className="p-2 text-start">{t('reports.by_type')}</th>
                      <th className="p-2 text-start">{t('reports.count')}</th>
                      <th className="p-2 text-start">{t('reports.quantity')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {MOVEMENT_TYPES.map((mt) => {
                      const row = query.data.by_type[mt];
                      return (
                        <tr key={mt} className="border-b border-border/60">
                          <td className="p-2 text-ink">{t(`reports.movement_${mt}`)}</td>
                          <td className="p-2 tabular-nums text-ink-muted">{row.count}</td>
                          <td className="p-2 tabular-nums text-ink">{fmt(row.net_quantity)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </CardContent>
            </Card>

            <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
              <Card>
                <CardContent className="pt-6">
                  <h2 className="mb-3 text-sm font-semibold text-ink">
                    {t('reports.fast_movers')}
                  </h2>
                  <MoverTable rows={query.data.fast_movers} />
                </CardContent>
              </Card>
              <Card>
                <CardContent className="pt-6">
                  <h2 className="mb-3 text-sm font-semibold text-ink">
                    {t('reports.slow_movers')}
                  </h2>
                  <MoverTable rows={query.data.slow_movers} />
                </CardContent>
              </Card>
            </div>
          </>
        ) : null}
      </QueryState>
    </div>
  );
}

function ExpiryWasteSubTab({
  branchId,
  canFinancial,
}: {
  branchId: string;
  canFinancial: boolean;
}) {
  const currency = useReportCurrency();
  const [dateFrom, setDateFrom] = useState(defaultFromIso());
  const [dateTo, setDateTo] = useState(todayIso());
  const query = useQuery({
    queryKey: ['expiry-waste-report', branchId, dateFrom, dateTo],
    queryFn: () => getExpiryWasteReport({ branchId, dateFrom, dateTo }),
    enabled: !!branchId && dateFrom <= dateTo,
  });

  return (
    <div className="space-y-6">
      <Card>
        <CardContent className="grid grid-cols-2 items-end gap-3 pt-5 sm:flex sm:flex-wrap">
          <div className="space-y-1.5">
            <Label className="text-xs">{t('reports.date_from')}</Label>
            <DayFirstDateInput
              aria-label={t('reports.date_from')}
              value={dateFrom}
              onValueChange={setDateFrom}
              className="h-11 px-2 text-xs min-[400px]:px-3 min-[400px]:text-sm precise:h-9"
            />
          </div>
          <div className="space-y-1.5">
            <Label className="text-xs">{t('reports.date_to')}</Label>
            <DayFirstDateInput
              aria-label={t('reports.date_to')}
              value={dateTo}
              onValueChange={setDateTo}
              className="h-11 px-2 text-xs min-[400px]:px-3 min-[400px]:text-sm precise:h-9"
            />
          </div>
          {dateFrom > dateTo && (
            <p role="alert" className="text-xs font-medium text-danger">
              {t('reports.range_invalid')}
            </p>
          )}
        </CardContent>
      </Card>

      <QueryState
        isLoading={query.isLoading}
        isError={query.isError}
        onRetry={() => void query.refetch()}
        isEmpty={!query.data}
        emptyText={emptyRangeText(t, dateFrom, dateTo)}
        emptyDescription={t('reports.empty_range_hint')}
        errorText={t('reports.load_expiry')}
        retryLabel={t('common.retry')}
      >
        {query.data ? (
          <>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {ALERT_BUCKETS.map((key) => {
                const bucket = query.data.buckets[key];
                return (
                  <Card key={key}>
                    <CardContent className="space-y-1 pt-5">
                      <div className="flex items-center justify-between">
                        <span className="text-xs text-ink-muted">
                          {t(`inventory.bucket_${key}`)}
                        </span>
                        <Badge tone={SEV_TONE[bucket.severity]}>
                          {t(`inventory.severity_${bucket.severity}`)}
                        </Badge>
                      </div>
                      <div className="text-2xl font-semibold tabular-nums text-ink">
                        {bucket.count}
                      </div>
                      <div className="text-xs tabular-nums text-ink-muted">
                        {canFinancial ? `${formatMoney(bucket.total_value, currency)} — ` : ''}
                        {fmt(bucket.total_quantity)}
                      </div>
                    </CardContent>
                  </Card>
                );
              })}
            </div>

            {canFinancial && (
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <KpiCard
                  label={moneyLabel(t('reports.expired_value'), currency)}
                  tone="danger"
                  value={formatAmount(query.data.expired_value)}
                />
                <KpiCard
                  label={moneyLabel(t('reports.locked_value'), currency)}
                  tone="danger"
                  value={formatAmount(query.data.locked_value)}
                />
                <div className="space-y-1">
                  <KpiCard
                    label={moneyLabel(t('reports.waste_value'), currency)}
                    tone="danger"
                    value={formatAmount(query.data.waste_swept.value)}
                  />
                  {query.data.waste_swept.count > 0 && (
                    <p className="text-xs text-ink-muted">
                      {t('reports.waste_count')}: {query.data.waste_swept.count}
                    </p>
                  )}
                </div>
              </div>
            )}

            {canFinancial && (
              <Card>
                <CardContent className="pt-6">
                  <h2 className="mb-3 text-sm font-semibold text-ink">
                    {moneyLabel(t('reports.expiry_trend'), currency)}
                  </h2>
                  <div className="h-64" dir="ltr">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart
                        data={query.data.trend.map((w) => ({
                          label: `${t('reports.week')} ${w.week + 1}`,
                          value: Number(w.value),
                        }))}
                      >
                        <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                        <XAxis
                          tick={{ fill: 'var(--chart-axis)' }}
                          dataKey="label"
                          fontSize={11}
                          stroke="var(--chart-axis)"
                        />
                        <YAxis
                          tick={{ fill: 'var(--chart-axis)' }}
                          fontSize={12}
                          stroke="var(--chart-axis)"
                          tickFormatter={moneyTick}
                          tickMargin={8}
                          width={64}
                        />
                        <Tooltip
                          contentStyle={TOOLTIP_BOX}
                          labelStyle={TOOLTIP_LABEL}
                          formatter={(value) => formatMoney(Number(value), currency)}
                        />
                        <Bar dataKey="value" fill="var(--warning)" />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </CardContent>
              </Card>
            )}

            {ALERT_BUCKETS.map((key) => {
              const bucket = query.data.buckets[key];
              if (bucket.batches.length === 0) return null;
              return (
                <Card key={key}>
                  <CardContent className="pt-6">
                    <h2 className="mb-3 text-sm font-semibold text-ink">
                      {t(`inventory.bucket_${key}`)}
                    </h2>
                    <table className="w-full text-sm">
                      <thead>
                        <tr className="border-b border-border text-xs text-ink-muted">
                          <th className="p-2 text-start">{t('inventory.medication')}</th>
                          <th className="p-2 text-start">{t('inventory.batch_number')}</th>
                          <th className="p-2 text-start">{t('inventory.expiry')}</th>
                          <th className="p-2 text-start">{t('inventory.days_left')}</th>
                          <th className="p-2 text-start">{t('inventory.quantity')}</th>
                          {canFinancial && (
                            <th className="p-2 text-start">
                              {moneyLabel(t('inventory.value'), currency)}
                            </th>
                          )}
                        </tr>
                      </thead>
                      <tbody>
                        {bucket.batches.map((row) => (
                          <tr key={row.batch_id} className="border-b border-border/60">
                            <td className="p-2 font-medium text-ink">
                              {row.trade_name_ar ?? row.trade_name}
                            </td>
                            <td className="p-2 text-ink-muted">{row.batch_number}</td>
                            <td className="p-2 tabular-nums text-ink-muted">
                              {formatDate(row.expiry_date)}
                            </td>
                            <td className="p-2 tabular-nums text-ink-muted">{row.days_left}</td>
                            <td className="p-2 tabular-nums text-ink">{fmt(row.quantity)}</td>
                            {canFinancial && (
                              <td className="p-2 tabular-nums text-ink">
                                {formatAmount(row.value)}
                              </td>
                            )}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </CardContent>
                </Card>
              );
            })}
          </>
        ) : null}
      </QueryState>
    </div>
  );
}

function MoverTable({
  rows,
}: {
  rows: {
    medication_id: string;
    trade_name: string;
    trade_name_ar: string | null;
    qty_sold: string;
  }[];
}) {
  if (rows.length === 0) {
    return <p className="py-4 text-center text-sm text-ink-muted">{t('reports.no_movers')}</p>;
  }
  return (
    <table className="w-full text-sm">
      <thead>
        <tr className="border-b border-border text-xs text-ink-muted">
          <th className="p-2 text-start">{t('reports.medication')}</th>
          <th className="p-2 text-start">{t('reports.qty_sold')}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.medication_id} className="border-b border-border/60">
            <td className="p-2 font-medium text-ink">{row.trade_name_ar ?? row.trade_name}</td>
            <td className="p-2 tabular-nums text-ink">{fmt(row.qty_sold)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/**
 * A table wider than its card says so, with the same fade the tab strip uses.
 *
 * Measured at 390 on the valuation tab: the table is 55px wider than the card and nothing indicated it, so the
 * cut column edge read as a rendering fault. One shared hook, one behaviour: useOverflowEdges measures the
 * scroller, OverflowFades draws the edge only while there is something beyond it, and both are aria-hidden.
 */
function HorizontalScroll({ children }: { children: React.ReactNode }) {
  const { ref, edges } = useOverflowEdges<HTMLDivElement>();
  return (
    <div className="relative">
      <OverflowFades edges={edges} />
      <div ref={ref} className="overflow-x-auto">
        {children}
      </div>
    </div>
  );
}
