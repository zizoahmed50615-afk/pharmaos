/**
 * Tab strip: route-navigation semantics, keyboard rule, focus ring (slice 1).
 *
 * Kept separate from tab-bar.test.tsx so the only edits there are the three
 * semantic assertions, and every other assertion in that file stays as it was.
 *
 * What this file can and cannot prove: it renders markup and checks the rule
 * function, plus a source guard that fails if the keydown wiring is removed. It
 * cannot prove focus movement, because there is no DOM here. Focus movement is
 * proven against the rendered fixture in a real browser, and that evidence is
 * kept with the patch rather than faked with a new test dependency.
 */

import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { renderToStaticMarkup } from 'react-dom/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale } from '@/lib/i18n';
import { tabKeyTarget } from '@/lib/tab-keyboard';
import { POS_HREF, type TabState, useTabs } from '@/lib/tabs-store';

vi.mock('next/navigation', () => ({
  usePathname: () => '/pos',
  useRouter: () => ({ push: vi.fn() }),
}));

const { TabStrip, tabTitleKey } = await import('@/components/tab-bar');

const tab = (href: string, dirty = false, titleKey = tabTitleKey(href)): TabState => ({
  id: href,
  href,
  titleKey,
  dirty,
});

const TABS = [tab('/dashboard'), tab(POS_HREF, true), tab('/inventory')];

const strip = (list: TabState[], activeId: string | null) =>
  renderToStaticMarkup(
    <TabStrip tabs={list} activeId={activeId} onSelect={() => {}} onClose={() => {}} />,
  );

const source = readFileSync(fileURLToPath(new URL('./tab-bar.tsx', import.meta.url)), 'utf8');

