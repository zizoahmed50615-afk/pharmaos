'use client';

/**
 * F-06b — one counter's Z report, on the screen the cashier closes a shift from.
 *
 * The API could already answer "what did THIS till take today" (F-06); without a
 * screen nobody could ask it, and the only report a cashier could print was the
 * branch's — which mixes two counters working at the same time.
 *
 * Printing: the 80mm block below is hidden on screen and becomes the only visible
 * element in print (the same `.receipt-print` mechanism the POS receipt uses), so
 * what the cashier hands over is the counter's own numbers plus the audit seal.
 */

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Label,
  Select,
  Spinner,
} from '@pharmaos/ui';
import { useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';

import { getSessionZ, getTillZReport, type SessionAuditSeal } from '@/lib/api';
import { counted, SHIFTS } from '@/lib/arabic-count';
import { formatAmount, formatCount, formatDate, formatDateTime, formatMoney } from '@/lib/format';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { drawerIdentity } from '@/lib/cashier-drawer';
import { postCloseLine } from '@/lib/post-close';
import { printPageBox } from '@/lib/print-page';

export interface TillOption {
  id: string;
  code: string;
  label: string;
}

/**
 * The counter's own day and the seal of its newest closed drawer - the two reads behind the Z sheet
 * and behind the post-close line the cashier screen carries in its header.
 *
 * IT IS A HOOK AND NOT A COPY because the two places that need it are on the same screen: the shift
 * card's header, which names the drawer and now says what happened after its last close, and the Z
 * card below it. Two copies would be two requests for one report, and two answers that can disagree.
 * The keys are the same, so React Query hands both callers one response.
 */
export function useTillPostClose(branchId: string, tillId: string | null, currency: string) {
  const reportQuery = useQuery({
    queryKey: ['till-z', branchId, tillId],
    queryFn: () => getTillZReport(branchId, tillId ?? ''),
    enabled: Boolean(branchId && tillId),
  });
  const newestClosed = reportQuery.data?.sessions?.filter((s) => s.closed_at).at(-1) ?? null;
  // The seal printed on the report is the one written when that drawer closed.
  const sealQuery = useQuery({
    queryKey: ['till-z-seal', newestClosed?.session_id],
    queryFn: () => getSessionZ(newestClosed?.session_id ?? ''),
    enabled: Boolean(newestClosed?.session_id),
  });
  const postClose = postCloseLine(
    sealQuery.data?.post_close ?? null,
    (value) => formatMoney(value, currency),
    (value) => formatDateTime(value),
  );
  return { reportQuery, newestClosed, sealQuery, postClose };
}

interface Props {
  branchId: string;
  tills: TillOption[];
  /** The counter this drawer sits on, when the gateway could place it. */
  sessionTillId: string | null;
  /**
   * The branch's currency. REQUIRED, and required on purpose: this sheet prints the drawer
   * equation and seven figures above it, and every one of them is money. A default would have
   * meant a report that quietly prints the wrong symbol for the branch it belongs to, which is
   * the same class of defect as printing no symbol at all.
   */
  currency: string;
  /**
   * Whether this sheet prints the post-close sentence itself. The cashier screen carries that
   * sentence in its own header, on the line that names the drawer, so it passes false there; the
   * till sheet, which has no such header, keeps the default.
   */
  showPostClose?: boolean;
}

function shortHash(hash: string): string {
  return `${hash.slice(0, 12)}…${hash.slice(-6)}`;
}

export function TillZReport({
  branchId,
  tills,
  sessionTillId,
  currency,
  showPostClose = true,
}: Props) {
  const [tillId, setTillId] = useState<string>(sessionTillId ?? tills[0]?.id ?? '');

  // Follow the drawer: when a session opens on a counter, that counter's report
  // is the one the cashier wants to see.
  useEffect(() => {
    if (sessionTillId) setTillId(sessionTillId);
  }, [sessionTillId]);

  // AND ADOPT THE FIRST COUNTER WHEN THE LIST ARRIVES AFTER THE FIRST RENDER. The initial state
  // reads `tills[0]?.id`, which is empty on the render before the counters have loaded - and the
  // report query is `enabled: Boolean(branchId && tillId)`, so it never fired and the card sat on
  // «جارٍ تحميل تقرير هذه النقطة من الخادم» for ever, with a retry button that could not help.
  // Measured on the served page at a 12 s settle: the counter's Z still pending, while the same
  // route answered the branch block beside it in 30 ms through the same proxy and 10 ms direct,
  // and five concurrent calls answered in 50 ms. The request was never made.
  useEffect(() => {
    if (!tillId && tills[0]?.id) setTillId(tills[0].id);
  }, [tills, tillId]);

  const { reportQuery, sealQuery, postClose } = useTillPostClose(branchId, tillId, currency);
  const report = reportQuery.data;
  // THE SECOND HOP, NAMED ONCE. `report.supplier_payments.total` is a read two levels into a
  // fetched payload: if the response is a 200 of the wrong shape, `supplier_payments` is undefined
  // and the read throws - the shape that blanked the cashier and the tills screen on 2026-12-19.
  // Hoisted to one optional hop, the sections below read a value that is either there or not, and
  // the sheet can say which instead of throwing. Same for the session table.
  const supplierPayments = report?.supplier_payments;
  const sessions = report?.sessions;
  // A Z REPORT IS A FISCAL DOCUMENT AND IT IS REPRINTABLE, so the sheet must never print a figure it
  // cannot stand behind. `sessions` is REQUIRED by the endpoint's own response model - both shapes
  // declare it with no default (routers/cashier.py:186 DayReportData, :303 TillDayReportData) - so a
  // payload that arrives without it is malformed, and `sessions?.length ?? 0` would turn "the server
  // sent nothing" into "there were no sessions": a claim about the day's drawers this product cannot
  // make. Refuse instead, and the shell's boundary says the response was not in the expected shape.
  // The optional blocks above stay optional - that is the difference this line draws.
  if (report !== undefined && !Array.isArray(report.sessions)) {
    throw new Error('till-z: the report arrived without its sessions block');
  }
  // A SPINNER WITH NO WORDS AND NO WAY OUT IS A HANG, NOT A LOADING STATE. The point card answered a
  // slow request with a bare spinner while the shift card beside it said what had failed and offered a
  // retry, so the one card that could still be waited on was the one that looked stuck. The sentence is
  // there from the first frame; the retry appears once the wait is long enough to be a problem, so a
  // normal load does not flash a button at a cashier.
  const [waited, setWaited] = useState(false);
  useEffect(() => {
    if (!reportQuery.isPending) {
      setWaited(false);
      return;
    }
    const timer = setTimeout(() => setWaited(true), 8000);
    return () => clearTimeout(timer);
  }, [reportQuery.isPending]);
  const newestClosed = report?.sessions?.filter((s) => s.closed_at).at(-1) ?? null;
  const seal: SessionAuditSeal | null = sealQuery.data?.audit_seal ?? null;
  // Post-close movement on the newest closed drawer. Rendered only when the API sends it: an
  // older API that does not compute the figure must not be shown as «لا حركة», because that
  // would be the screen answering a question nobody asked it. null means "not reported", and
  // the screen says nothing rather than saying zero.
  // THE DRAWER IDENTITY, PRINTED RATHER THAN TRUSTED. `till_day_report` sums each session's
  // `expected_cash`, and the card printed that sum beside five terms that are supposed to produce
  // it. On 2026-12-19 the fixture asserted 3,610.50 beside terms that reach 4,145.50 - a 535.00 gap
  // no figure on the card explained, and the same defect as a day report whose halves were written
  // independently. `drawerIdentity` is the server's own identity (cashier_service.py:335) and the
  // card now prints what it computes, so a total its terms do not reach cannot be shown.
  // ONE EXPECTED FIGURE, PRINTED IN BOTH PLACES. This card used to draw `drawer.computed` on screen
  // and `report.expected_cash` on the paper: when the terms and the stored figure disagreed, the
  // screen silently showed its own arithmetic and the paper showed the record, and neither said so.
  // A disagreement that exists and is made to not exist is the worst shape this screen can take, so
  // the stored figure is what both print, and the disagreement is a line of its own below.
  const zExpected = report?.expected_cash ?? null;
  // THE COUNT EXISTS ONLY WHERE A DRAWER WAS COUNTED. Per session, not from the day's summed field:
  // the sum of no counts is 0.00, and 0.00 reads as a count of nothing rather than as no count.
  const hasCount = (report?.sessions ?? []).some(
    (session) => session.closed_at !== null && session.counted_cash !== null,
  );
  // THE CARD KNOWS WHETHER THE DRAWER IT DESCRIBES IS OPEN, AND EVERY SURFACE READS THAT ONE FACT. The
  // open frame printed a seal, a counted figure and a difference for a drawer that had not closed: the
  // seal, the count, the difference and the print action are all consequences of a close, so they are
  // derived from the same state instead of each deciding for itself (seats 2 and 3, round 12).
  const drawerOpen = (report?.sessions ?? []).some(
    (session) => session.closed_at === null && session.status === 'open',
  );
  // WHAT THE DRAWER HELD WHEN IT WAS COUNTED. `expected_cash` is the live total (the terms are
  // recomputed from the ledger), and `post_close_cash` is what moved after the count, so the frozen
  // figure is the difference. The old line printed `expected_cash` under a label that says "before
  // anything moved after", which was the live number twice.
  const atClose =
    report &&
    Number.isFinite(Number(report.expected_cash)) &&
    Number.isFinite(Number(report.post_close_cash))
      ? formatAmount(Number(report.expected_cash) - Number(report.post_close_cash))
      : null;
  const drawer = report
    ? drawerIdentity({
        openingFloat: report.opening_float_total,
        cashNet: report.cash_total,
        cashExpenses: report.cash_expenses_total,
        cashIn: report.cash_in_total,
        cashOut: report.cash_out_total,
        expected: report.expected_cash,
      })
    : null;

  if (tills.length === 0) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>{t('cashier.till_z_title')}</CardTitle>
        </CardHeader>
        <CardContent>
          <p className="py-4 text-sm text-ink-muted">{t('cashier.till_z_no_tills')}</p>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader>
        {/* THE CARD SAYS WHICH DAY IT IS ABOUT. Every tile under it is qualified «اليوم», and the shift
            card above prints the session's opening date - so on a single-shift day the reader saw the
            same 1,610.00 called "today" in one card and "the session that opened on the 16th" in the
            other, with nothing tying the two together. The day travels in the title now, and the tiles'
            «اليوم» means that day. */}
        <CardTitle>
          {report?.day
            ? t('cashier.till_z_title_day', { day: formatDate(report.day) })
            : t('cashier.till_z_title_unknown_day')}
          {/* THE SESSION COUNT IS A CAPTION, NOT A TILE. It was the seventh tile in a row of money, and
              its presence is what forced the grid into four-plus-three. */}
          {report ? (
            <span className="ms-2 text-xs font-normal text-ink-muted">
              {t('cashier.till_z_sessions')}: {formatCount(report.session_count)}
            </span>
          ) : null}
        </CardTitle>
      </CardHeader>
      {/* THE VIEWPORT EDGE MUST NOT FALL INSIDE A VALUE. At 1024x768 the Z card begins just
          above the fold, and with the content starting straight under its title the frame ended
          inside the counter picker - a labelled control with its box sliced at the last pixel row,
          which reads as a control that failed to load rather than as a page that continues. The
          space between the card's title and its first row is what absorbs the edge: the boundary
          now falls between the heading and the content, which is a legitimate place for a page to
          end, instead of inside a figure. */}
      <CardContent className="space-y-4">
        {/* THE SCREEN, NOT ONLY THE PRINT. A drawer that keeps taking post-close movement is
            the state the drawer lane named and could not solve: a pharmacy that closes for a
            week has one closed session whose post-close section grows with nobody reading it.
            Only whoever reprints the Z sees the figure, so the figure is drawn here, on the
            screen, in a tone that asks to be looked at - and when there is none it says so with
            its timestamp instead of leaving a blank that reads as «nobody looked». */}
        {showPostClose && postClose.kind === 'moved' ? (
          <p
            role="status"
            className="rounded-[var(--radius-md)] border border-warning-border bg-warning-soft p-3 text-sm font-medium text-warning-ink"
          >
            {t('cashier.post_close_alert', postClose.params)}
          </p>
        ) : showPostClose && postClose.kind === 'still' ? (
          <p className="text-xs text-ink-muted">{t('cashier.post_close_none', postClose.params)}</p>
        ) : null}
        {/* THE RECONCILIATION LEADS. What should be in the drawer, what was found, and the
            difference - the three figures this card exists to put side by side - are the first row
            of the card, above the counter picker and above every aggregate. Before this, the count
            and the variance were not on the screen at all: they existed only inside the close modal,
            at the moment of closing, and were unreachable afterwards. Leading with them also puts
            the page's fold between the summary and the detail instead of inside a tile row. */}
        {report ? (
          <div className="flex flex-wrap items-baseline gap-x-6 gap-y-2 border-y border-border py-2">
            {/* THE SCOPE IS STATED ONCE. All three figures carried «(اليوم، هذه النقطة)» in one line, and the
                card's title already names the day and the counter (seat 2, round 12). */}
            <span className="text-xs text-ink-faint">{t('cashier.till_z_strip_scope')}</span>
            {[
              { label: t('cashier.till_z_day_expected'), value: zExpected ?? '0', shout: true },
              // A COUNT THAT HAS NOT HAPPENED IS NOT A COUNT OF ZERO, AND A DIFFERENCE FROM IT IS A LIE.
              // On an open drawer this row printed «المعدود نقداً 0.00» and «الفرق 0.00» - the first
              // stating as a fact something nobody has done, the second telling a cashier the drawer
              // balances while the shift is still open. Worse, the two did not agree with their own
              // operands: 0.00 against 1,610.00 is not a difference of 0.00 (measured 2026-12-22 in
              // ACCcOpen). The count exists only when a drawer has been counted, so both figures are
              // words until then and the expected figure stays, because it is live and it is true.
              hasCount
                ? {
                    label: t('cashier.till_z_day_counted'),
                    value: report.counted_cash,
                    shout: false,
                  }
                : {
                    label: t('cashier.till_z_day_counted'),
                    word: t('cashier.not_counted_yet'),
                    shout: false,
                  },
              hasCount
                ? {
                    label: t('cashier.till_z_day_difference'),
                    value: formatAmount(Number(report.counted_cash) - Number(report.expected_cash)),
                    // THE SAME NUMBER WEARS THE SAME COLOUR ON ONE SCREEN. -10.00 was danger-toned on the
                    // shift tile and on the branch tile and plain ink here, so the colour stopped meaning
                    // "this is the figure that is wrong" (seat 3, round 12).
                    tone:
                      Math.round(
                        (Number(report.counted_cash) - Number(report.expected_cash)) * 100,
                      ) !== 0
                        ? 'danger'
                        : undefined,
                    shout: false,
                  }
                : {
                    label: t('cashier.till_z_day_difference'),
                    word: t('cashier.no_difference_before_count'),
                    shout: false,
                  },
            ].map((term) => (
              <span key={term.label} className="flex items-baseline gap-2">
                <span className="text-xs text-ink-muted">{term.label}</span>
                <span
                  data-shout={term.shout ? '' : undefined}
                  data-value={term.word ?? term.value}
                  // THE RECONCILIATION STRIP IS THE POINT CARD'S HEADLINE ROW, AND ITS FIGURES ARE THE SAME
                  // SIZE AS THE OTHER TWO CARDS' HEADLINE FIGURES. At text-sm the expected figure measured a
                  // 10-11px digit band against 13-14px on the shift card's blue tile and the branch card's
                  // blue tile - the same number, in the same role, at two sizes, so the three cards read as
                  // three typographic systems (seat 1, round 13). The other two are unchanged: the figure
                  // comes up to them, not them down to it. The labels stay text-xs; a label is not a figure.
                  className={`${term.word ? '' : 'tabular-nums '}text-lg ${
                    term.shout
                      ? 'font-bold text-primary-700'
                      : term.tone === 'danger'
                        ? 'font-medium text-danger'
                        : 'font-medium text-ink'
                  }`}
                >
                  {term.word ?? formatMoney(term.value, currency)}
                </span>
              </span>
            ))}
          </div>
        ) : null}
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-[220px]">
            <Label htmlFor="till-z-select">{t('cashier.till_z_pick')}</Label>
            <Select
              aria-label={t('cashier.till_z_pick')}
              id="till-z-select"
              value={tillId}
              onChange={(event) => setTillId(event.target.value)}
            >
              {tills.map((till) => (
                <option key={till.id} value={till.id}>
                  {till.label} ({till.code})
                </option>
              ))}
            </Select>
          </div>
          {/* A Z REPORT IS A CLOSED DRAWER'S DOCUMENT. The button stayed live over an open drawer, so the
              screen offered to print a report of a session that has not ended. Disabled, with the reason
              in the accessible name rather than a tooltip nobody on a counter opens. */}
          <Button
            variant="outline"
            type="button"
            onClick={() => setTimeout(() => printPageBox('.till-z-print'), 80)}
            disabled={!report || drawerOpen}
            aria-label={
              drawerOpen
                ? `${t('cashier.till_z_print')} — ${t('cashier.till_z_print_open')}`
                : undefined
            }
            title={drawerOpen ? t('cashier.till_z_print_open') : undefined}
          >
            {t('cashier.till_z_print')}
          </Button>
        </div>

        {/* A FAILED REQUEST IS NOT AN EMPTY DAY, AND NEITHER IS A SPINNER.
            This panel used to answer a failure with a line of red text and nothing to press: the
            cashier closing a shift could read that the till had taken nothing, with no way to ask
            again. The three states are now three branches - failed (says so, and offers the same
            request again), still asking (spinner), and answered-with-nothing (the empty day, which
            is a different sentence from a failure). */}
        {/* A STATE'S MESSAGE AND ITS ACTION ALIGN TO THE CARD'S CONTENT EDGE. These three blocks were
            centred while the card's title sat on the right edge, so the failure and the loading sentence
            started 600px from the heading they answer (seat 2, round 12). Centring stays for a
            page-level failure, where there is no card to align to. */}
        {reportQuery.isError ? (
          <div className="space-y-3 py-4">
            <p role="alert" className="text-sm font-medium text-danger">
              {formatApiErrorMessage(reportQuery.error)}
            </p>
            <Button variant="outline" size="sm" onClick={() => void reportQuery.refetch()}>
              {t('common.retry')}
            </Button>
          </div>
        ) : reportQuery.isPending ? (
          <div className="flex flex-col items-start gap-2 py-6">
            <Spinner />
            <p className="text-sm text-ink">{t('cashier.till_z_pending')}</p>
            {waited ? (
              <>
                <p className="max-w-prose text-xs text-ink-muted">
                  {t('cashier.till_z_pending_slow')}
                </p>
                <Button variant="outline" size="sm" onClick={() => void reportQuery.refetch()}>
                  {t('common.retry')}
                </Button>
              </>
            ) : null}
          </div>
        ) : !report ? (
          <div className="space-y-1 py-4">
            <p className="text-sm font-medium text-ink">{t('cashier.empty_day')}</p>
            <p className="text-xs text-ink-muted">{t('cashier.empty_day_hint')}</p>
          </div>
        ) : (
          <div className="space-y-4">
            {/* FOUR COLUMNS, NOT THREE. Seven tiles in three columns leaves a last row holding one
                tile and two cards' worth of empty space, which reads as a tile that failed to load.
                Four columns gives 4 + 3, and the last tile takes the remaining cell so the grid has
                no gap at any width: two columns leave one cell, four leave one, and the same span
                closes both. */}
            {/* ONE ROW OF SIX, the grid the card above it uses. Seven tiles drew four then three at two
                widths with a hole in the second row, and a span filled that hole by making the day's
                smallest movement the widest thing on the card - both measured by seats. The seventh
                tile was the session count, which is not a money figure and does not belong in a row of
                them; it is a caption under the title now. The six that remain are the six facts this
                card exists to state, and six divides at every width. */}
            {/* A PARTIAL Z IS NOT A COMPLETE ONE, AND THE READER HAS TO SEE THAT BEFORE THE FIGURES.
                One line saying «لم تُذكر» fixes the line it is on and leaves the sheet looking closed;
                this statement is what stops an inspector, or the pharmacist filing it, mistaking a
                document with a gap for a document without one. It says what was not provided rather
                than that something went wrong, because nothing errored - a field was absent. */}
            {!supplierPayments ? (
              <p className="till-z-not-provided mb-3 rounded border border-danger-border bg-danger-soft p-2 text-xs text-danger-ink">
                {t('cashier.till_z_not_provided_notice')}
              </p>
            ) : null}
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
              {/* THE DAY'S OWN LABELS, AND THE BASIS WHERE THERE IS ONE. A label has to name its
                  period, its subject and its basis. Five of these measures also sit on the shift card
                  above this one, and on a single-shift day the figures are equal, so the first fix
                  named the period and the subject. But `till_day_report` builds `cash_total` and
                  `card_total` by summing each session's own figures, and `session_summary` defines
                  those as NET money movement out of the payments ledger - so the till card was showing
                  net cash above a day card showing gross cash, both called «مبيعات نقدية», and only
                  one of the two said which. Net is now in the label of the two tiles it applies to.
                  The float, the expenses and the expected cash have no gross/net axis: a cash expense
                  paid out of the drawer is the same number either way. */}
              <Stat
                label={t('cashier.float')}
                value={formatMoney(report.opening_float_total, currency)}
                rawValue={report.opening_float_total}
              />
              <Stat
                label={t('cashier.cash_sales_net')}
                value={formatMoney(report.cash_total, currency)}
                rawValue={report.cash_total}
              />
              <Stat
                label={t('cashier.cash_expenses')}
                value={formatMoney(report.cash_expenses_total, currency)}
                rawValue={report.cash_expenses_total}
              />
              <Stat
                label={t('cashier.card_sales_net')}
                value={formatMoney(report.card_total, currency)}
                rawValue={report.card_total}
              />
              <Stat
                label={t('cashier.cash_in')}
                value={formatMoney(report.cash_in_total, currency)}
                rawValue={report.cash_in_total}
              />
              <Stat
                label={t('cashier.cash_out')}
                value={formatMoney(report.cash_out_total, currency)}
                rawValue={report.cash_out_total}
              />
              {/* WHERE THE CASH WENT, ON THE SHEET. A generic outflow does not say where the money
                  went, and the owner's first question about a short drawer is whether the pharmacy
                  paid a distributor out of it. The figure is part of cash_out above, not in addition
                  to it, and the note says so. */}
              {supplierPayments ? (
                <Stat
                  label={t('cashier.supplier_payments')}
                  value={formatMoney(supplierPayments.total, currency)}
                  rawValue={supplierPayments.total}
                  // THE BREAKDOWN IS A BLOCK THE SHEET CAN LIVE WITHOUT; THE FIGURE IS NOT.
                  //
                  // This line read `supplierPayments.suppliers.length`. The API's type declares
                  // `suppliers` required, but a response that arrived without it did not produce a
                  // wrong number - it threw a TypeError, and the page-level boundary replaced the
                  // ENTIRE cashier screen with «تعذر عرض هذه الصفحة لأن رد الخادم لم يكن بالشكل
                  // المتوقع». A pharmacy standing at the till lost the whole page because one
                  // optional block was absent, while the Stat three lines up already answers the same
                  // situation correctly by saying «لم تُذكر» instead of a plausible zero.
                  //
                  // So the figure prints, and the note says as much of itself as the payload carried:
                  // with the breakdown when it is there, without it when it is not. A missing block
                  // is not a reason to refuse the document, and a guessed `?? 0` would print "to 0
                  // suppliers" on a sheet a reader files as fact.
                  count={t(
                    supplierPayments.suppliers
                      ? 'cashier.supplier_payments_note'
                      : 'cashier.supplier_payments_note_no_suppliers',
                    {
                      count: supplierPayments.count,
                      suppliers: supplierPayments.suppliers?.length ?? 0,
                    },
                  )}
                />
              ) : (
                // A FIGURE THE RESPONSE DID NOT CARRY IS NOT ZERO. The API declares supplier_payments
                // required, so this line only prints when something upstream is already wrong - and
                // on a fiscal sheet the two wrong answers are opposite: 0.00 is a plausible number a
                // reader will file as fact, and refusing the sheet costs the pharmacy the document it
                // closes the day with. So the line stays and says the figure was not provided, and
                // the sheet carries a statement of its own above the figures (below) so a partial Z
                // cannot be mistaken for a complete one.
                <Stat
                  label={t('cashier.supplier_payments')}
                  value={t('cashier.till_z_not_provided')}
                />
              )}
            </div>
            {/* THE DISAGREEMENT, SAID OUT LOUD. The shift card above shouts when its terms do not
                reach its stored figure; this card used to hide the same disagreement by drawing its
                own arithmetic. Same sentence, same rule: a number that cannot be checked is not
                closed on. */}
            {drawer && !drawer.agrees ? (
              <p role="alert" className="text-sm font-medium text-danger">
                {t('cashier.drawer_mismatch', {
                  computed: drawer.computed,
                  payload: drawer.expected,
                })}
              </p>
            ) : null}
            {/* WHICH SHIFT WAS SHORT. The day totals answer "did this counter balance"; only the
                sessions answer "which shift did not", and on a two-shift day that is the question
                someone actually asks. The frozen count and the frozen difference are the session
                row's own values, printed rather than recomputed.
                ONE SESSION IS NOT A TABLE. With a single shift the table has one row whose three
                figures are the three figures already printed at the top of this card, and a seat
                reading the frame called that what it is: the same reconciliation twice, forty pixels
                apart. The table earns its place only when there are two sessions to tell apart. */}
            {(sessions?.length ?? 0) > 1 ? (
              <table className="w-full text-xs">
                <thead className="text-ink-muted">
                  <tr>
                    <th className="p-1 text-start">{t('cashier.opened_at')}</th>
                    <th className="p-1 text-start">{t('cashier.closed_at')}</th>
                    <th className="p-1 text-start">{t('cashier.expected')}</th>
                    <th className="p-1 text-start">{t('cashier.counted')}</th>
                    <th className="p-1 text-start">{t('cashier.discrepancy')}</th>
                  </tr>
                </thead>
                <tbody className="tabular-nums">
                  {(sessions ?? []).map((row) => (
                    <tr key={row.session_id} className="border-t border-border">
                      <td className="p-1">{formatDateTime(row.opened_at)}</td>
                      <td className="p-1">
                        {row.closed_at ? formatDateTime(row.closed_at) : t('cashier.status_open')}
                      </td>
                      <td className="p-1">{formatMoney(row.expected_cash, currency)}</td>
                      <td className="p-1">
                        {row.counted_cash === null ? '—' : formatMoney(row.counted_cash, currency)}
                      </td>
                      <td
                        className={`p-1 ${
                          row.discrepancy && Number(row.discrepancy) !== 0 ? 'text-danger' : ''
                        }`}
                      >
                        {row.discrepancy === null ? '—' : formatMoney(row.discrepancy, currency)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : null}
            {report.unattributed_sessions > 0 && (
              <p className="text-xs text-ink-muted">
                {t('cashier.till_z_unattributed', {
                  n: counted(report.unattributed_sessions, SHIFTS),
                })}
              </p>
            )}
            {seal && !drawerOpen ? (
              <p className="text-xs text-ink-muted">
                {/* ONE SESSION'S HASH UNDER A DAY HEADING. The seal is written when a drawer closes,
                    so on a day with several closes it seals the last one - not the day. Saying which
                    close it belongs to is the difference between a value that is right and a label
                    that overstates it. */}
                <span className="font-semibold">
                  {newestClosed?.closed_at
                    ? t('cashier.till_z_seal_last', { at: formatDateTime(newestClosed.closed_at) })
                    : t('cashier.till_z_seal')}
                  :{' '}
                </span>
                <span dir="ltr" className="tabular-nums">
                  #{seal.chain_seq} · {shortHash(seal.row_hash)}
                </span>
              </p>
            ) : (
              <p className="text-xs text-ink-muted">{t('cashier.till_z_no_seal')}</p>
            )}
          </div>
        )}

        {/* 80mm printable copy — the only visible element in print. */}
        <div className="receipt-print till-z-print" dir="rtl">
          <h3>{t('cashier.till_z_title')}</h3>
          <p>
            {report?.till ? `${report.till.label} (${report.till.code}) — ` : ''}
            {report?.day}
          </p>
          <p className="till-z-meta">
            {t('cashier.till_z_sessions')}: {report?.session_count}
          </p>
          {/* The drawer equation, one term per line, so the paper can be added up
              by hand and land on the total. The opening float is on it because
              that money IS in the drawer — a paper without it reads as an
              overage of exactly the float. Card money never enters the drawer, so
              it is printed apart from the sum and labelled as such. */}
          <table className="till-z-drawer">
            <tbody>
              <tr>
                <th>{t('cashier.opening_float')}</th>
                <td>{report ? formatMoney(report.opening_float_total, currency) : ''}</td>
              </tr>
              <tr>
                <th>+ {t('cashier.cash_sales')}</th>
                <td>{report ? formatMoney(report.cash_total, currency) : ''}</td>
              </tr>
              <tr>
                <th>− {t('cashier.cash_expenses')}</th>
                <td>{report ? formatMoney(report.cash_expenses_total, currency) : ''}</td>
              </tr>
              <tr>
                <th>+ {t('cashier.till_z_cash_in')}</th>
                <td>{report ? formatMoney(report.cash_in_total, currency) : ''}</td>
              </tr>
              <tr>
                <th>− {t('cashier.till_z_cash_out')}</th>
                <td>{report ? formatMoney(report.cash_out_total, currency) : ''}</td>
              </tr>
              <tr className="till-z-total">
                <th>= {t('cashier.till_z_total')}</th>
                <td>{zExpected === null ? '' : formatMoney(zExpected, currency)}</td>
              </tr>
            </tbody>
          </table>
          {/* THE TOTAL ABOVE IS LIVE AND THIS LINE IS THE RECORD. The terms are recomputed from the
              ledger and the total is what is in the drawer now; a drawer that took cash after it was
              counted prints a total that has moved off the figure it was closed against. Printing
              only the live number would drop the record, and printing only the frozen one would
              leave the terms above unable to reach it. Both, and the post-close line below says
              what moved and when. */}
          {/* ALWAYS PRINTED WHEN THERE IS A CLOSED DRAWER. It used to appear only when money had
              moved after the close, and a figure that is conditional on being interesting is a
              figure whose absence the reader cannot tell from a zero. The number is now the frozen
              one - live total minus what moved after the count - so the line and the total above it
              differ by exactly the post-close movement, and say so. */}
          {atClose !== null ? (
            <p className="till-z-meta">
              {t('cashier.till_z_expected_at_close')}: {formatMoney(atClose, currency)}
            </p>
          ) : null}
          {drawer && !drawer.agrees ? (
            <p className="till-z-meta">
              {t('cashier.drawer_mismatch', {
                computed: drawer.computed,
                payload: drawer.expected,
              })}
            </p>
          ) : null}
          <p className="till-z-info">
            {t('cashier.card_sales')}: {report ? formatMoney(report.card_total, currency) : ''} (
            {t('cashier.till_z_not_in_drawer')})
          </p>
          {postClose.kind === 'moved' || postClose.kind === 'still' ? (
            // The section is the same section in both arms and the boundary marks it either way;
            // only the arm that asks for a review carries the weight. The kind travels as an
            // attribute because the stylesheet is the wrong place to decide which sentence this is.
            <p className="till-z-post-close" data-post-close={postClose.kind}>
              {t(
                postClose.kind === 'moved' ? 'cashier.post_close_alert' : 'cashier.post_close_none',
                postClose.params,
              )}
            </p>
          ) : null}
          <p className="till-z-seal" dir="ltr">
            {seal ? `#${seal.chain_seq} ${seal.row_hash}` : t('cashier.till_z_no_seal')}
          </p>
        </div>
      </CardContent>
    </Card>
  );
}

function Stat({
  label,
  value,
  rawValue,
  highlight = false,
  span = false,
  count,
}: {
  label: string;
  value: string;
  /** The line under the figure: how many movements the figure is made of, when it is a count. */
  count?: string;
  // THE NUMBER THE STRING WAS MADE FROM. Two tiles can show the same formatted amount and be two
  // facts about two periods; they can also be one amount collapsed into one string twice, which is
  // a defect. The capture gate can only tell those apart if the value travels beside its text.
  rawValue?: number | string;
  highlight?: boolean;
  /**
   * Fill the rest of the grid's last row.
   *
   * SEVEN TILES IN FOUR COLUMNS LEAVE ONE CELL EMPTY, and a bordered empty cell beside six bordered
   * figures reads as a tile that failed to load - the same impression a centred count gave on the
   * reports row. The count is seven at every width this grid is laid out at (two columns at the
   * narrowest, four above), so the remainder is one cell and the last tile takes two. It is stated
   * here rather than inferred so the next person adding an eighth tile sees the assumption fail
   * loudly: an eighth tile makes the count even and this span would open a new row.
   */
  span?: boolean;
}) {
  return (
    <div
      className={`min-h-[var(--tile-height)] min-w-0 rounded-[var(--radius-md)] border border-border p-3${span ? ' col-span-2' : ''}`}
    >
      {/* THE LABEL SLOT IS TWO LINES AT SIX ACROSS. Measured on the six-tile row: «مبيعات بطاقة صافي
          (اليوم، هذه النقطة)» wraps at 1440, and with a one-line slot it pushed its figure 18px below the
          five beside it - the same two-baseline defect the shift card's tiles were fixed for. Two lines
          reserved, every figure on one baseline, and a label that needs one line simply leaves the
          second empty in every tile. */}
      <div className="min-h-12 break-words text-xs text-ink-muted">{label}</div>
      {/* THE COUNT LINE IS RESERVED EVEN WHEN THERE IS NO COUNT. The shift card's tiles carry a «حركة»
          count under the figure and these did not, so the point card's tiles were 96px against the other
          two cards' 121 and the page ran three tile heights (seat 3, round 12). Same slot, same reserved
          height, so all three cards are one height - and a tile with no count still leaves the line. */}
      <div className="text-xs text-ink-faint">{count ?? ' '}</div>
      {/* 700 IS THE ONE LINE A SCREEN EXISTS TO MAKE YOU READ, and on the cashier screen that
          line is the expected cash: the drawer is counted against it. It was written as a bold
          class and nothing else, so the weight gate counted a fourth voice on the page - 400, 500,
          600 and this - and a fourth voice means none of the four is the one that matters. Marked
          as the shout, which is what it is, and the gate reads one marked line instead of an
          unlabelled extra weight. */}
      <div
        data-shout={highlight ? '' : undefined}
        data-value={rawValue === undefined ? undefined : String(rawValue)}
        // THE FIGURE IS THE SAME SIZE AS THE FIGURES ON THE OTHER TWO CARDS. At text-sm the point card's
        // value band measured 15px where the shift and branch tiles measured 19px, so the identical string
        // «500.00 ج.م» came out 64x15 on one card and 83x19 on the others and the three cards read as three
        // typographic systems (seat 3, round 12). Same band, same weight, same height.
        className={`tabular-nums text-lg font-semibold ${highlight ? 'font-bold text-primary-700' : 'text-ink'}`}
      >
        {value}
      </div>
    </div>
  );
}

export function TillZBadge({ sessionTillId }: { sessionTillId: string | null }) {
  return sessionTillId ? (
    <Badge tone="primary">{t('cashier.till_bound')}</Badge>
  ) : (
    <Badge tone="warning">{t('cashier.till_unbound')}</Badge>
  );
}
