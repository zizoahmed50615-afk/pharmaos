/**
 * The ten accent sets, measured out of the stylesheet they are stored in.
 *
 * The point of this file is that it does NOT trust `accent-sets.ts` and does not trust the generator
 * that produced the colours. It reads `app/globals.css`, pulls out every `[data-accent='x']` block and
 * every `[data-theme='dark'][data-accent='x']` block, and measures the pairs the product actually
 * renders: the ink on all three fills, the ink on the tint, and the fill against the page it sits on.
 *
 * That shape is deliberate. A copy of the numbers in TypeScript would be a second source of truth for a
 * value that has to agree with the CSS, and the copy is the one that goes stale - the same defect this
 * repository has already paid for twice (a fixture that invented a field, a baseline that drifted from
 * the command it described). Here the CSS is the only source, and a colour changed by hand in it is
 * measured the next time this test runs.
 */

import { readFileSync } from 'node:fs';
import path from 'node:path';

import { describe, expect, it } from 'vitest';

import {
  ACCENT_SETS,
  DEFAULT_ACCENT,
  accentCookie,
  accentName,
  parseAccent,
  readAccent,
} from './accent-sets';

const CSS = readFileSync(path.join(process.cwd(), 'src/app/globals.css'), 'utf8');

/** The page each theme paints an accent fill on. Read from the stylesheet, not typed here. */
function surface(theme: 'light' | 'dark'): string {
  const scope =
    theme === 'light'
      ? CSS.slice(0, CSS.indexOf("[data-theme='dark']"))
      : CSS.slice(CSS.indexOf("[data-theme='dark']"));
  const match = /--surface:\s*(#[0-9a-fA-F]{6})/.exec(scope);
  if (!match) throw new Error(`no --surface token in the ${theme} block of globals.css`);
  return match[1]!;
}

function block(selector: string, css: string = CSS): Record<string, string> {
  const at = css.indexOf(`${selector} {`);
  if (at === -1) throw new Error(`no ${selector} block in globals.css`);
  const end = css.indexOf('}', at);
  const body = css.slice(at, end);
  const tokens: Record<string, string> = {};
  for (const m of body.matchAll(/--([a-z0-9-]+):\s*(#[0-9a-fA-F]{6});/g)) tokens[m[1]!] = m[2]!;
  return tokens;
}

function channel(c: number): number {
  const s = c / 255;
  return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
}

function luminance(hex: string): number {
  const n = Number.parseInt(hex.slice(1), 16);
  return (
    0.2126 * channel((n >> 16) & 255) + 0.7152 * channel((n >> 8) & 255) + 0.0722 * channel(n & 255)
  );
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi! + 0.05) / (lo! + 0.05);
}

const TOKENS = [
  // --text-disabled JOINED THE VOCABULARY ON 1 JAN 2027, and it joined it because nothing measured it here.
  // It was declared in the base light block, in the base dark block, and a third time inside slate's dark
  // accent as #7d8896 - and deleting that third declaration left this test and theme-tokens.test.ts both
  // green, which is the definition of a value nobody measures. Every set now declares it explicitly, with
  // slate's own value kept: nothing changes on screen, and an inherited value can no longer hide.
  'text-disabled',
  'primary-50',
  'primary-500',
  'primary-600',
  'primary-700',
  'primary-fill-hover',
  'on-primary',
];

/** Every (theme, selector, token) an accent set is missing, as sentences. Used by the check and its plant. */
function missingTokens(css: string): string[] {
  const missing: string[] = [];
  for (const set of ACCENT_SETS) {
    for (const [theme, selector] of [
      ['light', `[data-accent='${set.id}']`],
      ['dark', `[data-theme='dark'][data-accent='${set.id}']`],
    ] as const) {
      let tokens: Record<string, string> = {};
      try {
        tokens = block(selector, css);
      } catch {
        missing.push(`${theme}: ${selector} is not in globals.css`);
        continue;
      }
      for (const token of TOKENS) {
        if (!tokens[token]) missing.push(`${theme}: ${selector} has no --${token}`);
      }
    }
  }
  return missing;
}

describe('the ten accent sets', () => {
  it('are ten, because ten is the decision and a list that drifts is a list nobody can pick from', () => {
    expect(ACCENT_SETS).toHaveLength(10);
    expect(new Set(ACCENT_SETS.map((s) => s.id)).size).toBe(10);
    expect(ACCENT_SETS[0]!.id).toBe(DEFAULT_ACCENT);
  });

  it('have a stylesheet block in both themes, carrying every token', () => {
    expect(missingTokens(CSS)).toEqual([]);
  });

  // THE PLANT, AND IT RUNS THE SAME FUNCTION THE ASSERTION ABOVE RUNS. A check widened to cover a token
  // that has never been able to fail is a check nobody can trust, so this removes slate's dark
  // --text-disabled from a COPY of the stylesheet and requires the same function to name it. It does not
  // touch the real file, and it fails if the widening is undone.
  it('reports a missing token when one is removed: the plant in the direction the check exists for', () => {
    const selector = "[data-theme='dark'][data-accent='blue']";
    const at = CSS.indexOf(`${selector} {`);
    const end = CSS.indexOf('}', at);
    const body = CSS.slice(at, end);
    const withoutToken = CSS.slice(0, at) + body.replace('    --text-disabled: #94a3b8;\n', '') + CSS.slice(end);
    expect(withoutToken).not.toEqual(CSS);
    expect(missingTokens(withoutToken)).toEqual(["dark: [data-theme='dark'][data-accent='blue'] has no --text-disabled"]);
  });


  it('have no orphan block: a set in the stylesheet that no screen can choose is dead colour', () => {
    const inCss = [...CSS.matchAll(/^\[data-accent='([a-z]+)'\] \{/gm)].map((m) => m[1]!).sort();
    const inTs = ACCENT_SETS.map((s) => s.id).sort();
    expect(inCss).toEqual(inTs);
  });

  it.each(ACCENT_SETS.map((s) => [s.id, accentName(s, 'en')] as const))(
    'carries 4.5:1 for text and 3:1 for the fill in both themes: %s (%s)',
    (id) => {
      const failures: string[] = [];
      for (const [theme, selector, page] of [
        ['light', `[data-accent='${id}']`, surface('light')],
        ['dark', `[data-theme='dark'][data-accent='${id}']`, surface('dark')],
      ] as const) {
        const t = block(selector);
        for (const fill of ['primary-500', 'primary-600', 'primary-fill-hover'] as const) {
          const ratio = contrast(t['on-primary']!, t[fill]!);
          if (ratio < 4.5)
            failures.push(`${theme}: --on-primary on --${fill} is ${ratio.toFixed(2)}:1`);
        }
        const onTint = contrast(t['primary-700']!, t['primary-50']!);
        if (onTint < 4.5)
          failures.push(`${theme}: --primary-700 on --primary-50 is ${onTint.toFixed(2)}:1`);
        const againstPage = contrast(t['primary-500']!, page);
        if (againstPage < 3)
          failures.push(`${theme}: --primary-500 on the page is ${againstPage.toFixed(2)}:1`);
      }
      expect(failures).toEqual([]);
    },
  );
});

describe('remembering the choice', () => {
  it('never paints an accent nobody measured: an unknown value is the default', () => {
    expect(parseAccent('chartreuse')).toBe(DEFAULT_ACCENT);
    expect(parseAccent(null)).toBe(DEFAULT_ACCENT);
    expect(parseAccent('violet')).toBe('violet');
    expect(readAccent({ getItem: () => 'nonsense' })).toBe(DEFAULT_ACCENT);
    expect(readAccent({ getItem: () => 'rose' })).toBe('rose');
    expect(readAccent(null)).toBe(DEFAULT_ACCENT);
  });

  it('writes a cookie the server can read before the first paint', () => {
    expect(accentCookie('teal')).toContain('pharmaos_accent=teal');
    expect(accentCookie('not-a-set')).toContain(`pharmaos_accent=${DEFAULT_ACCENT}`);
  });

  it('survives a device that refuses storage', () => {
    const storage = {
      setItem: () => {
        throw new Error('quota');
      },
    };
    expect(() => readAccent(storage as never)).not.toThrow();
  });
});
