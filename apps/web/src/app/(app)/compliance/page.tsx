'use client';

import { Ltr, Tabs } from '@pharmaos/ui';
import { Badge, Button, Card, CardContent, EmptyState, Label, Select, Spinner } from '@pharmaos/ui';
import { BranchReadFailed } from '@/components/branch-read-failed';
import { EreceiptReissueModal, type EreceiptRepairMode } from '@/components/ereceipt-reissue-modal';
import { OversellVariances } from '@/components/oversell-variances';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Fragment, useState } from 'react';

import { counted, RECEIPTS } from '@/lib/arabic-count';
import {
  drainEreceipts,
  drainTtEvents,
  type EReceiptRow,
  getComplianceServices,
  getMissingEreceipts,
  getSettings,
  getTaxProfile,
  listEreceipts,
  listInventoryBranches,
  listTtEvents,
  type TtEventRow,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { formatDate, formatDateTime, formatMoney } from '@/lib/format';
import {
  ERECEIPT_ACCEPTED,
  ERECEIPT_NOT_ACCEPTED,
  ereceiptReason,
  ereceiptTone,
  needsAttention,
} from '@/lib/ereceipt-state';
import { useSelectedBranch } from '@/lib/use-selected-branch';
import { formatApiErrorMessage, getLocale, t } from '@/lib/i18n';
import { toast } from '@/lib/toast-store';

const onErr = (e: unknown) => toast.error(formatApiErrorMessage(e));

/** EDA track & trace tones. The e-receipt states are NOT here: they live in
 *  lib/ereceipt-state.ts, because the same value is shown on the compliance
 *  screen and on the sale screen, and two tone maps is two answers to "is this
 *  row all right". tt_service only ever writes pending, reported and failed. */
const TT_STATUS_TONE: Record<string, 'neutral' | 'warning' | 'success' | 'danger' | 'primary'> = {
  pending: 'warning',
  reported: 'success',
  failed: 'danger',
};

function ttStatusBadge(status: string) {
  return <Badge tone={TT_STATUS_TONE[status] ?? 'neutral'}>{t(`compliance.st_${status}`)}</Badge>;
}

// THE THIRD TAB IS THE OVERSELL RECORD, rebuilt against `oversell_variances` (20261218000100) rather
// than repointed from the model it replaced. It sits here with the ETA and EDA tabs because the row is
// evidence, not money: a wrong count is not an expense. The money COLUMNS inside it are gated on the
// financial permission by the server, which omits them from the payload.
type ComplianceTab = 'ereceipts' | 'tt' | 'variances';

// The codes operational_health sends in `detail`. A code in this set is translated; anything else is printed
// raw, so an unrecognised diagnostic still reaches the person who has to act on it.
const SERVICE_DETAIL_KEYS = new Set([
  'database_probe_failed',
  'database_ahead_of_code',
  'database_behind_code',
  'database_reports_no_schema_version',
  'external_operations_unavailable',
  'printer_connect_failed',
]);

export default function CompliancePage() {
  const canEreceipt = useAuth((s) => s.hasPermission('compliance.ereceipt'));
  const canTt = useAuth((s) => s.hasPermission('compliance.tt_report'));
  // Correcting a count is the pharmacist's and the manager's daily work, which is the same tier
  // the inventory reports already use - and the same permission the report route itself demands.
  const canVariances = useAuth((s) => s.hasPermission('reports.inventory'));

  // ?tab= makes a tab linkable, and that is how a stock correction gets handed to the
  // person who has to make it ("look at Thursday's variances"). An unknown or
  // forbidden value falls back to the first tab this user may see.
  const [tab, setTab] = useState<ComplianceTab>(() => {
    const asked =
      typeof window === 'undefined' ? null : new URLSearchParams(window.location.search).get('tab');

    if (asked === 'tt' && canTt) return 'tt';
    if (asked === 'ereceipts' && canEreceipt) return 'ereceipts';
    if (asked === 'variances' && canVariances) return 'variances';
    return canEreceipt ? 'ereceipts' : canTt ? 'tt' : 'variances';
  });

  const branchesQuery = useQuery({ queryKey: ['inv-branches'], queryFn: listInventoryBranches });
  const branches = branchesQuery.data ?? [];
  // The branch the user last worked in, not simply the first one in the list.
  const { branchId, selectBranch } = useSelectedBranch(branches);
  // The branch's own currency, for the money columns of the oversell view. Read AFTER the
  // selected branch exists: the first version of this line sat above the hook and threw
  // "Cannot access 'branchId' before initialization" on mount, which painted the whole page
  // blank - and it type-checked, because the read is inside an arrow.
  const currencyCode = branches.find((b) => b.id === branchId)?.currency_code ?? 'EGP';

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
        title={t('compliance.title')}
      />
    );
  }
  if (branches.length === 0) {
    return <p className="py-10 text-center text-ink-muted">{t('compliance.no_branch')}</p>;
  }

  return (
    <div className="mx-auto max-w-content space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold text-ink">{t('compliance.title')}</h1>
        <div className="flex items-center gap-2">
          <Label className="text-xs">{t('inventory.branch')}</Label>
          <Select
            aria-label={t('inventory.branch')}
            value={branchId}
            onChange={(e) => selectBranch(e.target.value)}
          >
            {branches.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </Select>
        </div>
      </div>

      <ComplianceServiceBanner branchId={branchId} />

      {/* The Tabs primitive draws its own rule; a second border here cut a line
          between the wrapped tab rows at 390. */}
      <div className="flex">
        <Tabs
          className="max-sm:flex-wrap"
          value={tab}
          onChange={setTab}
          items={[
            { value: 'ereceipts', label: t('compliance.tab_ereceipts'), hidden: !canEreceipt },
            { value: 'tt', label: t('compliance.tab_tt'), hidden: !canTt },
            { value: 'variances', label: t('variances.tab'), hidden: !canVariances },
          ]}
        />
      </div>

      {tab === 'ereceipts' && canEreceipt ? (
        <>
          {/* THE BACKLOG RECORD. Not a defect count: nothing is owed before a branch enrols, and
              the banner's red number deliberately excludes these sales. But the day the pharmacy
              enrols, every sale it ever made has no queue row, and "how many did we issue before
              we were on the system, and since when" has to be answerable in one place - this one,
              the only screen whose whole subject is e-invoicing. */}
          <EreceiptBacklog branchId={branchId} />
          <EreceiptsTab branchId={branchId} />
        </>
      ) : tab === 'tt' && canTt ? (
        <TtEventsTab branchId={branchId} />
      ) : tab === 'variances' && canVariances ? (
        <OversellVariances branchId={branchId} currencyCode={currencyCode} />
      ) : (
        <p className="py-10 text-center text-sm text-ink-muted">{t('errors.E-AUTH-002')}</p>
      )}
    </div>
  );
}

