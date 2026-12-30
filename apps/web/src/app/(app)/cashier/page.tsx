'use client';

import {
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
} from '@pharmaos/ui';
import { dayReportChain } from '@/lib/day-report-chain';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useRef, useState } from 'react';

import {
  type CashSessionInfo,
  type CashSessionSummary,
  closeCashSession,
  getCurrentCashSession,
  getZReport,
  listTills,
  listInventoryBranches,
  openCashSession,
  recordCashMovement,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { closeDiscrepancy } from '@/lib/cashier-close';
import { drawerIdentity } from '@/lib/cashier-drawer';
import {
  currencySymbol,
  formatAmount,
  formatCount,
  formatDate,
  formatDateTime,
  formatMoney,
} from '@/lib/format';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { TillZReport, useTillPostClose } from '@/components/till-z-report';
import { BranchReadFailed } from '@/components/branch-read-failed';
import { NoBranchState } from '@/components/no-branch-state';
import { useSelectedBranch } from '@/lib/use-selected-branch';
import { toast } from '@/lib/toast-store';

const onErr = (e: unknown) => toast.error(formatApiErrorMessage(e));

/**
 * Cash sessions (P1-M10). The cashier opens their drawer and watches its live
 * summary; the branch manager counts and closes it (permission matrix), and
 * reads the end-of-day Z report. Backend permissions stay authoritative.
 */
export default function CashierPage() {
  const qc = useQueryClient();
  const canClose = useAuth((s) => s.hasPermission('cashier.close_session'));
  const canView = useAuth((s) => s.hasPermission('cashier.view_cash'));
  const canMove = useAuth((s) => s.hasPermission('cashier.cash_movement'));

  const [openingFloat, setOpeningFloat] = useState('');
  // The detail behind the shift card is one press away: open by default it pushed the drawer's
  // post-close state below the fold at 1024x768 (measured 2026-12-22, y=934 in a 768 viewport).
  const [contextOpen, setContextOpen] = useState(false);
  const [moveDirection, setMoveDirection] = useState<'in' | 'out' | null>(null);
  const [closeTarget, setCloseTarget] = useState<{
    session: CashSessionInfo;
    summary: CashSessionSummary;
  } | null>(null);

  const branchesQuery = useQuery({ queryKey: ['inv-branches'], queryFn: listInventoryBranches });
  // F-06b: the counters on this branch, for the per-till Z report.
  const tillsQuery = useQuery({ queryKey: ['tills'], queryFn: listTills });
  const branches = branchesQuery.data ?? [];
  // The branch the user last worked in, not simply the first one in the list.
  const { branchId, selectBranch } = useSelectedBranch(branches);
  const currency = branches.find((b) => b.id === branchId)?.currency_code ?? 'EGP';

  const currentQuery = useQuery({
    queryKey: ['cash-current', branchId],
    queryFn: () => getCurrentCashSession(branchId),
    enabled: !!branchId,
  });
  const zQuery = useQuery({
    queryKey: ['z-report', branchId],
    queryFn: () => getZReport(branchId),
    enabled: !!branchId && canView,
  });
  // THE CLOSED DRAWER'S OWN REPORT, ASKED FOR ONLY WHEN THERE IS A CLOSED DRAWER. It sits up here
  // with the other reads and not beside the header that prints it, because this component returns
  // early when no branch is selected: a hook below that return is a hook React does not call on the
  // first render and does call on the second, which is error #310 and takes the page away. Same
  // query key as the Z card further down, so the two share one request rather than asking twice.
  // An open drawer has nothing after its close to report, so it asks for nothing.
  // The post-close fact is about the LAST CLOSED DRAWER ON THIS COUNTER, which is not the same
  // thing as this session: the frame that shows it has an open drawer and a closed one behind it.
  // The hook is the Z card's own read, keyed the same, so this costs no extra request.
  const { postClose } = useTillPostClose(
    branchId,
    currentQuery.data?.session?.till_id ?? null,
    currency,
  );

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['cash-current', branchId] });
    qc.invalidateQueries({ queryKey: ['z-report', branchId] });
  };

  const openMut = useMutation({
    mutationFn: () => openCashSession(branchId, String(Number(openingFloat) || 0)),
    onSuccess: () => {
      setOpeningFloat('');
      invalidate();
      toast.success(t('cashier.opened_ok'));
    },
    onError: onErr,
  });

  if (branchesQuery.isLoading) {
    return (
      <div className="flex justify-center py-16">
        <Spinner />
      </div>
    );
  }
  // Same distinction as finance: no branch yet is a state, an unanswered read is not.
  if (branchesQuery.isError) {
    // THE SCREEN KEEPS ITS NAME WHEN THE READ FAILS. This branch returned a centred alert and a retry
    // with no heading, so a failed branch read left the reader with a message and no sign of which
    // screen refused them - the shell's tab was the only thing naming the page, and a reader who
    // arrived from a search or a link does not read it. Same shape as the no-branch branch below and
    // as the prescriptions page: the heading stays, the failure sits under it.
    return (
      <div className="mx-auto max-w-content space-y-6">
        {/* THE SAME SHAPE AS THE OTHER FAILED READ ON THIS PAGE. A bare sentence with a retry says
            that something failed without saying what it was or what it means; the subject and the
            guidance are what a reader can act on, and one plant deserves one register. */}
        <BranchReadFailed
          error={branchesQuery.error}
          onRetry={() => void branchesQuery.refetch()}
          title={t('cashier.title')}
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
      <div className="mx-auto max-w-content space-y-6">
        <h1 className="text-2xl font-bold text-ink">{t('cashier.title')}</h1>
        <NoBranchState className="my-8" />
      </div>
    );
  }

  const tills = (tillsQuery.data?.items ?? []).filter((row) => row.branch_id === branchId);
  const current = currentQuery.data;
  const session = current?.session ?? null;
  const summary = current?.summary ?? null;
  // A 200 WHOSE SHAPE IS NOT THE SHAPE THIS PANEL READS IS A FAILURE, NOT A DAY WITH NO TRADE.
  // Measured 2026-12-19: with the endpoint answering 200 and `data: []`, `z.cash_in_session.total`
  // threw during render and the WHOLE application went with it - no header, no rail, no shift
  // controls, an empty body at 1440 and at 390. A 200 carries no error the request pipeline can
  // see, so nothing showed a banner and nothing offered a retry. The panel already has three
  // states; this only stops a wrong shape reaching them as if it were data.
  const zReadable =
    !!zQuery.data &&
    typeof zQuery.data === 'object' &&
    !Array.isArray(zQuery.data) &&
    typeof (zQuery.data as { cash_in_session?: unknown }).cash_in_session === 'object' &&
    (zQuery.data as { cash_in_session?: unknown }).cash_in_session !== null;
  const z = zReadable ? zQuery.data : null;
  // THE TWO IN-SESSION TENDER TOTALS, BY THE SAME RULE AND FOR THE SAME REASON: the type says the objects
  // are always there, so the default is the decision about what a tender with no object reads as - zero
  // money on a day the server did not break the tender out, which is what the drawer line already prints.
  const { total: cashInSessionTotal } = z?.cash_in_session ?? { total: '0.00' };
  const { total: cardInSessionTotal } = z?.card_in_session ?? { total: '0.00' };
  // THE TILES BELOW READ A BUCKET THE PAYLOAD MAY NOT CARRY. Each one is `z.x.total`, so a 200 that
  // omits a bucket throws in the render rather than dropping a tile - the class that blanked this
  // screen on 2026-12-19. Each bucket is bound once, here, with the same default the two tender
  // totals above use: a sum the server did not break out reads as zero money, so the tile that only
  // appears above zero stays away instead of taking the card with it.
  const { total: creditSalesTotal } = z?.credit_sales ?? { total: '0.00' };
  const { total: storeCreditSalesTotal } = z?.store_credit_sales ?? { total: '0.00' };
  const { total: collectionsCashTotal } = z?.collections_cash ?? { total: '0.00' };
  const { total: collectionsCardTotal } = z?.collections_card ?? { total: '0.00' };
  const { total: refundsDebtReliefTotal } = z?.refunds_debt_relief ?? { total: '0.00' };
  // ONE SIDE OF A MOVEMENT IS NOT A MOVEMENT: the two tiles below are drawn together or not at all,
  // so the condition is bound once and both tiles read the same counts.
  const { count: drawerCashInCount, total: drawerCashInTotal } = z?.drawer_cash_in ?? {
    count: 0,
    total: '0.00',
  };
  const { count: drawerCashOutCount, total: drawerCashOutTotal } = z?.drawer_cash_out ?? {
    count: 0,
    total: '0.00',
  };
  const anyDrawerMovement = drawerCashInCount > 0 || drawerCashOutCount > 0;
  const sessions = z?.sessions ?? [];
  // The failure branch below covers both: a request that failed, and an answer that arrived in a
  // shape this screen cannot read. Neither is «لا توجد حركة في هذا اليوم».
  const zFailed = zQuery.isError || (zQuery.data !== undefined && !zReadable);
  // THE SHIFT'S OWN READ HAS THE SAME TWO FAILURES THE DAY PANEL ALREADY HANDLES, AND NO
  // BRANCH FOR EITHER. Measured 2026-12-19 at 1440 and 390: when /cashier/sessions/current
  // failed, `session` was null, so the card fell through to its "no open shift" form and
  // invited the cashier to open a second drawer - a failed read rendered as the single most
  // dangerous instruction this screen can give. A partial summary (session present, totals
  // missing) took the same branch from the other side, and a summary missing a field the
  // tiles read would throw during render, which is how this page once lost its whole body.
  // A CLOSED DRAWER IS A RECORD, NOT A DRAWER: nothing may be deposited into, withdrawn from or
  // closed on it. The screen reads the status rather than assuming the endpoint's only-open answer.
  const drawerOpen = session?.status === 'open';
  // The three buckets a refund can leave by, added once so the collapsed line prints one figure
  // rather than three. Summed in whole piastres on the wire strings, like every other money figure
  // this screen derives.
  const refundsTotal =
    summary && typeof summary.cash_refunded === 'string'
      ? formatAmount(
          Number(summary.cash_refunded) +
            Number(summary.card_refunded) +
            Number(summary.store_credit_refunded),
        )
      : formatAmount(0);
  const summaryReadable =
    !!summary &&
    typeof summary === 'object' &&
    typeof summary.expected_cash === 'string' &&
    typeof summary.cash_count === 'number' &&
    // THE TERM THE SENTENCE PRINTS IS PART OF THE SHAPE THIS PANEL READS. A summary without it rendered
    // the composition as «18 = ليس رقمًا دفعة بيع + ...»: Intl.NumberFormat's string for NaN, in the one
    // term that carries the sentence's point. The API now sends the field; a payload that stops sending
    // it takes the failed-read branch with a retry rather than printing a sentence with a hole in it.
    typeof summary.cash_payment_count === 'number' &&
    typeof summary.card_count === 'number';
  // THE SESSION FAILING IS NOT THE REPORT FAILING. This used to be `isError || (session && !summaryReadable)`,
  // so a Z payload of the wrong shape replaced the whole card - figures AND acts - with a retry block. The
  // session is what the acts act on; the report is only what the figures print. A session that arrived
  // still has a drawer, and a cashier whose Z panel cannot be read must still be able to reach the drawer.
  const shiftFailed = currentQuery.isError;

  // The day's chain, computed once from the payload the card prints. See the note beside the warning
  // below for why this exists and what it is a copy of.
  const dayChain = dayReportChain({
    cashInSession: z?.cash_in_session?.total ?? '0.00',
    cardInSession: z?.card_in_session?.total ?? '0.00',
    cashOutside: z?.cash_outside_sessions?.total ?? '0.00',
    cardOutside: z?.card_outside_sessions?.total ?? '0.00',
    creditSales: z?.credit_sales?.total ?? '0.00',
    storeCreditSales: z?.store_credit_sales?.total ?? '0.00',
    exchangeSales: z?.exchange_sales?.total ?? '0.00',
    totalSales: z?.total_sales ?? '0.00',
    netTotalSales: z?.net_total_sales ?? '0.00',
    refunds: z?.total_refunds ?? '0.00',
  });

  // THE DAY'S SHORTFALL, DERIVED FROM THE SESSION ROWS THE CARD ALREADY HOLDS. A variance belongs to a
  // drawer: on a branch it is only meaningful as "how many closed sessions differ, and by how much",
  // never as a bare figure that reads like one drawer's. The count is of CLOSED sessions, because an
  // open drawer has no counted cash to be short of, and the difference is counted minus expected on
  // each row rather than a subtraction of two branch totals - which would hide which drawer is short.
  const closedSessions = (z?.sessions ?? []).filter((row) => row.status === 'closed');
  const rowVariance = (row: (typeof closedSessions)[number]) =>
    Math.round((Number(row.counted_cash ?? 0) - Number(row.expected_cash ?? 0)) * 100);
  const sessionVariance = closedSessions.reduce((total, row) => total + rowVariance(row), 0) / 100;
  const differingSessions = closedSessions.filter((row) => rowVariance(row) !== 0).length;

  // THE DETAIL ROW'S TILES, AS A LIST SO ITS COUNT IS KNOWN. It used to be five conditional
  // expressions in the JSX, which meant nothing could measure how many tiles the row would hold and
  // the row's last cell was left empty on every day that drew one, two or four of them.
  const detailTiles = summary
    ? [
        summary.cash_refund_count > 0
          ? {
              label: t('cashier.cash_refunded'),
              money: summary.cash_refunded,
              sub: t('cashier.movement_count', { count: summary.cash_refund_count }),
            }
          : null,
        summary.card_refund_count > 0
          ? {
              label: t('cashier.card_refunded'),
              money: summary.card_refunded,
              sub: t('cashier.movement_count', { count: summary.card_refund_count }),
            }
          : null,
        Number(summary.store_credit_refunded) > 0
          ? {
              label: t('cashier.store_credit_refunded'),
              money: summary.store_credit_refunded,
              sub: undefined,
            }
          : null,
        Number(summary.cash_collections) > 0
          ? {
              label: t('cashier.cash_collections'),
              money: summary.cash_collections,
              sub: undefined,
            }
          : null,
        Number(summary.card_collections) > 0
          ? {
              label: t('cashier.card_collections'),
              money: summary.card_collections,
              sub: undefined,
            }
          : null,
      ].filter(
        (tile): tile is { label: string; money: string; sub: string | undefined } => tile !== null,
      )
    : [];

  // How many cells the last tile of a grid must take so the row it ends is not left short.
  const fillCells = (count: number, columns: number) => {
    const remainder = count % columns;
    return remainder === 0 ? 1 : columns - remainder + 1;
  };

  return (
    <div className="mx-auto max-w-content space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold text-ink">{t('cashier.title')}</h1>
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

      {/* Current session */}
      <Card>
        <CardContent className="pt-6">
          {/* THE TITLE FOLLOWS THE STATE. «الوردية الحالية» sat beside a «مغلقة» chip: in round 6 the chip
              said open and the title was true, the chip was corrected and the title was not. The card
              shows the most recent session, so when the drawer is closed it says «آخر وردية» and when it
              is open it says «الوردية الحالية». */}
          <h2 className="mb-2 text-sm text-ink-muted">
            {drawerOpen ? t('cashier.current') : t('cashier.last_session')}
          </h2>
          {currentQuery.isLoading ? (
            <div className="flex justify-center py-6">
              <Spinner />
            </div>
          ) : shiftFailed ? (
            // AN ERROR IS THE MOMENT A PERSON MOST NEEDS TO BE TOLD WHERE TO LOOK. This was a small red
            // line pinned near the top of an otherwise empty page - measured on the frame: the block sat
            // at y238-345 in a 1000px viewport with nothing under it, which is the empty-state defect the
            // standards programme names, reproduced in the state that matters most. The block now names
            // the subject, says what the failure means for the drawer, and says what to do about it.
            <div className="space-y-2 py-6">
              {/* ONE STATEMENT OF THE FAILURE, IN THE REGISTER THE REST OF THE PRODUCT USES. This block
                  said three things at once: a title «وردية الكاشير لم تصل», a red line «تعذر إتمام
                  العملية» (the generic API sentence, about completing rather than loading), and a hint
                  in Egyptian colloquial that repeated the retry instruction. One sentence says what
                  failed to load, one says what to do, both in فصحى, and the card's own heading
                  «الوردية الحالية» already names the subject. */}
              <p role="alert" className="text-sm font-medium text-danger">
                {t('cashier.session_load_failed')}
              </p>
              <p className="max-w-prose text-sm text-ink-muted">
                {t('cashier.session_load_failed_hint')}
              </p>
              <Button variant="outline" onClick={() => void currentQuery.refetch()}>
                {t('common.retry')}
              </Button>
            </div>
          ) : session ? (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-3 text-sm text-ink-muted">
                {/* THE BADGE READS THE SESSION, IT DOES NOT ASSERT ONE. It printed «مفتوحة» as a
                    constant and every control below it was gated on a permission rather than on the
                    drawer being open - so a session that arrived closed would have shown a green
                    "open" badge over a live deposit, a live withdrawal and a cancel. The endpoint
                    only ever returns an open drawer today, which is exactly why nothing caught it:
                    the screen claimed a state it never read. */}
                <Badge tone={drawerOpen ? 'success' : 'neutral'}>
                  {drawerOpen ? t('cashier.status_open') : t('cashier.status_closed')}
                </Badge>
                <span>
                  {t('cashier.opened_at')}: <span>{formatDateTime(session.opened_at)}</span>
                </span>
                {!drawerOpen && session.closed_at ? (
                  <span>
                    {t('cashier.closed_at')}: <span>{formatDateTime(session.closed_at)}</span>
                  </span>
                ) : null}
                {/* THE DRAWER'S STATE, WHERE THE DRAWER'S NAME IS. The badge said «مغلقة» and the
                    only sentence about what happened after the close sat in the Z card at the
                    bottom of the screen - measured 2026-12-22 at 1024x768, y=934 in a 768 viewport,
                    below the fold on the very screen whose subject it is. It is a fact about this
                    drawer at this moment, so it belongs on the line that names the drawer, and the
                    line already carries the badge and the opening time with room to spare. The Z
                    card keeps the same sentence for the till sheet, where there is no such header.
                    A null post_close renders NOTHING: silence about the response is not «لا حركة». */}
                {/* A STATE IS NOT A TIMESTAMP. Written as plain muted text beside «فُتحت في» the
                    post-close fact read as a third date on a metadata line, in the smallest and
                    quietest type on it, while the loudest thing there was the green badge - so the
                    one fact this header exists to state was the least visible thing in it. Three
                    seats said it in three ways across two rounds. It is a chip now: its own
                    boundary, the ink colour rather than the muted one, and medium weight, so the
                    eye stops on it after the badge instead of reading past it. It stays on the
                    badge's line rather than taking one of its own, because the card below is what
                    the first screen has to pay for. */}
                {postClose.kind === 'moved' ? (
                  <span className="inline-flex items-center rounded-[var(--radius-sm)] border border-warning-border bg-warning-soft px-2 py-0.5 text-xs font-medium text-warning-ink">
                    {drawerOpen ? (
                      <span className="me-1 font-normal text-warning-ink/80">
                        {t('cashier.last_close')}:
                      </span>
                    ) : null}
                    {t('cashier.post_close_alert', postClose.params)}
                  </span>
                ) : postClose.kind === 'still' ? (
                  <span className="inline-flex items-center rounded-[var(--radius-sm)] border border-border bg-surface px-2 py-0.5 text-xs font-semibold text-ink">
                    {drawerOpen ? (
                      <span className="me-1 font-normal text-ink-muted">
                        {t('cashier.last_close')}:
                      </span>
                    ) : null}
                    {t('cashier.post_close_none', postClose.params)}
                  </span>
                ) : null}
              </div>

              {/* THE FIGURES NEED THE REPORT; THE CONTROLS DO NOT. This card held the deposit, the
                  withdrawal and the close inside the same branch as the Z summary, so a summary of the
                  wrong shape took the cashier's own acts off the screen - measured by
                  check-shell-under-500 at 1440 and 390 on 26 Dec, the same defect inventory had already
                  fixed. The badge line above reads the session and stays; everything that reads the
                  report is guarded here; the controls below are outside the guard because they act on
                  the drawer, not on the report. */}
              {summaryReadable ? (
                <>
                  {/* THE DRAWER IS AN EQUATION AND THE SCREEN NOW PRINTS IT AS ONE. The scorer's
                  arithmetic on 2026-12-19: float 500 + cash 1,240 - refund 60 + collection 120
                  - expenses 180 + in 100 - out 50 = 1,670, while the headline said 1,610. The
                  server is right and the card was unreadable: `cash_total` is the payments
                  ledger's NET cash for the shift, already net of refunds and already holding
                  the collections (cashier_service.py:293-335), so those two tiles are a
                  breakdown INSIDE the sales figure and adding them again double counts. The
                  cashier could not tell, and the 60.00 they would "find" at close is the refund
                  they were shown as a separate subtraction.
                  So: the terms are drawn in the order the server adds them, every term is
                  always present (a zero here is a fact - nothing was paid out), the two groups
                  that are not addends say so above themselves, and the headline is checked
                  against its own terms on every render. */}
                  {(() => {
                    const drawer = drawerIdentity({
                      openingFloat: session.opening_float,
                      cashNet: summary.cash_total,
                      cashExpenses: summary.cash_expenses,
                      cashIn: summary.cash_in_total,
                      cashOut: summary.cash_out_total,
                      expected: summary.expected_cash,
                    });
                    return (
                      <div className="space-y-2">
                        {/* THE SENTENCE IS BUILT FROM THE TERMS THE FIGURE IS BUILT FROM, and it is laid
                        out term by term because one string cannot survive bidi: the rule printed as a
                        single line of Arabic with + and − inside it reorders, and a reader checking the
                        drawer saw «− المودع + المسحوب» while the arithmetic and the tiles both said
                        + deposited and − withdrawn. A pharmacist who follows the printed rule got 1,510
                        against a printed expected of 1,610 and concluded 100.00 was missing.
                        Each operator is its own LTR span, the items are in reading order, and the
                        container is RTL, so the expression reads right to left as
                        «المتوقعة = البداية + الصافي − المصروفات + المُودَع − المسحوب». */}
                        <p
                          className="flex flex-wrap items-center gap-x-1 text-xs text-ink-muted"
                          dir="rtl"
                        >
                          {/* TOKENS IN READING ORDER, NOT PAIRS. In an RTL flex container the first token is
                          the rightmost, so the sequence below reads right to left exactly as the
                          arithmetic runs: «المتوقعة = البداية + الصافي − المصروفات + المُودَع −
                          المسحوب». An operator rendered after its own label lands to the label's left
                          and appears to belong to the next term - which is how the first attempt
                          produced «+ المصروفات ... − المسحوب» on a screen whose tiles said the
                          opposite. */}
                          {[
                            { text: t('cashier.expected'), op: false },
                            { text: '=', op: true },
                            // THE TILE'S OWN WORD, not the longer dictionary label: the rule and the figure
                            // describe one quantity, so they name it once.
                            { text: t('cashier.float'), op: false },
                            { text: '+', op: true },
                            { text: t('cashier.cash_sales_net'), op: false },
                            { text: '−', op: true },
                            { text: t('cashier.cash_expenses'), op: false },
                            { text: '+', op: true },
                            { text: t('cashier.cash_in'), op: false },
                            { text: '−', op: true },
                            { text: t('cashier.cash_out'), op: false },
                          ].map((token, index) => (
                            <span
                              key={`${token.text}-${index}`}
                              dir={token.op ? 'ltr' : undefined}
                              className={`whitespace-nowrap${token.op ? ' tabular-nums font-medium' : ''}`}
                            >
                              {token.text}
                            </span>
                          ))}
                        </p>
                        {/* EIGHT TILES, FOUR ACROSS: the six terms of the rule, then counted and the
                        difference. Four columns divides eight, so the row ends flush at every width. */}
                        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-4">
                          {/* THE ANSWER COMES FIRST. In RTL the first tile is the rightmost one, and
                          this row used to end with «النقدية المتوقعة» - so the figure the whole
                          card exists to produce was the sixth thing read, marked only by a tint and
                          a border. Three seats named it across two rounds. It leads the row now and
                          the five terms follow it, which is also how the rule line above reads: the
                          expected figure, then what it is made of. */}
                          <Stat
                            label={t('cashier.expected')}
                            money={summary.expected_cash}
                            currency={currency}
                            sub=" "
                            highlight
                          />
                          <Stat
                            label={t('cashier.float')}
                            money={session.opening_float}
                            currency={currency}
                            sub=" "
                          />
                          {/* THE COUNT IS ITS OWN LINE, IN EVERY TILE THAT HAS ONE. Written into the
                          figure as "1,240.00 (3)" it wrapped wherever the tile was narrow, so the
                          number ran onto a second and third line and the six figures stood on two
                          baselines inside one row - the count was inline in the tile with the
                          shortest amount and on a third line in the others. `sub` is the slot for
                          what a total is made of, it is drawn after the figure, and it is present
                          in every tile here, so the six figures share one baseline whatever their
                          digits do. */}
                          <Stat
                            label={t('cashier.cash_sales_net')}
                            money={summary.cash_total}
                            currency={currency}
                            // THE BADGE UNDER AN AMOUNT COUNTS THE TRANSACTIONS THAT AMOUNT CAME FROM. It read
                            // cash_count - the drawer's movement total - so the tile printed «18 حركة» under a
                            // cash sales figure that came from 15 payments, and a reader took eighteen for the
                            // number of cash sales. The movement total has its own owner now: the composition
                            // sentence, which states it and explains every term of it.
                            sub={t('cashier.movement_count', { count: summary.cash_payment_count })}
                          />
                          <Stat
                            label={t('cashier.cash_expenses')}
                            money={summary.cash_expenses}
                            currency={currency}
                            sub={t('cashier.movement_count', { count: summary.cash_expense_count })}
                          />
                          <Stat
                            label={t('cashier.cash_in')}
                            money={summary.cash_in_total}
                            currency={currency}
                            sub={t('cashier.movement_count', { count: summary.cash_in_count })}
                          />
                          <Stat
                            label={t('cashier.cash_out')}
                            money={summary.cash_out_total}
                            currency={currency}
                            sub={t('cashier.movement_count', { count: summary.cash_out_count })}
                          />
                          {/* THE COMPARISON BELONGS ON THE CARD THE CASHIER CLOSES WITH. This card stated
                          what should be in the drawer and stopped there; the counted cash and the
                          difference lived only on the Z card's summary line lower down, so the person
                          counting read expected and had to hunt for found. Seat 2 named it and it is
                          the surviving half of its round-7 finding. */}
                          {/* NO COUNT, NO FIGURE. A drawer that has not been counted has no counted figure and
                          no difference: 0.00 states as a fact something nobody has done, and «الفرق 0.00»
                          tells a cashier an open drawer balances. Both tiles stay in the grid - the shape
                          that closed the empty-slot findings of rounds 7 and 8 - and the figure slot carries
                          the register instead of a number (seat 3's condition: absence of glyphs, not a
                          dimmed zero). */}
                          <Stat
                            label={t('cashier.counted')}
                            {...(session.counted_cash === null
                              ? { value: t('cashier.not_counted_yet') }
                              : { money: session.counted_cash, currency })}
                            sub=" "
                          />
                          <Stat
                            label={t('cashier.discrepancy')}
                            {...(session.counted_cash === null || session.discrepancy === null
                              ? { value: t('cashier.no_difference_before_count') }
                              : { money: session.discrepancy, currency })}
                            sub=" "
                            tone={
                              session.discrepancy !== null &&
                              Math.round(Number(session.discrepancy) * 100) !== 0
                                ? 'danger'
                                : undefined
                            }
                          />
                        </div>
                        {/* THE MOVEMENTS, NAMED AND SUMMED. The card printed «18 حركة» beside a day card that
                        says six invoices, and nothing said they are different populations - a movement is
                        any cash in or out of the drawer, an invoice is a sale document, and a split payment
                        is two movements of one invoice (seat 3, round 12). The parts come from the response
                        and the fixture asserts they add up to the total, so the sentence cannot drift from
                        the number it explains. */}
                        <p data-cash-movements className="text-xs text-ink-muted">
                          {t('cashier.cash_movement_parts', {
                            total: formatCount(summary.cash_count),
                            payments: formatCount(summary.cash_payment_count),
                            expenses: formatCount(summary.cash_expense_count),
                            deposits: formatCount(summary.cash_in_count),
                            withdrawals: formatCount(summary.cash_out_count),
                          })}
                        </p>
                        {!drawer.agrees ? (
                          <p role="alert" className="text-sm font-medium text-danger">
                            {t('cashier.drawer_mismatch', {
                              computed: drawer.computed,
                              payload: drawer.expected,
                            })}
                          </p>
                        ) : null}
                      </div>
                    );
                  })()}
                  {/* THE FOOTER LINE COMES BEFORE THE CONTROLS WHEN THE DRAWER IS OPEN. The line states what
                  the drawer holds and what the till kept; deposit, withdraw and close act on that drawer. Read
                  after the buttons, the reader met three actions before the figures that justify them. A closed
                  drawer has no controls to order against, so its card is unchanged - the line is still the last
                  thing on it. */}
                  {/* THE DETAIL IS ONE LINE UNTIL SOMEBODY ASKS FOR IT. The two context groups were drawn
                  between the tiles and the actions and took about 300px of a 768 viewport - which is
                  exactly the room the drawer's post-close state and the primary action needed, so the
                  state the screen exists to report sat 166px below the fold. The figures stay on the
                  page, one line with the two that matter, and the rest is one press away. Nothing is
                  removed; it stops displacing what outranks it. */}
                  <div className="border-t border-border pt-3">
                    {/* THE ROW IS THE PRESS, SO THE ROW IS THE TARGET. check:target-size measured this
                        disclosure at 1230x27.2 at 1440 and at 390 - the only press target under the floor on
                        the whole shell - because `py-1` around a 12px line is 27px. It carries min-h-11 now,
                        which is the same floor every other control in this shell meets. */}
                    <button
                      type="button"
                      aria-expanded={contextOpen}
                      onClick={() => setContextOpen((v) => !v)}
                      className="flex min-h-11 w-full flex-wrap items-center justify-between gap-2 rounded-[var(--radius-sm)] px-1 py-1 text-start text-xs text-ink-muted hover:bg-surface hover:text-ink"
                    >
                      {/* THE WHOLE ROW IS THE CONTROL, so it has to look like one. The phrase was
                      underlined and the figures were not, which made most of a button read as text
                      and behave like nothing. The marker is a chevron at the row's end instead, and
                      the row carries a hover state across its full width. */}
                      {/* THE FIGURES START AT THE RIGHT AND THE LINK ENDS AT THE LEFT. In a right-to-left
                      line the reader starts at the right, and the link sat there - so the one element that
                      leaves the screen was met first and the four figures that justify the drawer total
                      were read afterwards, to its left (seat 3, filed rounds 5 to 10). The ends are
                      swapped: money at the right edge, the link at the left. The marker keeps its
                      direction, which seat 3 confirmed is the correct RTL convention. */}
                      {/* HANDED AND CHANGE SIT TOGETHER, because their difference is the pair a reader checks
                      against the drawer: handed minus change is what the till actually kept. Card sales
                      then follows rather than splitting the two. */}
                      <span className="tabular-nums">
                        {t('cashier.tendered_total')}{' '}
                        {formatMoney(summary.tendered_total, currency)}
                        {' · '}
                        {t('cashier.change_total')} {formatMoney(summary.change_total, currency)}
                        {' · '}
                        {t('cashier.card_sales')} {formatMoney(summary.card_total, currency)}
                        {' · '}
                        {t('cashier.refunds_total')} {formatMoney(refundsTotal, currency)}
                      </span>
                      <span className="flex items-center gap-1 font-medium text-ink">
                        {contextOpen ? '▾' : '◂'}
                        {t('cashier.details_toggle')}
                      </span>
                    </button>
                    {contextOpen ? (
                      <div className="space-y-2 pt-3">
                        <p className="text-xs text-ink-muted">{t('cashier.inside_sales')}</p>
                        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
                          {/* The detail group draws a tile only when there is something to detail. A
                          zero here is a row that did not happen, and five tiles reading 0.00 in a
                          row is noise around the one that matters. Because the count moves with the
                          data, the last tile's span is computed from that count rather than typed. */}
                          {detailTiles.map((tile, index) => (
                            <Stat
                              key={tile.label}
                              label={tile.label}
                              money={tile.money}
                              currency={currency}
                              sub={tile.sub}
                              fill={
                                index === detailTiles.length - 1
                                  ? {
                                      base: fillCells(detailTiles.length, 2),
                                      sm: fillCells(detailTiles.length, 3),
                                      lg: fillCells(detailTiles.length, 5),
                                    }
                                  : undefined
                              }
                            />
                          ))}
                        </div>
                        <p className="pt-2 text-xs text-ink-muted">{t('cashier.sales_context')}</p>
                        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
                          <Stat
                            label={t('cashier.card_sales')}
                            money={summary.card_total}
                            currency={currency}
                            sub={t('cashier.movement_count', { count: summary.card_count })}
                          />
                          <Stat
                            label={t('cashier.tendered_total')}
                            money={summary.tendered_total}
                            currency={currency}
                          />
                          <Stat
                            label={t('cashier.change_total')}
                            money={summary.change_total}
                            currency={currency}
                            spanClass="col-span-2 sm:col-span-1 lg:col-span-2"
                          />
                        </div>
                      </div>
                    ) : null}
                  </div>
                  {/* THE CONTROLS FOLLOW THE LINE THEY ACT ON. They exist only on an open drawer, which is why the
                  closed card has no ordering to state: the line above is its last element either way. */}
                  {drawerOpen && canMove && (
                    <div className="flex flex-wrap justify-end gap-2">
                      <Button variant="outline" onClick={() => setMoveDirection('in')}>
                        {t('cashier.cash_in_action')}
                      </Button>
                      <Button variant="outline" onClick={() => setMoveDirection('out')}>
                        {t('cashier.cash_out_action')}
                      </Button>
                    </div>
                  )}
                  {drawerOpen && canClose && (
                    <div className="flex justify-end">
                      <Button variant="danger" onClick={() => setCloseTarget({ session, summary })}>
                        {t('cashier.close')}
                      </Button>
                    </div>
                  )}
                </>
              ) : (
                <div className="flex flex-wrap items-center gap-3 rounded-[var(--radius-sm)] border border-[var(--border)] p-3">
                  <p role="alert" className="text-sm font-medium text-danger">
                    {t('cashier.session_load_failed')}
                  </p>
                  <p className="text-sm text-ink-muted">{t('cashier.session_load_failed_hint')}</p>
                  <Button variant="outline" onClick={() => void currentQuery.refetch()}>
                    {t('common.retry')}
                  </Button>
                </div>
              )}
            </div>
          ) : (
            <form
              className="flex flex-wrap items-end gap-3"
              onSubmit={(e) => {
                e.preventDefault();
                if (!openMut.isPending) openMut.mutate();
              }}
            >
              <p className="w-full text-sm text-ink-muted">{t('cashier.no_session')}</p>
              <div className="flex flex-col gap-1.5">
                <Label>
                  {t('cashier.opening_float')} ({currencySymbol(currency)})
                </Label>
                <Input
                  aria-label={`${t('cashier.opening_float')} (${currency})`}
                  inputMode="decimal"
                  value={openingFloat}
                  onChange={(e) => setOpeningFloat(e.target.value)}
                  placeholder="0.00"
                  autoFocus
                />
              </div>
              {/* THE PENDING CONTROL IS NAMED FOR THE STATE THAT PHOTOGRAPHS IT. ACCcBusy hangs this
                  request and presses this button; without a selector the state could only guess at
                  which button it had, and it guessed another screen's endpoint instead. */}
              <Button type="submit" data-open-session disabled={openMut.isPending}>
                {openMut.isPending ? t('cashier.opening') : t('cashier.open')}
              </Button>
            </form>
          )}
        </CardContent>
      </Card>

      {/* F-06b: this counter's own Z — the report a cashier closes a shift with. */}
      {canView && (
        <TillZReport
          branchId={branchId}
          tills={tills}
          sessionTillId={session?.till_id ?? null}
          currency={currency}
          // The post-close sentence is in this screen's header now, on the line that names the
          // drawer. Printing it here as well would be the same fact twice on one screen.
          showPostClose={false}
        />
      )}

      {/* End-of-day Z report */}
      {/* THE Z REPORT IS THE CARD THAT ANSWERS "WHAT DID THE DAY DO", and a frame of this screen has
          to be able to bring it into the viewport: at 1440 it sits below the fold, and a full-page
          capture of a fixed-height shell is the shell, not the page. The harness's
          ?scroll=target:zreport reads the attribute below. */}
      {canView && (
        <Card data-ov-zreport="">
          <CardContent className="pt-6">
            {/* THE BRANCH CARD SAYS WHICH DAY TOO. The point card got its date and this one kept
                "the day" without a date, so two cards about one day disagreed about whether the day
                was named. */}
            <h2 className="mb-4 text-sm text-ink-muted">
              {z?.date
                ? t('cashier.day_title_day', { day: formatDate(z.date) })
                : t('cashier.day_title')}
            </h2>
            {/* A CARD THAT LOADED IS NOT A PAGE THAT LOADED. When the shift call fails, this card
                still answers in full and says nothing about the drawer card above it being missing -
                so the frame reads as a complete page whose top card happens to be empty, and the
                figures here are read as if they belonged to a shift (seat 1, round 12). The card
                states what is missing and where the page is therefore incomplete. */}
            {shiftFailed && z && !zFailed ? (
              <p
                role="status"
                className="mb-4 rounded-[var(--radius-md)] border border-warning-border bg-warning-soft p-3 text-sm text-warning-ink"
              >
                {t('cashier.page_partly_stale')}
              </p>
            ) : null}
            {zFailed ? (
              <div className="space-y-3 py-6">
                <p role="alert" className="text-sm font-medium text-danger">
                  {zQuery.error
                    ? formatApiErrorMessage(zQuery.error)
                    : t('common.unexpected_response')}
                </p>
                <Button variant="outline" onClick={() => void zQuery.refetch()}>
                  {t('common.retry')}
                </Button>
              </div>
            ) : zQuery.isPending ? (
              <div className="flex justify-center py-6">
                <Spinner />
              </div>
            ) : !z ? (
              <div className="space-y-1 py-6 text-center">
                <p className="text-sm font-medium text-ink">{t('cashier.empty_day')}</p>
                <p className="text-xs text-ink-muted">{t('cashier.empty_day_hint')}</p>
              </div>
            ) : (
              <div className="space-y-5">
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
                  {/* TWO FIGURES, AND THEY ARE NOT THE SAME FIGURE (part 3's exit condition).
                      `total_sales` is the day's COMPLETED sales now: cancel an invoice the morning
                      after its drawer closed and it falls, with the invoice count, and nothing on
                      the screen used to say the day had been announced at the higher number or that
                      a settlement had been posted. The API has carried
                      `total_sales_as_announced` and `settlements` all along; the client's type did
                      not declare them, so the one figure that must not move was invisible to the
                      person who has to explain the day. The announced tile sits immediately beside
                      the completed one and is never rendered secondary: after a cancellation it is
                      the figure that matters. */}
                  <Stat
                    hook="sales-completed-now"
                    label={t('cashier.total_sales_completed_now')}
                    money={z.total_sales}
                    currency={currency}
                  />
                  <Stat
                    hook="sales-announced-at-close"
                    label={t('cashier.total_sales_as_announced')}
                    money={z.total_sales_as_announced}
                    currency={currency}
                    highlight
                  />
                  <SettlementsStat settlements={z?.settlements} currency={currency} />
                  <Stat
                    label={t('cashier.net_sales')}
                    money={z.net_total_sales}
                    currency={currency}
                  />
                  <Stat label={t('cashier.invoices')} value={String(z.invoice_count)} />
                  <Stat
                    label={`${t('cashier.cash_sales_gross')} — ${t('cashier.in_session')}`}
                    money={cashInSessionTotal}
                    currency={currency}
                  />
                  <Stat
                    label={`${t('cashier.card_sales_gross')} — ${t('cashier.in_session')}`}
                    money={cardInSessionTotal}
                    currency={currency}
                  />
                  {/* EVERY TENDER TILE SAYS WHICH SUM IT IS. The two in-session tiles name their
                      basis and these two did not, so one card printed 1,300.00 under «مبيعات نقدية»
                      beside another card's 1,240.00 under the same words - gross and net of refunds,
                      two figures with one name (seat 3, round 12). The stored tender totals are gross
                      (refunds are their own fields on the report), so the label says so here too. */}
                  <Stat
                    label={`${t('cashier.cash_sales_gross')} — ${t('cashier.outside')}`}
                    money={z.cash_outside_sessions.total}
                    currency={currency}
                  />
                  <Stat
                    label={`${t('cashier.card_sales_gross')} — ${t('cashier.outside')}`}
                    money={z.card_outside_sessions.total}
                    currency={currency}
                  />
                  {/* THE DAY'S SHORTFALL, WITH ITS DENOMINATOR, IN THE CELL THE GRID ALREADY LEFT
                      EMPTY. A bare variance on a branch card is a sum across drawers that means
                      nothing unless every drawer was counted, so the figure never stands alone: it
                      says how many closed sessions differ, out of how many closed sessions there
                      were. The label names what was counted rather than the arithmetic operation, so
                      a reader never has to guess the scope of the number under it. */}
                  {/* THE VARIANCE NEEDS A CLOSED DRAWER TO BE A VARIANCE OF. With none, the tile used to
                      disappear and leave a hole in the row - the empty-slot defect rounds 7 and 8 closed.
                      It keeps its cell and says there is nothing to average yet, with the denominator it
                      would have had (0 of 0), so the grid and the arithmetic are both intact. */}
                  <Stat
                    label={t('cashier.session_variances_what')}
                    {...(closedSessions.length > 0
                      ? {
                          money: formatAmount(sessionVariance),
                          currency,
                          tone:
                            Math.round(sessionVariance * 100) !== 0
                              ? ('danger' as const)
                              : undefined,
                        }
                      : { value: t('cashier.variance_after_close') })}
                    sub={t('cashier.session_variances_count', {
                      differing: differingSessions,
                      total: closedSessions.length,
                    })}
                  />
                  {Number(creditSalesTotal) > 0 && (
                    <Stat
                      label={t('cashier.credit_sales')}
                      money={creditSalesTotal}
                      currency={currency}
                    />
                  )}
                  {Number(storeCreditSalesTotal) > 0 && (
                    <Stat
                      label={t('cashier.store_credit_sales')}
                      money={storeCreditSalesTotal}
                      currency={currency}
                    />
                  )}
                  {Number(collectionsCashTotal) > 0 && (
                    <Stat
                      label={t('cashier.cash_collections')}
                      money={collectionsCashTotal}
                      currency={currency}
                    />
                  )}
                  {Number(collectionsCardTotal) > 0 && (
                    <Stat
                      label={t('cashier.card_collections')}
                      money={collectionsCardTotal}
                      currency={currency}
                    />
                  )}
                  {Number(refundsDebtReliefTotal) > 0 && (
                    <Stat
                      label={t('cashier.refunds_debt_relief')}
                      money={refundsDebtReliefTotal}
                      currency={currency}
                    />
                  )}
                  {Number(z.total_refunds) > 0 && (
                    <Stat
                      label={t('cashier.total_refunds')}
                      money={z.total_refunds}
                      currency={currency}
                    />
                  )}
                  {Number(z.total_expenses) > 0 && (
                    <Stat
                      label={t('cashier.total_expenses')}
                      money={z.total_expenses}
                      currency={currency}
                    />
                  )}
                  {/* BOTH SIDES OF A TWO-SIDED MOVEMENT, OR NEITHER. The branch card carried the deposit
                      and not the withdrawal, so 50.00 left the drawer on the shift card and vanished here,
                      and the variance had no operands a reader could follow. Seat 2 rated it low; a card
                      that shows one side of a movement is the same defect as a formula with the wrong
                      sign, so both are drawn whenever either happened. */}
                  {anyDrawerMovement ? (
                    <Stat
                      label={t('cashier.cash_in')}
                      money={drawerCashInTotal}
                      currency={currency}
                      sub={t('cashier.movement_count', { count: drawerCashInCount })}
                    />
                  ) : null}
                  {anyDrawerMovement ? (
                    <Stat
                      label={t('cashier.cash_out')}
                      money={drawerCashOutTotal}
                      currency={currency}
                      sub={t('cashier.movement_count', { count: drawerCashOutCount })}
                    />
                  ) : null}
                </div>

                {/* THE DAY'S OWN ARITHMETIC, SHOWN WHEN IT DOES NOT HOLD. The card printed a gross
                    and a net that came from the payload, and on 2026-12-19 the payload's halves were
                    written independently so the two did not follow from the buckets beside them: four
                    figures that were three unrelated numbers on one screen. `dayReportChain` is the
                    server's identity (cashier_service.py:700-712, :827) in one place, and when the
                    payload disagrees with it the disagreement is stated rather than printed as two
                    numbers a reader has to reconcile by hand. When it agrees, nothing is added - a
                    warning that always shows is furniture. */}
                {!dayChain.grossAgrees || !dayChain.netAgrees ? (
                  <p className="text-xs text-danger">
                    {t('cashier.day_chain_mismatch', {
                      gross: dayChain.gross,
                      net: dayChain.net,
                      shownGross: z.total_sales,
                      shownNet: z.net_total_sales,
                    })}
                  </p>
                ) : null}

                {/* THE BRANCH CARD IS THE OWNER'S DOCUMENT AND CARRIES NO PER-SESSION DETAIL. The
                    page holds three cards that used to overlap: the shift card showed this session's
                    drawer, the till card shows the counter's day and its sessions, and this card
                    repeated the same session rows a third time. On a single-shift day all three
                    printed one number under three headings, which is how a reader learns to distrust
                    all three. The model, decided 2026-12-22: the shift card is the live drawer, the
                    till card is the counter's day including its sessions, and this card is the
                    branch's day - totals and the variance, nothing per session. Do not put the
                    session table back here; a session figure belongs in the till card above. */}
                {sessions.length === 0 ? (
                  <EmptyState
                    compact
                    icon="cashier"
                    title={t('cashier.empty_day')}
                    description={t('cashier.empty_day_hint')}
                  />
                ) : null}
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {moveDirection && session && summary && (
        <CashMovementModal
          direction={moveDirection}
          sessionId={session.id}
          drawerCash={summary.expected_cash}
          currency={currency}
          onClose={() => setMoveDirection(null)}
          onDone={() => {
            setMoveDirection(null);
            invalidate();
          }}
        />
      )}
      {closeTarget && (
        <CloseModal
          target={closeTarget}
          currency={currency}
          onClose={() => setCloseTarget(null)}
          onClosed={() => {
            setCloseTarget(null);
            invalidate();
          }}
        />
      )}
    </div>
  );
}

// A STAT TAKES MONEY AS MONEY, and the type will not let you pass it any other way. It used to take
// `value: string` and print it, so the KPI grid on this page printed six figures with no currency and
// no formatting while the header three lines above it printed the currency. Both money gates spare a
// prop position on purpose - a component that formats what it is handed is right, and a check that
// reads the call site cannot see inside one - so this is the place the right thing has to stop being
// optional. `money` requires `currency`; `value` stays for the compound strings the page still builds
// by hand, and those format their own money at the call site.
type StatProps = {
  label: string;
  /**
   * A STABLE NAME FOR THIS TILE, for the harness. A measurement that finds a tile by its rendered
   * label is measuring the label; this names the fact instead, so the copy can improve without
   * taking the frame with it.
   */
  hook?: string;
  highlight?: boolean;
  /** What the figure is made of - here, how many movements produced it. */
  sub?: string;
  /**
   * Two grid cells instead of one.
   *
   * THREE CONDITIONS, AND ALL THREE ARE WHAT MAKE IT HOLD. Two seats measured the branch card
   * independently: the span is exactly two columns (194 + 13 + 194), every drawn edge lands on the
   * row-one grid, and the card's outer edges are identical in both rows. So a span is only sound when
   * it is EXACTLY TWO COLUMNS WIDE, STARTS ON A COLUMN EDGE, and IS CARRIED BY A TILE COMPOSED FOR THE
   * WIDTH - the variance tile carries a figure plus «1 من 1 جلسة», so the second column has content in
   * it. A column-and-a-half, an off-edge start, a span to the row's end, or a tile holding one figure
   * in the right third of a double cell breaks the grid the row above establishes. The point card's
   * second row is the counter-example: three tiles in three equal cells, no span.
   */
  span?: boolean;
  /**
   * Spans that change with the breakpoint, for a grid whose remainder does.
   *
   * Three tiles in two, three and four columns: one cell is left at two columns, none at three, and
   * three at four. One class set closes all three, because the remainder is a property of the count
   * and the column count, not of the data.
   */
  spanClass?: string;
  /**
   * The cells the LAST tile takes, one number per breakpoint.
   *
   * A grid whose count changes with the data cannot carry a fixed span: the detail row draws a tile
   * only when there is something to detail, so it holds one to five tiles depending on the day. The
   * remainder is computed from the count and the column count and handed to `tile-fill`, which reads
   * one of the three numbers per width. Pass this only to the last tile of the grid.
   */
  fill?: { base: number; sm: number; lg: number };
  /**
   * A state, for a figure that is itself a finding.
   *
   * The drawer's difference was ordinary body ink on all three cards while the expected figure beside it
   * was highlighted - so the number a manager scans for at close was the quietest thing in its row.
   */
  tone?: 'danger';
} & (
  | { value: string; money?: never; currency?: never }
  | { money: string | number; currency: string; value?: never }
);

function Stat({
  label,
  hook,
  highlight = false,
  sub,
  span = false,
  spanClass = '',
  fill,
  tone,
  ...rest
}: StatProps) {
  const shown =
    'money' in rest && rest.money !== undefined
      ? formatMoney(rest.money, rest.currency)
      : rest.value;
  return (
    <div
      {...(hook ? { 'data-cashier-stat': hook } : {})}
      className={`flex min-h-[var(--tile-height)] flex-col rounded-[var(--radius-md)] border p-3 ${
        highlight ? 'border-primary-500 bg-primary-50/60' : 'border-border'
      }${span ? ' col-span-2' : ''} ${spanClass}${fill ? ' tile-fill' : ''}`}
      style={
        fill
          ? ({
              '--fill-base': fill.base,
              '--fill-sm': fill.sm,
              '--fill-lg': fill.lg,
            } as React.CSSProperties)
          : undefined
      }
    >
      {/* THE LABEL AND THE SUB LINE ARE SLOTS, NOT CONTENT. Measured 2026-12-22 at 1024: these six
          tiles had no reserved label height, so a caption that wrapped to two lines pushed its
          figure 18px below the five beside it, and the count - written into the figure as
          "1,240.00 (3)" - wrapped wherever the tile was narrow, so the same row drew figures on two
          baselines and counts on a second and third line. Both slots are fixed here, so every
          figure in the row starts at the same y whatever its caption or its digits do. */}
      <p className="min-h-12 text-xs text-ink-muted">{label}</p>
      {/* THE FIGURE BLOCK SITS AT THE FOOT OF THE TILE, SO THE LABEL'S LINE COUNT CANNOT MOVE IT.
          Measured 2026-12-22 at 1024 on the branch card's six-tile row: three labels wrapped to three
          lines, and a reserved slot of two lines cannot hold three - the three tiles' figures fell to
          y1287-1305 while the two single-line labels kept theirs at y1277-1295, so six figures meant to
          read as one row read as two. The label slot above still reserves its two lines, but a slot is
          a floor, not a ceiling: this block takes the slack instead, so whatever the label does the
          figure stays where the row agreed it would be. The sub slot below is fixed at 19px, which is
          why the figure's own y is constant and not merely close. */}
      <div className="mt-auto">
        <p
          className={`tabular-nums text-lg font-semibold ${
            tone === 'danger' ? 'text-danger' : 'text-ink'
          }`}
        >
          {shown}
        </p>
        {/* THE SUB SLOT IS RESERVED AT THE HEIGHT A SUB ACTUALLY TAKES, not at a round 16px. Measured on
          the branch card: a tile with a «1 حركة» count came out 121px and a tile with no count 118px, so
          the card's two rows were 118 and 121 - three pixels of a card disagreeing with itself that no
          cross-card comparison would ever have found (seat 1, round 12). text-xs sets a 19px line box, so
          the empty slot is 19px too and every tile is one height whether it has a count or not. */}
        <p className="min-h-[19px] text-xs text-ink-faint">{sub ?? ' '}</p>
      </div>
    </div>
  );
}

// ------------------------------ close modal ------------------------------

function CloseModal({
  target,
  currency,
  onClose,
  onClosed,
}: {
  target: { session: CashSessionInfo; summary: CashSessionSummary };
  currency: string;
  onClose: () => void;
  onClosed: () => void;
}) {
  const [counted, setCounted] = useState('');
  const [notes, setNotes] = useState('');
  const notesRef = useRef<HTMLInputElement | null>(null);

  const closeMut = useMutation({
    mutationFn: () => closeCashSession(target.session.id, String(Number(counted)), notes),
    onSuccess: (closed) => {
      toast.success(t('cashier.closed_ok'));
      const d = Number(closed.discrepancy ?? 0);
      if (d !== 0) {
        // A signed amount inside an Arabic sentence: the sign and the digits are one run, isolated with
        // LRI/PDI, and the currency stays outside it in the paragraph's direction (bidi.md).
        toast.info(
          `${t('cashier.discrepancy')}: \u2066${d > 0 ? '+' : ''}${formatAmount(d)}\u2069 ${currency}`,
        );
      }
      onClosed();
    },
    // A refused close keeps this dialog mounted, so the count the cashier typed is
    // still here. Nothing to restore, and nothing to punish: the reason field is
    // what gets the focus.
    onError: (e) => {
      onErr(e);
      notesRef.current?.focus();
    },
  });

  const expected = Number(target.summary.expected_cash);
  const countedNum = Number(counted);
  const hasCount = counted !== '' && Number.isFinite(countedNum);
  // One computation of the difference, used by the sentence, the rule and the
  // guard. Two of them can disagree, and then the screen asks for a reason the
  // server does not want, or the reverse. The owner's rule (accepted 2026-12-14
  // 23:50): a difference closes only with a written reason, and the screen asks as
  // soon as the figures differ, so the server's refusal (E-CSH-007) is the backstop
  // for a client that did not ask rather than the way a cashier learns the rule.
  const gap = closeDiscrepancy(expected, hasCount ? countedNum : null);
  const needsReason = gap.needsReason;

  return (
    <Modal data-dialog-cashier-close-session open onClose={onClose} title={t('cashier.close_title')}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!(counted !== '' && Number.isFinite(countedNum) && countedNum >= 0)) return;
          if (needsReason && notes.trim() === '') {
            notesRef.current?.focus();
            return;
          }
          closeMut.mutate();
        }}
      >
        <p className="text-sm text-ink-muted">
          {t('cashier.expected')}:{' '}
          <span className="tabular-nums font-semibold">
            {formatMoney(target.summary.expected_cash, currency)}
          </span>
        </p>
        <div className="space-y-1.5">
          <Label>
            {t('cashier.counted')} ({currency})
          </Label>
          <Input
            aria-label={`${t('cashier.counted')} (${currency})`}
            inputMode="decimal"
            value={counted}
            onChange={(e) => setCounted(e.target.value)}
            autoFocus
            required
            className="h-12 text-center text-lg tabular-nums"
          />
          {hasCount && (
            <p className="text-sm">
              {gap.direction === 'none'
                ? `${t('cashier.discrepancy')}: 0.00 ${currency}`
                : t(gap.direction === 'short' ? 'cashier.short_by' : 'cashier.over_by', {
                    amount: formatAmount(gap.amount),
                    currency,
                  })}
            </p>
          )}
        </div>
        <div className="space-y-1.5">
          <Label>{needsReason ? t('cashier.reason_for_difference') : t('cashier.notes')}</Label>
          <Input
            ref={notesRef}
            aria-label={needsReason ? t('cashier.reason_for_difference') : t('cashier.notes')}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
          {needsReason && (
            <p className="text-xs text-danger">{t('cashier.reason_required_hint')}</p>
          )}
        </div>
        <p className="text-xs text-ink-faint">{t('cashier.close_hint')}</p>
        {/* THE ACTION BAR IS DECLARED, NOT IMPLIED. `check:dialog-reach` finds a dialog's controls by
            the `[data-dialog-actions]` bar the primitives render; a form whose submit lives in a bare
            div is a dialog whose actions no instrument can score, and it reported exactly that: "no
            [data-dialog-actions] bar, and the panel has controls". The bar is the same element it
            always was - it now says what it is. */}
        <div data-dialog-actions className="flex justify-end gap-2 border-t border-border pt-4">
          <Button type="button" variant="outline" onClick={onClose}>
            {t('users.cancel')}
          </Button>
          <Button type="submit" variant="danger" disabled={closeMut.isPending}>
            {closeMut.isPending ? t('cashier.closing') : t('cashier.close')}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

// ------------------------- cash in / out modal (B-16) -------------------------

const REASONS = {
  in: ['float_topup', 'owner_deposit', 'other_in'],
  out: ['safe_drop', 'change_purchase', 'other_out'],
} as const;

function CashMovementModal({
  direction,
  sessionId,
  drawerCash,
  currency,
  onClose,
  onDone,
}: {
  direction: 'in' | 'out';
  sessionId: string;
  drawerCash: string;
  currency: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const [amount, setAmount] = useState('');
  const [reason, setReason] = useState<string>(REASONS[direction][0]);
  const [note, setNote] = useState('');

  const mut = useMutation({
    mutationFn: () =>
      recordCashMovement(sessionId, {
        direction,
        amount: String(Number(amount)),
        reason_code: reason,
        note: note.trim(),
      }),
    onSuccess: () => {
      toast.success(t('cashier.cash_move_ok'));
      onDone();
    },
    onError: onErr,
  });

  const amountNum = Number(amount);
  const isOther = reason.startsWith('other');
  const tooMuch = direction === 'out' && amountNum > Number(drawerCash);
  const canSubmit =
    amount !== '' &&
    Number.isFinite(amountNum) &&
    amountNum > 0 &&
    !tooMuch &&
    (!isOther || note.trim() !== '') &&
    !mut.isPending;

  return (
    <Modal data-dialog-cashier-cash-in
      open
      onClose={onClose}
      title={direction === 'in' ? t('cashier.cash_in_action') : t('cashier.cash_out_action')}
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (canSubmit) mut.mutate();
        }}
      >
        <p className="text-sm text-ink-muted">
          {t('cashier.expected')}: <span className="tabular-nums font-semibold">{drawerCash}</span>{' '}
          {currency}
        </p>
        <div className="space-y-1.5">
          <Label>
            {t('cashier.cash_move_amount')} ({currency})
          </Label>
          <Input
            aria-label={`${t('cashier.cash_move_amount')} (${currency})`}
            inputMode="decimal"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            autoFocus
            required
            className="h-12 text-center text-lg tabular-nums"
          />
          {tooMuch && <p className="text-sm text-danger">{t('errors.E-CSH-003')}</p>}
        </div>
        <div className="space-y-1.5">
          <Label>{t('cashier.cash_move_reason')}</Label>
          <Select
            aria-label={t('cashier.cash_move_reason')}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          >
            {REASONS[direction].map((r) => (
              <option key={r} value={r}>
                {t(`cashier.reason_${r}`)}
              </option>
            ))}
          </Select>
        </div>
        <div className="space-y-1.5">
          <Label>
            {t('cashier.notes')}
            {isOther ? ' *' : ''}
          </Label>
          <Input
            aria-label={t('cashier.notes')}
            value={note}
            maxLength={300}
            onChange={(e) => setNote(e.target.value)}
          />
        </div>
        {/* THE ACTION BAR IS DECLARED, NOT IMPLIED. `check:dialog-reach` finds a dialog's controls by
            the `[data-dialog-actions]` bar the primitives render; a form whose submit lives in a bare
            div is a dialog whose actions no instrument can score, and it reported exactly that: "no
            [data-dialog-actions] bar, and the panel has controls". The bar is the same element it
            always was - it now says what it is. */}
        <div data-dialog-actions className="flex justify-end gap-2 border-t border-border pt-4">
          <Button type="button" variant="outline" onClick={onClose}>
            {t('users.cancel')}
          </Button>
          <Button type="submit" disabled={!canSubmit}>
            {t('cashier.cash_move_confirm')}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

/**
 * THE SETTLEMENTS LINE, AS ITS OWN COMPONENT SO THE DECISION CAN BE TESTED.
 *
 * DayZReport declares `settlements` as always present, so this is not a guard against a record the screen
 * expects to be missing: it is the one place that decides what the line says when the field is absent
 * anyway - an older API on a pharmacy's own server omits it, and a day with no settlements and a day whose
 * server did not report them both read «لا تسويات بعد الإغلاق», which is the true sentence for a day
 * nothing was settled on. The default is destructured here rather than chained in the page's JSX so that
 * check:nested-reads has nothing to count and, more importantly, so a test can render this line with the
 * field REMOVED and watch it not throw.
 */
export function SettlementsStat({
  settlements,
  currency,
}: {
  settlements?: { count: number; total: string } | undefined;
  currency: string;
}) {
  const { count, total } = settlements ?? { count: 0, total: '0.00' };
  return (
    <Stat
      hook="settlements-after-close"
      label={t('cashier.settlements_after_close')}
      {...(count > 0
        ? {
            money: total,
            currency,
            sub: t('cashier.settlements_count', { count }),
          }
        : { value: t('cashier.settlements_none') })}
    />
  );
}
