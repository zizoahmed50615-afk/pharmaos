'use client';

import { Button } from '@pharmaos/ui';

import { t } from '@/lib/i18n';

/**
 * The undo bar under the sale (plan item 15).
 *
 * Two states and no third: a line was just deleted (button live), or the
 * undo has been used and the bar says so with the button disabled until the
 * next deletion. The plan asks for the button to disable after use rather than
 * vanish, because a control that disappears leaves the cashier unsure whether
 * the undo worked or the page glitched.
 *
 * `name` is the deleted line's own name, so the cashier sees which row is
 * coming back before pressing.
 */
export function PosUndoBar({
  name,
  canUndo,
  onUndo,
}: {
  name: string;
  canUndo: boolean;
  onUndo: () => void;
}) {
  return (
    <div
      role="status"
      data-undo-bar=""
      className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-md)] border border-border bg-surface px-3 py-2 text-sm text-ink"
    >
      <span>
        {t('pos.undo_deleted_line', { name })}
        {!canUndo && <span className="ms-2 text-ink-muted">{t('pos.undo_done')}</span>}
      </span>
      <Button
        type="button"
        variant="outline"
        data-undo-action=""
        disabled={!canUndo}
        onClick={onUndo}
      >
        {/* The key name is a desktop affordance. At 390 the shortcut reminder is
            deliberately not drawn because a phone has no function keys, so the
            label drops the key with it instead of naming a key that is not there. */}
        <span className="sm:hidden">{t('pos.undo_action_short')}</span>
        <span className="max-sm:hidden">{t('pos.undo_action')}</span>
      </Button>
    </div>
  );
}
