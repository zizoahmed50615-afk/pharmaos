'use client';

import * as React from 'react';

import { cn } from './cn';
import { useVerticalOverflow, VerticalFade } from './overflow-fade';

/**
 * Overlay registry — modal nesting support (RC-A phase 3): Escape closes ONLY
 * the topmost overlay, and the backdrop click belongs to it too. Without this,
 * a ConfirmDialog stacked over an editor Modal closes BOTH on one Escape.
 */
const overlayStack: number[] = [];
let overlaySeq = 0;
/** Body scroll-lock refcount — nested modals release only when ALL close. */
let scrollLocks = 0;

/**
 * INERT REFCOUNT, FOR THE SAME REASON AS THE SCROLL LOCK. React runs a child's effect before its parent's,
 * so a dialog stacked inside another marks the page first and the outer one marks it second. The inner
 * dialog's cleanup then ran first and removed the mark the outer dialog still needed: the page came back
 * to life underneath a dialog that was still open. The count makes the page behind the LAST dialog to
 * close the page that gets its interactivity back, and an element that was already inert for somebody
 * else's reason is never in this map and never unmarked by us.
 */
const inertCounts = new Map<Element, number>();

function markInert(elements: Element[]): void {
  for (const el of elements) {
    const already = inertCounts.get(el);
    if (already !== undefined) {
      inertCounts.set(el, already + 1);
      continue;
    }
    if (el.hasAttribute('inert')) continue;
    el.setAttribute('inert', '');
    inertCounts.set(el, 1);
  }
}

function unmarkInert(elements: Element[]): void {
  for (const el of elements) {
    const already = inertCounts.get(el);
    if (already === undefined) continue;
    if (already <= 1) {
      el.removeAttribute('inert');
      inertCounts.delete(el);
    } else {
      inertCounts.set(el, already - 1);
    }
  }
}

const FIELD_FIRST =
  '[data-autofocus], input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled])';
const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export type ModalSize = 'sm' | 'md' | 'lg' | 'xl';

export interface ModalProps {
  open: boolean;
  onClose: () => void;
  /**
   * Whether the dialog can be dismissed without choosing. True by default, because a dialog a person
   * cannot leave is a trap, and the two invisible exits - Escape and the backdrop - are the ones a
   * keyboard or a hurried pointer reaches for.
   *
   * Pass false for a DECISION THE APP WILL NOT LET PAST: a close-shift that has a discrepancy to
   * explain, a sale that must be voided or completed. That is a per-dialog property and not a
   * primitive default - the primitive cannot know which of its callers is a decision - so it is a
   * prop, and while it is false the close control, Escape and the backdrop all do nothing. The dialog
   * still traps focus: a decision that cannot be dismissed is not a dialog that can be tabbed out of.
   */
  dismissible?: boolean;
  /**
   * A NODE, NOT A STRING. The title was `string` and every caller passed one, which is fine until the
   * title carries an identifier: «أين ذهبت وحدات هذه التشغيلة — LOT-2291» broke after the hyphen at
   * 390 and a lot number split across two lines is two lot numbers to a reader. The fix belongs at the
   * caller (an `Ltr` span with `whitespace-nowrap`), and a type that only accepts a string forbids it.
   * A string is still a node, so every existing caller is unchanged.
   */
  title?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  /** Width preset (className still wins via tailwind-merge when both set). */
  size?: ModalSize;
  /**
   * Pass a label to render a visible close control in the header.
   *
   * Escape and the backdrop have always closed a Modal, and neither is visible:
   * round 1 of the design council could not find a way out of the parked-sales
   * dialog in any of the four parked frames, and the only exit it could name was
   * a key printed in a reminder line at the bottom of the page behind the
   * dialog. A dialog whose exit is invisible is a dialog a cashier has to act on
   * to escape. Opt-in rather than default, because a dialog whose own footer
   * already carries a dismiss action does not need two.
   */
  closeLabel?: string;
}

/**
 * Minimal accessible modal (CLAUDE.md UX rule: never use the browser's default
 * alert/confirm/prompt). Escape closes; clicking the backdrop closes; content
 * click is contained. Focus moves to the dialog on open.
 */
const SIZE_CLASS: Record<ModalSize, string> = {
  sm: 'max-w-sm',
  md: 'max-w-md',
  lg: 'max-w-lg',
  xl: 'max-w-2xl',
};

/** The modality of the last interaction anywhere in the document. Chrome decides :focus-visible from this for a
 *  user focus; a programmatic .focus() gets no ring at all, so the dialog reads it explicitly. */
let lastInteractionWasKeyboard = true;
if (typeof document !== 'undefined') {
  document.addEventListener(
    'keydown',
    () => {
      lastInteractionWasKeyboard = true;
    },
    true,
  );
  document.addEventListener(
    'pointerdown',
    () => {
      lastInteractionWasKeyboard = false;
    },
    true,
  );
}
const openedFromKeyboard = () => lastInteractionWasKeyboard;

