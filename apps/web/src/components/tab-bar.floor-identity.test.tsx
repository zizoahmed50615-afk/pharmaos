// @vitest-environment jsdom
/**
 * What a tab says about itself once its words are gone.
 *
 * At the floor a chip has no label, and for a while it had one mark: the section dot. A
 * dot is a colour, and a colour is one of six - two screens in the same section were the
 * same mark, so a cashier with المبيعات open twice could not tell point-of-sale from
 * returns without hovering each chip. The chip now carries the ROUTE'S OWN GLYPH, the one
 * the rail and the sidebar already use to reach that screen, and the close control waits
 * to be asked for instead of sitting 24px wide on a 56px tab.
 *
 * jsdom has no layout, so this file fakes the one measurement the strip takes: the
 * scrolling region's client width. 120px is under the floor for three chips, which is the
 * collapsed state; 760px is above it, where the label is still readable.
 */
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { TabStrip } from '@/components/tab-bar';
import { iconOf } from '@/lib/nav-groups';
import { setI18nLocale } from '@/lib/i18n';
import { type TabState } from '@/lib/tabs-store';

// AN ACT CALL IN AN ENVIRONMENT THAT DOES NOT SUPPORT ACT DOES NOT FLUSH. React printed "The current
// testing environment is not configured to support act(...)" beside every interaction in this file, which
// means the assertions after each act() were reading whatever the DOM happened to hold at that moment. The
// other five tab-bar test files set this on their first line; these two did not. Measured 25 Dec 2026 in the
// register's log, where the sentence sat in stderr next to a real failure.
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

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

const tab = (href: string, titleKey = 'nav.pos'): TabState => ({
  id: href,
  href,
  titleKey,
  dirty: false,
});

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

const classesOf = (el: Element | null | undefined) =>
  (el?.getAttribute('class') ?? '').split(/\s+/).filter(Boolean);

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

describe('the floor chip identifies its screen', () => {
  it('tabs.floor-carries-the-route-glyph: two screens in one section stop looking alike', () => {
    width = 120;
    render([tab('/pos'), tab('/returns'), tab('/prescriptions')]);
    const chips = [...container.querySelectorAll<HTMLElement>('[data-tab-chip]')];
    expect(chips.every((chip) => chip.getAttribute('data-tab-dot-only') === 'true')).toBe(true);
    // The glyph the rail uses, per route - not one glyph for the section.
    expect(
      container.querySelector('[data-tab="/pos"] [data-tab-icon]')?.getAttribute('data-tab-icon'),
    ).toBe(iconOf('/pos'));
    expect(
      container
        .querySelector('[data-tab="/returns"] [data-tab-icon]')
        ?.getAttribute('data-tab-icon'),
    ).toBe(iconOf('/returns'));
    expect(iconOf('/pos')).not.toBe(iconOf('/returns'));
    // And the glyph replaced the dot rather than joining it: one mark, one meaning.
    expect(container.querySelector('[data-tab-chip] [data-tab-tone]')).toBeNull();
  });

  it('tabs.floor-keeps-a-fallback-for-a-route-with-no-glyph: the dot and the first letter', () => {
    width = 120;
    render([tab('/nowhere', 'nav.pos')]);
    const chip = container.querySelector<HTMLElement>('[data-tab="/nowhere"]');
    expect(iconOf('/nowhere')).toBeNull();
    expect(chip?.querySelector('[data-tab-icon]')).toBeNull();
    expect(chip?.querySelector('[data-tab-tone]')?.getAttribute('data-tab-tone')).toBe('none');
    // The letter is a real character from the label, not a decorative shape.
    expect((chip?.querySelector('[data-tab-initial]')?.textContent ?? '').length).toBe(1);
  });

  it('tabs.the-glyph-is-there-above-the-floor-too: it is the favicon slot', () => {
    width = 760;
    render([tab('/pos'), tab('/returns'), tab('/catalog'), tab('/inventory')]);
    expect(container.querySelector('[data-tab-dot-only]')).toBeNull();
    // REVERSED 17 Dec 2026 - «عايز تابات زي المتصفح». A browser shows the page's glyph at
    // every width, not only when the label collapses, so the chip keeps its icon when
    // there is room for the words. This asserted the opposite until he rejected the
    // strip for the third time.
    expect(
      container.querySelector('[data-tab="/pos"] [data-tab-icon]')?.getAttribute('data-tab-icon'),
    ).toBe('pos');
    // And the section colour is the fallback for a route with no glyph, not a second
    // mark beside it: one mark, one meaning.
    expect(container.querySelector('[data-tab="/pos"] [data-tab-tone]')).toBeNull();
  });
});

