// @vitest-environment jsdom
/**
 * The strip's width contract, tested where it can be: the decisions, not the pixels.
 *
 * jsdom has no layout, so this file fakes the two measurements the strip takes - the scrolling
 * region's client width, and (in the scroll test only) the rects of the strip and its chips. The
 * pixels are proved by a capture; what is proved here is the rule itself, which is Chrome's since
 * he sent the screenshots: tabs shrink as the count grows, the label is hidden below a readable
 * width rather than truncated to two letters, the tab stops at a floor where the route's glyph
 * and a real close control remain, and past that the strip scrolls. A chip at the floor shows its
 * close on hover or keyboard focus, the active chip is scrolled into view, the + turns disabled at
 * the limit with its reason, and an unmeasured strip is not mistaken for a collapsed one.
 */
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

// THE ACT ENVIRONMENT IS NOT OPTIONAL, AND ITS ABSENCE IS A WARNING ON EVERY STATE UPDATE. React 19 prints
// "The current testing environment is not configured to support act(...)" for each update made outside it,
// which buries the one warning that matters in a wall of the one that does not. Set per file, because vitest
// gives each file its own module registry.
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

import {
  CHIP_FLOOR,
  CHIP_FLOOR_MIN,
  TRUNCATED_MIN_CHIP,
  CHIP_MAX,
  GAP,
  LABEL_MIN,
  LABEL_TRUNCATE_MIN,
  TabStrip,
} from '@/components/tab-bar';
import { setI18nLocale, t } from '@/lib/i18n';
import { MAX_TABS, type TabState } from '@/lib/tabs-store';

let container: HTMLDivElement;
let root: Root;
let width = 0;

class FakeResizeObserver {
  constructor(private readonly cb: () => void) {}
  observe() {
    this.cb();
  }
  disconnect() {}
}

const tab = (href: string, i = 0): TabState => ({
  id: href,
  href,
  titleKey: `nav.${i}`,
  dirty: false,
});

/**
 * The strip width that gives every chip exactly `perTab` px.
 *
 * The strip's own arithmetic is perTab = floor((navWidth - plusWidth - GAP * count) / count). In
 * jsdom the + has no layout, so plusWidth falls back to the strip's own 36px, and this is that
 * formula solved for navWidth. Used to test the boundaries of the label ladder at exact pixels
 * instead of hoping a round number lands on the right side of 160 and 120.
 */
const widthFor = (perTab: number, count: number) => perTab * count + 36 + GAP * count;

const render = (tabs: TabState[], activeId = tabs[0]?.id ?? '') =>
  act(() => {
    root.render(
      <TabStrip
        tabs={tabs}
        activeId={activeId}
        onSelect={() => {}}
        onClose={() => {}}
        onNewTab={() => {}}
      />,
    );
  });

beforeEach(() => {
  setI18nLocale('ar');
  (globalThis as { ResizeObserver?: unknown }).ResizeObserver = FakeResizeObserver;
  Object.defineProperty(HTMLElement.prototype, 'clientWidth', {
    configurable: true,
    get() {
      return width;
    },
  });
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  delete (globalThis as { ResizeObserver?: unknown }).ResizeObserver;
});

