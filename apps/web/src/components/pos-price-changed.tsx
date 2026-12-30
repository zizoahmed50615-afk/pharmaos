/**
 * THE PRICE MOVED UNDER THE CART. SAY SO, LINE BY LINE, AND DO NOT CHARGE ANYTHING YET.
 *
 * The till sent the total the customer was quoted; the server priced the cart again and refused
 * (409 E-PRC-001) with the figures it would charge now. This dialog is the only place those two
 * numbers meet, so it prints both - and every line whose price moved - instead of a sentence that
 * the total "changed".
 *
 * IT HAS NO "RETRY" BUTTON. The one action re-opens the payment sheet on the new figure, so the
 * cashier reads the difference, tells the customer, and presses pay themselves. Anything that
 * re-sent the sale from this dialog would be the automatic re-charge the guard exists to stop.
 */

'use client';

import { Button, Modal } from '@pharmaos/ui';

import { t } from '@/lib/i18n';
import { formatMoney } from '@/lib/format';

import type { AppliedPriceChange, PriceChange } from '@/lib/price-change';

export function PosPriceChangedDialog({
  change,
  applied,
  currency,
  onReview,
  onClose,
}: {
  change: PriceChange;
  /** What the cart became, so the dialog prints the lines that actually moved. */
  applied: AppliedPriceChange;
  currency: string;
  /** Re-open the payment sheet on the new total. Never sends anything itself. */
  onReview: () => void;
  onClose: () => void;
}) {
  const code = change.currencyCode ?? currency;
  return (
    <Modal data-dialog-pos-price-changed open onClose={onClose} title={t('pos.price_changed_title')} size="md">
      <div className="space-y-4" data-pos-price-changed="">
        <p className="text-sm text-ink-muted">{t('pos.price_changed_body')}</p>
        <div className="flex items-baseline justify-between rounded-md border border-border bg-surface px-3 py-2">
          <span className="text-sm text-ink-muted">{t('pos.price_changed_was')}</span>
          <span className="text-sm tabular-nums line-through">
            {formatMoney(Number(change.expectedTotal), code)}
          </span>
        </div>
        <div className="flex items-baseline justify-between rounded-md border border-border px-3 py-2">
          <span className="text-sm font-medium">{t('pos.price_changed_now')}</span>
          <span className="text-base font-semibold tabular-nums">
            {formatMoney(Number(change.serverTotal), code)}
          </span>
        </div>
        {applied.moved.length > 0 ? (
          <ul className="space-y-1 text-sm" data-pos-price-changed-lines="">
            {applied.moved.map((line) => (
              <li
                key={`${line.index}-${line.newPrice}`}
                className="flex items-baseline justify-between gap-2"
              >
                <span className="truncate">{line.name}</span>
                <span className="tabular-nums">
                  <span className="text-ink-muted line-through">
                    {formatMoney(Number(line.oldPrice), code)}
                  </span>
                  <span className="mx-1">←</span>
                  {formatMoney(Number(line.newPrice), code)}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          /* A TOTAL THAT MOVED WITH NO LINE PRICE IS STILL A DIFFERENT AMOUNT. A discount, a
             tax rate or a tender change can move it, and the two totals above already say so -
             printing an empty list under them would read as "nothing changed". */
          <p className="text-sm text-ink-muted">{t('pos.price_changed_no_line')}</p>
        )}
        {/* THE ACTIONS DECLARE THEMSELVES. check:dialog-reach scores only a container carrying
            data-dialog-actions, so a panel with controls and no declared bar is a FAIL - which is exactly
            what these three refusal dialogs measured on 2026-12-28 once a fixture could produce their
            refusals: "no [data-dialog-actions] bar, and the panel has controls". The bar was already here;
            it just did not say so, and an action nobody can find is an action nobody has measured. */}
        <div data-dialog-actions="" className="flex flex-row-reverse justify-end gap-2 border-t border-border pt-4">
          <Button type="button" onClick={onReview}>
            {t('pos.price_changed_review')}
          </Button>
          <Button type="button" variant="outline" onClick={onClose}>
            {t('pos.pay_back')}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
