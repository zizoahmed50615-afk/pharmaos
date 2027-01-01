'use client';

import * as React from 'react';

import { Button } from './button';
import { Modal } from './modal';

export interface ConfirmDialogProps {
  open: boolean;
  onClose: () => void;
  onConfirm: () => void;
  title: string;
  message: React.ReactNode;
  confirmLabel: string;
  cancelLabel: string;
  /** Busy state — both buttons disable while the confirmed mutation runs. */
  pending?: boolean;
  /** Default true: irreversible actions confirm with the danger button. */
  danger?: boolean;
  /**
   * WHAT WENT WRONG, SAID IN THE DIALOG THAT ASKED. A confirmation whose refusal arrives as a toast in
   * the opposite corner leaves the dialog sitting there unchanged, and the person reads the panel as
   * "nothing happened" - or as "the button is broken". The caller formats the sentence (it owns the
   * language) and this primitive renders it above the actions, announced, and stays open.
   */
  error?: React.ReactNode;
  /**
   * THE PRIMARY BECOMES THE WAY OUT WHEN THE CONFIRM HAS JUST FAILED.
   *
   * A refusal that leaves the same blue primary sitting under it says "press me again" about the one
   * action that has just been proved wrong, and pressing it again fails the same way - measured on
   * 990c966, 31 Dec 2026: the dialog showed «بيانات غير صالحة، راجع الحقول» with «اعتماد الرصيد» still
   * enabled and blue. The fix is not behind the dialog, so the honest primary is one that takes the
   * person to where the fix is: it closes the dialog, keeping the sentence readable up to that point.
   * Retrying the identical figure cannot succeed, and a disabled button would say nothing at all.
   * The caller supplies the words, because this package stays i18n-free.
   */
  errorPrimaryLabel?: string;
}

/**
 * App-standard confirmation for irreversible actions (CLAUDE.md UX rule:
 * never the browser's alert/confirm/prompt). A thin, label-injected wrapper
 * over Modal — labels come from callers so this package stays i18n-free.
 * (Phase 0b: gains an overlay registry so nested dialogs scope Escape to the
 * topmost layer.)
 */
export function ConfirmDialog({
  open,
  onClose,
  onConfirm,
  title,
  message,
  confirmLabel,
  cancelLabel,
  pending,
  danger = true,
  error,
  errorPrimaryLabel,
}: ConfirmDialogProps) {
  return (
    // No closeLabel: the footer below already carries the dismiss action, and the
    // Modal's own rule says a dialog with a footer dismiss does not need a second
    // one. Rendered here it also sat at the same x as the x of whatever dialog
    // opened it, so two identical glyphs closed two different things.
    // WHILE THE CONFIRMED MUTATION RUNS, THE DIALOG IS NOT DISMISSIBLE BY ANY EXIT. Escape or a backdrop
    // click during a running approval would close the panel while the answer is still in flight, and the
    // person would be left with no statement about whether the thing they confirmed happened. That is a
    // narrower rule than "a destructive dialog cannot be dismissed": it applies only while `pending`.
    <Modal open={open} onClose={onClose} title={title} className="max-w-md" dismissible={!pending}>
      <div className="space-y-4">
        <div className="text-sm leading-relaxed text-ink">{message}</div>
        {error ? (
          <p role="alert" className="text-sm leading-6 text-danger">
            {error}
          </p>
        ) : null}
        {/* THE ACTIONS DECLARE THEMSELVES, ONCE FOR EVERY CONFIRM DIALOG IN THE PRODUCT.
            check:dialog-reach scores only a container carrying data-dialog-actions; without it a panel with
            controls and no declared bar is a FAIL, and without the marker the check cannot tell a dialog whose
            actions are in a footer from one whose actions are loose in the body. Declared here rather than in
            each caller: this primitive draws the footer for every ConfirmDialog, and a contract repeated in
            thirty files is a contract thirty files can each get wrong. */}
        <div data-dialog-actions="" className="flex justify-end gap-2 border-t border-border pt-4">
          <Button type="button" variant="outline" onClick={onClose} disabled={pending}>
            {cancelLabel}
          </Button>
          {error && errorPrimaryLabel ? (
            // THE CONFIRM HAS FAILED: the primary is the way to the thing that needs fixing.
            <Button type="button" variant="primary" onClick={onClose}>
              {errorPrimaryLabel}
            </Button>
          ) : (
            <Button
              type="button"
              variant={danger ? 'danger' : 'primary'}
              onClick={onConfirm}
              disabled={pending}
            >
              {confirmLabel}
            </Button>
          )}
        </div>
      </div>
    </Modal>
  );
}
