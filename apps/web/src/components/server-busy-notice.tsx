'use client';

/**
 * THE BUSY SERVER, SAID WHERE THE CASHIER IS LOOKING.
 *
 * Two surfaces, one sentence: the pay dialog (where the commit was pressed) and the totals bar
 * (where the pay control is, after the dialog is closed). They are never on screen together - the
 * bar is not drawn while a dialog owns the screen - so the state is announced once and the words
 * cannot drift apart.
 *
 * It is not a toast. A toast is read in a queue, disappears in three seconds, and carries no room
 * for the two facts that decide what the cashier does next: when the server answers, and whether
 * the basket is safe. The notice stays until the state ends.
 *
 * Everything it says comes from the dictionary; the figure comes from `counted` (lib/arabic-count)
 * so the noun agrees with the number instead of a template writing «ثانية» beside a numeral.
 */

import { cn } from '@pharmaos/ui';

import { counted, SECONDS } from '@/lib/arabic-count';
import { getLocale, t } from '@/lib/i18n';
import type { BusyNoticeState } from '@/lib/server-busy';

/** The one line both surfaces share: the server is busy, and when it answers if that is known. */
export function busyHeadline(seconds: number | null): string {
  if (seconds === null) return t('pos.server_busy_nowait');
  return t('pos.server_busy_wait', {
    wait: counted(seconds, SECONDS, getLocale(), 'oblique'),
  });
}

/** The pay dialog's copy: the headline, what happened to the basket, and what the screen does next. */
export function ServerBusyNotice({
  state,
  className,
}: {
  state: BusyNoticeState;
  className?: string;
}) {
  return (
    <div
      role="status"
      data-pos-server-busy=""
      className={cn(
        'rounded-[var(--radius-md)] border border-warning-border bg-warning-soft p-3 text-sm text-warning-ink',
        className,
      )}
    >
      <p className="font-semibold">{busyHeadline(state.seconds)}</p>
      <p className="mt-1 text-ink-muted">{t('pos.server_busy_safe')}</p>
      <p className="mt-1 text-ink-muted">
        {state.retryArmed ? t('pos.server_busy_retrying') : t('pos.server_busy_retry_spent')}
      </p>
    </div>
  );
}

/**
 * The totals bar's copy: the headline alone, in the slot beside the total that already carries the
 * shortage rollup. A dialog's worth of sentences does not fit a bar pinned to the bottom of a phone.
 *
 * A SHAPE, NOT A COLOURED SENTENCE. Drawn as bare amber text under the total, the sentence read as
 * red at a glance - the colour of «إلغاء البيع» and of the shortage rollup - so a busy server looked
 * like a failure again, one screen after the dialog stopped saying so. The same answer the design
 * system already gives to "this state must not be read as that one": the surface does the work
 * (soft amber, its own border, a rounded block) and the ink only has to be legible on it. It is the
 * dialog's own treatment, so the two surfaces cannot drift.
 *
 * ROOM TO BE READ AT 390. In a bar pinned to a phone, 14px under a 30px total reads as a footnote
 * to the number rather than a message about the sale. Below `sm` the block takes the bar's full
 * width and the body size (16px); the cart reserves the bar's measured height, so nothing is pushed
 * out and nothing covers the pay control. It stays inside the bar on purpose: a strip floating above
 * it would sit over a cart row at some scroll position, which is the defect the bar's own count
 * chip was moved inside for.
 */
export function ServerBusyLine({ state }: { state: BusyNoticeState }) {
  return (
    <div
      role="status"
      data-pos-bar-busy=""
      className="mb-1 max-w-88 whitespace-normal rounded-[var(--radius-md)] border border-warning-border bg-warning-soft px-2 py-1 text-sm font-semibold leading-normal text-warning-ink max-sm:mb-2 max-sm:w-full max-sm:max-w-full max-sm:text-base"
    >
      {busyHeadline(state.seconds)}
    </div>
  );
}
