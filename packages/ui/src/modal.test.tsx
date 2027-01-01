import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { ConfirmDialog } from './confirm-dialog';
import { Modal } from './modal';

/** Wave UX: the overlay registry — Escape and backdrop close belong to the
 * TOPMOST overlay only, so a ConfirmDialog stacked over an editor Modal never
 * closes both layers at once. */
describe('Modal overlay stack', () => {
  it('Escape closes only the topmost modal', () => {
    const closeBottom = vi.fn();
    const closeTop = vi.fn();
    render(
      <>
        <Modal open onClose={closeBottom} title="bottom">
          <p>bottom content</p>
        </Modal>
        <Modal open onClose={closeTop} title="top">
          <p>top content</p>
        </Modal>
      </>,
    );
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(closeTop).toHaveBeenCalledTimes(1);
    expect(closeBottom).not.toHaveBeenCalled();
  });

  it('after the top modal unmounts, Escape reaches the next one', () => {
    const closeBottom = vi.fn();
    const { rerender } = render(
      <>
        <Modal open onClose={closeBottom} title="bottom">
          x
        </Modal>
        <Modal open onClose={vi.fn()} title="top">
          y
        </Modal>
      </>,
    );
    rerender(
      <>
        <Modal open onClose={closeBottom} title="bottom">
          x
        </Modal>
      </>,
    );
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(closeBottom).toHaveBeenCalledTimes(1);
  });
});

