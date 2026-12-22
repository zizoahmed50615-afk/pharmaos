'use client';

import { Button } from '@pharmaos/ui';

import { isPermissionDenial, QueryError } from '@/components/query-error';
import { t } from '@/lib/i18n';

/**
 * A BRANCH READ THAT FAILED IS NOT A PHARMACY WITH NO BRANCH.
 *
 * Twenty surfaces read the branch list and nineteen of them answered a 500 the same way they
 * answered an empty list: «لا يوجد فرع، أنشئ واحداً». That is a failed read wearing the empty
 * state's copy, and the action it invites is not cosmetic - a pharmacy told it has no branches
 * creates a second one over a database that did not answer, and the top bar stops naming the
 * branch the till is selling from. The failure is a fact about the request; "there is no branch"
 * is a claim about the data, and only a successful empty read may make it.
 *
 * Two shapes, because the surfaces need two. `BranchReadFailed` replaces the screen's body when
 * the whole screen is branch-scoped; `BranchReadFailedInline` sits in a toolbar, a modal field
 * or a panel whose other content still works, and says the same fact in one line.
 *
 * The retry is the shared refusal rule, not a local one: a permission denial answers the same way
 * however many times it is asked, so a 403 gets the sentence that names the next step and no
 * button whose only outcome is the same refusal (components/query-error.tsx owns that rule).
 */
export function BranchReadFailed({
  error,
  onRetry,
  title,
  className,
}: {
  error: unknown;
  onRetry: () => void;
  /**
   * The page's own name, required.
   *
   * THIS COMPONENT REPLACES THE SCREEN, so the heading is part of what it renders or the failed
   * screen has none: the shell guarantees nothing about headings, and eight pages were returning it
   * bare - measured 2026-12-22, every one of them a page whose title lived only in the branch that
   * the failure had just replaced. Required rather than optional, so a new call site cannot forget
   * it and a page cannot pass nothing by accident.
   */
  title: string;
  className?: string;
}) {
  return (
    // THE TITLE STAYS WHERE THE PAGE PUTS IT. Rendering it inside the centred error block moved it:
    // measured on the cashier's failed state, the page title sat at x784-919 where the working page
    // has it ending at x1271 - a title that jumps when the page fails reads as a different page. The
    // heading is a full-width line above the block now, so it lands on the page's own axis and the
    // block below keeps its centred column.
    <div className="space-y-6">
      <h1 className="text-2xl font-bold text-ink">{title}</h1>
      <div className={className ?? 'mx-auto max-w-md py-12'}>
        <QueryError
          error={error}
          onRetry={onRetry}
          subject={t('common.subject.branches')}
          size="md"
        />
      </div>
    </div>
  );
}

/**
 * The same failure where the surface keeps working around it: a filter row, a modal's branch
 * field, a payment panel. The sentence is the live region, not the wrapper, so what a screen
 * reader hears is the fact and not the retry control's label.
 */
export function BranchReadFailedInline({
  error,
  onRetry,
  className,
  id,
}: {
  error: unknown;
  onRetry: () => void;
  className?: string;
  id?: string;
}) {
  const denied = isPermissionDenial(error);
  return (
    <div className={`flex flex-wrap items-center gap-2 ${className ?? ''}`}>
      <span id={id} role="alert" className="text-xs font-medium text-danger">
        {denied ? t('branch_read.denied') : t('branch_read.failed')}
      </span>
      {denied ? null : (
        <Button variant="outline" size="sm" className="max-lg:h-11" onClick={onRetry}>
          {t('common.retry')}
        </Button>
      )}
    </div>
  );
}
