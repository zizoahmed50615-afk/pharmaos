'use client';

import * as React from 'react';

import { cn } from './cn';
import { Icon } from './icon';
import { IconSlot } from './icon-slot';

/**
 * Which stacking layer a surface is on.
 *
 * A popover has to paint above the thing that opened it and below anything that opens over it, and
 * z-index numbers scattered across screens is how that goes wrong quietly. The Drawer provides its
 * own layer through this context; a popover reads the nearest one and takes the next above it, so
 * "inside a drawer" and "on the page" are the same rule applied once rather than two special cases.
 */
export const LayerContext = React.createContext(0);

/**
 * The highest layer that is currently open, so a popover can stop existing when something opens over
 * it. Correct stacking of a stale control is still a stale control: a page popover dimmed under a
 * drawer's scrim is a control nobody can use, and the answer is not to style it.
 */
let topOpenLayer = 0;
const topLayerListeners = new Set<() => void>();

export function setTopOpenLayer(layer: number): void {
  topOpenLayer = layer;
  topLayerListeners.forEach((listener) => listener());
}

export function getTopOpenLayer(): number {
  return topOpenLayer;
}

function subscribeTopLayer(listener: () => void): () => void {
  topLayerListeners.add(listener);
  return () => {
    topLayerListeners.delete(listener);
  };
}

/**
 * The z-index for a layer. Named, so a screen never writes a number.
 *
 * The scale, in one place: the page's popover sits at 45, the Drawer's overlay at 50, and a popover
 * inside a drawer at 60. That is what makes "a page popover paints BELOW an open drawer's scrim" and
 * "a popover inside a drawer paints ABOVE its panel" true at the same time - the first frame of this
 * round had the page popover at the drawer's own level and it painted over the panel it should have
 * been behind.
 */
/** The tallest a scroll-edge fade may be, in px. Its depth is the clipped row's height, capped here. */
const FADE_BAND = 32;

export const layerZ = (layer: number): number => (layer === 0 ? 45 : 50 + layer * 10);

export interface PopoverProps {
  /** The trigger's label, used to name the panel for a screen reader. */
  label: string;
  trigger: React.ReactNode;
  children: React.ReactNode;
  /** Which inline edge the panel hangs from. Logical, never left or right. */
  align?: 'start' | 'end';
  /**
   * The panel's role, and with it the keyboard model.
   *
   * `menu` for a list of choices: choosing one closes the panel and returns focus to the trigger.
   * `dialog` for a form or a panel of facts: an interaction inside it does not close it, because a
   * form that closes when you touch a field is not a form. Default `dialog`, because a caller who
   * forgets gets the more permissive one.
   */
  role?: 'dialog' | 'menu';
  /**
   * Pins the panel's width. Omit it and the panel is CONTENT-SIZED between a minimum and a maximum:
   * a menu of long medicine names and a two-line note are the same primitive and they are not the
   * same width, and a fixed 288px with 180px of content is 80px of empty panel.
   */
  width?: string;
  /** Opens on mount. For a demo or a test that has to photograph the open state. */
  defaultOpen?: boolean;
  /**
   * Ignores the layer rule - both the close-on-open and the refuse-to-open. DEMO AND TEST ONLY: it
   * exists so the layer pair can be photographed, and nothing that ships may pass it.
   */
  ignoreLayer?: boolean;
  className?: string;
  triggerClassName?: string;
}

/** The gap between the trigger's box and the panel's, in px. */
const GAP = 4;
/**
 * The shortest a capped panel may get. About two rows and the padding: below that a panel is a sliver
 * with no readable content, and overlapping something is the better failure - a reader can still see
 * the panel and scroll it, where a sliver is a panel that has to be guessed at.
 */
const MIN_PANEL_HEIGHT = 160;
/** The page margin the panel keeps from the viewport's edges - the same token the shell uses. */
const margin = (): number => {
  const raw = getComputedStyle(document.documentElement).getPropertyValue('--page-margin').trim();
  const parsed = Number.parseFloat(raw);
  return Number.isFinite(parsed) ? parsed : 24;
};

