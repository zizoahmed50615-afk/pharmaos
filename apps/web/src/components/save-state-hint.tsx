'use client';

import { t } from '@/lib/i18n';

/**
 * The sentence beside a save control that has nothing to save.
 *
 * The branch card said it («لا توجد تغييرات لحفظها») and the settings form and the tax card did not, so on
 * one screen three disabled Save buttons looked like two different things: one explained, two apparently
 * broken. A disabled control that explains itself on one card and not the next is the same defect as a
 * total qualified on one view and not another.
 *
 * One component, used everywhere a save can be disabled for "nothing changed", so the sentence cannot
 * drift into four copies of itself.
 */
export function SaveStateHint({ show, className }: { show: boolean; className?: string }) {
  if (!show) return null;
  return <span className={className ?? 'text-xs text-ink-muted'}>{t('settings.no_changes')}</span>;
}
