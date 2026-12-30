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
  OPENING_OPERATIONAL_SIDES,
  OPENING_PARTY_SIDES,
  describeOpeningSide,
  hasUnapprovedDraft,
  isZeroAmount,
  openingCountsInCapital,
  openingSideFamily,
  openingSummaryFigure,
  type OpeningCopy,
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

/** The four terms of the capital identity, with the sign each one carries. */
const CAPITAL_TERMS: readonly { side: OpeningSideName; sign: string }[] = [
  { side: 'cash', sign: '+' },
  { side: 'stock', sign: '+' },
  { side: 'customer', sign: '+' },
  { side: 'supplier', sign: '−' },
];

/** A figure a person types: digits, at most two decimals, no thousands separator, not zero. */
const AMOUNT_RE = /^\d{1,12}(\.\d{1,2})?$/;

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
    onError: onErr,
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
        <div className="flex items-center gap-2">
          <h1 className="text-2xl font-bold text-ink">{t('opening.title')}</h1>
          {hasUnapprovedDraft(sides) && <Badge tone="warning">{t('opening.draft_badge')}</Badge>}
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

      <p className="max-w-prose text-sm text-ink-muted">{t('opening.intro')}</p>

      {stateQuery.isLoading ? (
        <Spinner />
      ) : sides.length === 0 ? (
        // AN EMPTY READ IS A STATE, NOT A BLANK SPACE. The page drew nothing at all when the read
        // answered with no sides, which reads as a screen that has not loaded rather than one that
        // has nothing to show. It names the branch and what would put something here.
        <EmptyState title={t('opening.empty')} description={t('opening.empty_desc')} />
      ) : (
        <div className="space-y-8">
          <OpeningSummary sides={ordered} currencyCode={currencyCode} />
          <OpeningSection
            title={t('opening.section_parties')}
            description={t('opening.section_parties_desc')}
            note={t('opening.parties_source')}
            sides={partySides}
            canApprove={canApprove}
            canAdjust={false}
            branchId={branchId}
            currencyCode={currencyCode}
            onApprove={setApproveFor}
            onReverse={(side) => {
              setReason('');
              setReverseFor(side);
            }}
            onSaved={refresh}
          />
          <OpeningSection
            title={t('opening.section_operational')}
            description={t('opening.section_operational_desc')}
            sides={operationalSides}
            canApprove={canApprove}
            canAdjust={canAdjust}
            branchId={branchId}
            currencyCode={currencyCode}
            onApprove={setApproveFor}
            onReverse={(side) => {
              setReason('');
              setReverseFor(side);
            }}
            onSaved={refresh}
          />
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

/** One figure, printed the one way this screen prints figures: bare, tabular, end-aligned. */
function Amount({
  value,
  tone = 'ink',
  strong = false,
}: {
  value: string;
  tone?: 'ink' | 'muted' | 'claim';
  strong?: boolean;
}) {
  const colour =
    tone === 'claim' ? 'text-warning-ink' : tone === 'muted' ? 'text-ink-muted' : 'text-ink';
  return (
    <Ltr
      className={[
        'block w-full text-end tabular-nums',
        strong ? 'text-base font-semibold' : 'text-sm',
        colour,
      ].join(' ')}
    >
      {formatAmount(value)}
    </Ltr>
  );
}

/**
 * THE FIVE FIGURES, ONCE, BEFORE THE CARDS.
 *
 * Column headers, every figure printed - drafts included, with the state in the next column - and
 * capital as the total row. When all four terms are signed the identity is written out with its
 * signs, because a reader who can check the arithmetic trusts the number; when one of them is still
 * a draft the line says so instead of adding a claim to a fact.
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
  const allCounted =
    terms.length === CAPITAL_TERMS.length &&
    terms.every((term) => openingCountsInCapital(term.state));
  const capital = bySide.get('capital');
  const capitalFigure = capital === undefined ? null : openingSummaryFigure(capital);
  const capitalCopy =
    capital === undefined ? null : describeOpeningSide(capital, { canApprove: false });
  return (
    <Card>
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
        <p className="max-w-prose text-xs text-ink-muted">{t('opening.summary_identity')}</p>

        <div className="flex items-center gap-3 border-b border-border pb-1 text-xs text-ink-muted">
          <span className="flex-1">{t('opening.summary_col_item')}</span>
          <span className="w-24 text-center">{t('opening.summary_col_state')}</span>
          <span className="w-32 text-end">{t('opening.summary_col_amount')}</span>
        </div>

        <dl className="divide-y divide-border">
          {SIDE_ORDER.filter((name) => name !== 'capital').map((name) => {
            const side = bySide.get(name);
            if (side === undefined) return null;
            const copy = describeOpeningSide(side, { canApprove: false });
            const figure = openingSummaryFigure(side);
            return (
              <div key={name} className="flex items-center gap-3 py-2">
                <dt className="flex-1 text-sm text-ink">
                  <OpeningSideHeading side={name} />
                </dt>
                <dd className="w-24 text-center">
                  <Badge tone={copy.badgeTone}>{t(copy.shortKey)}</Badge>
                </dd>
                <dd className="w-32">
                  {figure.kind === 'amount' && <Amount value={figure.amount} />}
                  {figure.kind === 'claim' && <Amount value={figure.amount} tone="claim" />}
                </dd>
              </div>
            );
          })}

          {capital !== undefined && capitalFigure !== null && (
            <div className="flex items-center gap-3 border-t-2 border-border pt-2">
              <dt className="flex-1 text-sm font-semibold text-ink">
                <OpeningSideHeading side="capital" />
              </dt>
              <dd className="w-24 text-center">
                {capitalCopy !== null && (
                  <Badge tone={capitalCopy.badgeTone}>{t(capitalCopy.shortKey)}</Badge>
                )}
              </dd>
              <dd className="w-32">
                {capitalFigure.kind === 'amount' && <Amount value={capitalFigure.amount} strong />}
                {capitalFigure.kind === 'claim' && (
                  <Amount value={capitalFigure.amount} tone="claim" strong />
                )}
              </dd>
            </div>
          )}
        </dl>

        {allCounted && capitalFigure !== null && capitalFigure.kind !== 'none' ? (
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-muted">
            {terms.map((term) => (
              <Ltr key={term.state.side} className="whitespace-nowrap tabular-nums">
                {term.sign} {formatAmount(openingTermAmount(term.state))}
              </Ltr>
            ))}
            <span>=</span>
            <Ltr className="whitespace-nowrap font-medium tabular-nums text-ink">
              {formatAmount(capitalFigure.amount)}
            </Ltr>
          </p>
        ) : (
          <p className="max-w-prose text-xs text-ink-muted">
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
        <p className="max-w-prose text-sm text-ink-muted">{description}</p>
        {note !== undefined && <p className="max-w-prose text-xs text-ink-muted">{note}</p>}
      </div>
      <div className="space-y-3">
        {sides.map((side) => (
          <OpeningSideCard
            key={side.side}
            side={side}
            copy={describeOpeningSide(side, { canApprove })}
            canAdjust={canAdjust}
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

/** The side's own name. A switch, not a template: every label is a literal the i18n gate can see. */
function OpeningSideHeading({ side }: { side: OpeningSideName }) {
  switch (side) {
    case 'customer':
      return <>{t('opening.side_customer')}</>;
    case 'supplier':
      return <>{t('opening.side_supplier')}</>;
    case 'cash':
      return <>{t('opening.side_cash')}</>;
    case 'stock':
      return <>{t('opening.side_stock')}</>;
    case 'capital':
      return <>{t('opening.side_capital')}</>;
  }
}

function OpeningSideCard({
  side,
  copy,
  canAdjust,
  branchId,
  currencyCode,
  onApprove,
  onReverse,
  onSaved,
}: {
  side: OpeningSideState;
  copy: OpeningCopy;
  canAdjust: boolean;
  branchId: string;
  currencyCode: string;
  onApprove: () => void;
  onReverse: () => void;
  onSaved: () => void;
}) {
  // THE COMPARISON, WHERE THE API HAS ONE. Stock compares the recorded figure with the shelves on
  // the switch date; capital compares it with what the four sides add up to. Cash has neither, and
  // says so rather than showing a zero that would read as agreement.
  const showsComparison =
    (side.side === 'stock' || side.side === 'capital') && side.operational_total !== null;
  const showsNoComparison = side.side === 'cash' && side.total_amount !== null;
  const differenceIsZero = side.difference !== null && isZeroAmount(side.difference);
  // ENTRY IS FOR THE FIGURES THAT ARE ONE NUMBER. Cash, stock and capital are one figure for the
  // branch; a customer balance is a list of parties, which is what the cutover file carries.
  const canEnter =
    canAdjust &&
    openingSideFamily(side.side) === 'operational' &&
    (side.state === 'none' || side.state === 'draft' || side.state === 'reversed');
  return (
    <Card>
      <CardContent className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-base font-semibold text-ink">
            <OpeningSideHeading side={side.side} />
          </h3>
          <Badge tone={copy.badgeTone}>{t(copy.headlineKey)}</Badge>
        </div>

        {/* THE FIGURE FIRST, AND THE ACTION BESIDE IT. The number a person came to read sat under
          two paragraphs and the button that acts on it sat ~900px below, at the foot of the card.
          `ms-auto` puts the action at the inline end whatever wraps: one place per card, at every
          width. */}
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="min-w-0 space-y-2">
            {copy.showsClaim && (
              <div className="rounded-md bg-warning-soft px-3 py-2">
                <div className="text-xs text-warning-ink">{t(copy.claimLabelKey)}</div>
                <div className="text-xl font-semibold text-warning-ink">
                  {side.total_amount !== null && (
                    <Ltr className="tabular-nums">{formatAmount(side.total_amount)}</Ltr>
                  )}
                </div>
              </div>
            )}
            {copy.showsPosted && (
              <div className="text-sm text-ink">
                {t(copy.postedLabelKey)}:{' '}
                <span className="font-medium">
                  <Ltr className="tabular-nums">{formatAmount(side.posted_total)}</Ltr>
                </span>
                {copy.showsPostedRows && (
                  <>
                    {' · '}
                    {t('opening.posted_rows')}: {side.posted_rows}
                  </>
                )}
              </div>
            )}
          </div>
          <div className="ms-auto flex items-center gap-2">
            {copy.canApprove && (
              <Button type="button" onClick={onApprove}>
                {t('opening.approve')}
              </Button>
            )}
            {/* THE DESTRUCTIVE CONTROL IS NOT THE LOUDEST THING ON THE CARD. It was a filled red
              button at the primary's size and weight; it is an outline secondary now, and the
              confirmation it opens keeps the danger tone where the decision is actually made. */}
            {copy.canReverse && (
              <Button type="button" variant="outline" onClick={onReverse}>
                {t('opening.reverse')}
              </Button>
            )}
          </div>
        </div>

        {/* THE MEASURE IS CAPPED. At 1440 these sentences ran about 100 characters, which is a
          paragraph the eye loses its place in; max-w-prose is the length a reader can hold. */}
        <p className="max-w-prose text-sm text-ink-muted">{t(copy.sideDetailKey)}</p>
        <p className="max-w-prose text-sm text-ink-muted">{t(copy.detailKey)}</p>

        {showsComparison && (
          <div className="space-y-2 rounded-md border border-border p-3 text-sm">
            {/* STACKED ON A PHONE. As a row at 390 the label and its value sat ~300px apart and every
              line had to be read across the whole card; the pair belongs together until there is
              room for them to face each other. */}
            <div className="flex flex-col gap-0.5 sm:flex-row sm:items-center sm:justify-between sm:gap-2">
              <span className="text-ink-muted">
                {side.side === 'capital'
                  ? t('opening.capital_computed')
                  : side.switch_date === null
                    ? t('opening.stock_at_cost_today')
                    : t('opening.stock_at_cost')}
              </span>
              <span className="w-32">
                {side.operational_total !== null && <Amount value={side.operational_total} />}
              </span>
            </div>
            {side.difference !== null && (
              <div className="flex flex-col gap-0.5 sm:flex-row sm:items-center sm:justify-between sm:gap-2">
                <span className="text-ink-muted">
                  {side.side === 'capital'
                    ? t('opening.capital_difference')
                    : t('opening.stock_difference')}
                </span>
                <span className="w-32">
                  <Amount value={side.difference} />
                </span>
              </div>
            )}
            {side.side === 'capital' && side.difference === null && (
              <p className="max-w-prose text-xs text-ink-muted">
                {t('opening.capital_breakdown_pending')}
              </p>
            )}
            {side.difference !== null && (
              <p
                className={differenceIsZero ? 'text-xs text-ink-muted' : 'text-xs text-warning-ink'}
              >
                {differenceIsZero
                  ? side.side === 'capital'
                    ? t('opening.capital_matches')
                    : t('opening.stock_matches')
                  : t('opening.stock_mismatch')}
              </p>
            )}
          </div>
        )}

        {showsNoComparison && (
          <p className="max-w-prose text-xs text-ink-muted">{t('opening.comparison_cash')}</p>
        )}

        {side.note !== null && side.note !== '' && (
          <p className="max-w-prose text-sm text-ink-muted">
            {t('opening.note')}: {side.note}
          </p>
        )}

        {copy.approverKey !== null && <p className="text-sm text-ink">{t(copy.approverKey)}</p>}

        {/* WHO SIGNED IT IS A PERSON, AND WHEN IS A TIME A READER CAN READ. This line printed the
          approver's UUID and the raw ISO timestamp - "اعتمده: 5540a31d-... · 2026-12-30T17:23:12.673136+00:00"
          - which the first real frame of this screen caught. A UUID is a fact about a row and an ISO
          string is a fact about a serialiser; the name comes from the payload (approved_by_name) and
          the moment is formatted for the reader. ABSOLUTE, not "today": this line is part of a
          permanent record, and a relative day is only true on the day it is read. */}
        {(side.approved_by_name !== null || side.approved_at !== null) && (
          <p className="text-sm text-ink-muted">
            {side.approved_by_name !== null && (
              <span>
                {t('opening.approved_by')}: {side.approved_by_name}
              </span>
            )}
            {side.approved_by_name !== null && side.approved_at !== null && ' · '}
            {side.approved_at !== null && <Ltr>{formatDateTimeAbsolute(side.approved_at)}</Ltr>}
          </p>
        )}

        {/* SEPARATION OF DUTIES IS A WARNING, NOT A FOOTNOTE. The surface was right and the type was
          not: a pale strip in footnote size reads as a note under the record rather than as the one
          thing on the card a manager should look at. */}
        {side.self_approved && (
          <p className="max-w-prose rounded-md bg-warning-soft px-3 py-2 text-sm font-medium text-warning-ink">
            {t('opening.self_approved')}
          </p>
        )}

        {side.reversal_reason !== null && (
          <p className="max-w-prose text-sm text-ink-muted">
            {t('opening.reversal_reason')}: {side.reversal_reason}
          </p>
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
 * way a balance reached this screen was the cutover import. This is that path for the three sides
 * that are one number each, and it says in its own heading which side it is entering - a form with
 * an amount field and no subject is a form a person fills in wrong.
 *
 * CAPITAL IS PREFILLED WITH THE SERVER'S OWN SUM. Capital is derived (cash + stock + customers -
 * suppliers) and the server already computes it; asking a person to type a number the system knows,
 * and refusing it when they type another, is a demand, not a question. The field arrives holding
 * that figure, the hint says what it is, and it can be corrected when one of the four is still a
 * draft - which is the only case where the derived number is not the answer.
 *
 * Nothing here computes money: the typed text goes to the server as the amount, and the server's
 * rules (no zero, one figure, stock must equal the shelf, capital must equal the identity) decide.
 * The checks below are about the SHAPE of the input, not about the arithmetic.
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
  const prefill = side.total_amount ?? side.operational_total ?? '';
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
        lines: [{ party_id: null, amount: amount.trim() }],
      }),
    onSuccess: () => {
      toast.success(t('opening.entry_saved'));
      setAmount('');
      setProblem(null);
      onSaved();
    },
    onError: onErr,
  });

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const value = amount.trim();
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
    <form onSubmit={submit} className="space-y-3 rounded-md border border-border p-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <h4 className="text-sm font-semibold text-ink">
          {t('opening.entry_title')}: <OpeningSideHeading side={side.side} />
        </h4>
        <span className="text-xs text-ink-muted">{t('opening.entry_hint')}</span>
      </div>
      {side.side === 'capital' && (
        <p className="max-w-prose text-xs text-ink-muted">{t('opening.entry_capital_hint')}</p>
      )}
      <div className="grid gap-3 sm:grid-cols-3">
        <div className="space-y-1">
          <Label htmlFor={`${field}-amount`} className="text-xs">
            {t('opening.entry_amount')}
          </Label>
          <Input
            id={`${field}-amount`}
            inputMode="decimal"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor={`${field}-date`} className="text-xs">
            {t('opening.switch_date')}
          </Label>
          <DayFirstDateInput
            id={`${field}-date`}
            value={switchDate}
            onValueChange={setSwitchDate}
            aria-label={t('opening.switch_date')}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor={`${field}-note`} className="text-xs">
            {t('opening.note')}
          </Label>
          <Input id={`${field}-note`} value={note} onChange={(e) => setNote(e.target.value)} />
        </div>
      </div>
      {problem !== null && <p className="text-xs text-danger">{problem}</p>}
      <div className="flex justify-end">
        <Button type="submit" disabled={save.isPending}>
          {t('opening.entry_submit')}
        </Button>
      </div>
    </form>
  );
}
