'use client';

import * as React from 'react';

import { cn } from './cn';
import { OverflowFades, useOverflowEdges } from './overflow-fade';

export interface TabItem<T extends string> {
  value: T;
  label: React.ReactNode;
  /** Hidden entirely (permission-gated tabs) — the bar renders nothing for it. */
  hidden?: boolean;
}

export interface TabsProps<T extends string> {
  value: T;
  onChange: (value: T) => void;
  items: TabItem<T>[];
  className?: string;
}

/**
 * The app's single tab bar (RC-A wave و): replaces the hand-rolled
 * border-b/px-4/py-2 pattern previously duplicated across 6+ pages, with
 * proper `role=tablist`/`aria-selected` semantics baked in.
 */
export function Tabs<T extends string>({ value, onChange, items, className }: TabsProps<T>) {
  const buttonsRef = React.useRef<Array<HTMLButtonElement | null>>([]);
  const visible = items.filter((it) => !it.hidden);
  // The strip's own scroller, measured by the shared hook; the fades below are its only rendering.
  const { ref: listRef, edges: overflowEdges } = useOverflowEdges<HTMLDivElement>();
  // THE ACTIVE TAB IS NEVER THE CLIPPED ONE. The strip scrolls (overflow-x-auto), and on a phone that
  // means the tab the screen is showing can sit outside the viewport with a two-letter sliver in its
  // place - a strip that hides where you are is worse than no strip. `block: 'nearest'` keeps the page
  // still: only the strip moves.
  //
  // THE FIRST FIX ONLY FIRED ON A CHANGE OF SELECTION OR COUNT, and that was half the cases. Focus is
  // the other half: tabbing through the strip scrolls it - the browser scrolls a focused element into
  // view - and nothing re-asserted afterwards, so the active tab stayed outside the tablist while the
  // focused one was inside it. Measured at 320 on the reports screen: after focusing another tab the
  // strip sat at scrollLeft -137 with the active tab at x=350 in a tablist 272px wide at x=24, and it
  // stayed there through a re-click of the active tab and four more seconds.
  const reveal = React.useCallback(() => {
    const list = listRef.current;
    if (!list) return;
    const active = list.querySelector<HTMLElement>('[aria-selected="true"]');
    if (!active) return;
    // Scrolled by arithmetic on scrollLeft, not by scrollIntoView: this strip is RTL, where Chrome
    // reports a negative scrollLeft, and `inline: 'nearest'` on a right-to-left scroller picked the
    // wrong edge in the reports frame (the active tab stayed at x=350 in a 272px strip). Adding the
    // overflow to scrollLeft moves the strip by the distance that is actually missing, in whichever
    // direction the writing mode scrolls.
    const strip = list.getBoundingClientRect();
    const tab = active.getBoundingClientRect();
    // ONE PIXEL OF INSET, so a tab at the end of the range is visibly inside rather than exactly on the
    // edge - a tab flush with the container edge reads as clipped even when it is not. Measured on the
    // real route at 320: End put العملاء at x=23 against a tablist at x=24, one pixel OUTSIDE.
    const INSET = 1;
    if (tab.left < strip.left + INSET) list.scrollLeft += tab.left - strip.left - INSET;
    else if (tab.right > strip.right - INSET) list.scrollLeft += tab.right - strip.right + INSET;
    // AND THE RESULT IS CLAMPED AND ROUNDED. At the end of the range the arithmetic lands a fraction
    // past the maximum - scrollWidth minus clientWidth is not an integer - and the strip takes the
    // fraction, which is how the active tab ended up a pixel outside its own tablist. RTL scrollers
    // report a negative scrollLeft, so the clamp is by magnitude in whichever direction applies.
    const max = Math.max(0, list.scrollWidth - list.clientWidth);
    const target = Math.round(list.scrollLeft);
    list.scrollLeft = target < 0 ? Math.max(-max, target) : Math.min(max, target);
    // listRef is a useRef object from useOverflowEdges: one identity for the life of the strip.
  }, [listRef]);

  // THE REVEAL RUNS AFTER THE LAYOUT THE SELECTION CHANGE PRODUCED, not before it. Pressing End moves
  // the selection several tabs at once, and a reveal that reads rects in the same frame as the change
  // measured the strip as it was: the active tab landed at x=350 in a tablist 272px wide at 320 and
  // stayed there. Two frames is the smallest delay that is reliably after layout in this browser, and
  // it is what the arrow walk needed too.
  React.useEffect(() => {
    reveal();
    const frame = requestAnimationFrame(() => requestAnimationFrame(() => reveal()));
    return () => cancelAnimationFrame(frame);
  }, [value, visible.length, reveal, listRef]);

  // Focus and size, not only selection.
  //
  // WHILE FOCUS IS INSIDE THE STRIP, THE FOCUSED TAB IS THE ONE TO SHOW - the browser scrolls it into
  // view, and that is right: a focus ring you cannot see is not a focus ring. The active tab is
  // allowed out of view for exactly that moment. What must not stand is the state after it: focus
  // leaves the strip and the active tab is still outside it, which is what the reports screen showed
  // (active at x=350 in a tablist 272px wide, and a re-click of the active tab did not bring it back).
  //
  // At 320 the two cannot both be satisfied - five tabs, 272px, three fit - so the strip shows the
  // focused tab while focus is inside and returns to the active tab the moment focus leaves. A user's
  // own scroll of the strip is not re-asserted while it is happening: they are looking at something
  // else on purpose, and snapping back mid-scroll fights them.
  React.useEffect(() => {
    const list = listRef.current;
    if (!list) return undefined;
    const onFocusOut = (event: FocusEvent) => {
      const next = event.relatedTarget as Node | null;
      if (next && list.contains(next)) return; // still walking the strip
      // Two frames: the browser scrolls the focused element into view as focus leaves, and a reveal
      // that ran before that scroll would be undone by it. The assertion is about the state the user
      // is left in, not the state between two scrolls.
      requestAnimationFrame(() => requestAnimationFrame(() => reveal()));
    };
    list.addEventListener('focusout', onFocusOut);
    // A resize can put the active tab outside the strip without any selection change: the phone
    // rotated, or the window narrowed. Same assertion, same reason.
    const observer = new ResizeObserver(() => reveal());
    observer.observe(list);
    return () => {
      list.removeEventListener('focusout', onFocusOut);
      observer.disconnect();
    };
  }, [reveal, listRef]);

  // A TABLIST IS ONE TAB STOP, NOT ONE PER TAB. WAI-ARIA's tabs pattern puts the SELECTED tab in the
  // page's tab order and takes every other tab out of it: Tab reaches the strip once, arrow keys move
  // between tabs and selection follows focus, and Tab again leaves the strip. Every tab was
  // individually tabbable here, which made this a row of buttons wearing role="tab": a keyboard user
  // pressed Tab five times to get past a navigation strip, and a screen reader announced five tabs
  // with the selected state doing no work.
  //
  // It also removes the trade the strip's scroll was making. With selection following focus, the
  // focused tab IS the active tab, so "show the focused tab" and "show the active tab" are the same
  // requirement - and at 320, where five tabs do not fit in 272px, there is nothing to trade: the
  // strip scrolls to the one tab that is both.
  const move = (from: number, delta: number | 'first' | 'last') => {
    const count = visible.length;
    const index =
      delta === 'first' ? 0 : delta === 'last' ? count - 1 : (from + delta + count) % count;
    const target = visible[index];
    if (!target) return;
    onChange(target.value);
    buttonsRef.current[index]?.focus();
    // And once more after the change has been laid out: End and Home move the selection further than
    // one step, so the scroll range the reveal needs is not the one that exists yet.
    requestAnimationFrame(() => requestAnimationFrame(() => reveal()));
  };
  const onKeyDown = (event: React.KeyboardEvent<HTMLButtonElement>, index: number) => {
    // Direction-aware: in a right-to-left strip the next tab is to the LEFT. Arrow keys move the eye,
    // and the eye does not care which end the document starts at.
    const rtl = getComputedStyle(event.currentTarget).direction === 'rtl';
    if (event.key === 'ArrowRight') {
      event.preventDefault();
      move(index, rtl ? -1 : 1);
    } else if (event.key === 'ArrowLeft') {
      event.preventDefault();
      move(index, rtl ? 1 : -1);
    } else if (event.key === 'Home') {
      event.preventDefault();
      move(index, 'first');
    } else if (event.key === 'End') {
      event.preventDefault();
      move(index, 'last');
    }
  };

  // THE STRIP SAYS WHEN IT HAS MORE TABS - through the shared hook, so a table that scrolls sideways gets the
  // same behaviour instead of a second implementation of it. The measurement, the direction and the
  // aria-hidden decision all live in overflow-fade.tsx.

  if (visible.length === 0) return null;
  return (
    <div className="relative">
      <OverflowFades edges={overflowEdges} />
      <div
        ref={listRef}
        role="tablist"
        // ONE PIXEL OF PADDING AT EACH END, so the tab at the end of the scroll range is not flush with
        // the strip's own edge. Without it a fully scrolled strip put the last tab's left edge at 23 in a
        // tablist at 24 - a pixel outside its own container, which is both a measurement failure and the
        // look of a clipped tab.
        className={cn('flex gap-1 overflow-x-auto border-b border-border px-px', className)}
      >
        {visible.map((it, index) => (
          <button
            key={it.value}
            ref={(node) => {
              buttonsRef.current[index] = node;
            }}
            type="button"
            role="tab"
            // One tab stop for the strip, on the selected tab.
            tabIndex={value === it.value ? 0 : -1}
            onKeyDown={(event) => onKeyDown(event, index)}
            aria-selected={value === it.value}
            // The tab's own value, so a harness or a test can reach a named tab without matching its copy:
            // a selector built from translated text breaks the moment the wording changes.
            data-tab={it.value}
            onClick={() => {
              onChange(it.value);
              // A click on the tab that is already selected changes no dependency, so the effect above
              // would not run: the one gesture a user makes to find out where they are has to work.
              if (value === it.value) reveal();
            }}
            className={cn(
              // THE 44px FLOOR APPLIES TO A TAB BAR TOO. py-2.5 kept the strip ≈40px on the argument
              // that navigation is not a form field; a pharmacist tapping a tab with a thumb on a
              // 390 counter is the same thumb, so the strip takes the same floor as every control.
              // Lifted here, in the primitive, so every screen gets it at once.
              'inline-flex min-h-11 items-center whitespace-nowrap border-b-2 px-4 text-sm font-semibold transition-colors',
              value === it.value
                ? 'border-primary-600 text-primary-700'
                : 'border-transparent text-ink-muted hover:text-ink',
            )}
          >
            {it.label}
          </button>
        ))}
      </div>
    </div>
  );
}
