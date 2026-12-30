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
 * FIVE SIDES (plan 5.14, migration 20261230000900). The API has returned five sides
 * since the constraint was widened; this screen labelled every one that was not a
 * customer "supplier account", so the cash in the safe, the stock on the shelves and
 * the capital printed under the suppliers' heading with the suppliers' words. They
 * are two different kinds of fact and they are drawn as two sections:
 *
 *   حساب العملاء والموردين  a party with a balance: approving it posts opening entries
 *                            to that party's ledger, and the lines come from the cutover
 *                            file - one per party - because a balance owed by fifty
 *                            customers is fifty facts, not one.
 *   أرقام الفرع              cash, stock and capital: ONE figure each, the branch's own.
 *                            Recorded as operational data and not posted, and entered
 *                            here - a pharmacy with no import file still has a safe, a
 *                            shelf and a capital.
 *
 * THE SUMMARY COMES FIRST (round 2, 30 Dec). Five equal cards ran 2,450px at 1440 and
 * 3,050px at 390 with the capital - the figure that ties the screen together - as the
 * last card two thousand pixels down. The summary states the five figures once, with
 * capital as a total row and the identity written beside it, so a reader can answer
 * "what did we state" before scrolling. A draft prints no number there: a figure in a
 * column of approved ones reads as a balance whatever the label says.
 *
 * The stock card also carries the comparison the API computes - the shelves at cost on
 * the switch date beside the recorded figure, and the difference - because the plan's
 * done-when is that the recorded figures MATCH the operational balances, and a figure
 * compared with itself proves nothing. Cash and capital say there is no such comparison
 * rather than showing a zero that would read as agreement.
 *
 * The copy for each state comes from lib/opening-balance.ts, which is where the
 * "a draft never renders as an amount" rule is tested.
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
import { formatDateTimeAbsolute, formatMoney } from '@/lib/format';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import {
  OPENING_OPERATIONAL_SIDES,
  OPENING_PARTY_SIDES,
  describeOpeningSide,
  hasUnapprovedDraft,
  isZeroAmount,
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
} from '@pharmaos/ui';

const onErr = (e: unknown) => toast.error(formatApiErrorMessage(e));

/** The order the plan names the five sides in, so a side the API adds later still lands last. */
const SIDE_ORDER: readonly OpeningSideName[] = [
  ...OPENING_PARTY_SIDES,
  ...OPENING_OPERATIONAL_SIDES,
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

      <p className="text-sm text-ink-muted">{t('opening.intro')}</p>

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
            titleKey="opening.section_parties"
            descriptionKey="opening.section_parties_desc"
            noteKey="opening.parties_source"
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
            titleKey="opening.section_operational"
            descriptionKey="opening.section_operational_desc"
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

/**
 * THE FIVE FIGURES, ONCE, BEFORE THE CARDS.
 *
 * Capital is the total row and the identity is written beside the heading, so the one relationship a
 * reader has to hold in their head is on the screen instead of in their head. A draft shows its
 * state and no number (see openingSummaryFigure); a side with nothing recorded shows a dash rather
 * than a zero, because zero is a value somebody stated.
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
  return (
    <Card>
      <CardContent className="space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <h2 className="text-lg font-semibold text-ink">{t('opening.summary_title')}</h2>
          <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
            {/* THE SWITCH DATE IS ONE FACT ABOUT THE BRANCH, stated once here instead of repeated in
              all five cards. */}
            {switchDate !== null && (
              <p className="text-xs text-ink-muted">
                {t('opening.switch_date')}: <Ltr>{switchDate}</Ltr>
              </p>
            )}
            <p className="max-w-prose text-xs text-ink-muted">{t('opening.summary_identity')}</p>
          </div>
        </div>
        <dl className="divide-y divide-border">
          {SIDE_ORDER.map((name) => {
            const side = bySide.get(name);
            if (side === undefined) return null;
            const copy = describeOpeningSide(side, { canApprove: false });
            const figure = openingSummaryFigure(side);
            const isTotal = name === 'capital';
            return (
              <div
                key={name}
                className={
                  isTotal
                    ? 'flex flex-wrap items-center justify-between gap-x-3 gap-y-1 pt-2'
                    : 'flex flex-wrap items-center justify-between gap-x-3 gap-y-1 py-2'
                }
              >
                <dt className={isTotal ? 'text-sm font-semibold text-ink' : 'text-sm text-ink'}>
                  <OpeningSideHeading side={name} />
                </dt>
                <dd className="flex items-center gap-2 text-sm">
                  <Badge tone={copy.badgeTone}>{t(copy.shortKey)}</Badge>
                  {figure.kind === 'amount' && (
                    <span className="font-medium text-ink">
                      <Ltr>{formatMoney(figure.amount, currencyCode)}</Ltr>
                    </span>
                  )}
                  {figure.kind === 'unapproved' && (
                    <span className="text-ink-muted">{t('opening.figure_unapproved')}</span>
                  )}
                  {/* A side with nothing recorded prints no number: the chip already says so, and
                    a dash in a column of figures is a value the reader has to decode. */}
                </dd>
              </div>
            );
          })}
        </dl>
      </CardContent>
    </Card>
  );
}

