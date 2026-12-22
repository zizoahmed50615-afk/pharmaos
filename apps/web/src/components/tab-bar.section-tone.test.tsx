// @vitest-environment jsdom
/**
 * The strip carries the section colour (plan item 3, round 4).
 *
 * A source assertion would show the attribute in the file; this shows it in the
 * rendered strip, on the tab of a real route, and that the colour element is
 * actually painted with the section's token.
 */
import { act } from 'react';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { setI18nLocale } from '@/lib/i18n';
import type { TabState } from '@/lib/tabs-store';
import { isFullscreen } from '@/lib/use-fullscreen';

import { TabStrip } from './tab-bar';

let container: HTMLDivElement;
let root: Root;

const tabs: TabState[] = [
  { id: '/pos', href: '/pos', titleKey: 'nav.pos', dirty: false },
  { id: '/returns', href: '/returns', titleKey: 'nav.returns', dirty: false },
  { id: '/nowhere', href: '/nowhere', titleKey: '', dirty: false },
];

beforeEach(() => {
  setI18nLocale('ar');
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

function render() {
  act(() =>
    root.render(<TabStrip tabs={tabs} activeId="/pos" onSelect={() => {}} onClose={() => {}} />),
  );
}

describe('tab strip section colour', () => {
  it('tabs.strip-marks-each-tab-with-its-section: two screens, two sections', () => {
    render();
    const pos = container.querySelector('[data-tab="/pos"]');
    const returns = container.querySelector('[data-tab="/returns"]');
    expect(pos?.getAttribute('data-section')).toBe('sales');
    expect(returns?.getAttribute('data-section')).toBe('sales');
  });

  it('tabs.strip-paints-the-section-token: the colour is the palette token, not a hard-coded hex', () => {
    // The mark before the label is the ROUTE'S GLYPH now, at every width, in the
    // browser's favicon slot - 17 Dec 2026, «عايز تابات زي المتصفح». So a route the nav map
    // claims shows its glyph and no dot, and the section colour survives as the
    // fallback for a route no section declares. The contract under test is unchanged:
    // the colour is a palette token, never a hard-coded hex.
    render();
    expect(container.querySelector('[data-tab="/pos"] [data-tab-tone]')).toBeNull();
    const tone = container.querySelector('[data-tab="/nowhere"] [data-tab-tone]');
    expect(tone?.getAttribute('data-tab-tone')).toBe('none');
    expect(tone?.getAttribute('style') ?? '').toContain('--tab-tone-none');
  });

  it('tabs.strip-has-a-neutral-for-an-unknown-route: a screen no section claims is visibly ungrouped', () => {
    render();
    expect(container.querySelector('[data-tab="/nowhere"]')?.getAttribute('data-section')).toBe(
      'none',
    );
  });

  it('tabs.the-colour-is-not-the-only-signal: the label is still there for a colour-blind reader', () => {
    render();
    // The label is on every chip, and the mark beside it is decorative in either form
    // - a glyph or the fallback dot - so neither carries meaning on its own.
    const pos = container.querySelector('[data-tab="/pos"]');
    // The parts are joined with a NON-BREAKING space so the separator survives at the RTL boundary
    // between two isolated spans; what the reader sees is the label with its space, so the assertion
    // reads the same string the eye does.
    expect((pos?.textContent ?? '').replace(/\u00a0/g, ' ')).toContain('نقطة البيع');
    const nowhere = container.querySelector('[data-tab="/nowhere"]');
    expect(nowhere?.querySelector('[data-tab-tone]')?.getAttribute('aria-hidden')).toBe('true');
  });
});

describe('tab strip language', () => {
  it('tabs.the-label-follows-the-language: switching to English renames the tab, in place', () => {
    render();
    expect(
      (container.querySelector('[data-tab="/pos"]')?.textContent ?? '').replace(/\u00a0/g, ' '),
    ).toContain('نقطة البيع');
    setI18nLocale('en');
    render();
    const label = (container.querySelector('[data-tab="/pos"]')?.textContent ?? '').replace(
      /\u00a0/g,
      ' ',
    );
    expect(label).toContain('Point of Sale');
    expect(label).not.toContain('نقطة البيع');
    setI18nLocale('ar');
  });

  it('tabs.the-colour-does-not-follow-the-language: a section is the same section in both', () => {
    setI18nLocale('en');
    render();
    expect(container.querySelector('[data-tab="/pos"]')?.getAttribute('data-section')).toBe(
      'sales',
    );
    setI18nLocale('ar');
  });

  it('tabs.a-route-nobody-named-shows-a-page-name-never-a-path-segment', () => {
    // THIS REVERSES THE OLD RULE ON PURPOSE. A route no section claims used to print its own path -
    // which is how the strip came to show a truncated uuid for an open customer. The fallback is a
    // page name in both languages now, and the path segment must never appear on a chip.
    setI18nLocale('en');
    render();
    const chip = container.querySelector('[data-tab="/nowhere"]');
    expect(chip?.textContent ?? '').toContain('Screen');
    expect(chip?.textContent ?? '').not.toContain('nowhere');
    setI18nLocale('ar');
    render();
    expect(container.querySelector('[data-tab="/nowhere"]')?.textContent ?? '').toContain('شاشة');
    setI18nLocale('ar');
  });
});

describe('tab strip in fullscreen', () => {
  afterEach(() => {
    Object.defineProperty(document, 'fullscreenElement', { value: null, configurable: true });
  });

  it('tabs.strip-is-hidden-in-fullscreen: the sale gets the whole screen', () => {
    Object.defineProperty(document, 'fullscreenElement', { value: null, configurable: true });
    render();
    expect(container.querySelector('nav')).not.toBeNull();

    Object.defineProperty(document, 'fullscreenElement', {
      value: document.body,
      configurable: true,
    });
    act(() => {
      document.dispatchEvent(new Event('fullscreenchange'));
    });
    expect(container.querySelector('nav')).toBeNull();
  });

  it('tabs.strip-returns-when-fullscreen-ends: Esc brings the tabs back', () => {
    Object.defineProperty(document, 'fullscreenElement', {
      value: document.body,
      configurable: true,
    });
    render();
    expect(container.querySelector('nav')).toBeNull();

    Object.defineProperty(document, 'fullscreenElement', { value: null, configurable: true });
    act(() => {
      document.dispatchEvent(new Event('fullscreenchange'));
    });
    expect(container.querySelector('nav')).not.toBeNull();
  });

  it('tabs.is-fullscreen-reads-the-browser: the flag is the browser s own state, not ours', () => {
    expect(isFullscreen({ fullscreenElement: null })).toBe(false);
    expect(isFullscreen({ fullscreenElement: document.body })).toBe(true);
    expect(isFullscreen(null)).toBe(false);
  });
});
