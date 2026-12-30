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
 *                            to that party's ledger.
 *   أرقام الفرع              cash, stock and capital: the branch's own figures, recorded
 *                            as operational data and NOT posted (their entries are 11.9).
 *
 * The stock card also carries the comparison the API computes - the shelves at batch
 * cost beside the recorded figure, and the difference - because the plan's done-when
 * is that the recorded figures MATCH the operational balances, and a figure compared
 * with itself proves nothing. Cash and capital say there is no such comparison rather
 * than showing a zero that would read as agreement.
 *
 * The copy for each state comes from lib/opening-balance.ts, which is where the
 * "a draft never renders as an amount" rule is tested.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';

import {
  approveOpening,
  getOpeningState,
  listInventoryBranches,
  reverseOpening,
  type OpeningSideName,
  type OpeningSideState,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { formatDateTime, formatMoney } from '@/lib/format';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import {
  OPENING_OPERATIONAL_SIDES,
  OPENING_PARTY_SIDES,
  describeOpeningSide,
  hasUnapprovedDraft,
  isZeroAmount,
  openingSideFamily,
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
  Input,
  Label,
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

export default function OpeningBalancesPage() {
  const canApprove = useAuth((s) => s.hasPermission('inventory.opening_approve'));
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

  const approveMutation = useMutation({
    mutationFn: (id: string) => approveOpening(id),
    onSuccess: () => {
      toast.success(t('opening.approved_done'));
      setApproveFor(null);
      void qc.invalidateQueries({ queryKey: ['opening-balances', branchId] });
    },
    onError: onErr,
  });

  const reverseMutation = useMutation({
    mutationFn: (input: { id: string; reason: string }) => reverseOpening(input.id, input.reason),
    onSuccess: () => {
      toast.success(t('opening.reversed_done'));
      setReverseFor(null);
      setReason('');
      void qc.invalidateQueries({ queryKey: ['opening-balances', branchId] });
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
          <OpeningSection
            titleKey="opening.section_parties"
            descriptionKey="opening.section_parties_desc"
            sides={partySides}
            canApprove={canApprove}
            currencyCode={currencyCode}
            onApprove={setApproveFor}
            onReverse={(side) => {
              setReason('');
              setReverseFor(side);
            }}
          />
          <OpeningSection
            titleKey="opening.section_operational"
            descriptionKey="opening.section_operational_desc"
            sides={operationalSides}
            canApprove={canApprove}
            currencyCode={currencyCode}
            onApprove={setApproveFor}
            onReverse={(side) => {
              setReason('');
              setReverseFor(side);
            }}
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

/** One of the two families, with the sentence that says what makes its figures the same kind of fact. */
function OpeningSection({
  titleKey,
  descriptionKey,
  sides,
  canApprove,
  currencyCode,
  onApprove,
  onReverse,
}: {
  titleKey: string;
  descriptionKey: string;
  sides: OpeningSideState[];
  canApprove: boolean;
  currencyCode: string;
  onApprove: (side: OpeningSideState) => void;
  onReverse: (side: OpeningSideState) => void;
}) {
  if (sides.length === 0) return null;
  return (
    <section className="space-y-3">
      <div className="space-y-1">
        <h2 className="text-lg font-semibold text-ink">{t(titleKey)}</h2>
        <p className="text-sm text-ink-muted">{t(descriptionKey)}</p>
      </div>
      <div className="space-y-3">
        {sides.map((side) => (
          <OpeningSideCard
            key={side.side}
            side={side}
            copy={describeOpeningSide(side, { canApprove })}
            currencyCode={currencyCode}
            onApprove={() => onApprove(side)}
            onReverse={() => onReverse(side)}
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
  currencyCode,
  onApprove,
  onReverse,
}: {
  side: OpeningSideState;
  copy: OpeningCopy;
  currencyCode: string;
  onApprove: () => void;
  onReverse: () => void;
}) {
  // THE RECORDED FIGURE BESIDE THE COMPUTED ONE, and only where the API has one to compare with.
  // A zero here would read as agreement, which is the failure the service refuses to make.
  const showsComparison = side.side === 'stock' && side.operational_total !== null;
  const showsNoComparison =
    !showsComparison &&
    (side.side === 'cash' || side.side === 'capital') &&
    side.total_amount !== null;
  const differenceIsZero = side.difference === null || isZeroAmount(side.difference);
  return (
    <Card>
      <CardContent className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="font-medium text-ink">
            <OpeningSideHeading side={side.side} />
          </h3>
          <Badge tone={copy.tone === 'claim' ? 'warning' : 'neutral'}>{t(copy.headlineKey)}</Badge>
        </div>

        <p className="text-sm text-ink-muted">{t(copy.sideDetailKey)}</p>
        <p className="text-sm text-ink-muted">{t(copy.detailKey)}</p>

        {copy.showsClaim && (
          <div className="rounded-md bg-warning-soft p-3 text-sm text-warning-ink">
            <div className="text-xs">{t('opening.state_draft_claim')}</div>
            <div className="font-medium">{formatMoney(side.total_amount, currencyCode)}</div>
          </div>
        )}

        {copy.showsPosted && (
          <div className="text-sm text-ink">
            {t(copy.postedLabelKey)}:{' '}
            <span className="font-medium">{formatMoney(side.posted_total, currencyCode)}</span>
            {copy.showsPostedRows && (
              <>
                {' · '}
                {t('opening.posted_rows')}: {side.posted_rows}
              </>
            )}
          </div>
        )}

        {showsComparison && (
          <div className="space-y-1 rounded-md border border-border p-3 text-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              {/* THE LABEL CARRIES THE DAY, because the number does. A recorded side compares
                against the shelf as it stood on the switch date; a side with nothing recorded is a
                question about today's shelf. One number, one date, and the label says which. */}
              <span className="text-ink-muted">
                {side.switch_date !== null
                  ? t('opening.stock_at_cost')
                  : t('opening.stock_at_cost_today')}
              </span>
              <span className="font-medium text-ink">
                {formatMoney(side.operational_total, currencyCode)}
              </span>
            </div>
            {side.difference !== null && (
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-ink-muted">{t('opening.stock_difference')}</span>
                <span className="font-medium text-ink">
                  {formatMoney(side.difference, currencyCode)}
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

        {side.switch_date !== null && (
          <p className="text-sm text-ink-muted">
            {t('opening.switch_date')}: {side.switch_date}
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
          the moment is formatted for the reader in device-local time. The id is still carried for
          machines and is never printed. */}
        {(side.approved_by_name !== null || side.approved_at !== null) && (
          <p className="text-sm text-ink-muted">
            {side.approved_by_name !== null && (
              <span>
                {t('opening.approved_by')}: {side.approved_by_name}
              </span>
            )}
            {side.approved_by_name !== null && side.approved_at !== null && ' · '}
            {side.approved_at !== null && <span>{formatDateTime(side.approved_at)}</span>}
            {side.self_approved && ` · ${t('opening.self_approved')}`}
          </p>
        )}

        {side.reversal_reason !== null && (
          <p className="text-sm text-ink-muted">
            {t('opening.reversal_reason')}: {side.reversal_reason}
          </p>
        )}

        {(copy.canApprove || copy.canReverse) && (
          <div className="flex justify-end gap-2 border-t border-border pt-4">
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
        )}
      </CardContent>
    </Card>
  );
}
