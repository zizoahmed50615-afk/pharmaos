'use client';

import * as React from 'react';

import { cn } from './cn';
import { Icon } from './icon';
import { LayerContext, setTopOpenLayer } from './popover';

/**
 * How many drawers are open right now. The body scroll lock is not re-entrant on its own: two open
 * drawers both save "the overflow before I opened", the second saves "hidden", and when both close
 * the page is left locked. A count is what makes the last one out restore what the first one found.
 */
let openDrawers = 0;
let overflowBeforeLock: string | null = null;

export interface DrawerItem {
  href: string;
  label: React.ReactNode;
  icon?: React.ReactNode;
  /** The page the reader is on. Rendered with aria-current="page". */
  current?: boolean;
}

export interface DrawerProps {
  open: boolean;
  onClose: () => void;
  /** Announced as the drawer's name; also the visible heading. */
  title: string;
  items?: DrawerItem[];
  children?: React.ReactNode;
  /** Which inline edge the panel comes from. Logical, never left or right. */
  side?: 'start' | 'end';
  /**
   * Render the panel where it sits, with no scrim and no fixed positioning.
   *
   * For a documentation surface that has to show the drawer's own body - the
   * design route - without covering the page it is documenting. A screen never
   * wants this; a screen wants the overlay.
   */
  inline?: boolean;
  /**
   * The panel's width above md, as a class. A token, and a PROP rather than a
   * constant: a confirm, a filter panel and a navigation sheet are three
   * different widths, and one value for all of them is the same mistake as the
   * single hard-coded 320 that put the panel off the screen at 390.
   */
  width?: string;
  /**
   * Whether a click on the scrim dismisses. False for a drawer that is confirming
   * something destructive: a cashier's palm should not dismiss a delete, and the
   * scrim then says so rather than looking broken when nothing happens.
   */
  dismissOnScrim?: boolean;
  /**
   * Whether the header carries a close control. False for a destructive confirm, where the explicit
   * cancel is the way out: two visible dismiss controls, one of them the smaller target, is how a
   * mis-tap deletes something.
   */
  showClose?: boolean;
  /**
   * The accessible name of the close control, supplied by the caller. REQUIRED, not defaulted: an
   * aria-label is read aloud to someone who cannot see the screen to correct it, so a primitive must
   * not carry a language, and a default would carry one for every caller who forgets.
   */
  closeLabel: string;
  /**
   * The accessible name of the scrim when a click on it does not dismiss. Required for the same
   * reason: the scrim looks broken otherwise, and the sentence that explains it is the caller's to
   * write in the reader's language.
   */
  scrimLockedLabel: string;
  className?: string;
}

/**
 * A navigation drawer: a scrim, a panel, and a list that says where you are.
 *
 * The 390 defect this replaces was a hand-rolled panel per screen, and the two
 * things it kept getting wrong were the scrim (present or not depending on the
 * screen) and the current page (never marked, so a reader could not tell which
 * item they were on). Both are properties of the primitive now: the scrim is
 * always there and closes the drawer, and `current` renders aria-current="page"
 * rather than a colour that only sighted readers can see.
 */
