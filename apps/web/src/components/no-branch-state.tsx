'use client';

import { Button, EmptyState } from '@pharmaos/ui';
import { useRouter } from 'next/navigation';

import { useAuth } from '@/lib/auth-store';
import { t } from '@/lib/i18n';

/**
 * NoBranchState — what a screen says when this device has no branch yet.
 *
 * Seven screens used to answer this with a bare centred paragraph reading
 * «لا يوجد فرع. أنشئ فرعاً أولاً» and no control: an instruction to do
 * something the screen did not offer and, for most roles, could not. A reader
 * who cannot act is being told to go and find out where - and on a first
 * install nobody knows where.
 *
 * The destination is `/setup`, not `/settings/branches`, because a pharmacy
 * with no branch has not finished first-run setup: the wizard's till step
 * creates the branch and the counter together (`first_branch_or_create`), so
 * it is one guided place that fixes this and whatever else is still missing,
 * instead of a branch screen that leaves the till and the printer undone.
 *
 * A reader without `settings.edit` cannot run that wizard, so they get the
 * sentence that names who can - never a button that leads to a refusal.
 */
export function NoBranchState({ className }: { className?: string }) {
  const router = useRouter();
  const canEdit = useAuth((s) => s.hasPermission('settings.edit'));
  return (
    <EmptyState
      icon="branches"
      className={className}
      title={t('no_branch.title')}
      description={canEdit ? t('no_branch.body') : t('no_branch.ask_manager')}
      action={
        canEdit ? (
          <Button onClick={() => router.push('/setup')} data-no-branch-action="">
            {t('no_branch.action')}
          </Button>
        ) : undefined
      }
    />
  );
}
