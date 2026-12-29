/**
 * The shell's surfaces read the tokens, not fixed colours (plan item 12, round
 * 5).
 *
 * The plan's approach is a gradual replacement: hard-coded colours become token
 * references page by page. A gradual change needs a ratchet, or the next page
 * quietly adds a `bg-white` and the dark theme has a white rectangle in it
 * again. This test is that ratchet for the files already converted: it fails if
 * a fixed surface or text colour comes back.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

/** Files converted to tokens so far. New conversions add themselves here. */
const CONVERTED = [
  'src/components/topbar.tsx',
  'src/components/icon-rail.tsx',
  'src/components/tab-bar.tsx',
  'src/components/top-menus.tsx',
  'src/components/command-palette.tsx',
  'src/components/app-settings-card.tsx',
  'src/components/checkbox-field.tsx',
  // First page converted through the full-loop metric (16 Dec): 117 fixed
  // colours to none, all of them slate text plus the chart's two hex values.
  'src/app/(app)/reports/page.tsx',
  // Round 2: the sale screen, 74 -> 0. The three colours the table left over
  // were hand decisions: a success and a warning chip whose hover tint became
  // the state's border token, and an invalid-input border that became danger.
  'src/app/(app)/pos/page.tsx',
  // Rounds 3 and 4: the exchange panel (38 -> 0, no hand decisions needed) and
  // the stock screen (60 -> 0).
  'src/components/exchange-panel.tsx',
  'src/app/(app)/inventory/page.tsx',
  // Rounds 5 and 6: the app frame the pages sit in (13 -> 0) and the DDI
  // confirmation modal (25 -> 0).
  'src/app/(app)/layout.tsx',
  'src/components/ddi-confirm-modal.tsx',
  // Round 7, the one the harness found: the shared library in packages/ui was
  // white inside, so every page was white in dark mode. Converted to zero there,
  // and this page - the one in the capture - with it.
  'src/app/(app)/page.tsx',
];

/**
 * Tokens a page reads. Each must be defined in the light block AND re-pointed in
 * the dark one: a token defined once is a light-only colour with a name, which is
 * how a white rectangle ends up in a dark theme.
 */
const SEMANTIC_TOKENS = [
  '--panel',
  '--page-bg',
  '--surface',
  '--border',
  '--text',
  '--text-muted',
  '--text-faint',
  '--warning-soft',
  '--warning-ink',
  '--warning-border',
  '--danger-soft',
  '--danger-ink',
  '--danger-border',
  '--success-soft',
  '--success-ink',
  '--success-border',
  '--info-soft',
  '--info-ink',
  '--chart-axis',
  '--chart-series',
];

/**
 * The fixed colours a dark theme cannot survive: every palette utility, the same
 * rule the tree-wide ratchet uses.
 *
 * This list was three patterns. The harness found the hole that left: the tab
 * strip carried `bg-slate-50`, which is none of the three, so a file marked
 * converted could regain a fixed colour as long as the global count did not
 * rise. In dark mode that painted a white band behind the tabs. A per-file check
 * that is narrower than the tree-wide one is not a check.
 */
const PALETTES =
  'slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose';
const PROPS =
  'bg|text|border|ring|outline|divide|from|via|to|fill|stroke|placeholder|decoration|accent|caret|shadow';
const BANNED = [
  new RegExp(`\\b(?:${PROPS})-(?:${PALETTES})-(?:50|100|200|300|400|500|600|700|800|900|950)\\b`),
];

describe('shell surfaces', () => {
  it('theme.converted-files-use-tokens-only: no fixed surface or text colour', () => {
    const offenders: string[] = [];
    for (const file of CONVERTED) {
      const source = readFileSync(resolve(process.cwd(), file), 'utf8');
      for (const pattern of BANNED) {
        const match = pattern.exec(source);
        if (match) offenders.push(`${file}: ${match[0]}`);
      }
    }
    expect(offenders).toEqual([]);
  });

  it('theme.a-panel-token-exists-in-both-themes: a bar must read as its own layer', () => {
    const css = readFileSync(resolve(process.cwd(), 'src/app/globals.css'), 'utf8');
    const light = css.slice(css.indexOf(':root'), css.indexOf('@theme inline'));
    const dark = css.slice(css.indexOf("[data-theme='dark']"));
    expect(light).toContain('--panel:');
    expect(dark).toContain('--panel:');
  });

  it('theme.every-semantic-token-is-defined-in-both-themes: a token defined once is a light-only colour', () => {
    const css = readFileSync(resolve(process.cwd(), 'src/app/globals.css'), 'utf8');
    const light = css.slice(css.indexOf(':root'), css.indexOf('@theme inline'));
    const dark = css.slice(css.indexOf("[data-theme='dark']"));
    const missing = SEMANTIC_TOKENS.filter(
      (token) =>
        !new RegExp(`${token}\\s*:`).test(light) || !new RegExp(`${token}\\s*:`).test(dark),
    );
    expect(missing).toEqual([]);
  });
});
