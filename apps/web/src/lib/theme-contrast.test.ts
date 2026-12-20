/**
 * Contrast of the token pairs, in both themes (plan item 12, round 6).
 *
 * The plan's first accept criterion is "لا يوجد نص بتباين أقل من الحد المقروء" -
 * no text below the readable threshold. A screenshot cannot prove that, and
 * neither can an eye; the ratio can. This computes WCAG contrast for the pairs
 * the shell actually paints, from the values in globals.css, and fails under the
 * thresholds: 4.5 for body text, 3 for large or non-text UI.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

const css = readFileSync(resolve(process.cwd(), 'src/app/globals.css'), 'utf8');

function block(selector: string): Map<string, string> {
  const start = css.indexOf(selector);
  const open = css.indexOf('{', start);
  let depth = 0;
  let end = open;
  for (let i = open; i < css.length; i += 1) {
    if (css[i] === '{') depth += 1;
    if (css[i] === '}') {
      depth -= 1;
      if (depth === 0) {
        end = i;
        break;
      }
    }
  }
  const out = new Map<string, string>();
  for (const m of css.slice(open, end).matchAll(/(--[a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{3,8})/g)) {
    out.set(m[1] as string, m[2] as string);
  }
  return out;
}

const rgb = (hex: string) => {
  const value = hex.replace('#', '');
  const full =
    value.length === 3
      ? value
          .split('')
          .map((c) => c + c)
          .join('')
      : value.slice(0, 6);
  return [0, 2, 4].map((i) => parseInt(full.slice(i, i + 2), 16) / 255);
};

const luminance = (hex: string) => {
  const [r, g, b] = rgb(hex).map((channel) =>
    channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4,
  ) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};

const contrast = (a: string, b: string) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
};

const light = block(':root');
const dark = block("[data-theme='dark']");

const pairs = (tokens: Map<string, string>) => {
  const get = (name: string) => {
    const value = tokens.get(name);
    if (!value) throw new Error(`missing ${name}`);
    return value;
  };
  return [
    ['body text on the page', get('--text'), get('--page-bg'), 4.5],
    ['muted text on the page', get('--text-muted'), get('--page-bg'), 4.5],
    ['muted text on a panel', get('--text-muted'), get('--panel'), 4.5],
    ['faint text on a panel (labels, placeholders)', get('--text-faint'), get('--panel'), 3],
    ['success as text on a panel', get('--success'), get('--panel'), 3],
    ['warning as text on a panel', get('--warning'), get('--panel'), 3],
    ['danger as text on a panel', get('--danger'), get('--panel'), 3],
    // The semantic pairs a converted page paints: a state's ink sits on that
    // state's own soft ground, never on the page, so it needs its own ratio.
    ['warning ink on warning soft', get('--warning-ink'), get('--warning-soft'), 4.5],
    ['danger ink on danger soft', get('--danger-ink'), get('--danger-soft'), 4.5],
    ['success ink on success soft', get('--success-ink'), get('--success-soft'), 4.5],
    ['info ink on info soft', get('--info-ink'), get('--info-soft'), 4.5],
  ] as const;
};

describe('theme contrast', () => {
  it('theme.light-pairs-are-readable', () => {
    const failures = pairs(light)
      .map(([label, fg, bg, min]) => [label, contrast(fg, bg), min] as const)
      .filter(([, ratio, min]) => ratio < min)
      .map(([label, ratio, min]) => `${label}: ${ratio.toFixed(2)} < ${min}`);
    expect(failures).toEqual([]);
  });

  it('theme.dark-pairs-are-readable', () => {
    const failures = pairs(dark)
      .map(([label, fg, bg, min]) => [label, contrast(fg, bg), min] as const)
      .filter(([, ratio, min]) => ratio < min)
      .map(([label, ratio, min]) => `${label}: ${ratio.toFixed(2)} < ${min}`);
    expect(failures).toEqual([]);
  });

  it('theme.warning-and-success-are-distinguishable-by-hue-not-only-lightness', () => {
    // The plan's POS edge case: the two colours the cashier reads at a glance.
    for (const tokens of [light, dark]) {
      const success = tokens.get('--success');
      const warning = tokens.get('--warning');
      expect(success).toBeTruthy();
      expect(warning).toBeTruthy();
      const successRgb = rgb(success as string);
      const warningRgb = rgb(warning as string);
      const sr = successRgb[0] ?? 0;
      const sg = successRgb[1] ?? 0;
      const wr = warningRgb[0] ?? 0;
      const wb = warningRgb[2] ?? 0;
      // Green-ish vs amber-ish: the green channel leads for success, red for
      // warning. Equal channels would be the same colour at a different
      // brightness, which is the mistake the plan warns about.
      expect(sg).toBeGreaterThan(sr);
      expect(wr).toBeGreaterThan(wb);
    }
  });
});
