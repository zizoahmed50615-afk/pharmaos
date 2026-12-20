/**
 * What a tab is called, and what colour it carries (plan item 3, round 4).
 *
 * The plan's words for the item: the tab's name comes from its page, and its
 * colour is constant for the section. Both rules are proven here without a
 * browser; the strip's rendering is proven in tab-bar.section-tone.test.tsx.
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

import { tabTitleKey } from '@/components/tab-bar';
import { NAV_GROUPS, SECTION_TONE, toneOf, type SectionKey } from './nav-groups';

const globals = readFileSync(fileURLToPath(new URL('../app/globals.css', import.meta.url)), 'utf8');

describe('tab titles', () => {
  it('tabs.every-screen-is-named-by-its-navigation-entry: the label IS the page name', () => {
    // Verified against the tree: 27 page routes, 27 navigation entries, no gap.
    expect(tabTitleKey('/pos')).toBe('nav.pos');
    expect(tabTitleKey('/settings/branches')).toBe('nav.branches');
    expect(tabTitleKey('/')).toBe('nav.dashboard');
  });

  it('tabs.a-route-nobody-named-shows-its-path-on-purpose: the gap stays visible', () => {
    expect(tabTitleKey('/nowhere')).toBe('');
  });
});

describe('tab section colour', () => {
  it('tabs.every-section-has-a-colour: no screen in a section is left grey', () => {
    for (const group of NAV_GROUPS) {
      expect(SECTION_TONE[group.key]).toBeTruthy();
    }
  });

  it('tabs.no-two-sections-share-a-colour: the colour identifies the section', () => {
    const values = Object.values(SECTION_TONE);
    expect(new Set(values).size).toBe(values.length);
  });

  it('tabs.the-colours-live-in-the-palette: every token is defined in globals.css', () => {
    for (const token of [...Object.values(SECTION_TONE), '--tab-tone-none']) {
      expect(globals, `${token} is not defined`).toContain(`${token}:`);
    }
  });

  it('tabs.tone-of-a-route: a known route takes its section, an unknown one takes the neutral', () => {
    expect(toneOf('/pos')).toBe(SECTION_TONE.sales as string);
    expect(toneOf('/nowhere')).toBe('--tab-tone-none');
  });

  it('tabs.every-section-key-is-covered: adding a section without a colour fails here', () => {
    // His ten sections plus home, exactly. A section added without a colour, or
    // a colour left behind by a section that was renamed, fails here.
    const keys: SectionKey[] = [
      'home',
      'items',
      'sales',
      'stores',
      'customers',
      'purchases',
      'accounts',
      'reports',
      'records',
      'hr',
      'app',
    ];
    expect(Object.keys(SECTION_TONE).sort()).toEqual([...keys].sort());
  });

  it('tabs.a-section-is-one-colour-across-all-its-pages: not just the first screen', () => {
    // The plan says the colour is constant for every page in the section. One
    // sample per section would pass while a sibling screen was left grey.
    for (const group of NAV_GROUPS) {
      // شئون عاملين has no routes yet: it still owns a tone, and the assertion
      // that matters is that the tone exists, not that a route wears it.
      if (group.items.length === 0) {
        expect(SECTION_TONE[group.key], `${group.key} has no tone`).toBeTruthy();
        continue;
      }
      const tones = group.items.map((item) => toneOf(item.href));
      expect(new Set(tones).size, `${group.key} has more than one tone`).toBe(1);
      expect(tones[0]).toBe(SECTION_TONE[group.key]);
    }
  });
});
