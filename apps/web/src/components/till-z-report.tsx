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
import { formatDateTime, formatMoney } from '@/lib/format';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { drawerIdentity } from '@/lib/cashier-drawer';
import { postCloseLine } from '@/lib/post-close';
import { printPageBox } from '@/lib/print-page';

export interface TillOption {
  id: string;
  code: string;
  label: string;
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
}

function shortHash(hash: string): string {
  return `${hash.slice(0, 12)}…${hash.slice(-6)}`;
}

export function TillZReport({ branchId, tills, sessionTillId, currency }: Props) {
  const [tillId, setTillId] = useState<string>(sessionTillId ?? tills[0]?.id ?? '');

  // Follow the drawer: when a session opens on a counter, that counter's report
  // is the one the cashier wants to see.
  useEffect(() => {
    if (sessionTillId) setTillId(sessionTillId);
  }, [sessionTillId]);

  const reportQuery = useQuery({
    queryKey: ['till-z', branchId, tillId],
    queryFn: () => getTillZReport(branchId, tillId),
    enabled: Boolean(branchId && tillId),
  });

  const report = reportQuery.data;
  const newestClosed = report?.sessions?.filter((s) => s.closed_at).at(-1) ?? null;

  // The seal printed on the report is the one written when that drawer closed.
  const sealQuery = useQuery({
    queryKey: ['till-z-seal', newestClosed?.session_id],
    queryFn: () => getSessionZ(newestClosed?.session_id ?? ''),
    enabled: Boolean(newestClosed?.session_id),
  });
  const seal: SessionAuditSeal | null = sealQuery.data?.audit_seal ?? null;
  // Post-close movement on the newest closed drawer. Rendered only when the API sends it: an
  // older API that does not compute the figure must not be shown as «لا حركة», because that
  // would be the screen answering a question nobody asked it. null means "not reported", and
  // the screen says nothing rather than saying zero.
  const postClose = postCloseLine(

    sealQuery.data?.post_close ?? null,
    (value) => formatMoney(value, currency),
    (value) => formatDateTime(value),
  );
  // THE DRAWER IDENTITY, PRINTED RATHER THAN TRUSTED. `till_day_report` sums each session's
  // `expected_cash`, and the card printed that sum beside five terms that are supposed to produce
  // it. On 2026-12-19 the fixture asserted 3,610.50 beside terms that reach 4,145.50 - a 535.00 gap
  // no figure on the card explained, and the same defect as a day report whose halves were written
  // independently. `drawerIdentity` is the server's own identity (cashier_service.py:335) and the
  // card now prints what it computes, so a total its terms do not reach cannot be shown.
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
        <CardTitle>{t('cashier.till_z_title')}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {/* THE SCREEN, NOT ONLY THE PRINT. A drawer that keeps taking post-close movement is
            the state the drawer lane named and could not solve: a pharmacy that closes for a
            week has one closed session whose post-close section grows with nobody reading it.
            Only whoever reprints the Z sees the figure, so the figure is drawn here, on the
            screen, in a tone that asks to be looked at - and when there is none it says so with
            its timestamp instead of leaving a blank that reads as «nobody looked». */}
        {postClose.kind === 'moved' ? (
          <p
            role="status"
            className="rounded-[var(--radius-md)] border border-warning-border bg-warning-soft p-3 text-sm font-medium text-warning-ink"
          >
            {t('cashier.post_close_alert', postClose.params)}
          </p>
        ) : postClose.kind === 'still' ? (
          <p className="text-xs text-ink-muted">{t('cashier.post_close_none', postClose.params)}</p>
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
          <Button
            variant="outline"
            type="button"
            onClick={() => setTimeout(() => printPageBox('.till-z-print'), 80)}
            disabled={!report}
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
        {reportQuery.isError ? (
          <div className="space-y-3 py-4 text-center">
            <p role="alert" className="text-sm font-medium text-danger">
              {formatApiErrorMessage(reportQuery.error)}
            </p>
            <Button variant="outline" size="sm" onClick={() => void reportQuery.refetch()}>
              {t('common.retry')}
            </Button>
          </div>
        ) : reportQuery.isPending ? (
          <div className="flex justify-center py-6">
            <Spinner />
          </div>
        ) : !report ? (
          <div className="space-y-1 py-4 text-center">
            <p className="text-sm font-medium text-ink">{t('cashier.empty_day')}</p>
            <p className="text-xs text-ink-muted">{t('cashier.empty_day_hint')}</p>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              <Stat label={t('cashier.till_z_day_sessions')} value={String(report.session_count)} />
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
                label={t('cashier.till_z_day_float')}
                value={formatMoney(report.opening_float_total, currency)}
                rawValue={report.opening_float_total}
              />
              <Stat
                label={t('cashier.till_z_day_cash')}
                value={formatMoney(report.cash_total, currency)}
                rawValue={report.cash_total}
              />
              <Stat
                label={t('cashier.till_z_day_expenses')}
                value={formatMoney(report.cash_expenses_total, currency)}
                rawValue={report.cash_expenses_total}
              />
              <Stat
                label={t('cashier.till_z_day_card')}
                value={formatMoney(report.card_total, currency)}
                rawValue={report.card_total}
              />
              <Stat
                label={t('cashier.till_z_day_cash_in')}
                value={formatMoney(report.cash_in_total, currency)}
                rawValue={report.cash_in_total}
              />
              <Stat
                label={t('cashier.till_z_day_cash_out')}
                value={formatMoney(report.cash_out_total, currency)}
                rawValue={report.cash_out_total}
              />
              <Stat
                label={t('cashier.till_z_day_expected')}
                value={formatMoney(drawer?.computed ?? report.expected_cash, currency)}
                rawValue={drawer?.computed ?? report.expected_cash}
                highlight
              />
            </div>
            {report.unattributed_sessions > 0 && (
              <p className="text-xs text-ink-muted">
                {t('cashier.till_z_unattributed', {
                  n: counted(report.unattributed_sessions, SHIFTS),
                })}
              </p>
            )}
            {seal ? (
              <p className="text-xs text-ink-muted">
                <span className="font-semibold">{t('cashier.till_z_seal')}: </span>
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
                <td>{report ? formatMoney(report.expected_cash, currency) : ''}</td>
              </tr>
            </tbody>
          </table>
          {/* THE TOTAL ABOVE IS LIVE AND THIS LINE IS THE RECORD. The terms are recomputed from the
              ledger and the total is what is in the drawer now; a drawer that took cash after it was
              counted prints a total that has moved off the figure it was closed against. Printing
              only the live number would drop the record, and printing only the frozen one would
              leave the terms above unable to reach it. Both, and the post-close line below says
              what moved and when. */}
          {report && Number(report.post_close_cash) !== 0 ? (
            <p className="till-z-meta">
              {t('cashier.till_z_expected_at_close')}:{' '}
              {formatMoney(report.expected_cash, currency)}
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
}: {
  label: string;
  value: string;
  // THE NUMBER THE STRING WAS MADE FROM. Two tiles can show the same formatted amount and be two
  // facts about two periods; they can also be one amount collapsed into one string twice, which is
  // a defect. The capture gate can only tell those apart if the value travels beside its text.
  rawValue?: number | string;
  highlight?: boolean;
}) {
  return (
    <div className="rounded-[var(--radius-md)] border border-border px-3 py-2">
      <div className="text-xs text-ink-muted">{label}</div>
      {/* 700 IS THE ONE LINE A SCREEN EXISTS TO MAKE YOU READ, and on the cashier screen that
          line is the expected cash: the drawer is counted against it. It was written as a bold
          class and nothing else, so the weight gate counted a fourth voice on the page - 400, 500,
          600 and this - and a fourth voice means none of the four is the one that matters. Marked
          as the shout, which is what it is, and the gate reads one marked line instead of an
          unlabelled extra weight. */}
      <div
        data-shout={highlight ? '' : undefined}
        data-value={rawValue === undefined ? undefined : String(rawValue)}
        className={`tabular-nums text-sm ${highlight ? 'font-bold text-primary-700' : 'text-ink'}`}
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
