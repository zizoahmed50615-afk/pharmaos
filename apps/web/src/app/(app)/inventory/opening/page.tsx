'use client';

/**
 * Opening balances (الأرصدة الافتتاحية).
 *
 * The owner's rule (accepted 2026-12-14 23:50 EET): a draft until somebody approves
 * it, then locked. This screen exists because the rule is only real if a person can
 * see it and act on it: a branch whose draft nobody approved says so, says who can
 * approve it, and the reversal of an approved balance is one button and a reason
 * here - not an API call nobody makes.
 *
 * FIVE SIDES (plan 5.14, migration 20261230000900). The API returns five sides and
 * this screen drew every one that was not a customer as "supplier account". They are
 * two kinds of fact and they are drawn as two sections:
 *
 *   حساب العملاء والموردين  a party with a balance: approving it posts opening entries
 *                            to that party's ledger, and the lines come from the cutover
 *                            file - one per party - because a balance owed by fifty
 *                            customers is fifty facts, not one.
 *   أرقام الفرع              cash, stock and capital: ONE figure each, the branch's own,
 *                            recorded as operational data and not posted - and entered
 *                            here, because a pharmacy with no import file still has a
 *                            safe, a shelf and a capital.
 *
 * THE SUMMARY COMES FIRST and carries every figure, drafts included, with the state in
 * the next column: the numbers a person needs in order to decide what to approve are the
 * numbers themselves. Capital is the total row, with the four terms and their signs on
 * one line when all four are signed, because the identity is the one relationship this
 * screen exists to make visible.
 *
 * MONEY IS PRINTED WITHOUT ITS SYMBOL AND THE CURRENCY IS STATED ONCE. `formatMoney`
 * puts the symbol after the amount in an isolated run, and the same value still came out
 * with the symbol on the other side in one place and this one in another - a flip a
 * reader sees and a code review does not. `formatAmount` plus one stated currency removes
 * the class: every figure on the page is a bare number in a tabular, end-aligned run, so
 * the decimals line up in the summary and in the stock comparison.
 *
 * The copy for each state comes from lib/opening-balance.ts, which is where the
 * "a draft never renders as a balance" rule is tested.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState, type FormEvent } from 'react';

import {
  approveOpening,
  getOpeningState,
  listInventoryBranches,
  reverseOpening,
  saveOpeningDraft,
  type OpeningSideName,
  type OpeningSideState,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { currencySymbol, formatAmount, formatDateTimeAbsolute } from '@/lib/format';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import {
  OPENING_CAPITAL_TERMS,
  OPENING_OPERATIONAL_SIDES,
  OPENING_PARTY_SIDES,
  describeOpeningSide,
  hasUnapprovedDraft,
  isZeroAmount,
  openingCapitalFigure,
  openingSideFamily,
  openingSummaryFigure,
  type OpeningCapitalFigure,
  type OpeningCopy,
  type OpeningSummaryFigure,
  type OpeningState,
} from '@/lib/opening-balance';
import { toast } from '@/lib/toast-store';
import { useSelectedBranch } from '@/lib/use-selected-branch';
import { BranchReadFailed } from '@/components/branch-read-failed';
import {
  Badge,
  Button,
  Card,
  CardContent,
  ConfirmDialog,
  DayFirstDateInput,
  Input,
  Label,
  Ltr,
  Modal,
  Select,
  Spinner,
  EmptyState,
  toDayFirstDisplay,
} from '@pharmaos/ui';

const onErr = (e: unknown) => toast.error(formatApiErrorMessage(e));

/** The order the plan names the five sides in, so a side the API adds later still lands last. */
const SIDE_ORDER: readonly OpeningSideName[] = [
  ...OPENING_PARTY_SIDES,
  ...OPENING_OPERATIONAL_SIDES,
];

/**
 * The four terms of the capital identity. THE DEFINITION IS IN lib/opening-balance.ts, beside the
 * function that decides whether capital may be recorded, so the arithmetic and the permission cannot
 * drift apart; this is the screen's name for the same array.
 */
const CAPITAL_TERMS = OPENING_CAPITAL_TERMS;

/** A figure a person types: digits, at most two decimals, no thousands separator, not zero. */
const AMOUNT_RE = /^\d{1,12}(\.\d{1,2})?$/;

/**
 * The digits of a typed figure, whatever separators came with it. `1,200.00` and `1200.00` are the
 * same amount, and a field that shows the figure the page prints has to accept it back.
 */