/** One of the two families, with the sentence that says what makes its figures the same kind of fact. */
function OpeningSection({
  titleKey,
  descriptionKey,
  noteKey,
  sides,
  canApprove,
  canAdjust,
  branchId,
  currencyCode,
  onApprove,
  onReverse,
  onSaved,
}: {
  titleKey: string;
  descriptionKey: string;
  noteKey?: string;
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
        <h2 className="text-lg font-semibold text-ink">{t(titleKey)}</h2>
        <p className="text-sm text-ink-muted">{t(descriptionKey)}</p>
        {noteKey !== undefined && <p className="text-xs text-ink-muted">{t(noteKey)}</p>}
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
  // THE RECORDED FIGURE BESIDE THE COMPUTED ONE, and only where the API has one to compare with.
  // A zero here would read as agreement, which is the failure the service refuses to make.
  const showsComparison = side.side === 'stock' && side.operational_total !== null;
  const showsNoComparison =
    !showsComparison &&
    (side.side === 'cash' || side.side === 'capital') &&
    side.total_amount !== null;
  const differenceIsZero = side.difference === null || isZeroAmount(side.difference);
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
          <h3 className="font-medium text-ink">
            <OpeningSideHeading side={side.side} />
          </h3>
          <Badge tone={copy.badgeTone}>{t(copy.headlineKey)}</Badge>
        </div>

        {/* THE FIGURE FIRST, AND THE ACTION BESIDE IT. The number a person came to read sat under
          two paragraphs and the button that acts on it sat ~900px below, at the foot of the card. */}
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="space-y-2">
            {copy.showsClaim && (
              <div className="rounded-md bg-warning-soft px-3 py-2">
                <div className="text-xs text-warning-ink">{t(copy.claimLabelKey)}</div>
                <div className="text-xl font-semibold text-warning-ink">
                  <Ltr>{formatMoney(side.total_amount, currencyCode)}</Ltr>
                </div>
              </div>
            )}
            {copy.showsPosted && (
              <div className="text-sm text-ink">
                {t(copy.postedLabelKey)}:{' '}
                <span className="font-medium">
                  <Ltr>{formatMoney(side.posted_total, currencyCode)}</Ltr>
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
          <div className="flex items-center gap-2">
            {copy.canApprove && (
              <Button type="button" onClick={onApprove}>
                {t('opening.approve')}
              </Button>
            )}
            {copy.canReverse && (
              <Button type="button" variant="danger" onClick={onReverse}>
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
              {/* THE LABEL CARRIES THE DAY, because the number does. A recorded side compares
                against the shelf as it stood on the switch date; a side with nothing recorded is a
                question about today's shelf. One number, one date, and the label says which. */}
              <span className="text-ink-muted">
                {side.switch_date !== null
                  ? t('opening.stock_at_cost')
                  : t('opening.stock_at_cost_today')}
              </span>
              <span className="font-medium text-ink">
                <Ltr>{formatMoney(side.operational_total, currencyCode)}</Ltr>
              </span>
            </div>
            {side.difference !== null && (
              <div className="flex flex-col gap-0.5 sm:flex-row sm:items-center sm:justify-between sm:gap-2">
                <span className="text-ink-muted">{t('opening.stock_difference')}</span>
                <span className="font-medium text-ink">
                  <Ltr>{formatMoney(side.difference, currencyCode)}</Ltr>
                </span>
              </div>
            )}
            <p className={differenceIsZero ? 'text-xs text-ink-muted' : 'text-xs text-warning-ink'}>
              {differenceIsZero ? t('opening.stock_matches') : t('opening.stock_mismatch')}
            </p>
          </div>
        )}

        {showsNoComparison && (
          <p className="text-xs text-ink-muted">
            {side.side === 'cash' ? t('opening.comparison_cash') : t('opening.comparison_capital')}
          </p>
        )}

        {side.note !== null && side.note !== '' && (
          <p className="text-sm text-ink-muted">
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
            {side.approved_at !== null && (
              <span>
                <Ltr>{formatDateTimeAbsolute(side.approved_at)}</Ltr>
              </span>
            )}
          </p>
        )}

        {/* SEPARATION OF DUTIES IS A WARNING, NOT A TIMESTAMP FRAGMENT. It was appended to the
          approval line in the same muted grey as the date, where it read as part of the record
          rather than as the one thing on the card a manager should look at. */}
        {side.self_approved && (
          <p className="max-w-prose rounded-md bg-warning-soft px-3 py-2 text-xs text-warning-ink">
            {t('opening.self_approved')}
          </p>
        )}

        {side.reversal_reason !== null && (
          <p className="text-sm text-ink-muted">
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
 * ENTERING A FIGURE, WHERE THE FIGURE LIVES.
 *
 * The API has accepted a draft since 5.14 landed and `saveOpeningDraft` had zero callers: the only
 * way a balance reached this screen was the cutover import, so a pharmacy without an import file
 * had no path to state its cash, its shelves or its capital. This is that path for the three sides
 * that are one number each. The customer and supplier sides are a list of parties - one line per
 * customer - which is the shape of the cutover file and not of a form, and the section says so.
 *
 * Nothing here computes money: the typed text goes to the server as the amount, and the server's
 * rules (no zero, one figure, stock must equal the shelf on the switch date) are the ones that
 * decide. The checks below are about the SHAPE of the input, not about the arithmetic.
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
  const [amount, setAmount] = useState('');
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
        <h4 className="text-sm font-medium text-ink">{t('opening.entry_title')}</h4>
        <span className="text-xs text-ink-muted">{t('opening.entry_hint')}</span>
      </div>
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