describe('tab strip: semantics, keyboard rule, focus ring', () => {
  beforeEach(() => {
    setI18nLocale('en');
    useTabs.getState().reset();
  });

  it('tabs.strip-is-route-navigation: a nav with aria-current, not a tablist', () => {
    const markup = strip(TABS, POS_HREF);
    expect(markup).toMatch(/<nav[^>]*aria-label="Tabs"/);
    expect(markup).not.toContain('role="tablist"');
    expect(markup).not.toContain('role="tab"');
    expect(markup).toContain('aria-current="page"');
  });

  // Counting tab stops honestly: this is route navigation, so every route
  // control is in the tab order and the arrow keys are an enhancement, not the
  // only way through. Each named close control is a separate stop of its own.
  it('tabs.every-route-control-is-tabbable: nothing is hidden from the tab order', () => {
    const markup = strip(TABS, POS_HREF);
    expect(markup).not.toContain('tabindex="-1"');
    expect(markup).not.toContain('tabindex="0"');
    const routes = markup.match(/<button[^>]*data-tab="[^"]*"[^>]*>/g) ?? [];
    expect(routes).toHaveLength(TABS.length);
    for (const route of routes) expect(route).not.toContain('tabindex');
    const closes = markup.match(/<button[^>]*aria-label="Close tab"[^>]*>/g) ?? [];
    // EVERY tab carries a close, the active one included, and every one of them is
    // in the tab order. This assertion is the opposite of the one it replaced:
    // until 17 Dec 2026 the active chip rendered no close at all, because the
    // strip refused to close the tab you were working in. His answer on the
    // resting frames - «التابات كويس بس مفيش علامة × الإغلاق التابة» - reversed that. A tab holding work now asks
    // in a dialog instead, so the control can exist on every chip.
    expect(closes).toHaveLength(TABS.length);
    for (const close of closes) expect(close).not.toContain('tabindex');
    const activeChip = markup.slice(markup.indexOf('data-tab-active="true"'));
    expect(activeChip.slice(0, activeChip.indexOf('data-tab-chip')).includes('Close tab')).toBe(
      true,
    );
  });

  it('tabs.close-stays-reachable: labelled, and not removed from the tab order', () => {
    const markup = strip(TABS, POS_HREF);
    const closes = markup.match(/<button[^>]*aria-label="Close tab"[^>]*>/g) ?? [];
    // Changed 17 Dec 2026 with the close's rule: one per tab now, the active
    // chip's included, all reachable. See the note above.
    expect(closes).toHaveLength(TABS.length);
    for (const close of closes) expect(close).not.toContain('tabindex="-1"');
  });

  it('tabs.keydown-is-wired: removing the handler breaks this test', () => {
    expect(source).toMatch(/onKeyDown=\{\(event\) => onTabKeyDown\(event, tab\.id\)\}/);
    expect(source).toContain('next?.focus();');
    // A crowded strip scrolls; focus that lands off-screen is not usable focus.
    expect(source).toContain("scrollIntoView?.({ block: 'nearest', inline: 'nearest' })");
    // Focus only: the handler must not activate a route by itself.
    const handler = source.slice(
      source.indexOf('const onTabKeyDown'),
      source.indexOf('return (', source.indexOf('const onTabKeyDown')),
    );
    expect(handler).not.toContain('onSelect(');
    expect(handler).toContain('.focus()');
    // Direction is read from the DOM, not hardcoded, so forcing RTL breaks this.
    expect(handler).toContain("closest('[dir]')");
    expect(handler).toContain("getAttribute('dir')");
    // A handled key must not also scroll the strip or submit anything.
    expect(handler).toContain('event.preventDefault()');
  });

  it('tabs.arrow-keys-follow-reading-direction: RTL next is to the left', () => {
    const ids: string[] = TABS.map((x) => x.id);
    expect(tabKeyTarget(TABS, ids[0]!, 'ArrowLeft', 'rtl')).toBe(ids[1]);
    expect(tabKeyTarget(TABS, ids[1]!, 'ArrowRight', 'rtl')).toBe(ids[0]);
    expect(tabKeyTarget(TABS, ids[1]!, 'ArrowLeft', 'ltr')).toBe(ids[0]);
    expect(tabKeyTarget(TABS, ids[1]!, 'ArrowRight', 'ltr')).toBe(ids[2]);
    expect(tabKeyTarget(TABS, ids[2]!, 'ArrowLeft', 'rtl')).toBeNull();
    expect(tabKeyTarget(TABS, ids[0]!, 'ArrowRight', 'rtl')).toBeNull();
  });

  it('tabs.home-and-end-reach-the-ends: Home and End, and nothing else moves focus', () => {
    const ids: string[] = TABS.map((x) => x.id);
    expect(tabKeyTarget(TABS, ids[1]!, 'Home', 'rtl')).toBe(ids[0]);
    expect(tabKeyTarget(TABS, ids[1]!, 'End', 'rtl')).toBe(ids[2]);
    expect(tabKeyTarget(TABS, ids[1]!, 'Enter', 'rtl')).toBeNull();
    expect(tabKeyTarget(TABS, ids[1]!, ' ', 'rtl')).toBeNull();
    expect(tabKeyTarget(TABS, null, 'ArrowLeft', 'rtl')).toBeNull();
  });

  it('tabs.focus-ring-uses-the-existing-token: no new colour in the strip', () => {
    const markup = strip(TABS, POS_HREF);
    const buttons = markup.match(/<button[^>]*>/g) ?? [];
    expect(buttons.length).toBeGreaterThan(0);
    for (const button of buttons) {
      expect(button).toMatch(/focus-visible:(?:outline-2|ring-2)/);
      expect(button).toContain('focus-visible:ring-primary-500');
    }
  });

  it('tabs.strip-keeps-its-box-model: padding and text size stay on the row', () => {
    const markup = strip(TABS, POS_HREF);
    // gap-2 is the agreed 8px between the label and its close control: the
    // close target is under 24px, so the 2.5.8 spacing exception needs that gap.
    // The width is the label's own, not a round number: his instruction was to
    // use the measured requirement for the longest section name. The row is
    // content-width (whitespace-nowrap) above a 192px floor, with symmetric padding.
    // His Chrome screenshots: tabs are adjacent, so the chip has no rounded box of
    // its own and no gap between neighbours; the hairline and the raised active
    // tab carry the separation. The stable head is asserted, not the whole string,
    // because cn/tailwind-merge may drop or move a repeated utility.
    expect(markup).toMatch(
      /class="group flex min-h-11 items-center overflow-hidden whitespace-nowrap text-xs/,
    );
    // THE INNER ROW CHANGED 17 Dec 2026 - «عايز تابات زي المتصفح»: the chip is a segment of
    // the strip, so its content is glyph, centred label and close on an 8px rhythm
    // (gap-2 px-1.5) rather than the old justify-between/gap-1, which spread them to the
    // two edges. The head above is unchanged; this is the line that moved.
    // THE PADDING MOVED 17 Dec 2026, 8 a side to 6: at ten tabs on the app's 1264px strip the
    // label box was 49px and three names needed 50, 52 and 53. The row is still gap-2, and it
    // is asserted not to be the old px-2 so the arithmetic cannot drift back unnoticed.
    expect(markup).toContain('gap-2 px-1.5');
    expect(markup).not.toContain('gap-2 px-2');
    // 192px, not the 160 he complained about twice: his instruction was wider, so the
    // floor is two Tailwind steps (12rem) above the old 10rem, and content beyond
    // it is never squeezed.
    // THE WIDTH IS NO LONGER A FLOOR, IT IS A MEASUREMENT. The 12rem minimum was the direct cause
    // of the overflow: nine chips at 192px is 1728px for labels averaging eight characters. The
    // width now comes from the strip's own client width divided by the chip count, so the chip
    // shrinks before the strip scrolls. This render is unmeasured (jsdom has no layout), and an
    // unmeasured strip renders the widest chip rather than collapsing to dots - so 192 here is the
    // ceiling, not the floor.
    // The resting width, from his fourth screenshot: 264px per tab before any
    // shrinking, so two tabs sit at their full width in a 1440 window.
    expect(markup).toMatch(/style="width:264px;flex:0 0 auto;min-width:0"/);
    expect(markup).not.toMatch(/min-width:12rem/);
    // The label and the close no longer sit at the two ENDS: 17 Dec 2026, «عايز تابات زي المتصفح»,
    // made the chip a segment of one band - glyph, centred label, close on an 8px
    // rhythm - so the row is gap-2 px-2 and the label takes the space between them.
    // THE PADDING MOVED 17 Dec 2026, 8 a side to 6: at ten tabs on the app's 1264px strip the
    // label box was 49px and three names needed 50, 52 and 53. The row is still gap-2, and it
    // is asserted not to be the old px-2 so the arithmetic cannot drift back unnoticed.
    expect(markup).toContain('gap-2 px-1.5');
    expect(markup).not.toContain('gap-2 px-2');
    expect(markup).not.toContain('justify-between');
    expect(markup).not.toMatch(/\b(ml|mr|pl|pr)-(auto|\d)/);
    expect(markup).not.toMatch(/\btext-(left|right)\b/);
  });

  it('tabs.strip-cannot-submit-a-sale: no form, no submit control', () => {
    expect(source).not.toContain('<form');
    expect(source).not.toContain('type="submit"');
    expect(strip(TABS, POS_HREF)).not.toContain('type="submit"');
  });
});