describe('ConfirmDialog', () => {
  it('calls onConfirm once per confirm click and onClose on cancel', () => {
    const onConfirm = vi.fn();
    const onClose = vi.fn();
    render(
      <ConfirmDialog
        open
        onClose={onClose}
        onConfirm={onConfirm}
        title="t"
        message="m"
        confirmLabel="OK"
        cancelLabel="Cancel"
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'OK' }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('disables both buttons while pending', () => {
    render(
      <ConfirmDialog
        open
        onClose={vi.fn()}
        onConfirm={vi.fn()}
        title="t"
        message="m"
        confirmLabel="OK"
        cancelLabel="Cancel"
        pending
      />,
    );
    expect(screen.getByRole('button', { name: 'OK' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeDisabled();
  });
});

/** THE DIALOG OPENS WITH A VISIBLE FOCUS POSITION.
 *
 * Programmatic .focus() does not set Chrome's :focus-visible heuristic, so a dialog opened from the keyboard put
 * focus on a real control and drew no ring: measured on the oversell confirmation at 390 and 1440, light and
 * dark, activeElement was the safe action, matches(':focus-visible') was false and the box-shadow was empty. On
 * a screen where the choice is between cancelling a sale and overselling it, that is the difference between
 * Enter being safe and Enter being a guess.
 *
 * jsdom cannot evaluate :focus-visible, so this asserts the MECHANISM the ring hangs on: the initial target
 * carries data-initial-focus, and the marker comes off on the first key or pointer interaction so a mouse user
 * does not keep a keyboard ring on a control they are not using.
 */
describe('Modal initial focus is visible', () => {
  it('marks the first focusable element and clears the mark on the first interaction', () => {
    render(
      <Modal open onClose={() => {}} title="confirm">
        <button type="button">إلغاء</button>
      </Modal>,
    );
    const target = screen.getByRole('button', { name: 'إلغاء' });
    expect(document.activeElement).toBe(target);
    expect(target.hasAttribute('data-initial-focus')).toBe(true);
    fireEvent.keyDown(document, { key: 'Tab' });
    expect(target.hasAttribute('data-initial-focus')).toBe(false);
  });

  it('does not mark a dialog a pointer opened', () => {
    // A ring on a dialog a mouse user just opened points at a control they are not using - the inverse
    // annoyance. The mark follows the modality of the opening interaction.
    fireEvent.pointerDown(document.body);
    render(
      <Modal open onClose={() => {}} title="clicked open">
        <button type="button">إلغاء</button>
      </Modal>,
    );
    const target = screen.getByRole('button', { name: 'إلغاء' });
    expect(document.activeElement).toBe(target);
    expect(target.hasAttribute('data-initial-focus')).toBe(false);
    // ...and the next keyboard open marks again, because the modality moved back.
    fireEvent.keyDown(document, { key: 'Escape' });
  });

  it('opens on its field, not on a button that comes before it in the DOM', () => {
    // The pay dialog: three method buttons, then the amount field. "First focusable" put the cashier on «نقدي».
    render(
      <Modal open onClose={() => {}} title="pay">
        <button type="button">نقدي</button>
        <button type="button">بطاقة</button>
        <input aria-label="المبلغ المستلم" />
      </Modal>,
    );
    expect(document.activeElement).toBe(screen.getByLabelText('المبلغ المستلم'));
  });

  it('falls back to the dialog itself when it has no focusable child', () => {
    render(
      <Modal open onClose={() => {}} title="plain">
        <p>no controls here</p>
      </Modal>,
    );
    const dialog = screen.getByRole('dialog');
    expect(document.activeElement).toBe(dialog);
    expect(dialog.hasAttribute('data-initial-focus')).toBe(true);
  });
});

/**
 * A DIALOG WHOSE FOCUS IS TAKEN BACK ON EVERY RENDER CANNOT BE FILLED.
 *
 * The Modal's focus effect listed `onClose` in its dependencies and every caller passes a fresh closure, so each
 * render of the page re-ran it and re-focused the first focusable. Measured on the pay dialog in the harness: focus
 * returned to «نقدي» within 450ms of focusing the amount field, and within 450ms of focusing «بطاقة». The reader
 * could reach the dialog and nothing else in it.
 *
 * A re-render is a re-render: this proves the failure mode without a browser.
 */
describe('Modal focus survives a re-render', () => {
  it('keeps focus on the field the reader chose when the dialog re-renders with a new onClose', () => {
    // The reader is on the SECOND field - a control the dialog's own initial focus does not pick. With `onClose`
    // in the effect's dependencies, a re-render re-ran the focus and put them back on the first field, which is the
    // pay dialog's failure: the amount field could not keep focus long enough to type into.
    const dialog = (onClose: () => void) => (
      <Modal open onClose={onClose} title="pay">
        <input aria-label="البحث" />
        <input aria-label="المبلغ المستلم" />
      </Modal>
    );
    const { rerender } = render(dialog(() => {}));
    const amount = screen.getByLabelText('المبلغ المستلم');
    amount.focus();
    expect(document.activeElement).toBe(amount);

    // The parent re-renders on its clock, and a caller that writes the handler inline hands the dialog a new
    // function each time - the exact shape that used to move focus.
    rerender(dialog(() => {}));
    expect(document.activeElement).toBe(amount);
  });

  it('still closes on Escape after a re-render, because onClose is read through a ref', () => {
    const first = vi.fn();
    const second = vi.fn();
    const { rerender } = render(
      <Modal open onClose={first} title="pay">
        <input aria-label="المبلغ المستلم" />
      </Modal>,
    );
    rerender(
      <Modal open onClose={second} title="pay">
        <input aria-label="المبلغ المستلم" />
      </Modal>,
    );
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(first).not.toHaveBeenCalled();
    expect(second).toHaveBeenCalledTimes(1);
  });
});

describe('what a modal does to the page behind it', () => {
  it('marks every background sibling inert while it is open, and unmarks on close', () => {
    // MEASURED 31 Dec 2026 on 990c966: the scrim was real and nothing behind it was disabled - no inert,
    // no aria-hidden, and a control in main could take focus while the dialog was open.
    function Page({ open }: { open: boolean }) {
      return (
        <div>
          <main data-testid="page">
            <button type="button">اعتماد الرصيد</button>
          </main>
          <Modal open={open} onClose={() => {}} title="t">
            <p>dialog</p>
          </Modal>
        </div>
      );
    }
    const { rerender, unmount } = render(<Page open />);
    expect(screen.getByTestId('page')).toHaveAttribute('inert');
    rerender(<Page open={false} />);
    expect(screen.getByTestId('page')).not.toHaveAttribute('inert');
    unmount();
  });

  it('does not un-inert the page an outer dialog still covers', () => {
    function Nested({ inner }: { inner: boolean }) {
      return (
        <div>
          <main data-testid="page">
            <button type="button">page control</button>
          </main>
          <Modal open onClose={() => {}} title="outer">
            <Modal open={inner} onClose={() => {}} title="inner">
              <p>inner</p>
            </Modal>
          </Modal>
        </div>
      );
    }
    const { rerender } = render(<Nested inner />);
    expect(screen.getByTestId('page')).toHaveAttribute('inert');
    rerender(<Nested inner={false} />);
    expect(screen.getByTestId('page')).toHaveAttribute('inert');
  });

  it('pulls focus back into the dialog when it is outside and Tab is pressed', () => {
    function Page() {
      return (
        <div>
          <main>
            <button type="button">outside</button>
          </main>
          <Modal open onClose={() => {}} title="t">
            <button type="button">inside</button>
          </Modal>
        </div>
      );
    }
    render(<Page />);
    const outside = screen.getByRole('button', { name: 'outside' });
    outside.focus();
    expect(document.activeElement).toBe(outside);
    fireEvent.keyDown(document, { key: 'Tab' });
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'inside' }));
  });

  it('gives focus back to whatever opened it', () => {
    function Page({ open }: { open: boolean }) {
      return (
        <div>
          <button type="button">فتح</button>
          <Modal open={open} onClose={() => {}} title="t">
            <button type="button">داخل</button>
          </Modal>
        </div>
      );
    }
    const { rerender } = render(<Page open={false} />);
    const opener = screen.getByRole('button', { name: 'فتح' });
    opener.focus();
    rerender(<Page open />);
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'داخل' }));
    rerender(<Page open={false} />);
    expect(document.activeElement).toBe(opener);
  });

  it('a running confirmation cannot be dismissed by Escape', () => {
    const onClose = vi.fn();
    render(
      <ConfirmDialog
        open
        onClose={onClose}
        onConfirm={vi.fn()}
        title="t"
        message="m"
        confirmLabel="اعتماد"
        cancelLabel="إلغاء"
        pending
      />,
    );
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).not.toHaveBeenCalled();
  });
});

