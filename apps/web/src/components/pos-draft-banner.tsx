'use client';

/**
 * The draft banner: the cart came back, and here is what changed.
 *
 * Two jobs, and the second is the one that matters.
 *
 * 1. RESTORE IS VISIBLE, NOT MAGIC. A cart that reappears on its own is a cart
 *    the cashier will sell without checking. So the banner says a draft was
 *    restored and whose it was - "draft from Mostafa, 14:20" - and offers the
 *    one action that matters, Discard.
 *
 * 2. A RESTORED DRAFT RE-PRICES, AND SAYS SO PER LINE. If a price moved or the
 *    shelf cannot cover a line any more, the banner names the line, the old
 *    price and the new one. A cart silently restored at yesterday's price is a
 *    wrong sale with a confident total, and the number looks plausible enough
 *    that nobody catches it.
 *
 * It also carries the choice when the till already holds a sale: restoring is an
 * explicit decision, never an automatic union, because a union produces a cart
 * nobody built.
 */

import { Button } from '@pharmaos/ui';

import { counted, LINES } from '@/lib/arabic-count';
import { formatMoney } from '@/lib/format';
import { getLocale, t } from '@/lib/i18n';
import type { DraftChanges } from '@/lib/pos-draft';

export type DraftBannerState =
  | {
      kind: 'restored';
      cashierName: string;
      when: string;
      changes: DraftChanges;
      /** True when the copy on this device was used because the server could not answer. */
      fromDeviceOnly: boolean;
    }
  | {
      kind: 'offer';
      cashierName: string;
      when: string;
      lineCount: number;
      /**
       * The cart was built by a cashier who is not standing at this till now.
       *
       * A counter is shared, so the ordinary case is a shift change: the cart is real,
       * it is on this till, and it is not the one this cashier was building. It is
       * offered with that said out loud, because a cart that comes back silently as
       * "yours" is the defect the draft table exists to fix.
       */
      fromEarlierShift: boolean;
      onRestore: () => void;
      onDiscard: () => void;
    }
  | { kind: 'expired'; when: string };

export function PosDraftBanner({
  state,
  currency,
  onDiscard,
}: {
  state: DraftBannerState;
  /** The branch's currency: the same formatter the till's totals use. */
  currency: string;
  onDiscard: () => void;
}) {
  if (state.kind === 'expired') {
    return (
      <div
        role="status"
        data-pos-draft-banner="expired"
        className="rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--panel)] p-3 text-sm text-ink-muted"
      >
        {t('pos.draft_expired', { time: state.when })}
      </div>
    );
  }

  if (state.kind === 'offer') {
    return (
      <div
        role="status"
        data-pos-draft-banner="offer"
        className="flex flex-wrap items-center gap-3 rounded-[var(--radius-md)] border border-warning-border bg-warning-soft p-3 text-sm text-warning-ink"
      >
        <span className="min-w-0 flex-1">
          {state.fromEarlierShift ? (
            <span
              data-pos-draft="earlier-shift"
              className="mb-1 block text-xs font-bold text-warning-ink"
            >
              {t('pos.draft_earlier_shift')}
            </span>
          ) : null}
          {t('pos.draft_offer', {
            owner: state.cashierName,
            time: state.when,
            lines: counted(state.lineCount, LINES, getLocale()),
          })}
        </span>
        <Button size="sm" variant="outline" className="min-h-11" onClick={state.onRestore}>
          {t('pos.draft_restore')}
        </Button>
        <Button size="sm" variant="ghost" className="min-h-11" onClick={state.onDiscard}>
          {t('pos.draft_discard')}
        </Button>
      </div>
    );
  }

  const { changes } = state;
  return (
    <div
      role="status"
      data-pos-draft-banner="restored"
      className="rounded-[var(--radius-md)] border border-[var(--info-ink)] bg-info-soft p-3 text-sm text-info-ink"
    >
      <div className="flex flex-wrap items-center gap-3">
        <span className="min-w-0 flex-1">
          {t('pos.draft_restored', { owner: state.cashierName, time: state.when })}
        </span>
        <Button size="sm" variant="ghost" className="min-h-11" onClick={onDiscard}>
          {t('pos.draft_discard')}
        </Button>
      </div>

      {state.fromDeviceOnly && (
        <p className="mt-2 text-xs text-ink-muted">{t('pos.draft_device_only')}</p>
      )}

      {changes.priceChanges.length > 0 && (
        <div className="mt-2" data-pos-draft-price-changes="">
          <p className="font-medium">{t('pos.draft_price_changed')}</p>
          <ul className="mt-1 space-y-1">
            {changes.priceChanges.map((change) => (
              <li key={`p-${change.index}`} className="flex flex-wrap gap-x-2">
                <span className="font-medium">{change.name}</span>
                <span className="text-ink-muted line-through">
                  {formatMoney(change.oldPrice, currency)}
                </span>
                <span aria-hidden="true">{'\u2190'}</span>
                <span className="font-semibold">{formatMoney(change.newPrice, currency)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {changes.outOfStock.length > 0 && (
        <div className="mt-2 text-danger" data-pos-draft-out-of-stock="">
          <p className="font-medium">{t('pos.draft_out_of_stock')}</p>
          <ul className="mt-1 space-y-1">
            {changes.outOfStock.map((problem) => (
              <li key={`s-${problem.index}`}>
                {t('pos.draft_out_of_stock_line', {
                  name: problem.name,
                  wanted: problem.requested,
                  available: problem.available ?? '0',
                })}
              </li>
            ))}
          </ul>
        </div>
      )}

      {changes.unavailable.length > 0 && (
        <div className="mt-2 text-danger" data-pos-draft-unavailable="">
          <p className="font-medium">{t('pos.draft_unavailable')}</p>
          <ul className="mt-1 space-y-1">
            {changes.unavailable.map((problem) => (
              <li key={`u-${problem.index}`}>{problem.name}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