/** The sales this branch issued before it was enrolled - the record, not a defect count.
 *
 * Renders nothing when there is no backlog or when the branch is already enrolled (the server
 * returns null in that case, so an enrolled branch's gap is counted once, by the banner).
 */
export function EreceiptBacklog({ branchId }: { branchId: string }) {
  const backlogQuery = useQuery({
    queryKey: ['compliance-ereceipt-backlog', branchId],
    queryFn: () => getMissingEreceipts(branchId),
    staleTime: 30_000,
    enabled: !!branchId,
  });
  const [open, setOpen] = useState(false);
  const backlog = backlogQuery.data?.unenrolled_backlog;
  if (!backlog || backlog.count === 0) return null;
  return (
    <Card data-ereceipt-backlog="">
      <CardContent className="space-y-2 p-4 text-sm">
        {/* THE DATE CANNOT BREAK. It used to sit inside one interpolated sentence, and at 390 the
            arm broke it across two lines («منذ 2026-» / «12-16»): five client rects over two line
            tops. Its own `dir="ltr"` span with nowrap keeps it whole at every width. */}
        <p className="flex flex-wrap items-baseline gap-x-1.5 gap-y-0.5">
          <span>{t('compliance.ereceipt_backlog_count', { count: String(backlog.count) })}</span>
          {backlog.since && (
            <>
              <span>{t('compliance.ereceipt_backlog_since')}</span>
              <span dir="ltr" className="numeric inline-block whitespace-nowrap">
                {backlog.since}
              </span>
            </>
          )}
        </p>
        <p className="text-xs text-ink-muted">{t('compliance.ereceipt_backlog_note')}</p>
        {/* A REAL CONTROL, NOT A <summary>. A <summary> is 19px tall and no control walk sees it,
            which is how it stayed 19px: invisible to the instrument that measures target sizes.
            This is a button with a 44px box and aria-expanded, so it is measured and reachable. */}
        <button
          type="button"
          data-ereceipt-backlog-toggle=""
          aria-expanded={open}
          onClick={() => setOpen((current) => !current)}
          className="flex min-h-11 w-full items-center justify-between gap-2 text-start text-xs underline"
        >
          <span>{t('compliance.ereceipt_backlog_open')}</span>
          <span aria-hidden="true">{open ? '▴' : '▾'}</span>
        </button>
        {open && (
          <div data-ereceipt-backlog-list="">
            <ul className="space-y-1 text-xs">
              {backlog.invoices.map((row) => (
                <li key={row.invoice_number} className="flex justify-between gap-2">
                  <span dir="ltr" className="inline-block whitespace-nowrap">
                    {row.invoice_number}
                  </span>
                  <span className="numeric inline-block whitespace-nowrap" dir="ltr">
                    {formatDate(row.created_at)}
                  </span>
                  <span className="numeric inline-block whitespace-nowrap" dir="ltr">
                    {formatMoney(row.total, row.currency_code)}
                  </span>
                </li>
              ))}
            </ul>
            {backlog.list_truncated && (
              <p className="mt-1 text-xs text-ink-muted">
                {t('compliance.ereceipt_backlog_truncated', {
                  shown: String(backlog.invoices.length),
                  count: String(backlog.count),
                })}
              </p>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

/** Wave 1 §1: ETA/EDA service state, said out loud.
 *
 * The queue can fill silently when credentials are missing or the connection
 * is down, and the pharmacy only finds out at an audit. This banner states the
 * mode (local simulator vs real credentials), whether production fail-closed
 * is holding rows back, and how much work is waiting — and it renders nothing
 * at all when the state cannot be read, so it can never break the page.
 */
export function ComplianceServiceBanner({ branchId }: { branchId: string }) {
  const stateQuery = useQuery({
    queryKey: ['compliance-services'],
    queryFn: getComplianceServices,
    staleTime: 30_000,
  });
  // The sales the queue cannot show: no row at all in an enrolled branch, plus rows that never
  // landed. Branch-scoped, like every other number on this screen.
  const missingQuery = useQuery({
    queryKey: ['compliance-missing-ereceipts', branchId],
    queryFn: () => getMissingEreceipts(branchId),
    staleTime: 30_000,
    enabled: !!branchId,
  });
  const missing = missingQuery.data;
  const state = stateQuery.data;
  // THE BANNER MUST NEVER BE ABSENT WHEN IT CANNOT READ. It used to `return null` whenever the state
  // was missing, which covered three different facts with one blank: a request still in flight, a
  // request that failed, and a payload that came back empty. On a compliance screen a blank strip
  // reads as "nothing to report" - the most reassuring of the three - and that is the one thing it
  // does not mean. Each case now says which it is, and the two failures carry a retry.
  if (stateQuery.isLoading) {
    return (
      <div
        data-compliance-services="loading"
        role="status"
        aria-live="polite"
        className="flex items-center gap-2 rounded-[var(--radius-md)] border border-border bg-surface px-4 py-2 text-xs text-ink-muted"
      >
        <Spinner aria-hidden="true" />
        <span>{t('compliance.services_loading')}</span>
      </div>
    );
  }
  if (stateQuery.isError || !state) {
    // Two different facts, two different sentences: a read that FAILED is not a service that
    // ANSWERED with nothing. The second is the more dangerous of the two, because the pharmacy may
    // have lost the state without anything having gone wrong on the wire.
    const unreadable = stateQuery.isError;
    return (
      <div
        data-compliance-services={unreadable ? 'unreadable' : 'absent'}
        role="status"
        aria-live="polite"
        className="flex flex-wrap items-center gap-2 rounded-[var(--radius-md)] border border-danger-border bg-danger-soft px-4 py-2 text-xs text-danger-ink"
      >
        {/* The title names the subject and the sentence finishes it: without the colon the two ran
            together as one long phrase that said the subject twice. */}
        {/* The colon is followed by a NON-BREAKING space, because an ordinary one is trimmed at the
            end of a flex item and the frame then reads «…التتبع:تعذّرت…» - one run-together phrase,
            which is what the colon was added to prevent. */}
        <span className="font-semibold">
          {t('compliance.services_title')}:{'\u00A0'}
        </span>
        <span>
          {t(unreadable ? 'compliance.services_unreadable' : 'compliance.services_absent')}
        </span>
        <button
          type="button"
          onClick={() => void stateQuery.refetch()}
          className="min-h-11 rounded-[var(--radius-md)] border border-danger-border px-4 text-xs text-danger-ink"
        >
          {t('variances.retry')}
        </button>
      </div>
    );
  }
  const queues = state.queues;
  // The API answers a failed backlog query with a SEPARATE document (`available: false`, no
  // totals). Reading it as zeroes is how a database failure renders as a green all-clear on a
  // compliance screen: the screen would be reassuring while it knows nothing.
  const unavailable = queues?.available === false;
  const pending = queues?.total_pending ?? 0;
  // Rows that stopped and need a human. `failed` alone is only one of the five statuses that
  // mean that, so a screen reading it under-counts: twelve abandoned receipts would show nothing.
  const attention = (queues?.ereceipt?.needs_attention ?? 0) + (queues?.tt_events?.failed ?? 0);
  // Pending work whose oldest row has outlived the drain cadence: the scheduled drain is not
  // running. Without it a dead drain looks exactly like a queue with work in it.
  const stalled = queues?.ereceipt?.stalled === true;
  const oldest = queues?.ereceipt?.oldest_pending_at ?? null;
  const blocked = state.eta?.fail_closed_active || state.eda?.fail_closed_active;
  const simulator = state.eta?.mode === 'simulator';
  // "No e-receipt" counts rows in failed/rejected/invalid/unconfirmed/abandoned, which is the
  // same population the attention badge beside it reports. Two red numbers over one set of rows
  // read as two problems, so the line under them says the smaller one is inside the bigger.
  const overlapsAttention = !!missing && missing.not_landed > 0 && attention > 0;

  const tone =
    blocked || unavailable || stalled
      ? 'rounded-[var(--radius-md)] border border-danger-border bg-danger-soft px-4 py-2 text-xs text-danger-ink'
      : 'rounded-[var(--radius-md)] border border-border bg-surface px-4 py-2 text-xs text-ink-muted';

  return (
    <div className={tone}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold">{t('compliance.services_title')}</span>
        <Badge tone={state.eta?.state === 'ready' ? 'success' : 'warning'}>
          ETA: {t(`health.mode_${state.eta?.mode}`)}
        </Badge>
        <Badge tone={state.eda?.state === 'ready' ? 'success' : 'warning'}>
          EDA: {t(`health.mode_${state.eda?.mode}`)}
        </Badge>

        {unavailable ? (
          // No counts at all: the numbers are unknown, and a zero would be a claim.
          <Badge tone="danger">{t('compliance.services_unavailable')}</Badge>
        ) : (
          <>
            <Badge tone={pending === 0 && !stalled ? 'success' : 'warning'}>
              {t('compliance.services_pending', { count: pending })}
            </Badge>
            {attention > 0 && (
              <Badge tone="danger">
                {t('compliance.services_attention', { count: attention })}
              </Badge>
            )}
            {stalled && <Badge tone="danger">{t('compliance.services_stalled_badge')}</Badge>}
            {missing && missing.total > 0 && (
              <Badge tone="danger">
                {t('compliance.missing_ereceipts', { count: String(missing.total) })}
              </Badge>
            )}
          </>
        )}
      </div>

      {unavailable && <p className="pt-1">{t('compliance.services_unavailable_detail')}</p>}
      {stalled && (
        <p className="pt-1" data-ereceipt-stalled="">
          {t('compliance.services_stalled_before')}{' '}
          <span dir="ltr" className="numeric inline-block whitespace-nowrap">
            {oldest ? formatDate(oldest) : '—'}
          </span>
          {t('compliance.services_stalled_after')}
        </p>
      )}
      {blocked && <p className="pt-1">{t('compliance.services_blocked')}</p>}

      {/* Everything below is explanation, and at 390 the explanation was a red wall filling the top
          third of the till: five Arabic lines plus a three-line English block before a pharmacist
          had read a single number. The chips and the one sentence above are the headline; the
          period the count covers, the overlap between the two red numbers, the simulator note and
          the adapter's own diagnostic fold away behind one control. A native <details> so it
          works without state and is keyboard-reachable; closed by default at every width, because
          the shape that was wrong at 390 was wrong at 1440 too - six lines before the first
          number. */}
      <details className="pt-1" data-compliance-details="">
        {/* min-h-11 WITH PADDING, NOT flex: flex removes the ::marker disclosure triangle. */}
        <summary className="min-h-11 cursor-pointer py-3 text-xs underline">
          {t('compliance.banner_details')}
        </summary>
        {!unavailable && missing && missing.total > 0 && (
          <p className="pt-1" data-ereceipt-missing-excluded="">
            {missing.window_from ? (
              <>
                {t('compliance.missing_ereceipts_window_before')}{' '}
                <span dir="ltr" className="numeric inline-block whitespace-nowrap">
                  {missing.window_from}
                </span>
                {t('compliance.missing_ereceipts_window_after')}
              </>
            ) : (
              t('compliance.missing_ereceipts_no_window')
            )}{' '}
            {t('compliance.missing_ereceipts_excluded')}
          </p>
        )}
        {overlapsAttention && (
          <p className="pt-1" data-ereceipt-missing-overlap="">
            {t('compliance.missing_includes_attention')}
          </p>
        )}
        {/* The simulator sentence only where the simulator is what would run. On a device with real
            credentials it contradicted the badge two lines above it, on a screen about tax. */}
        {simulator && <p className="pt-1">{t('compliance.simulator_note')}</p>}
        {(['eta', 'eda'] as const).map((key) =>
          state[key]?.state !== 'ready' && state[key]?.detail ? (
            <div key={key} className="pt-1" data-service-detail={key}>
              <p>{t('compliance.service_detail_prefix', { service: key.toUpperCase() })}</p>
              {/* THE DIAGNOSTIC IS A CODE, SO IT IS TRANSLATED; THE CODE IS THE FALLBACK. `detail` is a stable
                  machine code from operational_health (database_ahead_of_code, printer_connect_failed, ...), and
                  rendering it verbatim told an Arabic-speaking pharmacist «database_ahead_of_code» in a monospace
                  box. The six codes below have a sentence each; anything the app does not recognise is still
                  printed raw, because a diagnostic that hides an unknown code is worse than one that shows it. */}
              {SERVICE_DETAIL_KEYS.has(state[key].detail) ? (
                <p className="mt-0.5 text-xs opacity-90">
                  {t(`compliance.service_detail.${state[key].detail}`)}
                </p>
              ) : (
                <p dir="ltr" className="mt-0.5 text-start font-mono text-xs opacity-90">
                  {state[key].detail}
                </p>
              )}
            </div>
          ) : null,
        )}
      </details>
    </div>
  );
}

/** The queue, with the state column and the one filter this screen exists for.
 *
 * The column and the filter are the same question asked twice: the column says
 * what happened to one receipt, the filter says which receipts are in that
 * state. "Not accepted yet" is a chip rather than an entry in a menu, because it
 * is the question someone opens this screen to ask.
 *
 * The filter is answered by the SERVER (`status=not_accepted`), not by sifting
 * the rows on the client: the API caps the page, so a client-side filter would
 * report none for a branch whose unaccepted receipts are older than the rows on
 * screen. The count above the table comes from the envelope's total, for the
 * same reason.
 */
function EreceiptsTab({ branchId }: { branchId: string }) {
  // The re-issue and the repair both need compliance.ereceipt, so the screen does not offer either
  // to somebody the server would refuse: a button that ends in "permission denied" taught the
  // pharmacist nothing and cost them the password they typed to reach it.
  const canEreceipt = useAuth((s) => s.hasPermission('compliance.ereceipt'));
  const qc = useQueryClient();
  const [filter, setFilter] = useState<string>('all');
  // A returned sale is two queue rows under ONE invoice number: the receipt and the credit
  // note that reverses it. Without this the screen shows the same invoice twice with nothing
  // saying which row is which, and "which sales did the authority not accept" cannot be
  // answered by reading it. Filtered on the server, like the status filter.
  const [docFilter, setDocFilter] = useState<'all' | 'receipt' | 'credit_note'>('all');
  // The row being repaired, and which repair it is: an Invalid verdict is replaced by a new
  // document that names it, a receipt the authority refused at submission is corrected and sent
  // again in its own chain position. Offered ONLY where the row's state makes it legal.
  const [repair, setRepair] = useState<{ row: EReceiptRow; mode: EreceiptRepairMode } | null>(null);
  const listQuery = useQuery({
    queryKey: ['ereceipts', branchId, filter, docFilter],
    queryFn: () =>
      listEreceipts(branchId, {
        status: filter === 'all' ? undefined : filter,
        documentType: docFilter === 'all' ? undefined : docFilter,
      }),
    enabled: !!branchId,
  });
  const rows: EReceiptRow[] = listQuery.data?.data ?? [];
  // The envelope's total, not rows.length: the page is capped, and a count that
  // silently stopped at the cap would say "nothing to fix" about older rows.
  const total = listQuery.data?.meta.total ?? rows.length;

  // Can this branch issue an e-receipt at all? Two facts decide it and both stop a
  // row from ever existing: the branch is not enrolled, or its tax profile is not
  // the electronic receipt (enqueue_for_invoice returns early and writes nothing).
  // Either way the table below is empty, and on a compliance screen an empty table
  // reads as "nothing to answer for" unless the screen says which of the two it is.
  // The same read the sale screen makes before it prints, from the same endpoints.
  const settingsQuery = useQuery({
    queryKey: ['branch-settings', branchId],
    queryFn: () => getSettings(branchId),
    enabled: !!branchId,
    staleTime: 60_000,
  });
  const taxProfileQuery = useQuery({
    queryKey: ['branch-tax-profile', branchId],
    queryFn: () => getTaxProfile(branchId),
    enabled: !!branchId,
    staleTime: 60_000,
  });
  const notEnrolled = settingsQuery.data?.eta_enrolled === false;
  const wrongTaxSystem =
    settingsQuery.data?.eta_enrolled === true &&
    taxProfileQuery.isSuccess &&
    taxProfileQuery.data?.einvoice_system !== 'eta_ereceipt';
  const cannotIssue = notEnrolled || wrongTaxSystem;

  const drainMut = useMutation({
    mutationFn: () => drainEreceipts(branchId),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['ereceipts', branchId] });
      // Fail-closed honesty: on a production device without real ETA
      // credentials the drain SKIPS every row (nothing is sent, nothing is
      // marked) — a plain "done" toast would lie that the backlog cleared.
      if ((res.skipped_fail_closed ?? 0) > 0 && res.accepted === 0 && res.failed === 0) {
        toast.info(
          t('compliance.drained_skipped').replace('{count}', String(res.skipped_fail_closed)),
        );
      } else {
        toast.success(t('compliance.drained_ok'));
      }
    },
    onError: onErr,
  });

  const docFilters: { value: 'all' | 'receipt' | 'credit_note'; label: string }[] = [
    { value: 'all', label: t('compliance.doc_all') },
    { value: 'receipt', label: t('compliance.doc_sales') },
    { value: 'credit_note', label: t('compliance.doc_returns') },
  ];
  const filters = [
    { value: 'all', label: t('compliance.filter_all') },
    { value: ERECEIPT_NOT_ACCEPTED, label: t('compliance.filter_not_accepted') },
    { value: ERECEIPT_ACCEPTED, label: t('compliance.filter_accepted') },
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div
          className="flex flex-wrap items-center gap-2"
          role="group"
          aria-label={t('compliance.ereceipt_state')}
        >
          {filters.map((choice) => (
            <Button
              key={choice.value}
              size="sm"
              variant={filter === choice.value ? 'primary' : 'outline'}
              aria-pressed={filter === choice.value}
              onClick={() => setFilter(choice.value)}
            >
              {choice.label}
            </Button>
          ))}
        </div>
        <div
          className="flex flex-wrap items-center gap-2"
          role="group"
          aria-label={t('compliance.doc_type')}
        >
          {docFilters.map((choice) => (
            <Button
              key={choice.value}
              size="sm"
              variant={docFilter === choice.value ? 'primary' : 'outline'}
              aria-pressed={docFilter === choice.value}
              onClick={() => setDocFilter(choice.value)}
            >
              {choice.label}
            </Button>
          ))}
        </div>
        {canEreceipt && (
          <Button onClick={() => drainMut.mutate()} disabled={drainMut.isPending}>
            {drainMut.isPending ? t('compliance.draining') : t('compliance.drain')}
          </Button>
        )}
      </div>

      {cannotIssue && (
        <p
          data-ereceipt-cannot-issue=""
          className="rounded-[var(--radius-md)] border border-danger/40 bg-panel px-4 py-2 text-xs text-danger"
        >
          {t('compliance.cannot_issue')} {t('compliance.cannot_issue_reason')}
          {': '}
          {t(
            notEnrolled
              ? 'compliance.cannot_issue_not_enrolled'
              : 'compliance.cannot_issue_tax_profile',
          )}
        </p>
      )}

      {/* The countable form of the same answer (decision 3): a failed submission
          surfaces here without anyone going to look for it. The noun comes from
          counted(), because a numeral written next to an Arabic noun by hand is
          how this product shipped two wrong plurals on one screen. */}
      {filter !== 'all' && !listQuery.isLoading && !listQuery.isError && (
        <p className="text-xs text-ink-muted" data-ereceipt-count="">
          <span className="tabular-nums">{counted(total, RECEIPTS, getLocale())}</span>
          {' · '}
          <span>
            {t(
              filter === ERECEIPT_ACCEPTED
                ? 'compliance.filter_accepted'
                : 'compliance.filter_not_accepted',
            )}
          </span>
        </p>
      )}

      <Card>
        <CardContent className="pt-6">
          {listQuery.isError ? (
            <p role="alert" className="py-6 text-center text-sm text-danger">
              {formatApiErrorMessage(listQuery.error)}
            </p>
          ) : listQuery.isLoading ? (
            <div className="flex justify-center py-8">
              <Spinner />
            </div>
          ) : rows.length === 0 ? (
            <p className="py-6 text-center text-sm text-ink-muted">
              {filter === 'all' ? t('compliance.empty_ereceipts') : t('compliance.empty_filtered')}
            </p>
          ) : (
            // A narrow device scrolls the table rather than cutting its columns
            // off the edge; the same wrapper the catalog and the till screens use.
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border text-xs text-ink-muted">
                    <th className="p-2 text-start">{t('compliance.invoice')}</th>
                    <th className="p-2 text-start">{t('compliance.doc_type')}</th>
                    <th className="p-2 text-start">{t('compliance.ereceipt_state')}</th>
                    <th className="p-2 text-start">{t('compliance.eta_uuid')}</th>
                    <th className="p-2 text-start">{t('compliance.attempts')}</th>
                    <th className="p-2 text-start">{t('compliance.created')}</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => {
                    // The reason a human can act on, when there is one: the
                    // authority's own words for an Invalid verdict, the error the
                    // attempt raised for everything else. It gets its own row
                    // across the table instead of a second line inside the state
                    // cell, because a technical sentence does not fit a column and
                    // a truncated one is a reason the reader cannot act on.
                    const reason = needsAttention(r.status) ? ereceiptReason(r) : null;
                    // A credential fault backs the row off for up to an hour, so a row that
                    // says only "failed" understates the wait: it will not be retried until
                    // this instant. It rides on the reason row, which already exists and
                    // already spans the table, so it costs no width at 390.
                    const nextAttempt = r.next_attempt_at;
                    const detail = reason !== null || nextAttempt !== null;
                    return (
                      <Fragment key={r.id}>
                        <tr className={detail ? '' : 'border-b border-border/60'}>
                          {/* An identifier is never broken: an invoice number wrapped
                              over three lines at 390px reads as three numbers, and it is
                              the number someone matches against the authority's portal. */}
                          <td className="whitespace-nowrap p-2 font-mono text-xs text-ink">
                            {r.invoice_number ?? r.invoice_id.slice(0, 8)}
                          </td>
                          {/* A sale and the credit note that reverses it are two rows under one
                              invoice number; the type is what tells them apart, so it gets its
                              own column rather than a word inside the state cell. The badge never
                              wraps: at 390 "فاتورة بيع" broke across two lines and the column read
                              as two stacked words rather than one label. The table already
                              scrolls sideways when it has to. */}
                          <td className="whitespace-nowrap p-2">
                            <Badge tone={r.document_type === 'credit_note' ? 'warning' : 'neutral'}>
                              {t(`compliance.doc_${r.document_type}`)}
                            </Badge>
                          </td>
                          <td className="p-2">
                            <Badge tone={ereceiptTone(r.status)}>
                              {t(`compliance.st_${r.status}`)}
                            </Badge>
                          </td>
                          <td className="whitespace-nowrap p-2 font-mono text-xs text-ink-muted">
                            {r.eta_uuid ?? '—'}
                          </td>
                          <td className="p-2 tabular-nums text-ink-muted">
                            {r.submission_attempts}
                          </td>
                          <td className="p-2 text-xs text-ink-faint">
                            {formatDateTime(r.created_at)}
                          </td>
                        </tr>
                        {detail && (
                          <tr className="border-b border-border/60">
                            <td colSpan={6} className="px-2 pb-2 text-xs text-danger" dir="auto">
                              {reason}
                              {reason !== null && nextAttempt !== null && ' · '}
                              {r.status === 'invalid' &&
                                (canEreceipt ? (
                                  <Button
                                    size="sm"
                                    variant="outline"
                                    className="ms-2"
                                    onClick={() => setRepair({ row: r, mode: 'reissue' })}
                                  >
                                    {t('compliance.reissue')}
                                  </Button>
                                ) : (
                                  <span className="ms-2 text-ink-muted">
                                    {t('compliance.reissue_needs_permission')}
                                  </span>
                                ))}
                              {r.status === 'rejected' && (
                                <>
                                  {canEreceipt ? (
                                    <Button
                                      size="sm"
                                      variant="outline"
                                      className="ms-2"
                                      onClick={() => setRepair({ row: r, mode: 'repair' })}
                                    >
                                      {t('compliance.repair')}
                                    </Button>
                                  ) : (
                                    <span className="ms-2 text-ink-muted">
                                      {t('compliance.repair_needs_permission')}
                                    </span>
                                  )}
                                  <span className="ms-2 text-ink-muted">
                                    {t('compliance.reissue_only_invalid')}
                                  </span>
                                </>
                              )}
                              {nextAttempt !== null && (
                                <span className="text-ink-muted">
                                  {t('compliance.next_attempt')}
                                  {': '}
                                  {/* The instant is a number run inside an Arabic sentence, so it
                                      gets the bidi isolate the app keeps for exactly this. */}
                                  <Ltr>{formatDateTime(nextAttempt)}</Ltr>
                                </span>
                              )}
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
      {repair !== null && (
        <EreceiptReissueModal
          row={repair.row}
          mode={repair.mode}
          onClose={() => setRepair(null)}
          onDone={() => {
            void listQuery.refetch();
          }}
        />
      )}
    </div>
  );
}

function TtEventsTab({ branchId }: { branchId: string }) {
  const qc = useQueryClient();
  const listQuery = useQuery({
    queryKey: ['tt-events', branchId],
    queryFn: () => listTtEvents(branchId),
    enabled: !!branchId,
  });
  const rows: TtEventRow[] = listQuery.data ?? [];

  const drainMut = useMutation({
    mutationFn: () => drainTtEvents(branchId),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['tt-events', branchId] });
      if ((res.skipped_fail_closed ?? 0) > 0 && res.reported === 0 && res.failed === 0) {
        toast.info(
          t('compliance.drained_skipped').replace('{count}', String(res.skipped_fail_closed)),
        );
      } else {
        toast.success(t('compliance.drained_ok'));
      }
    },
    onError: onErr,
  });

  return (
    <div className="space-y-4">
      {/* ONE CONTROL PER ACT PER STATE: while the table is empty the send lives in the box below. */}
      {rows.length > 0 && (
        <div className="flex justify-end">
          <Button onClick={() => drainMut.mutate()} disabled={drainMut.isPending}>
            {drainMut.isPending ? t('compliance.draining') : t('compliance.drain')}
          </Button>
        </div>
      )}
      <Card>
        <CardContent className="pt-6">
          {listQuery.isError ? (
            <p role="alert" className="py-6 text-center text-sm text-danger">
              {formatApiErrorMessage(listQuery.error)}
            </p>
          ) : listQuery.isLoading ? (
            <div className="flex justify-center py-8">
              <Spinner />
            </div>
          ) : rows.length === 0 ? (
            <EmptyState
              compact
              title={t('compliance.empty_tt')}
              description={t('compliance.empty_tt_desc')}
              action={
                <Button size="sm" onClick={() => drainMut.mutate()} disabled={drainMut.isPending}>
                  {drainMut.isPending ? t('compliance.draining') : t('compliance.drain')}
                </Button>
              }
            />
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-xs text-ink-muted">
                  <th className="p-2 text-start">{t('compliance.event_type')}</th>
                  <th className="p-2 text-start">{t('compliance.serial')}</th>
                  <th className="p-2 text-start">{t('compliance.status')}</th>
                  <th className="p-2 text-start">{t('compliance.attempts')}</th>
                  <th className="p-2 text-start">{t('compliance.created')}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} className="border-b border-border/60">
                    <td className="p-2">
                      <Badge tone="neutral">{t(`compliance.evt_${r.event_type}`)}</Badge>
                    </td>
                    <td className="p-2 font-mono text-xs text-ink-muted">
                      <Ltr>{r.serial_number}</Ltr>
                    </td>
                    <td className="p-2">{ttStatusBadge(r.status)}</td>
                    <td className="p-2 tabular-nums text-ink-muted">{r.report_attempts}</td>
                    <td className="p-2 text-xs text-ink-faint">{formatDateTime(r.created_at)}</td>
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