describe('the close control at the floor', () => {
  it('tabs.floor-active-x-is-always-visible: the tab being worked in shows its close', () => {
    width = 120;
    render([tab('/pos'), tab('/returns'), tab('/catalog')], '/pos');
    // 17 Dec 2026, his correction after the resting frames: «خليه ظاهر دايمة للتابة النشطة أما الباقي بلما يتحرك بالتابة بتاعته» -
    // always for the active tab, the others when the pointer moves over them. So the
    // active chip's close carries no visibility state at all, and it is the only one
    // at the floor that does not.
    const active = container.querySelector<HTMLElement>('[data-tab-chip][data-tab-active]');
    const close = active?.querySelector<HTMLElement>('[data-tab-close]');
    expect(close).not.toBeNull();
    expect(classesOf(close).some((token) => token.includes('opacity'))).toBe(false);
    expect(close?.getAttribute('aria-label')).toBeTruthy();
    // Every other chip's close is revealed on hover or keyboard focus, as it was.
    for (const chip of container.querySelectorAll<HTMLElement>('[data-tab-chip]')) {
      if (chip.hasAttribute('data-tab-active')) continue;
      const other = chip.querySelector<HTMLElement>('[data-tab-close]');
      expect(classesOf(other)).toContain('opacity-0');
      expect(classesOf(other)).toContain('group-hover:opacity-100');
    }
  });

  it('tabs.floor-inactive-x-exists-where-hover-does-not: a touch panel is not left without one', () => {
    width = 120;
    render([tab('/pos'), tab('/returns'), tab('/catalog')], '/pos');
    const inactive = [...container.querySelectorAll<HTMLElement>('[data-tab-chip]')].filter(
      (chip) => !chip.hasAttribute('data-tab-active'),
    );
    expect(inactive).toHaveLength(2);
    for (const chip of inactive) {
      const close = chip.querySelector<HTMLElement>('[data-tab-close]')!;
      const classes = classesOf(close);
      // Tailwind compiles group-hover inside `@media (hover: hover)`, so without this
      // token a device that reports no hover has no close on any tab it is not working
      // in. The token is asserted, not the media query: jsdom evaluates neither, and a
      // test that pretended to would be the green that proves nothing. Unchanged from
      // 0011, and kept for the same reason: his rule is hover for the inactive tabs,
      // which is exactly the rule that needs the fallback.
      expect(classes).toContain('pointer-coarse:opacity-100');
      expect(classes).not.toContain('pointer-events-none');
      expect(close.hasAttribute('disabled')).toBe(false);
    }
  });

  it('tabs.floor-active-chip-has-a-close-too: the tab being worked in can be closed', () => {
    width = 120;
    render([tab('/pos'), tab('/returns')], '/pos');
    const active = container.querySelector<HTMLElement>('[data-tab-chip][data-tab-active]');
    expect(active).not.toBeNull();
    // REVERSED 17 Dec 2026 on his word: «التابات كويس بس مفيش علامة × الإغلاق التابة», refined in the same breath
    // to «خليه ظاهر دايمة للتابة النشطة أما الباقي بلما يتحرك بالتابة بتاعته». The active chip carries a close, always visible. What
    // protects the sale in it is not the absence of the control any more, it is the
    // dialog the close opens when the tab has items - proved in
    // tab-bar.focus.dom.test.tsx, where the click is real.
    const close = active?.querySelector<HTMLElement>('[data-tab-close]');
    expect(close).not.toBeNull();
    expect(classesOf(close).some((token) => token.includes('opacity'))).toBe(false);
    expect(close?.getAttribute('aria-label')).toBeTruthy();
  });
});
