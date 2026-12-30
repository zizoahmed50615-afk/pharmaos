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
  type OpeningSideState,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { formatMoney } from '@/lib/format';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { describeOpeningSide, hasUnapprovedDraft, type OpeningCopy } from '@/lib/opening-balance';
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
        <div className="space-y-3">
          {sides.map((side) => (
            <OpeningSideCard
              key={side.side}
              side={side}
              copy={describeOpeningSide(side, { canApprove })}
              currencyCode={currencyCode}
              onApprove={() => setApproveFor(side)}
              onReverse={() => {
                setReason('');
                setReverseFor(side);
              }}
            />
          ))}
        </div>
      )}

      <ConfirmDialog data-dialog-opening-approve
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

      <Modal data-dialog-opening-reverse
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
  return (
    <Card>
      <CardContent className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-medium text-ink">
            {side.side === 'customer' ? t('opening.side_customer') : t('opening.side_supplier')}
          </h2>
          <Badge tone={copy.tone === 'claim' ? 'warning' : 'neutral'}>{t(copy.headlineKey)}</Badge>
        </div>

        <p className="text-sm text-ink-muted">{t(copy.detailKey)}</p>

        {copy.showsClaim && (
          <div className="rounded-md bg-warning-soft p-3 text-sm text-warning-ink">
            <div className="text-xs">{t('opening.state_draft_claim')}</div>
            <div className="font-medium">{formatMoney(side.total_amount, currencyCode)}</div>
          </div>
        )}

        {copy.showsPosted && (
          <div className="text-sm text-ink">
            {t('opening.posted_total')}:{' '}
            <span className="font-medium">{formatMoney(side.posted_total, currencyCode)}</span>
            {' · '}
            {t('opening.posted_rows')}: {side.posted_rows}
          </div>
        )}

        {copy.approverKey !== null && <p className="text-sm text-ink">{t(copy.approverKey)}</p>}

        {side.approved_by !== null && (
          <p className="text-sm text-ink-muted">
            {t('opening.approved_by')}: {side.approved_by}
            {side.approved_at ? ` · ${side.approved_at}` : ''}
            {side.self_approved ? ` · ${t('opening.self_approved')}` : ''}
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