export function Drawer({
  open,
  onClose,
  title,
  items,
  children,
  side = 'start',
  inline = false,
  width = 'md:w-80',
  dismissOnScrim = true,
  showClose = true,
  closeLabel,
  scrimLockedLabel,
  className,
}: DrawerProps) {
  const panelRef = React.useRef<HTMLDivElement>(null);
  const overlayRef = React.useRef<HTMLDivElement>(null);
  const returnTo = React.useRef<HTMLElement | null>(null);

  // A drawer opening closes any page popover: correct stacking of a stale control is still a stale
  // control, and a panel dimmed under a scrim is one nobody can use.
  React.useEffect(() => {
    if (inline) return undefined;
    setTopOpenLayer(open ? 1 : 0);
    // And on the document itself, so the rule holds even when a bundler hands the popover a second
    // copy of this module - which is exactly what happened: the effect fired and the popover's
    // module-level counter never saw it.
    if (open) document.documentElement.dataset.overlayOpen = '1';
    else delete document.documentElement.dataset.overlayOpen;
    return () => {
      setTopOpenLayer(0);
      delete document.documentElement.dataset.overlayOpen;
    };
  }, [open, inline]);

  React.useEffect(() => {
    if (!open || inline) return undefined;
    // Where focus came from, so it can go back there. Captured before the panel takes focus.
    returnTo.current = (document.activeElement as HTMLElement) ?? null;
    const panel = panelRef.current;
    const focusables = () =>
      Array.from(
        panel?.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ) ?? [],
      );

    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        onClose();
        return;
      }
      // The trap. Tab and Shift+Tab cycle inside the panel and never reach the page
      // behind it; without this the drawer is a visual overlay over a page a keyboard
      // user can still walk into.
      if (event.key !== 'Tab') return;
      const items = focusables();
      if (items.length === 0) {
        event.preventDefault();
        panel?.focus();
        return;
      }
      const first = items[0] as HTMLElement;
      const last = items[items.length - 1] as HTMLElement;
      const active = document.activeElement;
      if (event.shiftKey && (active === first || active === panel)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && active === last) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener('keydown', onKey);
    // The panel takes focus on open, so a keyboard user lands inside the thing that
    // just appeared rather than at the top of the page behind it.
    panel?.focus();

    // The page behind is inert: no scroll, and nothing reachable by a screen reader's
    // virtual cursor. The scrim covers it visually, which is not the same thing.
    openDrawers += 1;
    if (openDrawers === 1) {
      overflowBeforeLock = document.body.style.overflow;
      document.body.style.overflow = 'hidden';
    }
    const hidden: { el: Element; ariaHidden: string | null; inert: boolean }[] = [];
    let node: Element | null = overlayRef.current;
    while (node && node.parentElement && node.parentElement !== document.body) {
      for (const sibling of Array.from(node.parentElement.children)) {
        if (sibling === node) continue;
        hidden.push({
          el: sibling,
          ariaHidden: sibling.getAttribute('aria-hidden'),
          inert: (sibling as HTMLElement).inert === true,
        });
        sibling.setAttribute('aria-hidden', 'true');
        (sibling as HTMLElement).inert = true;
      }
      node = node.parentElement;
    }

    return () => {
      document.removeEventListener('keydown', onKey);
      openDrawers = Math.max(0, openDrawers - 1);
      if (openDrawers === 0) {
        document.body.style.overflow = overflowBeforeLock ?? '';
        overflowBeforeLock = null;
      }
      for (const entry of hidden) {
        if (entry.ariaHidden === null) entry.el.removeAttribute('aria-hidden');
        else entry.el.setAttribute('aria-hidden', entry.ariaHidden);
        (entry.el as HTMLElement).inert = entry.inert;
      }
      // Focus goes back where it came from, so a keyboard user is where they were
      // rather than at the top of the document.
      returnTo.current?.focus?.();
    };
  }, [open, inline, onClose]);

  if (!open) return null;

  const panel = (
    <div
      ref={panelRef}
      role="dialog"
      aria-modal={inline ? undefined : 'true'}
      aria-label={title}
      tabIndex={-1}
      className={cn(
        // THE PANEL NEEDS AN EDGE, and it had none: `bg-panel` against the page is a fill change of a few
        // percent, and measured on the rendered pixels the dark drawer's boundary was 1.12:1 - a dialog with
        // no boundary at all. A 1px `--surface-edge` line is the boundary; the shadow stays the lift.
        'flex max-w-full flex-col border border-[var(--surface-edge)] bg-panel outline-none',
        inline
          ? 'relative h-full w-72 shadow-none'
          : [
              // One primitive, two placements, chosen by WIDTH rather than by the caller.
              // Below md it is a bottom sheet: inset by the page margin, flush to the bottom,
              // rounded at the top, and capped so the scrim stays visible above it - a sheet
              // flush to all four edges reads as a page rather than as something you dismiss.
              // From md up it is a side panel whose width comes from the prop.
              'absolute shadow-lg',
              'max-md:inset-x-[var(--page-margin)] max-md:bottom-0 max-md:w-auto max-md:max-h-[85vh]',
              'max-md:rounded-t-2xl max-md:shadow-[0_-8px_24px_-12px_rgb(0_0_0/0.45)]',
              'md:inset-y-0 md:w-80',
              width,
              side === 'start' ? 'md:start-0' : 'md:end-0',
            ],
        className,
      )}
    >
      {/* One header height for every drawer, whether or not it carries a close control. Sizing the
          row by its tallest child made the nav sheet 76px and the confirm 58px in the same set - the
          header became a consequence of its contents rather than a token, which is the thing a design
          system exists to stop. 64px holds the 44px target with 10px above and below it. */}
      <div className="flex min-h-16 items-center justify-between border-b border-border p-2 ps-4">
        <h2 className="text-base font-semibold text-ink">{title}</h2>
        {showClose ? (
          <button
            type="button"
            onClick={onClose}
            aria-label={closeLabel}
            // The hit box is 44x44 at every width, and the GLYPH stays the size it was: the ink was
            // 17x32, which seat 2 called "the smallest thing on the panel and the only thing a hand
            // has to hit". A bigger glyph would have been a different design; a bigger target is the
            // fix. The focus ring is what makes it findable by keyboard.
            className={cn(
              'flex h-11 w-11 items-center justify-center rounded-md text-ink-muted',
              'hover:bg-surface-2 focus-visible:outline focus-visible:outline-2',
              'focus-visible:outline-offset-2 focus-visible:outline-primary-500',
            )}
          >
            {/* The box was 44px and the ink was 6px - "a speck floating in a 64px header". A target
                nobody can see is half a fix, so the glyph is the shared close icon at 20px, which
                paints at the size it says. The box and the ring are unchanged. */}
            <Icon name="close" size={20} />
          </button>
        ) : null}
      </div>
      {items ? (
        <nav className="min-h-0 flex-1 overflow-y-auto p-2">
          <ul className="flex flex-col gap-1">
            {items.map((item) => (
              <li key={item.href}>
                <a
                  href={item.href}
                  aria-current={item.current ? 'page' : undefined}
                  className={cn(
                    // The row is a control, so it carries the control floor: measured at 36px with
                    // `p-2 text-sm` alone, against a 44px floor everywhere else in the product. The
                    // height comes from the token rather than a number, so the floor moves once.
                    'relative flex min-h-[var(--control-h-md)] items-center gap-2 rounded-md p-2 text-sm',
                    item.current
                      ? 'bg-primary-50 font-semibold text-primary-700'
                      : 'text-ink hover:bg-surface-2',
                  )}
                >
                  {/* The current item carries a NON-COLOUR marker: a bar on the inline-start edge,
                      plus the weight that was already there. A tint alone is a near-miss - one
                      competent reader registers it and two do not, which is exactly the spread the
                      council returned on R1.10 (10, 8, 6) - and it disappears in greyscale, in
                      bright light, and for a reader who is colour-blind. */}
                  {item.current ? (
                    <span
                      aria-hidden="true"
                      data-current-bar=""
                      className="absolute inset-y-1 start-0 w-1 rounded-full bg-primary-600"
                    />
                  ) : null}
                  {item.icon}
                  <span>{item.label}</span>
                </a>
              </li>
            ))}
          </ul>
        </nav>
      ) : null}
      {children}
    </div>
  );

  // The panel provides its layer, so anything that opens inside the drawer takes the next one above
  // it and a popover on the page stays below the drawer's scrim. One rule, applied once.
  if (inline) return <LayerContext.Provider value={1}>{panel}</LayerContext.Provider>;

  return (
    <div ref={overlayRef} className="fixed inset-0 z-50">
      {/* The scrim is a button: clicking it closes, and it is reachable by a
          pointer without pretending to be part of the page. */}
      <button
        type="button"
        aria-label={dismissOnScrim ? closeLabel : scrimLockedLabel}
        onClick={dismissOnScrim ? onClose : undefined}
        className={cn(
          'absolute inset-0 h-full w-full bg-black/40',
          dismissOnScrim ? 'cursor-default' : 'cursor-not-allowed',
        )}
      />
      <LayerContext.Provider value={1}>{panel}</LayerContext.Provider>
    </div>
  );
}
