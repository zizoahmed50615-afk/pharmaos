'use client';

import { Button, Input, Label, Modal } from '@pharmaos/ui';
import { useMutation } from '@tanstack/react-query';
import { useState } from 'react';

import { requestDiscountApproval } from '@/lib/api';
import { formatPercent } from '@/lib/format';
import { t, formatApiErrorMessage } from '@/lib/i18n';
import { toast } from '@/lib/toast-store';

/**
 * WAVE 2 / D-05 — a manager approves ONE discount. The manager types their own
 * credentials here; the password lives only in this component's state and is
 * cleared on close/success. What leaves is a single-use, 10-minute token bound
 * to this branch, this cashier and this exact percent.
 */
export function DiscountApprovalModal({
  branchId,
  percent,
  onCancel,
  onApproved,
}: {
  branchId: string;
  percent: string;
  onCancel: () => void;
  onApproved: (token: string, approvedByName: string) => void;
}) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');

  const mut = useMutation({
    mutationFn: () =>
      requestDiscountApproval({
        branch_id: branchId,
        discount_percent: percent,
        approver_username: username.trim(),
        approver_password: password,
      }),
    onSuccess: (res) => {
      setPassword('');
      onApproved(res.token, res.approved_by_name);
    },
    onError: (e) => {
      setPassword('');
      toast.error(formatApiErrorMessage(e));
    },
  });

  const canSubmit = username.trim() !== '' && password !== '' && !mut.isPending;

  return (
    <Modal open onClose={onCancel} title={t('pos.discount_approval_title')}>
      <form
        data-discount-approval=""
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (canSubmit) mut.mutate();
        }}
      >
        <p className="text-sm text-ink-muted">{t('pos.discount_approval_hint')}</p>
        <p className="text-center text-lg font-semibold tabular-nums text-ink">
          {formatPercent(Number(percent))}
        </p>
        <div className="space-y-1">
          <Label>{t('pos.discount_approver_username')}</Label>
          <Input
            aria-label={t('pos.discount_approver_username')}
            autoFocus
            autoComplete="off"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <Label>{t('pos.discount_approver_password')}</Label>
          <Input
            aria-label={t('pos.discount_approver_password')}
            type="password"
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </div>
        {/* THE ACTIONS DECLARE THEMSELVES: check:dialog-reach scores only a container carrying
            data-dialog-actions, and a panel with controls and no declared bar is a FAIL - the shape the inventory
            receive dialog shipped in with its actions below the fold. */}
        <div data-dialog-actions="" className="flex justify-end gap-2 border-t border-border pt-4">
          <Button type="button" variant="outline" onClick={onCancel}>
            {t('users.cancel')}
          </Button>
          <Button type="submit" disabled={!canSubmit}>
            {t('pos.discount_approve')}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