describe('ConfirmDialog after a refusal', () => {
  it('the primary stops offering the action that just failed', () => {
    // MEASURED ON 990c966, 31 Dec 2026: the dialog showed «بيانات غير صالحة، راجع الحقول» with
    // «اعتماد الرصيد» still enabled and blue, so the one control on screen said "press me again" about
    // the action that had just been proved wrong. The fix is behind the dialog, so the primary becomes
    // the way back to it: it closes, and the sentence stays readable up to that point.
    const onConfirm = vi.fn();
    const onClose = vi.fn();
    render(
      <ConfirmDialog
        open
        onClose={onClose}
        onConfirm={onConfirm}
        title="اعتماد الرصيد"
        message="تأكيد"
        confirmLabel="اعتماد الرصيد"
        cancelLabel="إلغاء"
        error="رقم المخزون لا يطابق الرفوف في 2026-12-30: الرفوف كانت تساوي 3000.00"
        errorPrimaryLabel="إغلاق وتصحيح الرقم"
      />,
    );
    const primary = screen.getByRole('button', { name: 'إغلاق وتصحيح الرقم' });
    expect(screen.queryByRole('button', { name: 'اعتماد الرصيد' })).toBeNull();
    fireEvent.click(primary);
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it('without a refusal the confirm is still the confirm', () => {
    const onConfirm = vi.fn();
    render(
      <ConfirmDialog
        open
        onClose={vi.fn()}
        onConfirm={onConfirm}
        title="t"
        message="m"
        confirmLabel="اعتماد الرصيد"
        cancelLabel="إلغاء"
        errorPrimaryLabel="إغلاق وتصحيح الرقم"
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'اعتماد الرصيد' }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });
});
