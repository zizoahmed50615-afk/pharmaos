'use client';

import * as React from 'react';

/**
 * A horizontal scroller says when it has more to show, once, for every scroller in the product.
 *
 * THE FIRST VERSION LIVED INSIDE Tabs. Measured on the reports screen at 320: the tablist is 272px with
 * scrollWidth 410, three tabs fit, and the fourth was clipped to its leading «ال» at the edge. A chopped label
 * reads as a rendering fault, not as "two more that way", and a reader who concludes the UI is broken stops
 * looking. The fade fixed the strip; the same defect is one element down, on every table wider than its card -
 * the inventory lane measured the expiry table at 390: 377px inside a 292px card, 85px of overflow, no sign of
 * it, and every header cell intact.
 *
 * So it is a hook and two overlays, not a decoration inside one primitive.
 *
 * TWO CONDITIONS, and they are the ones that make it a rule rather than an ornament:
 *   - driven by MEASURED overflow - scrollWidth against clientWidth and the scroll position - never by a
 *     breakpoint, so a strip or table that fits shows nothing;
 *   - aria-hidden. A screen reader already announces the columns; an affordance that says "more" to a reader
 *     who can count them is noise, and one announced as a control is a lie.
 *
 * Direction is read from the element: the inline-start edge is the right one in an RTL document, and the
 * gradient has to run from the surface colour at that edge inwards. Chrome reports a negative scrollLeft in
 * RTL, so position is a magnitude.
 */
export interface OverflowEdges {
  start: boolean;
  end: boolean;
  rtl: boolean;
}

const NONE: OverflowEdges = { start: false, end: false, rtl: false };

export function useOverflowEdges<T extends HTMLElement = HTMLDivElement>() {
  const ref = React.useRef<T | null>(null);
  const [edges, setEdges] = React.useState<OverflowEdges>(NONE);

  React.useEffect(() => {
    const node = ref.current;
    if (!node) return undefined;
    const measure = () => {
      const max = node.scrollWidth - node.clientWidth;
      const pos = Math.abs(node.scrollLeft);
      const rtl = getComputedStyle(node).direction === 'rtl';
      const next: OverflowEdges = { start: pos > 1, end: max - pos > 1, rtl };
      setEdges((prev) =>
        prev.start === next.start && prev.end === next.end && prev.rtl === next.rtl ? prev : next,
      );
    };
    measure();
    node.addEventListener('scroll', measure, { passive: true });
    const resize = new ResizeObserver(measure);
    resize.observe(node);
    // The content can change width without the scroller resizing - a longer translation, a font swap, a row
    // that arrives late - and a cue that outlives the overflow it describes is the same lie as one that never
    // appeared.
    const mutations = new MutationObserver(measure);
    mutations.observe(node, { childList: true, subtree: true, characterData: true });
    return () => {
      node.removeEventListener('scroll', measure);
      resize.disconnect();
      mutations.disconnect();
    };
  }, []);

  return { ref, edges };
}

/**
 * The two overlays. Rendered only for the edges that have content beyond them.
 *
 * `from` is the colour the fade starts at, and it defaults to the page. A scroller that sits on a panel
 * needs the panel's colour instead: on 20 December the catalogue's sheet drew its fade in --page-bg
 * (#0b1220 in dark) over a card painted --panel (#111827), so the cue was a darker band than the surface
 * it was meant to disappear into - a stripe that read as a defect of its own.
 */
export function OverflowFades({
  edges,
  className,
  from = 'var(--page-bg)',
}: {
  edges: OverflowEdges;
  className?: string;
  from?: string;
}) {
  const fade = (side: 'start' | 'end') =>
    `linear-gradient(to ${(side === 'start') !== edges.rtl ? 'right' : 'left'}, ${from}, transparent)`;
  if (!edges.start && !edges.end) return null;
  return (
    <>
      {edges.start ? (
        <div
          aria-hidden="true"
          data-overflow-cue="start"
          className={
            className ?? 'pointer-events-none absolute inset-y-0 z-10 w-8 [inset-inline-start:0]'
          }
          style={{ backgroundImage: fade('start') }}
        />
      ) : null}
      {edges.end ? (
        <div
          aria-hidden="true"
          data-overflow-cue="end"
          className={
            className ?? 'pointer-events-none absolute inset-y-0 z-10 w-8 [inset-inline-end:0]'
          }
          style={{ backgroundImage: fade('end') }}
        />
      ) : null}
    </>
  );
}

/**
 * The vertical case, for a dialog body that scrolls.
 *
 * Measured on the catalogue's rejected-import panel at 320 and 390: the body scrolled, nothing said so,
 * and the last reason was severed horizontally at the panel's edge with no fade, no ellipsis and no
 * scrollbar in sight. A row cut through the middle of a line reads as a rendering fault, and the reader
 * who needed that reason concludes the screen is broken rather than that there is more below it.
 *
 * Same two conditions as the horizontal case: driven by measured overflow and scroll position, never by a
 * breakpoint, and aria-hidden - the content below is already in the accessibility tree, so a cue announced
 * as a control would be a lie about what it does.
 */
export function useVerticalOverflow<T extends HTMLElement = HTMLDivElement>() {
  const ref = React.useRef<T | null>(null);
  const [edges, setEdges] = React.useState<{ top: boolean; bottom: boolean }>({
    top: false,
    bottom: false,
  });

  React.useEffect(() => {
    const node = ref.current;
    if (!node) return undefined;
    const measure = () => {
      const max = node.scrollHeight - node.clientHeight;
      const next = { top: node.scrollTop > 1, bottom: max - node.scrollTop > 1 };
      setEdges((prev) => (prev.top === next.top && prev.bottom === next.bottom ? prev : next));
    };
    measure();
    node.addEventListener('scroll', measure, { passive: true });
    const resize = new ResizeObserver(measure);
    resize.observe(node);
    const mutations = new MutationObserver(measure);
    mutations.observe(node, { childList: true, subtree: true, characterData: true });
    return () => {
      node.removeEventListener('scroll', measure);
      resize.disconnect();
      mutations.disconnect();
    };
  }, []);

  return { ref, edges };
}

/** The bottom cue for a scrolling dialog body: the panel's own surface fading out, so the cut is
 *  visibly "there is more" rather than a line that stopped. */
export function VerticalFade({ edges }: { edges: { top: boolean; bottom: boolean } }) {
  if (!edges.top && !edges.bottom) return null;
  return (
    <>
      {edges.top ? (
        <div
          aria-hidden="true"
          data-overflow-cue="top"
          className="pointer-events-none absolute inset-x-0 top-0 z-10 h-6"
          style={{ backgroundImage: 'linear-gradient(to bottom, var(--panel), transparent)' }}
        />
      ) : null}
      {edges.bottom ? (
        <div
          aria-hidden="true"
          data-overflow-cue="bottom"
          className="pointer-events-none absolute inset-x-0 bottom-0 z-10 h-6"
          style={{ backgroundImage: 'linear-gradient(to top, var(--panel), transparent)' }}
        />
      ) : null}
    </>
  );
}
