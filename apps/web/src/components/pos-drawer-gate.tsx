'use client';

/**
 * The drawer gate, in one place and testable (decided 17 Dec).
 *
 * A sale belongs to a drawer and to a person: the API refuses a sale with no
 * open cash session (E-CSH-005). The rule is only acceptable because the block
 * is one step deep and the cashier can clear it from the screen they are
 * standing on, so this component is not a warning — it is the way out. It names
 * the reason in plain Arabic and carries the action that opens the session with
 * the opening float, without leaving the sale screen and without touching the
 * cart the cashier has already built.
 *
 * Why refusing is right here and wrong for the tax gate: a missing ETA
 * credential or an unactivated device cannot be fixed by the person at the till,
 * so blocking on it costs a patient their medicine. A missing drawer session is
 * one tap away, and the same person fixes it.
 *
 * It renders nothing while a session is open or while the answer is still on its
 * way: a block that appears before the server has answered would teach a cashier
 * to ignore it, which is how a real block gets ignored on the day it matters.
 */
import { Button, Input, Label, Modal } from '@pharmaos/ui';
import { useState } from 'react';

import { t } from '@/lib/i18n';

export interface PosDrawerGateProps {
  /** Controlled by the page, so the primary control can open this dialog directly. */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  /** The API says this cashier has no open session in this branch. */
  blocked: boolean;
  /** The open-session request is in flight. */
  busy?: boolean;
  /** The last open-session attempt's sentence, already translated. */
  error?: string | null;
  /** Open the session with the float the cashier typed. */
  onOpen: (openingFloat: string) => void;
  /**
   * HIDE THE CARD BELOW sm, AND ONLY THE CARD. At 390 with a cart the card sat entirely behind the
   * sticky bar, so it was hidden - by a wrapper around this whole component, which took the dialog with
   * it. The cashier pressed the bar's «افتح الوردية», the dialog mounted inside a `display:none`
   * subtree, and the screen did nothing at all: no dialog, no sentence, no way out. The page still
   * decides when the card is hidden (it knows the cart); the component decides what that hides, and
   * the dialog is not it.
   */
  hideCardBelowSm?: boolean;
}

export function PosDrawerGate({
  blocked,
  busy = false,
  error = null,
  onOpen,
  open: controlledOpen,
  onOpenChange,
  hideCardBelowSm = false,
}: PosDrawerGateProps) {
  const [uncontrolledOpen, setUncontrolledOpen] = useState(false);
  const open = controlledOpen ?? uncontrolledOpen;
  const setOpen = onOpenChange ?? setUncontrolledOpen;
  const [openingFloat, setOpeningFloat] = useState('0');

  if (!blocked) return null;

  const submit = () => {
    if (busy) return;
    onOpen(openingFloat.trim() === '' ? '0' : openingFloat.trim());
  };

  return (
    <>
      <div className={hideCardBelowSm ? 'max-sm:hidden' : undefined}>
        <div
          className="mb-3 rounded-[var(--radius-md)] border border-danger-border bg-danger-soft px-3 py-2 text-sm text-danger-ink"
          data-pos-drawer-gate=""
          role="status"
        >
          <p className="font-medium">{t('pos.drawer_closed_title')}</p>
          <p className="mt-1 text-xs">{t('pos.drawer_closed_body')}</p>
          {/* Round three, two seats: this button and the bar's primary control were the same
              action twice, 60px apart. The card states the condition; the primary control in
              the bar performs it, and the card no longer carries a second copy. The dialog
              itself is unchanged - the bar opens it. */}
          {!onOpenChange && (
            <Button
              type="button"
              variant="outline"
              className="mt-2"
              data-drawer-open-action=""
              onClick={() => setOpen(true)}
            >
              {t('pos.drawer_open_action')}
            </Button>
          )}
        </div>
      </div>

      {open && (
        <Modal open onClose={() => setOpen(false)} title={t('pos.drawer_open_action')}>
          <form
            className="space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              submit();
            }}
          >
            <p className="text-sm text-ink">{t('pos.drawer_closed_body')}</p>
            <div className="space-y-1.5">
              <Label htmlFor="drawer-opening-float">{t('pos.drawer_open_float')}</Label>
              <Input
                id="drawer-opening-float"
                aria-label={t('pos.drawer_open_float')}
                inputMode="decimal"
                value={openingFloat}
                data-drawer-opening-float=""
                onChange={(e) => setOpeningFloat(e.target.value)}
              />
            </div>
            {error && (
              <p role="alert" className="text-sm text-danger">
                {error}
              </p>
            )}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setOpen(false)}>
                {t('pos.drawer_open_cancel')}
              </Button>
              <Button type="submit" disabled={busy}>
                {busy ? t('pos.drawer_opening') : t('pos.drawer_open_confirm')}
              </Button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}
