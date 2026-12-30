/**
 * THE LAST SALE ATTEMPT HAS NO KNOWN OUTCOME. DO NOT START ANOTHER ONE ON TOP OF IT.
 *
 * The server commits the invoice, the stock and the money in one transaction and writes the
 * client's key on the invoice, so a repeated attempt with that key can only answer with the
 * invoice it already made. What the client cannot know on its own is whether the first attempt
 * ever reached the server: a timeout, a 5xx, or a tab that died mid-request all look the same.
 *
 * This dialog is the only exit from that state, and it is a read: ask the server whether the key
 * produced an invoice. `found` is an answer either way - the invoice lives in the same transaction
 * as the sale, so an invoice absent for this key is a sale that never posted.
 *
 * - found: the sale went through. The cashier is told the invoice number and the total, and the
 *   cart is closed as sold rather than left to be sold a second time.
 * - not found: nothing posted. The attempt is settled and the cashier charges again - the cart is
 *   untouched, and the next press carries a fresh key.
 */

'use client';

import { Button, Modal, Spinner } from '@pharmaos/ui';

import { t } from '@/lib/i18n';
import { formatMoney } from '@/lib/format';
import type { SaleAttempt } from '@/lib/sale-attempt';
import type { SaleAttemptLookup } from '@/lib/api';

export function PosSaleUnresolvedDialog({
  checking,
  result,
  error,
  currency,
  onCheck,
  onSettled,
}: {
  attempt: SaleAttempt;
  checking: boolean;
  /** The server's answer, once it has one. */
  result: SaleAttemptLookup | null;
  /** The check itself failed (offline, 5xx): the outcome is still unknown and nothing is settled. */
  error: boolean;
  currency: string;
  onCheck: () => void;
  /** Close the attempt: `sold` clears the cart, `not_sold` keeps it. */
  onSettled: (outcome: 'sold' | 'not_sold') => void;
}) {
  const found = result?.found === true;
  return (
    <Modal data-dialog-pos-sale-unresolved
      open
      /* THE ONE DIALOG ON THIS SCREEN THAT CANNOT BE DISMISSED WITH ESCAPE. Every other exit
         leaves an unresolved attempt behind a button that is disabled with no way to clear it,
         and the cashier has no path back to a working till. */
      dismissible={false}
      /* Required by the primitive, and deliberately inert: with `dismissible` false the close
         control, Escape and the backdrop all do nothing, and this dialog's own button is the
         only exit. Passing the real handler would suggest an exit that is not there. */
      onClose={() => {}}
      title={t('pos.unresolved_title')}
      size="md"
    >
      <div className="space-y-4" data-pos-sale-unresolved="">
        <p className="text-sm text-ink-muted">{t('pos.unresolved_body')}</p>
        {checking && (
          <p className="flex items-center gap-2 text-sm text-ink-muted">
            <Spinner /> {t('pos.unresolved_checking')}
          </p>
        )}
        {error && !checking && (
          <p className="text-sm text-danger-ink" role="alert">
            {t('pos.unresolved_check_failed')}
          </p>
        )}
        {result !== null && !checking && (
          <div className="rounded-md border border-border px-3 py-2 text-sm">
            {found ? (
              <>
                <p className="font-medium">{t('pos.unresolved_found')}</p>
                <p className="mt-1 tabular-nums text-ink-muted">
                  {result.invoice_number}
                  {result.total !== null && ` · ${formatMoney(Number(result.total), result.currency_code ?? currency)}`}
                </p>
              </>
            ) : (
              <p className="font-medium">{t('pos.unresolved_not_found')}</p>
            )}
          </div>
        )}
        {/* THE ACTIONS DECLARE THEMSELVES. check:dialog-reach scores only a container carrying
            data-dialog-actions, so a panel with controls and no declared bar is a FAIL - which is exactly
            what these three refusal dialogs measured on 2026-12-28 once a fixture could produce their
            refusals: "no [data-dialog-actions] bar, and the panel has controls". The bar was already here;
            it just did not say so, and an action nobody can find is an action nobody has measured. */}
        <div data-dialog-actions="" className="flex flex-row-reverse justify-end gap-2 border-t border-border pt-4">
          {result === null ? (
            <Button type="button" onClick={onCheck} disabled={checking}>
              {t('pos.unresolved_check')}
            </Button>
          ) : found ? (
            <Button type="button" onClick={() => onSettled('sold')}>
              {t('pos.unresolved_new_sale')}
            </Button>
          ) : (
            <Button type="button" onClick={() => onSettled('not_sold')}>
              {t('pos.unresolved_charge_again')}
            </Button>
          )}
        </div>
      </div>
    </Modal>
  );
}