/**
 * A panel anchored to the control that opened it.
 *
 * Non-modal by definition: no trap, no aria-modal, no scrim. A screen that needs a modal panel uses
 * the Drawer. Focus moves into the panel on open, Tab leaving it closes it and continues after the
 * trigger - the APG behaviour for a non-modal dialog, and what stops a panel hanging open over a page
 * the reader has walked away from.
 *
 * It is `position: fixed`, which is what keeps an `absolute` panel inside a container with
 * `overflow: hidden` from disappearing - the panel is placed against the viewport rather than the
 * container's box. (A portal would be the other way to say it, and packages/ui has no react-dom
 * dependency; fixed placement is the same guarantee for every ancestor except one carrying a
 * transform, which the design route does not use and the test below asserts.) It CLOSES rather than
 * follows when the page scrolls or the viewport changes: a panel that stays where its trigger used to
 * be looks like it belongs to whatever it is now sitting over.
 */
export function Popover({
  label,
  trigger,
  children,
  align = 'start',
  role = 'dialog',
  width,
  defaultOpen = false,
  ignoreLayer = false,
  className,
  triggerClassName,
}: PopoverProps) {
  const [open, setOpen] = React.useState(defaultOpen);
  const [position, setPosition] = React.useState<{
    top: number;
    left: number;
    maxHeight: number;
  } | null>(null);
  // A capped panel has to say that it continues. A fade at the clipped edge is honest at both widths
  // and does not lie about how much is left; a scrollbar is invisible on a touch screen until it is
  // touched, and noise on a 230px desktop panel.
  //
  // The fade may dim only what the container has already clipped, and it stops at the first complete
  // row: its depth is the height of the partial row at that edge, capped at the band. A fixed band
  // taller than the sliver it hides paints a whole sentence at about 1.9:1, which reads as a faint
  // line rather than as "there is more above". Rule and reason: scroll-edges.md.
  const [edges, setEdges] = React.useState({ up: 0, down: 0 });

  // Both edges, and only where a row is actually cut: a permanent top fade on a list scrolled to the
  // top is a lie about content that does not exist, and a fade over a row that is wholly visible
  // dims text someone is meant to read.
  const measureEdges = React.useCallback(() => {
    const scroller = scrollRef.current;
    if (!scroller) return;
    const box = scroller.getBoundingClientRect();
    let up = 0;
    let down = 0;
    for (const row of Array.from(scroller.children) as HTMLElement[]) {
      const r = row.getBoundingClientRect();
      if (r.top < box.top && r.bottom > box.top) up = Math.min(FADE_BAND, r.bottom - box.top);
      if (r.top < box.bottom && r.bottom > box.bottom)
        down = Math.min(FADE_BAND, box.bottom - r.top);
    }
    up = Math.max(0, Math.round(up));
    down = Math.max(0, Math.round(down));
    setEdges((previous) =>
      previous.up === up && previous.down === down ? previous : { up, down },
    );
  }, []);
  const wrapperRef = React.useRef<HTMLDivElement>(null);
  const triggerRef = React.useRef<HTMLButtonElement>(null);
  const panelRef = React.useRef<HTMLDivElement>(null);
  const scrollRef = React.useRef<HTMLDivElement>(null);
  const panelId = React.useId();
  const layer = React.useContext(LayerContext);
  const topOpen = React.useSyncExternalStore(subscribeTopLayer, getTopOpenLayer, () => 0);

  // A layer above this popover's own opens: it closes rather than sitting stale underneath. The same
  // mechanism decides where it paints and whether it should exist at all.
  React.useEffect(() => {
    if (!ignoreLayer && open && topOpen > layer) setOpen(false);
  }, [open, topOpen, layer, ignoreLayer]);

  const close = React.useCallback((returnFocus = true) => {
    setOpen(false);
    setPosition(null);
    if (returnFocus) triggerRef.current?.focus();
  }, []);

  // R1.8a: never silently clipped. A fixed element is placed against the viewport UNLESS an ancestor
  // creates a containing block for it - a transform, a filter, a perspective, `contain: paint` or
  // `contain: layout`, or a will-change naming one of those - and then it is clipped exactly as an
  // absolute panel would be, in a way no screenshot explains. Walking up and failing loudly is
  // strictly better than portalling: a portal would have made this silent again the moment someone
  // wrapped a card in an animation.
  React.useEffect(() => {
    // `process` is not typed here: this package is consumed by both the Next.js app and the Vite
    // build, and @types/node is not a dependency of either surface it compiles under. Reading it
    // off globalThis keeps the production check without claiming a Node type this package does not
    // have, and the optional chain is what makes it safe in a browser where `process` is absent.
    const nodeEnv = (globalThis as { process?: { env?: Record<string, string | undefined> } })
      .process?.env?.NODE_ENV;
    if (!open || nodeEnv === 'production') return;
    let node: HTMLElement | null = triggerRef.current;
    while (node && node !== document.documentElement) {
      const style = getComputedStyle(node);
      const containing =
        style.transform !== 'none' ||
        style.filter !== 'none' ||
        style.perspective !== 'none' ||
        style.backdropFilter !== 'none' ||
        /paint|layout/.test(style.contain) ||
        /transform|filter|perspective/.test(style.willChange);
      if (containing) {
        const name = `${node.tagName.toLowerCase()}${node.className ? `.${String(node.className).split(' ')[0]}` : ''}`;
        throw new Error(
          `Popover: an ancestor (${name}) creates a containing block for fixed positioning ` +
            `(${style.transform !== 'none' ? 'transform' : style.filter !== 'none' ? 'filter' : 'contain/will-change'}), ` +
            'so the panel will be clipped by it. Move the popover out of that subtree, or remove the property.',
        );
      }
      node = node.parentElement;
    }
  }, [open]);

  // Where the panel goes. Measured after it renders, because a panel that has not been laid out has
  // no width to place.
  React.useLayoutEffect(() => {
    if (!open) return;
    const triggerBox = triggerRef.current?.getBoundingClientRect();
    const panelBox = panelRef.current?.getBoundingClientRect();
    if (!triggerBox || !panelBox) return;
    const m = margin();
    const viewportWidth = window.innerWidth;
    const rtl = getComputedStyle(triggerRef.current as HTMLElement).direction === 'rtl';
    const onStart = align === 'start';

    // Which physical edge the panel hangs from: inline-start is the right in RTL.
    let fromRight = rtl ? onStart : !onStart;
    let left = fromRight ? triggerBox.right - panelBox.width : triggerBox.left;

    // Flip when there is no room on the declared edge, then cap to the viewport.
    if (left < m) {
      fromRight = false;
      left = triggerBox.left;
    } else if (left + panelBox.width > viewportWidth - m) {
      fromRight = true;
      left = triggerBox.right - panelBox.width;
    }
    left = Math.min(Math.max(m, left), Math.max(m, viewportWidth - m - panelBox.width));

    // Vertical placement, with the same rule as the horizontal one: go where there is room. A trigger
    // near the bottom of the viewport - a control inside a bottom sheet, which is exactly where a
    // phone puts one - would otherwise open its panel off the screen.
    const viewportHeight = window.innerHeight;
    const below = triggerBox.bottom + GAP;
    const above = triggerBox.top - GAP - panelBox.height;
    const spaceBelow = viewportHeight - m - below;
    const spaceAbove = triggerBox.top - GAP - m;
    const fitsBelow = spaceBelow >= panelBox.height;
    const fitsAbove = spaceAbove >= panelBox.height;
    // Prefer below, then above, then the roomier side. And cap to that side's space but never below
    // MIN_PANEL_HEIGHT: a panel that shrinks to a sliver to avoid an overlap is a worse outcome than
    // a panel that overlaps something.
    const top = fitsBelow || (!fitsAbove && spaceBelow >= spaceAbove) ? below : Math.max(m, above);
    const space = viewportHeight - m - top;
    const maxHeight = Math.max(MIN_PANEL_HEIGHT, space);
    setPosition({ top, left, maxHeight });
    const panel = panelRef.current;
    // The provisional state says only "there is more below"; the real depths come from measureEdges,
    // which reads the clipped row's height rather than a band.
    if (panel) setEdges({ up: 0, down: panel.scrollHeight > maxHeight + 1 ? FADE_BAND : 0 });
    requestAnimationFrame(() => measureEdges());
    // measureEdges is a useCallback([]) reading only refs, so its identity never changes: listing
    // it says the truth without making this effect run more often.
  }, [open, align, measureEdges]);

  React.useEffect(() => {
    if (!open) return undefined;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        close();
      }
    };
    const onPointer = (event: MouseEvent) => {
      if (
        !wrapperRef.current?.contains(event.target as Node) &&
        !panelRef.current?.contains(event.target as Node)
      ) {
        close(false);
      }
    };
    // R1.13: the panel closes rather than follows. A panel that stays where its trigger used to be
    // looks like it belongs to whatever it is now sitting over.
    // A scroll INSIDE the panel is the panel being used, not the page moving under it: without this
    // the capped panel closed the moment a reader scrolled it, which is the one thing a capped panel
    // exists to be scrolled.
    const onMove = (event?: Event) => {
      // The demo flag photographs the panel: the scroll rule is suppressed too, because the harness
      // scrolls a control into view before clicking it and that scroll would close the panel the
      // click just opened. The anchor still comes from a real click on the real trigger.
      if (ignoreLayer) return;
      const target = event?.target;
      if (target instanceof Node && panelRef.current?.contains(target)) return;
      close(false);
    };
    document.addEventListener('keydown', onKey);
    document.addEventListener('mousedown', onPointer);
    window.addEventListener('scroll', onMove, true);
    window.addEventListener('resize', onMove);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('mousedown', onPointer);
      window.removeEventListener('scroll', onMove, true);
      window.removeEventListener('resize', onMove);
    };
  }, [open, close, ignoreLayer]);

  // Focus moves into the panel, so a keyboard user lands in it rather than behind it.
  React.useEffect(() => {
    if (!open || !position) return;
    const first = panelRef.current?.querySelector<HTMLElement>(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    );
    (first ?? panelRef.current)?.focus();
  }, [open, position]);

  const onPanelKeyDown = (event: React.KeyboardEvent) => {
    if (event.key !== 'Tab' || event.shiftKey) return;
    const panel = panelRef.current;
    if (!panel) return;
    const focusables = Array.from(
      panel.querySelectorAll<HTMLElement>(
        'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
      ),
    );
    if (focusables[focusables.length - 1] !== document.activeElement) return;
    // Tab off the end: the panel closes and the browser moves focus on from the trigger, which is
    // where the reader was before they opened it.
    event.preventDefault();
    close();
    const trigger = triggerRef.current;
    const focusablesAfter = Array.from(
      document.querySelectorAll<HTMLElement>('a[href], button:not([disabled])'),
    );
    const index = trigger ? focusablesAfter.indexOf(trigger) : -1;
    focusablesAfter[index + 1]?.focus();
  };

  const panel = open ? (
    <div
      ref={panelRef}
      id={panelId}
      role={role}
      aria-label={label}
      tabIndex={-1}
      onKeyDown={onPanelKeyDown}
      onClick={() => {
        // A menu closes on selection; a dialog does not, because a form that closes when you touch
        // a field is not a form.
        if (role === 'menu') close();
      }}
      // Rendered before it is measured - a panel that has not been laid out has no width to place -
      // and hidden until the measurement lands, so it never flashes at the wrong corner.
      style={{
        position: 'fixed',
        top: position?.top ?? 0,
        left: position?.left ?? 0,
        maxHeight: position?.maxHeight,
        zIndex: layerZ(layer),
        visibility: position ? 'visible' : 'hidden',
      }}
      className={cn(
        // Its own surface, not the panel's: a popover inside a drawer sat at #ffffff on #ffffff, and
        // on the page at #ffffff on #ffffff too, so a 1.11:1 ring carried the whole separation.
        'relative overflow-hidden rounded-md border border-[var(--surface-edge)] bg-[var(--popover-surface)]',
        // Lifted on all four sides. The old shadow fell only below, and on a white page the top
        // edge was carried by a single hairline - a card on one side and nothing on the other.
        'shadow-[var(--shadow-popover)]',
        // One max-width, not two: tailwind-merge keeps the last, so a separate viewport cap would
        // silently replace the content cap and the panel would grow to the viewport's width.
        width ?? 'w-max min-w-48 max-w-[min(20rem,calc(100vw_-_var(--page-margin)_*_2))]',
        width && 'max-w-[calc(100vw_-_var(--page-margin)_*_2)]',
        className,
      )}
    >
      {/* The scroll container is the inner box and the fade sits on the outer one, so the padding
            that clears the fade belongs to the scrolled content: scrolled to the end, the last full
            line sits clear above the fade instead of being half erased by it. */}
      <div
        ref={scrollRef}
        onScroll={measureEdges}
        className={cn('overflow-y-auto p-2', edges.down > 0 && 'pb-8', edges.up > 0 && 'pt-8')}
        style={{ maxHeight: 'inherit' }}
      >
        {children}
      </div>
      {edges.up > 0 ? (
        <div
          aria-hidden="true"
          data-popover-fade="up"
          style={{ height: `${edges.up}px` }}
          className="pointer-events-none absolute inset-x-0 top-0 bg-[linear-gradient(to_bottom,var(--popover-surface),transparent)]"
        />
      ) : null}
      {edges.down > 0 ? (
        <div
          aria-hidden="true"
          data-popover-fade="down"
          style={{ height: `${edges.down}px` }}
          className="pointer-events-none absolute inset-x-0 bottom-0 bg-[linear-gradient(to_top,var(--popover-surface),transparent)]"
        />
      ) : null}
    </div>
  ) : null;

  // ONE CONTROL, ONE NAME, ONE FOCUSABLE STOP.
  //
  // The trigger used to be rendered inside this component's own <button>, so a caller passing a Button -
  // which is every Popover trigger on the POS screen - produced a <button> inside a <button>: invalid
  // nesting, two focusable stops for one control, and two announced names («المزيد» from the wrapper and
  // «المزيد - المبيعات المعلّقة (2)» from the inner button). A screen reader user hears the wrapper and then
  // the real one and cannot tell whether there are two controls or one.
  //
  // So when the caller passes a component as the trigger, THAT component is the trigger: it receives the
  // ref, the click, and the aria state, and nothing wraps it. A plain element (a <span>, which the design
  // route uses for its specimens) is not focusable on its own, so it keeps the wrapper and the chevron.
  // A FOCUSABLE CHILD IS THE TRIGGER, whether it is a component (Button) or a host element (<button>, <a>).
  // Only a non-interactive child - the <span> the design route uses for its specimens - keeps the wrapper,
  // because a span is not a control and the wrapper is what makes it one.
  const FOCUSABLE_TAGS = ['button', 'a', 'input', 'select', 'textarea', 'summary'];
  const triggerIsComponent =
    React.isValidElement(trigger) &&
    (typeof trigger.type !== 'string' ||
      FOCUSABLE_TAGS.includes(String(trigger.type).toLowerCase()));

  const onTriggerClick = () => {
    if (open) return close();
    // A layer above this one is already open: opening a control that would sit under it is
    // opening a control nobody can use.
    if (ignoreLayer) return setOpen(true);
    // BOTH signals, and the escape hatch suppresses both: the counter and the document
    // attribute are two ways of saying the same thing, and suppressing one leaves the other
    // closing the panel - which is exactly how the first forced-scrim capture came back
    // byte-identical to the closed one.
    if (getTopOpenLayer() > layer || document.documentElement.dataset.overlayOpen === '1') {
      return undefined;
    }
    return setOpen(true);
  };

  if (triggerIsComponent) {
    const child = trigger as React.ReactElement<Record<string, unknown>>;
    return (
      <div ref={wrapperRef} className="relative inline-block">
        {React.cloneElement(child, {
          ref: triggerRef,
          'aria-expanded': open,
          'aria-controls': open ? panelId : undefined,
          'aria-haspopup': role,
          'aria-label': (child.props['aria-label'] as string | undefined) ?? label,
          onClick: (event: React.MouseEvent) => {
            const theirs = child.props.onClick as ((e: React.MouseEvent) => void) | undefined;
            theirs?.(event);
            if (event.defaultPrevented) return;
            onTriggerClick();
          },
          className: cn(child.props.className as string | undefined, triggerClassName),
        })}
        {panel}
      </div>
    );
  }

  return (
    <div ref={wrapperRef} className="relative inline-block">
      <button
        ref={triggerRef}
        type="button"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        aria-haspopup={role}
        aria-label={label}
        onClick={onTriggerClick}
        className={cn(
          // A trigger has to look like one BEFORE anything is open: a chevron is the resting cue,
          // and the pressed state is the expanded one. No boxed surface - a second button in a text
          // toolbar is noise.
          // A TRIGGER IS A TARGET, NOT ONLY A LABEL. Measured on the design page 2026-12-21: 59.1x24,
          // under the floor every other control in the system carries (44 below sm, 32 at sm and up).
          // The floor goes on the primitive rather than on each call site, because a popover trigger
          // is a control wherever it is used.
          'inline-flex min-h-11 min-w-11 items-center justify-center gap-1 rounded-sm px-0.5',
          'hover:bg-[var(--trigger-surface)] aria-expanded:bg-[var(--trigger-surface)]',
          'focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2',
          'focus-visible:outline-primary-500',
          triggerClassName,
        )}
      >
        <IconSlot
          position="end"
          className="gap-1"
          icon={
            <Icon
              name="chevron_down"
              size={14}
              className={cn('transition-transform', open && 'rotate-180')}
            />
          }
        >
          {trigger}
        </IconSlot>
      </button>
      {panel}
    </div>
  );
}