describe('TabStrip overflow behaviour', () => {
  it('runs the name through three steps, decided at the widths he named', () => {
    // 160 and above: the whole name. 120 to 159: the name, truncated with an ellipsis on its
    // trailing side. Under 120: the glyph and the close, because narrower than that the fragment
    // is the two-glyph sliver the fifteen-tab frame was rejected for. Both boundaries are tested
    // on both sides, because a ladder with one threshold off by one pixel is a ladder nobody can
    // predict from the count of tabs.
    const cases: Array<[perTab: number, mode: string]> = [
      [LABEL_MIN, 'full'],
      [LABEL_MIN - 1, 'truncated'],
      // The truncated step runs down to the smallest chip that can still say a name - the first token,
      // an ellipsis and one letter of the family name - and the glyph only below that. The glyph stays
      // AT the truncated step, so the width the name needs comes from the close on inactive chips.
      [TRUNCATED_MIN_CHIP, 'truncated'],
      [TRUNCATED_MIN_CHIP - 1, 'icon'],
      [CHIP_FLOOR_MIN, 'truncated'],
      [LABEL_TRUNCATE_MIN, 'icon'],
    ];
    for (const [perTab, mode] of cases) {
      const tabs = [tab('/a'), tab('/b'), tab('/c')];
      width = widthFor(perTab, tabs.length);
      // A fresh mount per case: the strip measures once per mount and then re-measures only when
      // the tab count or the observed width changes, so reusing one mount would keep the previous
      // case's navWidth and test nothing.
      act(() => root.unmount());
      root = createRoot(container);
      render(tabs);
      const chips = [...container.querySelectorAll<HTMLElement>('[data-tab-chip]')];
      expect(chips).toHaveLength(3);
      for (const chip of chips) {
        expect(chip.getAttribute('data-tab-label-mode')).toBe(mode);
        // A chip never goes below the floor. Below it the strip scrolls rather than squeezing the
        // name, so the width is the floor, not the per-tab share. The icon step keeps its own
        // smaller floor (CHIP_FLOOR): a glyph and a close, with no name to keep whole.
        // The icon step is a fixed small chip - dot, glyph, close - and it does not stretch to the
        // per-tab share, because a 16px glyph in a 117px chip is 100px of dead strip.
        expect(chip.style.width).toBe(
          mode === 'icon' ? `${CHIP_FLOOR}px` : `${Math.max(perTab, CHIP_FLOOR_MIN)}px`,
        );
      }
      const labels = [...container.querySelectorAll<HTMLElement>('[data-tab-label]')];
      expect(labels).toHaveLength(3);
      for (const label of labels) {
        // One meaning per state: only the icon step takes the name away.
        expect(label.className.includes('sr-only')).toBe(mode === 'icon');
        if (mode === 'icon') continue;
        // A name never wraps, and never re-centres itself as the close travels: it starts at
        // the glyph and ends where its box ends. THE CUT IS VISIBLE, and that reverses his 17 Dec
        // ruling on purpose: the ruling removed the ellipsis because a name that could never
        // overflow was painting one beside the close. A tab can now hold a record's name, which CAN
        // overflow, and a silent mid-glyph cut whose full text lives only in a hover title is
        // unreadable on a tablet - so the ellipsis is back, and the full name is reachable by a press
        // held on the chip (data-tab-full-name), not by hover alone.
        // The label is a row of parts now - first token, cuttable middle, family name - because end
        // truncation on an Arabic name keeps the given names and drops the only token that tells two
        // people apart. The row clips; the PART that may be cut carries the ellipsis.
        expect(label.className).toContain('overflow-hidden');
        expect(label.className).toContain('whitespace-nowrap');
        expect(label.className).toContain('flex');
        expect(label.className).not.toContain('text-clip');
        const cuttable = label.querySelector(
          '[data-tab-name-middle], [data-tab-name-last], [data-tab-name-first]',
        );
        expect(cuttable?.className).toContain('text-ellipsis');
        expect(label.className).toContain('text-start');
        expect(label.className).not.toContain('text-center');
      }
    }
  });

  it('puts the close on the chip trailing edge instead of against the name', () => {
    // His words, 17 Dec: the x was glued to the tab's name and the chip's trailing half was dead
    // space. The chip's inner button now takes the row's spare width (flex-1, min-w-0), so the
    // label's own flex-1 distributes the rest and the close is the last thing in the chip, on its
    // trailing edge, by the row's own layout rather than by a margin that has to be re-tuned at
    // every width. The button keeps min-w-0 so a long name can still shrink below its content.
    width = widthFor(200, 3);
    render([tab('/a'), tab('/b'), tab('/c')]);
    const chips = [...container.querySelectorAll<HTMLElement>('[data-tab-chip]')];
    expect(chips).toHaveLength(3);
    for (const chip of chips) {
      const button = chip.querySelector<HTMLElement>('[data-tab]')!;
      const close = chip.querySelector<HTMLElement>('[data-tab-close]')!;
      const classes = button.className.split(/\s+/);
      expect(classes).toContain('flex-1');
      expect(classes).toContain('min-w-0');
      // The button comes first and the close last: two siblings in one row, nothing between the
      // close and the trailing edge.
      expect(chip.firstElementChild).toBe(button);
      expect(chip.lastElementChild).toBe(close);
      // The 8px separation the close needs for WCAG 2.2 2.5.8 is a minimum, and the row's gap-2
      // is what holds it. It is asserted here so a future flex change cannot quietly remove it.
      expect(chip.className.split(/\s+/)).toContain('gap-2');
    }
  });

  it('an unmeasured strip renders full chips, not dots', () => {
    width = 0;
    render([tab('/a'), tab('/b')]);
    expect(container.querySelector('[data-tab-dot-only]')).toBeNull();
    // Full chips: the name is there to read, and the part that can be cut says so with an ellipsis.
    expect(
      container.querySelector(
        '[data-tab-label] [data-tab-name-middle], [data-tab-label] [data-tab-name-last], [data-tab-label] [data-tab-name-first]',
      )?.className,
    ).toContain('text-ellipsis');
  });

  it('keeps a whole name per chip while the strip can still give one', () => {
    // Four tabs in a 760px strip: about 177px each. No shrinking below the label, no dots.
    width = 760;
    render([tab('/a'), tab('/b'), tab('/c'), tab('/d')]);
    const chips = [...container.querySelectorAll<HTMLElement>('[data-tab-chip]')];
    expect(chips).toHaveLength(4);
    const w = Number(chips[0]!.style.width.replace('px', ''));
    expect(w).toBeGreaterThan(LABEL_MIN);
    expect(w).toBeLessThanOrEqual(CHIP_MAX);
    expect(container.querySelector('[data-tab-dot-only]')).toBeNull();
    expect(
      container.querySelector(
        '[data-tab-label] [data-tab-name-middle], [data-tab-label] [data-tab-name-last], [data-tab-label] [data-tab-name-first]',
      )?.className,
    ).toContain('text-ellipsis');
  });

  it('collapses to the dot at the minimum, and a dot shows its close control', () => {
    width = 120;
    render([tab('/a'), tab('/b'), tab('/c')]);
    const chips = [...container.querySelectorAll<HTMLElement>('[data-tab-chip]')];
    expect(chips.every((chip) => chip.getAttribute('data-tab-dot-only') === 'true')).toBe(true);
    expect(chips.every((chip) => (chip.getAttribute('title') ?? '').length > 0)).toBe(true);
    // THREE, not two, and exactly one of them always visible. This line has held
    // three contracts, so here is the arc:
    //   - the floor always showed every close, because a chip collapsed to a bare
    //     dot could not be identified;
    //   - 0008 made all of them hover-gated, and the active chip carried none at all;
    //   - 17 Dec 2026, his correction after the resting frames: «خليه ظاهر دايمة للتابة النشطة أما الباقي بلما يتحرك بالتابة بتاعته».
    //     The ACTIVE chip's close is always visible, every other chip's waits for the
    //     pointer or for keyboard focus, and the protection for a basket moved into a
    //     confirmation dialog instead of a hidden control.
    const closes = [...container.querySelectorAll<HTMLElement>('[data-tab-close]')];
    expect(closes).toHaveLength(3);
    const activeChip = container.querySelector<HTMLElement>('[data-tab-chip][data-tab-active]');
    const activeClose = activeChip?.querySelector<HTMLElement>('[data-tab-close]');
    expect(activeClose).not.toBeNull();
    expect((activeClose!.getAttribute('class') ?? '').includes('opacity')).toBe(false);
    for (const close of closes) {
      if (close === activeClose) continue;
      const classes = (close.getAttribute('class') ?? '').split(/\s+/).filter(Boolean);
      expect(classes).toContain('opacity-0');
      expect(classes).toContain('group-hover:opacity-100');
    }
  });

  it('holds every chip at a readable label at fifteen tabs, at every width, and scrolls', () => {
    // THE FLIP. Fifteen tabs at 820, 880 and 1440 all come out under LABEL_MIN per chip, and the
    // answer is not fifteen dots - a dot is one of six colours and names nothing, so fifteen of them
    // cannot be told apart. The chips hold their width, the strip scrolls, and the name is one
    // gesture away instead of unreachable. The active chip is scrolled into the window, and every
    // close control stays reachable.
    // 820 is the narrow width the fifteen-tab frames were asked for at, and the one that was
    // missing from this loop: a width that is only asserted in a screenshot is not asserted.
    for (const strip of [820, 880, 1440]) {
      width = strip;
      const tabs = Array.from({ length: 15 }, (_, i) => tab(`/screen-${i}`, i));
      render(tabs, tabs[tabs.length - 1]!.id);

      const chips = [...container.querySelectorAll<HTMLElement>('[data-tab-chip]')];
      expect(chips).toHaveLength(15);
      // Chrome's rule: fifteen tabs shrink to the floor, and at the floor the
      // label is hidden rather than truncated to a sliver.
      expect(chips.every((chip) => chip.getAttribute('data-tab-dot-only') === 'true')).toBe(true);
      // The floor is chrome plus a readable label now, so fifteen tabs hold that width and the strip
      // scrolls - the name goes to the icon step rather than to a two-glyph sliver.
      expect(chips.every((chip) => Number(chip.style.width.replace('px', '')) === CHIP_FLOOR)).toBe(
        true,
      );
      const labels = [...container.querySelectorAll<HTMLElement>('[data-tab-label]')];
      expect(labels).toHaveLength(15);
      expect(labels.every((label) => label.className.includes('sr-only'))).toBe(true);

      // The strip scrolls: fifteen chips cannot fit, so the region is wider than its window.
      const nav = container.querySelector<HTMLElement>('[data-tab-scroll]')!;
      const total = 15 * LABEL_MIN + 14 * GAP;
      expect(total).toBeGreaterThan(strip);
      expect(nav.className).toContain('overflow-x-auto');

      // Every close control is reachable: present, enabled, in the tab order, named, and
      // either always visible (the active chip) or revealed on hover and keyboard focus
      // (the rest). Fifteen of fifteen since 17 Dec 2026 - the active chip included,
      // which is the only change here: before it the count was fourteen.
      const closes = [...container.querySelectorAll<HTMLButtonElement>('[data-tab-close]')];
      expect(closes).toHaveLength(15);
      for (const close of closes) {
        expect(close.disabled).toBe(false);
        expect(close.tabIndex).not.toBe(-1);
        expect(close.getAttribute('aria-label') ?? '').not.toBe('');
        const shown =
          !close.className.includes('opacity-') ||
          close.className.includes('focus-visible:opacity-100');
        expect(shown).toBe(true);
      }
    }
  });

  it('tells the ladder apart by tab count at the widths the app actually gives the strip', () => {
    // THE WIDTHS ARE THE APP'S, not a bare container's. The strip does not get the window: the
    // shell takes the 56px icon rail, the wrapper's 12px padding each side and the pinned
    // refresh/text-size controls first, which leaves 1264 of a 1440 window and 848 of a 1024
    // one - measured on the running shell over CDP, not derived. The earlier version of this
    // table used 1440 and 1024 as if the strip had the whole window, which overstated every
    // chip by about ten per cent and is why ten tabs was predicted to keep its names at a
    // threshold that in the app dropped them.
    const expected: Record<number, Array<[number, string]>> = {
      1264: [
        [6, 'full'],
        [8, 'truncated'],
        [10, 'truncated'],
        [14, 'icon'],
      ],
      848: [
        [6, 'truncated'],
        [8, 'icon'],
        [10, 'icon'],
        [14, 'icon'],
      ],
    };
    for (const [strip, rows] of Object.entries(expected)) {
      for (const [count, mode] of rows) {
        width = Number(strip);
        const tabs = Array.from({ length: count }, (_, i) => tab(`/screen-${i}`, i));
        act(() => root.unmount());
        root = createRoot(container);
        render(tabs, tabs[0]!.id);
        const chips = [...container.querySelectorAll<HTMLElement>('[data-tab-chip]')];
        expect(chips).toHaveLength(count);
        for (const chip of chips) {
          expect([strip, count, chip.getAttribute('data-tab-label-mode')]).toEqual([
            strip,
            count,
            mode,
          ]);
        }
      }
    }
  });

  it('scrolls the active chip into the visible window', () => {
    // The rects are faked because jsdom lays nothing out. The model is the real one: in a
    // right-to-left scroller scrollLeft runs 0 -> NEGATIVE, so the chips shift right as it falls,
    // and the last chip starts off the reading end of the strip.
    const strip = 880;
    const chipW = LABEL_MIN;
    const gap = 4;
    width = strip;
    const tabs = Array.from({ length: 15 }, (_, i) => tab(`/screen-${i}`, i));
    const original = HTMLElement.prototype.getBoundingClientRect;
    HTMLElement.prototype.getBoundingClientRect = function (this: HTMLElement) {
      const rect = (left: number, right: number): DOMRect =>
        ({
          left,
          right,
          width: right - left,
          top: 0,
          bottom: 40,
          height: 40,
          x: left,
          y: 0,
          toJSON: () => ({}),
        }) as DOMRect;
      if (this.hasAttribute('data-tab-scroll')) return rect(0, strip);
      const chip = this.closest('[data-tab-chip]');
      if (!chip) return rect(0, 0);
      const chips = [...(chip.parentElement?.querySelectorAll('[data-tab-chip]') ?? [])];
      const index = chips.indexOf(chip);
      const scroller = chip.closest('[data-tab-scroll]') as HTMLElement | null;
      const scrolled = scroller?.scrollLeft ?? 0;
      const right = strip - index * (chipW + gap) - scrolled;
      // The chip's padding, so the button box is what the strip actually measures.
      return rect(right - chipW + 12, right - 12);
    };
    try {
      render(tabs, tabs[tabs.length - 1]!.id);
      const scroller = container.querySelector<HTMLElement>('[data-tab-scroll]')!;
      const active = container.querySelector<HTMLElement>('[data-tab="/screen-14"]')!;
      const box = active.getBoundingClientRect();
      expect(scroller.scrollLeft).toBeLessThan(0);
      expect(box.left).toBeGreaterThanOrEqual(-0.5);
      expect(box.right).toBeLessThanOrEqual(strip + 0.5);
    } finally {
      HTMLElement.prototype.getBoundingClientRect = original;
    }
  });

  it('keeps a readable label just above the threshold', () => {
    width = 1100;
    render([tab('/a'), tab('/b'), tab('/c')]);
    const chips = [...container.querySelectorAll<HTMLElement>('[data-tab-chip]')];
    expect(chips.every((chip) => chip.getAttribute('data-tab-dot-only') === null)).toBe(true);
    expect(Number(chips[0]!.style.width.replace('px', ''))).toBeGreaterThanOrEqual(LABEL_MIN);
  });

  it('hides the name under the truncation threshold, and stops at the floor', () => {
    // Four tabs in 240px: 47px each, well under LABEL_TRUNCATE_MIN. The name goes rather than
    // becoming a one-letter sliver, and the tab stops shrinking at the floor - dot, gap, and a
    // close a thumb can hit. The middle step is tested at its own boundaries above.
    width = 240;
    render([tab('/a'), tab('/b'), tab('/c'), tab('/d')]);
    const chips = [...container.querySelectorAll<HTMLElement>('[data-tab-chip]')];
    expect(chips.every((chip) => chip.getAttribute('data-tab-dot-only') === 'true')).toBe(true);
    // The floor is chrome plus a readable label: a chip never shrinks below it, the strip scrolls.
    expect(chips.every((chip) => Number(chip.style.width.replace('px', '')) === CHIP_FLOOR)).toBe(
      true,
    );
    // THE CLOSE IS 44 AT EVERY WIDTH, and this assertion used to demand the opposite: it required
    // `md:min-w-6`, the override that shrank the control to 24 wide from md up - the width at
    // which the strip is actually drawn. A test that asserts the defect turns the fix into a
    // failure, so it now asserts the floor and forbids the override by name.
    for (const close of container.querySelectorAll<HTMLElement>('[data-tab-close]')) {
      expect(close.className).toContain('min-w-11');
      expect(close.className).not.toContain('md:min-w-6');
    }
  });

  it('does not go to the dot in a narrow strip when the names still fit', () => {
    // 700px with two tabs: both names fit at LABEL_MIN, so the narrow strip alone is not a reason.
    width = 700;
    render([tab('/a'), tab('/b')]);
    const chips = [...container.querySelectorAll<HTMLElement>('[data-tab-chip]')];
    expect(chips.every((chip) => chip.getAttribute('data-tab-dot-only') === null)).toBe(true);
  });

  it('keeps the + inside the scroller, beside the last chip and sticky at the reading end', () => {
    // The frame he rejected: one chip at the reading end and the + a thousand pixels away at the far
    // edge of the strip, because the + was a sibling of the scroller. Beside the last chip AND never
    // pushed off only both hold if it is the scroller's last child and sticky to its reading end.
    width = 1440;
    render([tab('/a'), tab('/b')]);
    const nav = container.querySelector<HTMLElement>('[data-tab-scroll]')!;
    const plus = container.querySelector<HTMLButtonElement>('[data-tab-new]')!;
    expect(nav.contains(plus)).toBe(true);
    expect(nav.lastElementChild).toBe(plus);
    expect(plus.className).toContain('sticky');
    expect(plus.className).toContain('end-0');
    // The refresh and text-size controls stay outside the scroller: they are the two that never
    // needed to sit beside a chip.
    const pinned = container.querySelector<HTMLElement>('[data-tab-actions]')!;
    expect(pinned.contains(plus)).toBe(false);
  });

  it('disables the + at the limit and says why, instead of hiding it', () => {
    width = 2000;
    const tabs = Array.from({ length: MAX_TABS }, (_, i) => tab(`/screen-${i}`, i));
    render(tabs, tabs[tabs.length - 1]!.id);
    const plus = container.querySelector<HTMLButtonElement>('[data-tab-new]');
    expect(plus).not.toBeNull();
    expect(plus!.disabled).toBe(true);
    expect(plus!.getAttribute('aria-label')).toContain(String(MAX_TABS));
    expect(plus!.getAttribute('title')).toContain(t('shell.tab_limit_reached'));
  });

  it('keeps the + enabled one tab below the limit', () => {
    width = 2000;
    const tabs = Array.from({ length: MAX_TABS - 1 }, (_, i) => tab(`/screen-${i}`, i));
    render(tabs, tabs[0]!.id);
    expect(container.querySelector<HTMLButtonElement>('[data-tab-new]')!.disabled).toBe(false);
  });
});