function stripGrouping(text: string): string {
  return text.replace(/[\s,'\u066C\u00A0]/g, '');
}

export default function OpeningBalancesPage() {
  const canApprove = useAuth((s) => s.hasPermission('inventory.opening_approve'));
  const canAdjust = useAuth((s) => s.hasPermission('inventory.adjust'));
  const qc = useQueryClient();

  const branchesQuery = useQuery({
    queryKey: ['inventory-branches'],
    queryFn: listInventoryBranches,
  });
  const branches = branchesQuery.data ?? [];
  const { branchId, selectBranch } = useSelectedBranch(branches);
  const currencyCode = branches.find((b) => b.id === branchId)?.currency_code ?? 'EGP';

  const stateQuery = useQuery({
    queryKey: ['opening-balances', branchId],
    queryFn: () => getOpeningState(branchId),
    enabled: Boolean(branchId),
  });
  const sides = stateQuery.data?.sides ?? [];
  const ordered = [...sides].sort(
    (a, b) => SIDE_ORDER.indexOf(a.side) - SIDE_ORDER.indexOf(b.side),
  );
  const partySides = ordered.filter((side) => openingSideFamily(side.side) === 'party');
  const operationalSides = ordered.filter((side) => openingSideFamily(side.side) === 'operational');

  const [approveFor, setApproveFor] = useState<OpeningSideState | null>(null);
  const [reverseFor, setReverseFor] = useState<OpeningSideState | null>(null);
  const [reason, setReason] = useState('');

  const refresh = () => void qc.invalidateQueries({ queryKey: ['opening-balances', branchId] });

  const approveMutation = useMutation({
    mutationFn: (id: string) => approveOpening(id),
    onSuccess: () => {
      toast.success(t('opening.approved_done'));
      setApproveFor(null);
      refresh();
    },
    // no toast: the dialog renders the refusal, and the dialog is what the person is looking at
  });

  const reverseMutation = useMutation({
    mutationFn: (input: { id: string; reason: string }) => reverseOpening(input.id, input.reason),
    onSuccess: () => {
      toast.success(t('opening.reversed_done'));
      setReverseFor(null);
      setReason('');
      refresh();
    },
    onError: onErr,
  });

  // ONE ACTION, TWO CALLS, NO TYPING: the derived figure is saved as a draft and approved in the
  // same gesture. The service refuses a capital draft that disagrees with the identity, so the only
  // figure this can submit is the one the server itself computed - and if the approval is refused
  // the draft is still there to see, which is why a failure refreshes instead of hiding.
  const recordCapital = useMutation({
    mutationFn: async (side: OpeningSideState) => {
      const derived = side.operational_total;
      // `?.switch_date` is `string | null | undefined` and a null switch date is the same answer as
      // no side at all: there is no day to record the figure against. The guard says all three out
      // loud because tsc refuses the call otherwise, and it is right to - `switch_date` is a date.
      const switchDate = ordered.find((candidate) => candidate.switch_date !== null)?.switch_date;
      if (derived === null || switchDate === undefined || switchDate === null) {
        throw new Error(t('opening.capital_no_derived'));
      }
      const draft = await saveOpeningDraft({
        branch_id: branchId,
        side: 'capital',
        switch_date: switchDate,
        currency_code: currencyCode,
        note: null,
        lines: [{ party_id: null, amount: derived }],
      });
      if (draft.id === null) throw new Error(t('opening.capital_no_derived'));
      return approveOpening(draft.id);
    },
    onSuccess: () => {
      toast.success(t('opening.capital_recorded'));
      refresh();
    },
    onError: (error) => {
      onErr(error);
      refresh();
    },
  });

  // CAPITAL IS THE ONE FIGURE NOBODY TYPES, SO THE SCREEN MUST NOT OFFER A HALF-BUILT ONE. The
  // identity sums the APPROVED rows of the other four sides, which means that while any of them is
  // still a draft the sum is partial - 161,150.00 instead of 124,600.00 on the owner's own figures -
  // and a partial sum is not a capital figure anybody should sign. The card is told which sides it
  // is waiting for, and shows no number until the list is empty.
  const capitalState = openingCapitalFigure(
    ordered.find((candidate) => candidate.side === 'capital'),
    ordered,
  );
  // NOTHING RECORDED: no side has a figure of its own, so the screen's first job is to ask for one.
  const nothingRecorded = ordered.every(
    (candidate) => candidate.state === 'none' || candidate.state === 'reversed',
  );
  const screenStatus: { tone: 'warning' | 'primary' | 'success' | 'neutral'; label: string } =
    hasUnapprovedDraft(ordered)
      ? { tone: 'warning', label: t('opening.draft_badge') }
      : capitalState.kind === 'derived'
        ? { tone: 'primary', label: t('opening.status_ready_to_record') }
        : capitalState.kind === 'recorded'
          ? { tone: 'success', label: t('opening.status_recorded') }
          : { tone: 'neutral', label: t('opening.status_not_started') };
  const capitalRule: CapitalRule = {
    state: capitalState,
    switchDate: ordered.find((side) => side.switch_date !== null)?.switch_date ?? null,
    onRecord: (side) => recordCapital.mutate(side),
    recording: recordCapital.isPending,
  };

  if (branchesQuery.isError) {
    // A FAILED READ IS NOT AN EMPTY LIST. Without this the screen rendered as a branch screen
    // with no branch: the branch field empty and the list below it empty, both true of a
    // pharmacy whose branch read did not answer. Only a successful empty read may say that.
    return (
      <BranchReadFailed
        error={branchesQuery.error}
        onRetry={() => void branchesQuery.refetch()}
        title={t('opening.title')}
      />
    );
  }
  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-col items-start gap-1 sm:flex-row sm:items-center sm:gap-2">
          <h1 className="text-3xl font-bold text-ink">{t('opening.title')}</h1>
          {/* ONE CHIP, ALWAYS. It said "awaiting approval" only while a draft existed, so the counted
            state - four sides approved and capital waiting to be recorded - carried no chip at all and
            a reader could not tell whether that was the next step or a stuck screen. The chip now names
            the state the screen is in, in all four. */}
          <span className="whitespace-nowrap">
            {/* data-opening-status is the pill the surface gate measures against the card it sits on. */}
            <Badge tone={screenStatus.tone} data-opening-status>
              {screenStatus.label}
            </Badge>
          </span>
        </div>
        <div className="flex items-center gap-2">
          <Label htmlFor="opening-branch" className="text-xs">
            {t('inventory.branch')}
          </Label>
          <Select
            id="opening-branch"
            value={branchId}
            onChange={(e) => selectBranch(e.target.value)}
            aria-label={t('inventory.branch')}
          >
            {branches.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </Select>
        </div>
      </div>

      <p className="max-w-prose text-sm leading-6 text-ink-muted">{t('opening.intro')}</p>

      {stateQuery.isLoading ? (
        <Spinner />
      ) : sides.length === 0 ? (
        // AN EMPTY READ IS A STATE, NOT A BLANK SPACE. The page drew nothing at all when the read
        // answered with no sides, which reads as a screen that has not loaded rather than one that
        // has nothing to show. It names the branch and what would put something here.
        <EmptyState title={t('opening.empty')} description={t('opening.empty_desc')} />
      ) : (
        <div className="space-y-8">
          {/* ITEM 5, THE OTHER HALF: WHAT IS THERE TO DO COMES FIRST WHEN THERE IS EVERYTHING TO DO.
            With nothing recorded, the first screen was the summary - five rows of nothing on a phone,
            with the only two inputs a person can type into a full screen below it. In that state the
            operational section (cash and stock, the two figures somebody states) goes above the
            summary; as soon as anything is recorded the overview is back on top, because then the
            overview is the answer to "where am I". */}
          {!nothingRecorded && <OpeningSummary sides={ordered} currencyCode={currencyCode} />}
          {nothingRecorded && (
            <OpeningSection
              title={t('opening.section_operational')}
              description={t('opening.section_operational_desc')}
              sides={operationalSides}
              canApprove={canApprove}
              canAdjust={canAdjust}
              capital={capitalRule}
              branchId={branchId}
              currencyCode={currencyCode}
              onApprove={setApproveFor}
              onReverse={(side) => {
                setReason('');
                setReverseFor(side);
              }}
              onSaved={refresh}
            />
          )}
          {nothingRecorded && <OpeningSummary sides={ordered} currencyCode={currencyCode} />}
          <OpeningSection
            title={t('opening.section_parties')}
            description={t('opening.section_parties_desc')}
            note={t('opening.parties_source')}
            sides={partySides}
            canApprove={canApprove}
            canAdjust={false}
            capital={capitalRule}
            branchId={branchId}
            currencyCode={currencyCode}
            onApprove={setApproveFor}
            onReverse={(side) => {
              setReason('');
              setReverseFor(side);
            }}
            onSaved={refresh}
          />
          {/* ONE RENDER OF EACH SECTION: the operational one above already took this slot when there
            is nothing recorded. */}
          {!nothingRecorded && (
            <OpeningSection
              title={t('opening.section_operational')}
              description={t('opening.section_operational_desc')}
              sides={operationalSides}
              canApprove={canApprove}
              canAdjust={canAdjust}
              capital={capitalRule}
              branchId={branchId}
              currencyCode={currencyCode}
              onApprove={setApproveFor}
              onReverse={(side) => {
                setReason('');
                setReverseFor(side);
              }}
              onSaved={refresh}
            />
          )}
        </div>
      )}

      <ConfirmDialog
        data-dialog-opening-approve
        open={approveFor !== null}
        onClose={() => setApproveFor(null)}
        onConfirm={() => approveFor && approveMutation.mutate(approveFor.id ?? '')}
        title={t('opening.approve_confirm_title')}
        message={t('opening.approve_confirm')}
        confirmLabel={t('opening.approve')}
        cancelLabel={t('common.cancel')}
        pending={approveMutation.isPending}
        danger={false}
        // A REFUSED APPROVAL IS THE DIALOG'S ANSWER, NOT A TOAST'S. The panel stays open with the
        // server's sentence in it, which is the state the round-4 frame showed as "a dialog that
        // stays open while a corner says «بيانات غير صالحة»".
        error={approveMutation.error ? formatApiErrorMessage(approveMutation.error) : null}
        // AND THE PRIMARY STOPS OFFERING THE ACTION THAT JUST FAILED. While the refusal is on screen the
        // fix is on the page behind this dialog, so the primary becomes the way back to it rather than a
        // second press of the same button (see ConfirmDialog's errorPrimaryLabel).
        errorPrimaryLabel={approveMutation.error ? t('opening.fix_figure') : undefined}
      />

      <Modal
        data-dialog-opening-reverse
        open={reverseFor !== null}
        onClose={() => setReverseFor(null)}
        title={t('opening.reverse')}
      >
        <div className="space-y-3">
          <p className="text-sm text-ink-muted">{t('opening.reverse_hint')}</p>
          <div className="space-y-1">
            <Label htmlFor="opening-reverse-reason">{t('opening.reverse_reason')}</Label>
            <Input
              id="opening-reverse-reason"
              aria-label={t('opening.reverse_reason')}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              autoFocus
            />
          </div>
          {/* THE REVERSE DIALOG'S ACTION BAR IS DECLARED. check:dialog-reach finds a dialog's controls by
            the [data-dialog-actions] bar; this form's two buttons sat in a bare div, so the check refused
            to score them ("no [data-dialog-actions] bar, and the panel has controls") rather than guessing
            which div was the bar. Same element, now saying what it is. */}
          <div data-dialog-actions className="flex justify-end gap-2 border-t border-border pt-4">
            <Button type="button" variant="outline" onClick={() => setReverseFor(null)}>
              {t('common.cancel')}
            </Button>
            <Button
              type="button"
              variant="danger"
              disabled={reason.trim() === '' || reverseMutation.isPending}
              onClick={() =>
                reverseFor &&
                reverseMutation.mutate({ id: reverseFor.id ?? '', reason: reason.trim() })
              }
            >
              {t('opening.reverse_submit')}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

/** One figure, printed the one way this screen prints figures: bare, tabular, no symbol. */
function Amount({
  value,
  size = 'body',
  align = 'end',
  tone = 'ink',
}: {
  value: string;
  size?: 'hero' | 'body' | 'small';
  align?: 'start' | 'end';
  tone?: 'ink' | 'muted' | 'claim';
}) {
  const colour =
    tone === 'claim' ? 'text-warning-ink' : tone === 'muted' ? 'text-ink-muted' : 'text-ink';
  const scale =
    size === 'hero' ? 'text-2xl font-semibold' : size === 'small' ? 'text-xs' : 'text-sm';
  return (
    <Ltr
      className={[
        'block w-full tabular-nums',
        align === 'start' ? 'text-start' : 'text-end',
        scale,
        colour,
      ].join(' ')}
    >
      {formatAmount(value)}
    </Ltr>
  );
}

/** What the capital rule needs to know, handed to the one card that applies it. */
type CapitalRule = {
  /**
   * THE ONE ANSWER TO "WHAT STATE IS CAPITAL IN": waiting on a term, derived and unrecorded, or
   * recorded. It replaces a `complete` boolean that could not tell the last two apart, which is how
   * the counted state came to show a "waiting on the four sides" sentence about four approved sides.
   */
  state: OpeningCapitalFigure;
  /** The branch's switch day, which a capital row has to carry when it is recorded. */
  switchDate: string | null;
  onRecord: (side: OpeningSideState) => void;
  recording: boolean;
};

/**
 * THE FIVE FIGURES, ONCE, BEFORE THE CARDS.
 *
 * Column headers, every figure printed - drafts included, with the state in the next column - and
 * capital as the total row. When all four terms are signed the identity is written out with its
 * signs, because a reader who can check the arithmetic trusts the number; when one of them is still
 * a draft the line says so instead of adding a claim to a fact.
 *
 * ONE GRID FOR THE HEADER AND THE ROWS. The columns are a template rather than three flex children
 * with fixed widths, because the header's «الرقم» sat 106px off the values it labels and a flex row
 * is free to disagree with itself; a grid cannot. On a phone the amount takes only the width it
 * needs and the state moves under the item name, which is where the name had three lines and the
 * amount column held 60px nobody used.
 */
function OpeningSummary({
  sides,
  currencyCode,
}: {
  sides: OpeningSideState[];
  currencyCode: string;
}) {
  // Built with a loop rather than `new Map(pairs)`: the tuple inference there depends on the
  // contextual type reaching a callback, and a build that refuses a test file has taught this lane
  // not to lean on inference it cannot run.
  const bySide = new Map<OpeningSideName, OpeningSideState>();
  for (const side of sides) bySide.set(side.side, side);
  const switchDate = sides.find((side) => side.switch_date !== null)?.switch_date ?? null;
  const terms = CAPITAL_TERMS.map((term) => ({
    sign: term.sign,
    state: bySide.get(term.side),
  })).filter((term): term is { sign: string; state: OpeningSideState } => term.state !== undefined);
  // A COLUMN HEADER OVER A COLUMN OF NOTHING IS A PROMISE THE TABLE DOES NOT KEEP. The resting state
  // printed «الرقم» above five rows that carry no figure; the header is drawn only when some row has
  // one, which is the same condition the rows already test.
  const anyFigure = SIDE_ORDER.filter((name) => name !== 'capital').some((name) => {
    const side = bySide.get(name);
    return side !== undefined && openingSummaryFigure(side).kind !== 'none';
  });
  const capital = bySide.get('capital');
  const capitalState = openingCapitalFigure(capital, sides);
  const capitalCopy =
    capital === undefined ? null : describeOpeningSide(capital, { canApprove: false });
  return (
    // data-opening-card is the surface the surface gate measures against the page ground.
    <Card data-opening-card>
      <CardContent className="space-y-2">
        <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <h2 className="text-xl font-semibold text-ink">{t('opening.summary_title')}</h2>
          <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 text-xs text-ink-muted">
            {switchDate !== null && (
              <p>
                {t('opening.switch_date')}: <Ltr>{toDayFirstDisplay(switchDate)}</Ltr>
              </p>
            )}
            <p>{t('opening.currency_note', { code: currencySymbol(currencyCode) })}</p>
          </div>
        </div>
        <p className="max-w-prose text-xs leading-6 text-ink-muted">
          {t('opening.summary_identity')}
        </p>

        {/* THE COLUMN HEADINGS BELONG TO THE TABLE, so they go with it: a header row over one sentence
          labels a table that is not there. */}
        {!(!anyFigure && capitalState.kind === 'waiting') && (
          <div className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 border-b border-border pb-1 text-xs text-ink-muted sm:grid-cols-[minmax(0,1fr)_6rem_8rem]">
            <span className="col-start-1 row-start-1">{t('opening.summary_col_item')}</span>
            <span className="hidden sm:col-start-2 sm:row-start-1 sm:block sm:text-center">
              {t('opening.summary_col_state')}
            </span>
            {anyFigure && (
              <span className="col-start-2 row-start-1 text-end sm:col-start-3">
                {t('opening.summary_col_amount')}
              </span>
            )}
          </div>
        )}

        {/* ITEM 5, THE HALF THAT IS A COLLAPSE: five rows of «غير مسجل» is a screen of nothing. When no
          side carries a figure yet, the table says so once and leaves the first screen to the thing a
          person came to do. The five rows return the moment one of them has a number. */}
        {!anyFigure && capitalState.kind === 'waiting' ? (
          <p className="max-w-prose rounded-[var(--radius-md)] border border-border px-3 py-3 text-sm leading-6 text-ink-muted">
            {t('opening.empty')}
          </p>
        ) : (
          <dl className="max-w-3xl divide-y divide-border">
            {SIDE_ORDER.filter((name) => name !== 'capital').map((name) => {
              const side = bySide.get(name);
              if (side === undefined) return null;
              const copy = describeOpeningSide(side, { canApprove: false });
              const figure = openingSummaryFigure(side);
              return (
                <div
                  key={name}
                  // ITEM 13, THE 390 ROW: the state chip sat on a SECOND line under the item name, so
                  // every row was two lines tall and its figure was orphaned on the first one. On a
                  // phone the row is one line - name, its chip beside it, figure at the end of that
                  // same line - and from sm up it goes back to the three columns the desktop reads.
                  className="flex items-center justify-between gap-x-3 py-2 sm:grid sm:grid-cols-[minmax(0,1fr)_6rem_8rem] sm:gap-y-1"
                >
                  <dt className="flex min-w-0 items-center gap-2 text-sm text-ink sm:col-start-1 sm:row-start-1 sm:block">
                    <OpeningSideHeading side={name} />
                    <span className="sm:hidden">
                      <Badge tone={copy.badgeTone}>{stateBadgeLabel(side.state)}</Badge>
                    </span>
                  </dt>
                  <dd className="hidden sm:col-start-2 sm:row-start-1 sm:block sm:justify-self-center">
                    <Badge tone={copy.badgeTone}>{stateBadgeLabel(side.state)}</Badge>
                  </dd>
                  <dd className="shrink-0 text-end sm:col-start-3 sm:justify-self-end">
                    {figure.kind === 'amount' && <Amount value={figure.amount} align="end" />}
                    {figure.kind === 'claim' && (
                      <Amount value={figure.amount} tone="claim" align="end" />
                    )}
                  </dd>
                </div>
              );
            })}

            {capital !== undefined && (
              // THE TOTAL ROW HAS THE SHAPE THE OTHER ROWS HAVE: name and chip on one line, the
              // figure at the end of that same line, three columns from sm up. It was the one row that
              // stacked, and it is the row whose number matters most.
              <div className="flex items-center justify-between gap-x-3 border-t-2 border-border pt-2 sm:grid sm:grid-cols-[minmax(0,1fr)_6rem_8rem] sm:gap-y-1">
                <dt className="flex min-w-0 items-center gap-2 text-sm font-semibold text-ink sm:col-start-1 sm:row-start-1 sm:block">
                  <OpeningSideHeading side="capital" />
                  <span className="sm:hidden">
                    {capitalCopy !== null && (
                      <Badge tone={capitalCopy.badgeTone}>{stateBadgeLabel(capital.state)}</Badge>
                    )}
                  </span>
                </dt>
                <dd className="hidden sm:col-start-2 sm:row-start-1 sm:block sm:justify-self-center">
                  {capitalCopy !== null && (
                    <Badge tone={capitalCopy.badgeTone}>{stateBadgeLabel(capital.state)}</Badge>
                  )}
                </dd>
                <dd className="shrink-0 text-end sm:col-start-3 sm:justify-self-end">
                  {capitalState.kind === 'recorded' && (
                    <Amount
                      value={capitalState.amount}
                      tone={capitalState.state === 'draft' ? 'claim' : 'ink'}
                      align="end"
                    />
                  )}
                  {capitalState.kind === 'derived' && (
                    // THE DERIVED SUM, ON THE SAME LINE AS ITS LABEL AND CHIP. The caption that says
                    // where the number comes from is printed once, in the identity line under the
                    // table, rather than twice - and never as a second line inside the row, which made
                    // the total the only row that was three lines tall.
                    <Amount value={capitalState.amount} tone="ink" align="end" />
                  )}
                </dd>
              </div>
            )}
          </dl>
        )}

        {capitalState.kind !== 'waiting' ? (
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-muted">
            {terms.map((term) => (
              <Ltr key={term.state.side} className="whitespace-nowrap tabular-nums">
                {term.sign} {formatAmount(openingTermAmount(term.state))}
              </Ltr>
            ))}
            {/* THE SUM AND ITS RESULT WRAP AS ONE RUN. At 390 the line broke between «=» and the
              number, so the equation began with an equals sign and its answer sat on the next line -
              a sum separated from its result is not an equation. One inline group, so the break can
              only happen before it. */}
            <span className="inline-flex items-baseline gap-x-2 whitespace-nowrap">
              <span>=</span>
              <Ltr className="font-medium tabular-nums text-ink">
                {formatAmount(capitalState.amount)}
              </Ltr>
            </span>
            {capitalState.kind === 'derived' && (
              <span className="text-ink-muted">{t('opening.capital_computed')}</span>
            )}
          </p>
        ) : (
          <p className="max-w-prose text-xs leading-6 text-ink-muted">
            {t('opening.capital_breakdown_pending')}
          </p>
        )}
      </CardContent>
    </Card>
  );
}

/** The figure a term contributes: the signed amount when it is signed, otherwise nothing to add. */
function openingTermAmount(side: OpeningSideState): string {
  const figure = openingSummaryFigure(side);
  return figure.kind === 'none' ? '0.00' : figure.amount;
}

/** One of the two families, with the sentence that says what makes its figures the same kind of fact. */
function OpeningSection({
  title,
  description,
  note,
  sides,
  canApprove,
  canAdjust,
  capital,
  branchId,
  currencyCode,
  onApprove,
  onReverse,
  onSaved,
}: {
  title: string;
  description: string;
  note?: string;
  sides: OpeningSideState[];
  canApprove: boolean;
  canAdjust: boolean;
  capital: CapitalRule;
  branchId: string;
  currencyCode: string;
  onApprove: (side: OpeningSideState) => void;
  onReverse: (side: OpeningSideState) => void;
  onSaved: () => void;
}) {
  if (sides.length === 0) return null;
  return (
    <section className="space-y-3">
      <div className="space-y-1">
        <h2 className="text-xl font-semibold text-ink">{title}</h2>
        <p className="max-w-prose text-sm leading-6 text-ink-muted">{description}</p>
        {note !== undefined && (
          <p className="max-w-prose text-xs leading-6 text-ink-muted">{note}</p>
        )}
      </div>
      <div className="space-y-3">
        {sides.map((side) => (
          <OpeningSideCard
            key={side.side}
            side={side}
            copy={describeOpeningSide(side, { canApprove })}
            canAdjust={canAdjust}
            capital={capital}
            branchId={branchId}
            currencyCode={currencyCode}
            onApprove={() => onApprove(side)}
            onReverse={() => onReverse(side)}
            onSaved={onSaved}
          />
        ))}
      </div>
    </section>
  );
}

/** The side's own name, as a string. A switch, not a template: every label is a literal. */
function sideLabel(side: OpeningSideName): string {
  switch (side) {
    case 'customer':
      return t('opening.side_customer');
    case 'supplier':
      return t('opening.side_supplier');
    case 'cash':
      return t('opening.side_cash');
    case 'stock':
      return t('opening.side_stock');
    case 'capital':
      return t('opening.side_capital');
  }
}

/**
 * THE SAME SWITCH THE SIDE NAMES ALREADY USE, FOR THE SAME REASON. `describeOpeningSide` hands back key
 * names computed from the state, so `t(copy.shortKey)` is a call site no reader can check against the
 * dictionary: check:token-params cannot see which key it names and refuses it as unreadable. A switch of
 * literal keys is a call site the gate reads, so every key here is proved to exist. The literals mirror
 * SHORT_KEYS and SIDE_DETAIL_KEYS in lib/opening-balance.ts - that file stays the source of the mapping,
 * and these four functions are where the keys meet the dictionary.
 */
function stateBadgeLabel(state: OpeningState): string {
  switch (state) {
    case 'none':
      return t('opening.short_none');
    case 'draft':
      return t('opening.short_draft');
    case 'approved':
      return t('opening.short_approved');
    case 'locked':
      return t('opening.short_locked');
    case 'predates_approval':
      return t('opening.short_predates');
    case 'reversed':
      return t('opening.short_reversed');
  }
}

function sideDetailLabel(side: OpeningSideName): string {
  switch (side) {
    case 'customer':
      return t('opening.side_customer_detail');
    case 'supplier':
      return t('opening.side_supplier_detail');
    case 'cash':
      return t('opening.side_cash_detail');
    case 'stock':
      return t('opening.side_stock_detail');
    case 'capital':
      return t('opening.side_capital_detail');
  }
}

function claimLabel(side: OpeningSideState): string {
  return t(side.side === 'capital' ? 'opening.capital_claim_label' : 'opening.state_draft_claim');
}

function postedLabel(side: OpeningSideState): string {
  return t(
    openingSideFamily(side.side) === 'operational'
      ? 'opening.recorded_total'
      : 'opening.posted_total',
  );
}

function OpeningSideHeading({ side }: { side: OpeningSideName }) {
  return <>{sideLabel(side)}</>;
}

/**
 * ONE CARD, ONE FIGURE, ONE READING ORDER.
 *
 * The figure a person came to read is the largest thing on the card whatever state the side is in -
 * the same `openingSummaryFigure` the summary uses, printed by the same `Amount` - so a draft, a
 * signed figure and the summary row cannot present the same number three different ways. The
 * action sits at the end of the card at every width: the phone used to put the button above the
 * paragraph that explains it while the desktop put it after, which is one card reading two ways.
 *
 * THE CAPITAL CARD DOES NOT OFFER A FIGURE IT CANNOT STAND BEHIND. Its number is derived from the
 * four sides' approved rows, so while one of them is a draft the sum is partial - 161,150.00
 * instead of 124,600.00 on the owner's own figures - and a partial sum presented for approval is
 * the one error that gets signed. Until all four are signed the card names the ones it is waiting
 * for and shows no figure; then it shows the sum and offers to record it, which is a click, not a
 * typed number.
 */
function OpeningSideCard({
  side,
  copy,
  canAdjust,
  capital,
  branchId,
  currencyCode,
  onApprove,
  onReverse,
  onSaved,
}: {
  side: OpeningSideState;
  copy: OpeningCopy;
  canAdjust: boolean;
  capital: CapitalRule;
  branchId: string;
  currencyCode: string;
  onApprove: () => void;
  onReverse: () => void;
  onSaved: () => void;
}) {
  const figure: OpeningSummaryFigure =
    side.side === 'capital' && capital.state.kind === 'derived'
      ? { kind: 'amount', amount: capital.state.amount }
      : openingSummaryFigure(side);
  // THE COMPARISON, WHERE THE API HAS ONE. Stock compares the recorded figure with the shelves on
  // the switch date; capital with what the four sides add up to, and only once all four are signed.
  const showsComparison =
    side.operational_total !== null &&
    (side.side === 'stock' ||
      // ONLY A RECORDED FIGURE CAN BE COMPARED WITH THE SUM. Comparing nothing with the sum prints a
      // difference the reader cannot act on, and it is what made the counted state look stuck.
      (side.side === 'capital' && capital.state.kind === 'recorded'));
  const showsNoComparison = side.side === 'cash' && side.total_amount !== null;
  const differenceIsZero = side.difference !== null && isZeroAmount(side.difference);
  // ENTRY IS FOR THE FIGURES THAT ARE ONE NUMBER AND ARE NOT DERIVED. Cash and stock are stated by a
  // person; a customer balance is a list of parties, which is the cutover file's job; capital is the
  // server's own sum and is never typed.
  const canEnter =
    canAdjust &&
    openingSideFamily(side.side) === 'operational' &&
    side.side !== 'capital' &&
    (side.state === 'none' || side.state === 'draft' || side.state === 'reversed');
  const canRecordCapital =
    side.side === 'capital' &&
    capital.state.kind === 'derived' &&
    canAdjust &&
    side.operational_total !== null;
  const hasAction = copy.canApprove || copy.canReverse || canRecordCapital;
  return (
    <Card>
      <CardContent className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-lg font-semibold text-ink">
            <OpeningSideHeading side={side.side} />
          </h3>
          <Badge tone={copy.badgeTone}>{stateBadgeLabel(side.state)}</Badge>
        </div>

        {figure.kind !== 'none' && (
          <div className="space-y-0.5">
            <p className="text-xs text-ink-muted">
              {figure.kind === 'claim' ? claimLabel(side) : postedLabel(side)}
            </p>
            <Amount
              value={figure.amount}
              size="hero"
              align="end"
              tone={figure.kind === 'claim' ? 'claim' : 'ink'}
            />
          </div>
        )}

        <div className="space-y-2">
          <p className="max-w-prose text-sm leading-6 text-ink-muted">
            {sideDetailLabel(side.side)}
          </p>
          <p className="max-w-prose text-sm leading-6 text-ink-muted">{t(copy.detailKey)}</p>
        </div>

        {copy.showsPosted && copy.showsPostedRows && (
          <p className="text-xs text-ink-muted">
            {t('opening.posted_rows')}: {side.posted_rows}
          </p>
        )}

        {showsComparison && (
          <div className="space-y-1 border-t border-border pt-3 text-sm">
            <div className="grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-3">
              <span className="text-ink-muted">
                {side.side === 'capital'
                  ? t('opening.capital_computed')
                  : side.switch_date === null
                    ? t('opening.stock_at_cost_today')
                    : t('opening.stock_at_cost')}
              </span>
              {side.operational_total !== null && (
                <Amount value={side.operational_total} size="small" />
              )}
            </div>
            {side.difference !== null && (
              <div className="grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-3">
                <span className="text-ink-muted">
                  {side.side === 'capital'
                    ? t('opening.capital_difference')
                    : t('opening.stock_difference')}
                </span>
                <Amount value={side.difference} size="small" />
              </div>
            )}
            {side.difference !== null && (
              <p
                className={
                  differenceIsZero
                    ? 'max-w-prose text-xs leading-6 text-ink-muted'
                    : 'max-w-prose text-xs leading-6 text-warning-ink'
                }
              >
                {differenceIsZero
                  ? side.side === 'capital'
                    ? t('opening.capital_matches')
                    : t('opening.stock_matches')
                  : side.side === 'capital'
                    ? t('opening.capital_mismatch')
                    : t('opening.stock_mismatch')}
              </p>
            )}
          </div>
        )}

        {side.side === 'capital' && capital.state.kind === 'waiting' && (
          <div className="space-y-1 border-s-4 border-s-border ps-3">
            <p className="max-w-prose text-sm leading-6 text-ink-muted">
              {t('opening.capital_breakdown_pending')}
            </p>
            <p className="max-w-prose text-sm font-medium leading-6 text-ink">
              {t('opening.capital_waiting_on', {
                sides: capital.state.pending
                  .map((name) => sideLabel(name))
                  .join(t('common.list_separator')),
              })}
            </p>
          </div>
        )}

        {showsNoComparison && (
          <p className="max-w-prose text-xs leading-6 text-ink-muted">
            {t('opening.comparison_cash')}
          </p>
        )}

        {side.note !== null && side.note !== '' && (
          <p className="max-w-prose text-sm leading-6 text-ink-muted">
            {t('opening.note')}: {side.note}
          </p>
        )}

        {copy.approverKey !== null && (
          <p className="max-w-prose text-sm leading-6 text-ink">{t(copy.approverKey)}</p>
        )}

        {/* WHO SIGNED IT IS A PERSON, AND WHEN IS A TIME A READER CAN READ. This line printed the
          approver's UUID and the raw ISO timestamp, which the first real frame caught. A UUID is a
          fact about a row and an ISO string is a fact about a serialiser; the name comes from the
          payload and the moment is formatted for the reader, absolutely rather than as "today". */}
        {(side.approved_by_name !== null || side.approved_at !== null) && (
          <p className="max-w-prose text-sm leading-6 text-ink-muted">
            {side.approved_by_name !== null && (
              <span>
                {t('opening.approved_by')}: {side.approved_by_name}
              </span>
            )}
            {side.approved_by_name !== null && side.approved_at !== null && ' · '}
            {side.approved_at !== null && <Ltr>{formatDateTimeAbsolute(side.approved_at)}</Ltr>}
          </p>
        )}

        {/* SEPARATION OF DUTIES IS AN EXCEPTION, SO IT LOOKS LIKE ONE. A pale strip in footnote size
          read as a note under the record; it is a marked block now, on the warning surface with a
          warning rule down its inline start, in body size and medium weight. */}
        {side.self_approved && (
          <p className="max-w-prose border-s-4 border-s-warning-ink bg-warning-soft px-3 py-2 text-sm font-medium leading-6 text-warning-ink">
            {t('opening.self_approved')}
          </p>
        )}

        {side.reversal_reason !== null && (
          <p className="max-w-prose text-sm leading-6 text-ink-muted">
            {t('opening.reversal_reason')}: {side.reversal_reason}
          </p>
        )}

        {hasAction && (
          <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-3">
            {copy.canApprove && (
              <Button type="button" onClick={onApprove}>
                {t('opening.approve')}
              </Button>
            )}
            {/* THE DESTRUCTIVE CONTROL IS NOT THE LOUDEST THING ON THE CARD: outline here, danger
              tone where the decision is actually made, in the confirmation it opens. */}
            {copy.canReverse && (
              // data-opening-reverse-open lets the contrast gate reach the dialog whose submit is disabled
              // until a reason is typed - the only rendered disabled primary on this screen.
              <Button
                type="button"
                variant="outline"
                onClick={onReverse}
                data-opening-reverse-open=""
              >
                {t('opening.reverse')}
              </Button>
            )}
            {canRecordCapital && (
              <Button
                type="button"
                onClick={() => capital.onRecord(side)}
                disabled={capital.recording}
              >
                {t('opening.capital_record_derived')}
              </Button>
            )}
          </div>
        )}

        {canEnter && (
          <OpeningEntryForm
            side={side}
            branchId={branchId}
            currencyCode={currencyCode}
            onSaved={onSaved}
          />
        )}
      </CardContent>
    </Card>
  );
}

/**
 * ENTERING A FIGURE, WHERE THE FIGURE LIVES AND NAMING WHICH SIDE IT IS.
 *
 * The API has accepted a draft since 5.14 landed and `saveOpeningDraft` had zero callers: the only
 * way a balance reached this screen was the cutover import. This is that path for the two sides a
 * person states by hand, and its heading IS the side's name, because a form with an amount field
 * and no subject is a form a person fills in wrong - and a heading built as "record a figure: cash"
 * reads as a label and a value rather than as a title.
 *
 * The field carries the currency it is stated in, the way the summary states it once for the
 * figures it prints: a person typing 18250 next to a note about a safe should not have to scroll
 * 2,300px to learn the unit.
 *
 * Nothing here computes money: the typed text goes to the server as the amount, and the server's
 * rules (no zero, one figure, stock must equal the shelf) decide. The checks below are about the
 * SHAPE of the input, not about the arithmetic - and a figure typed with thousands separators is
 * the same figure, so the separators are stripped before it is sent.
 */
function OpeningEntryForm({
  side,
  branchId,
  currencyCode,
  onSaved,
}: {
  side: OpeningSideState;
  branchId: string;
  currencyCode: string;
  onSaved: () => void;
}) {
  // THE FIELD SHOWS THE FIGURE THE WAY THE PAGE PRINTS IT. A draft's amount used to arrive as
  // `1200.00` while the band above it read `1,200.00`, which is the same number written two ways on
  // one card; the separators are stripped again on submit.
  const prefill = side.total_amount === null ? '' : formatAmount(side.total_amount);
  const [amount, setAmount] = useState(prefill);
  const [switchDate, setSwitchDate] = useState(side.switch_date ?? '');
  const [note, setNote] = useState(side.note ?? '');
  const [problem, setProblem] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: () =>
      saveOpeningDraft({
        branch_id: branchId,
        side: side.side,
        switch_date: switchDate,
        currency_code: currencyCode,
        note: note.trim() === '' ? null : note.trim(),
        lines: [{ party_id: null, amount: stripGrouping(amount) }],
      }),
    onSuccess: () => {
      toast.success(t('opening.entry_saved'));
      setAmount('');
      setProblem(null);
      onSaved();
    },
    // THE REFUSAL IS RENDERED WHERE THE FIGURE WAS TYPED. It used to be a toast in the opposite
    // corner from the form that caused it, naming nothing; the sentence now sits under the field it
    // is about, stays until the next attempt, and carries the server's own words when it named a
    // cause («المبلغ أكبر من قيمة الرفوف المسجَّلة» instead of «بيانات غير صالحة، راجع الحقول»).
    onError: (error) => setProblem(formatApiErrorMessage(error)),
  });

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const value = stripGrouping(amount);
    if (value === '') {
      setProblem(t('opening.entry_amount_required'));
      return;
    }
    if (!AMOUNT_RE.test(value) || isZeroAmount(value)) {
      setProblem(t('opening.entry_invalid_amount'));
      return;
    }
    if (switchDate === '') {
      setProblem(t('opening.entry_invalid_date'));
      return;
    }
    setProblem(null);
    save.mutate();
  };

  const field = `opening-entry-${side.side}`;
  return (
    <form onSubmit={submit} className="space-y-3 border-t border-border pt-3">
      <div className="space-y-0.5">
        <h4 className="text-sm font-semibold text-ink">
          <OpeningSideHeading side={side.side} />
        </h4>
        <p className="text-xs text-ink-muted">{t('opening.entry_title')}</p>
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        <div className="space-y-1">
          <Label htmlFor={`${field}-amount`} className="text-xs">
            {t('opening.entry_amount_unit', { code: currencySymbol(currencyCode) })}
          </Label>
          <Input
            id={`${field}-amount`}
            inputMode="decimal"
            className="text-start"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            // THE FIELD GATE DOES NOT ACCEPT htmlFor PLUS A MATCHING id, and it is right to be
            // strict here: the pair looks associated and the control's own tag carries no name, so
            // a screen reader announces an unnamed edit field. The date field already says its name
            // this way; these two are the same shape and now say theirs.
            aria-label={t('opening.entry_amount_unit', { code: currencySymbol(currencyCode) })}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor={`${field}-date`} className="text-xs">
            {t('opening.switch_date')}
          </Label>
          {/* THE DATE FIELD IS AN LTR ISLAND, SO ITS TEXT HAS TO BE ASKED FOR THE RIGHT EDGE. The
            amount sits at its field's inline start (the right, in Arabic) and the date sat at its
            field's left, so two fields in one row aligned their values to opposite edges. */}
          <DayFirstDateInput
            id={`${field}-date`}
            className="text-end"
            value={switchDate}
            onValueChange={setSwitchDate}
            aria-label={t('opening.switch_date')}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor={`${field}-note`} className="text-xs">
            {t('opening.note')}
          </Label>
          <Input
            id={`${field}-note`}
            className="text-start"
            placeholder={t('opening.entry_note_placeholder')}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            aria-label={t('opening.note')}
          />
        </div>
      </div>
      {problem !== null && (
        <p role="alert" className="text-xs text-danger">
          {problem}
        </p>
      )}
      <div className="flex justify-end">
        {/* SAVING A DRAFT IS NOT APPROVING IT. Two filled blue buttons with opposite meanings sat
          in one card; the draft save is the quiet one and approval keeps the primary weight. */}
        <Button type="submit" variant="outline" disabled={save.isPending}>
          {t('opening.entry_submit')}
        </Button>
      </div>
    </form>
  );
}