/** The dialog's scrolling body, with a measured bottom cue.
 *
 *  A body that scrolls and does not say so severs the last row at its edge - measured on the
 *  catalogue's rejected-import panel at 320 and 390, where the final reason was cut through the
 *  middle of a line with no fade, no ellipsis and no scrollbar. The cue is drawn only while there
 *  is content below, so a dialog that fits is unchanged. */
function ScrollBody({ children }: { children: React.ReactNode }) {
  const { ref, edges } = useVerticalOverflow<HTMLDivElement>();
  return (
    // THE WRAPPER IS A FLEX COLUMN AND THE SCROLLER IS ITS FLEX CHILD. The first version made the
    // scroller `h-full` inside a plain wrapper and measured it at 803px inside a 768px dialog: the
    // height resolved against the parent's auto height, so the body never clamped, the sticky action
    // row was pushed to y832 - outside both the dialog and the 800px viewport - and the frame showed
    // a dialog with no way out. A dialog whose exit is off-screen is a dead end.
    <div className="relative flex min-h-0 flex-1 flex-col overflow-hidden">
      <div ref={ref} className="min-h-0 flex-1 overflow-y-auto">
        {children}
      </div>
      <VerticalFade edges={edges} />
    </div>
  );
}

export function Modal({
  open,
  onClose,
  title,
  children,
  className,
  size = 'md',
  closeLabel,
  dismissible = true,
}: ModalProps) {
  const ref = React.useRef<HTMLDivElement>(null);
  const idRef = React.useRef<number>(0);
  // A DIALOG IS NAMED BY ITS TITLE ELEMENT, not by a copy of the title string. aria-label repeats the
  // text and then the visible heading is a second, unlinked copy: a screen reader announces the name
  // and the reader hears the same sentence twice, and a title that changes while the dialog is open
  // leaves the name stale. aria-labelledby points at the h2, so there is one source.
  const titleId = React.useId();

  // ONCLOSE IS READ THROUGH A REF AND IS NOT A DEPENDENCY OF THE FOCUS EFFECT. It used to be, and every caller
  // passes a fresh closure (`onClose={() => setPayOpen(false)}`), so the effect re-ran on every render of the page
  // and each run called target.focus() on the first focusable. Measured on the pay dialog: the page re-renders on
  // its clock, focus was back on «نقدي» within 450ms of focusing the amount field, and back again within 450ms of
  // focusing «بطاقة» - so a cashier working from the keyboard could not type the tendered amount at all. The
  // dialog could not be filled without a mouse.
  const onCloseRef = React.useRef(onClose);
  onCloseRef.current = onClose;

  React.useEffect(() => {
    if (!open) return;
    const id = ++overlaySeq;
    idRef.current = id;
    overlayStack.push(id);

    scrollLocks += 1;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';

    // THE PAGE BEHIND A MODAL IS INERT, NOT MERELY DARKER. Measured 31 Dec 2026 on 990c966: the scrim
    // was real (black 40%, page 248,250,252 -> 149,150,151, a uniform 0.601 factor) and NOTHING behind it
    // was disabled - no aria-hidden on any child of body, no inert on any ancestor, and focusing the first
    // control in main moved document.activeElement to «اعتماد الرصيد» (focusReachedBehind: true). A dialog
    // that dims what it does not disable is a suggestion: a keyboard can leave it and a pointer can press
    // a control it has covered.
    //
    // `inert` is the platform's own answer - it takes the subtree out of the tab order, out of hit testing
    // and out of the accessibility tree, and Chromium (the shell this product ships in) has had it since
    // 102. Every ancestor's OTHER children are marked, walking up from the panel, so the dialog's own
    // chain stays live while everything beside it is dead. Each mark records whether the element was
    // already inert, and the cleanup removes only what this effect added: a nested dialog must not
    // un-inert the page the outer dialog still covers.
    const covered: Element[] = [];
    let walker: Element | null = ref.current;
    while (walker && walker !== document.body && walker.parentElement) {
      const parent: Element = walker.parentElement;
      for (const sibling of Array.from(parent.children)) {
        if (sibling !== walker) covered.push(sibling);
      }
      walker = parent;
    }
    markInert(covered);

    // WHO HAD FOCUS BEFORE THE DIALOG IS WHO GETS IT BACK. Without this a keyboard user who opens a
    // dialog and closes it lands at the top of the document, having lost their place in a table of
    // fifty rows - and Escape is the only way out for them, so it happens on every cancel. The opener
    // is captured before the dialog takes focus, and restored only if it is still in the document (a
    // trigger that the dialog itself removed has nowhere to return to).
    const opener = document.activeElement as HTMLElement | null;
    // Autofocus: first field when present (forms), else the dialog itself.
    //
    // AND THE FOCUS MUST BE VISIBLE. Programmatic .focus() does not set Chrome's :focus-visible heuristic, so a
    // dialog opened from the keyboard put focus on a real control and drew no ring: measured on the oversell
    // confirmation at 390 and 1440, light and dark, activeElement was the safe action and
    // activeElement.matches(':focus-visible') was false with an empty box-shadow. On a screen where the choice
    // is between cancelling a sale and overselling it, an invisible focus position is the difference between
    // Enter being safe and Enter being a guess.
    //
    // `data-initial-focus` carries the same ring the app's focus-visible rule draws, and it comes off on the
    // first pointer or key interaction - so the dialog always opens with a visible position, and a mouse user
    // who then clicks does not keep a keyboard ring on a control they are not using.
    // A FORM DIALOG OPENS ON ITS FIELD, NOT ON ITS FIRST BUTTON. The comment above says "first field when present"
    // and the selector below said "first focusable", which are different rules: the pay dialog opens on «نقدي»
    // because the three method buttons come before the amount input in the DOM, so the cashier who opened it to
    // type an amount is put on a button and has to Tab. The field is what the dialog was opened for.
    // `[data-autofocus]` stays available for a dialog whose field is not the first one.
    const target = (ref.current?.querySelector<HTMLElement>(FIELD_FIRST) ??
      ref.current?.querySelector<HTMLElement>(FOCUSABLE) ??
      ref.current) as HTMLElement | null;
    target?.focus();
    const clearInitialFocus = () => target?.removeAttribute('data-initial-focus');
    // AND ONLY WHEN THE READER IS DRIVING FROM THE KEYBOARD. A ring on a dialog a mouse user just opened is the
    // inverse annoyance - it points at a control they are not using - so the mark follows the modality of the
    // interaction that opened the dialog: keyboard or none-yet (a keyboard open, F4, or a cold start) marks it,
    // and a dialog opened by a click does not. Chrome's own heuristic cannot answer this for a programmatic
    // focus, which is the whole reason the mark exists.
    if (target && openedFromKeyboard()) {
      target.setAttribute('data-initial-focus', '');
      target.addEventListener('blur', clearInitialFocus, { once: true });
      document.addEventListener('pointerdown', clearInitialFocus, { once: true });
      document.addEventListener('keydown', clearInitialFocus, { once: true });
    }

    const onKey = (e: KeyboardEvent) => {
      if (overlayStack[overlayStack.length - 1] !== id) return;
      if (e.key === 'Escape') {
        if (dismissible) onCloseRef.current();
        return;
      }
      if (e.key === 'Tab' && ref.current) {
        // Focus trap: wrap Tab / Shift+Tab inside this dialog.
        const items = Array.from(ref.current.querySelectorAll<HTMLElement>(FOCUSABLE));
        if (items.length === 0) {
          e.preventDefault();
          return;
        }
        const first = items.at(0);
        const last = items.at(-1);
        if (!first || !last) {
          e.preventDefault();
          return;
        }
        const active = document.activeElement as HTMLElement | null;
        // FOCUS OUTSIDE THE DIALOG COMES BACK IN, IN EITHER DIRECTION. The trap used to wrap only at the
        // two ends, so a focus that was already outside (a browser without inert, a programmatic focus, a
        // control the dialog itself just removed) could tab onward through the page behind: the condition
        // tested `!e.shiftKey && active === last`, which is false when active is a control in main.
        if (!ref.current.contains(active)) {
          e.preventDefault();
          (e.shiftKey ? last : first).focus();
          return;
        }
        if (e.shiftKey && active === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && active === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener('keydown', onKey);

    return () => {
      unmarkInert(covered);
      if (opener && document.contains(opener)) opener.focus();
      const at = overlayStack.indexOf(id);
      if (at >= 0) overlayStack.splice(at, 1);
      document.removeEventListener('keydown', onKey);
      scrollLocks -= 1;
      if (scrollLocks <= 0) document.body.style.overflow = prevOverflow;
    };
  }, [open, dismissible]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      onMouseDown={() => {
        // Backdrop close belongs to THIS overlay only when it is the topmost
        // (the dialog content stopPropagation already shields inner clicks).
        if (dismissible && overlayStack[overlayStack.length - 1] === idRef.current) onClose();
      }}
    >
      <div
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-labelledby={title ? titleId : undefined}
        aria-label={title ? undefined : 'Dialog'}
        tabIndex={-1}
        onMouseDown={(e) => e.stopPropagation()}
        className={cn(
          // C2-3: a dialog taller than the viewport used to scroll the PAGE behind it, so the
          // action row and the title could not be on screen at once and the overlay moved under
          // the pointer. The panel is bounded to the viewport and the BODY scrolls inside it, so
          // the title and the actions stay put while the content moves - which is what a dialog
          // is for. Measured on the import dialog at 390 with a long file list.
          'flex max-h-[var(--dialog-max-h)] w-full flex-col rounded-[var(--radius-lg)] border border-border bg-panel p-6 shadow-xl outline-none',
          SIZE_CLASS[size],
          className,
        )}
      >
        {title && (
          <div className="mb-4 flex items-start justify-between gap-3">
            <h2 id={titleId} className="text-lg font-bold text-ink">
              {title}
            </h2>
            {closeLabel && dismissible && (
              <button
                type="button"
                aria-label={closeLabel}
                data-modal-close=""
                onClick={onClose}
                className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded text-xl text-ink-muted hover:bg-surface hover:text-ink focus-visible:ring-2 focus-visible:ring-primary-500"
              >
                ×
              </button>
            )}
          </div>
        )}
        <ScrollBody>{children}</ScrollBody>
      </div>
    </div>
  );
}
