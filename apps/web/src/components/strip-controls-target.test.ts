/**
 * Wiring: the strip's three glyph controls are a touch target at every width,
 * and the size they use is the design system's own control height.
 *
 * All three carried a floor and then dropped it again at md with md:min-h-0,
 * which left zoom 32x24, refresh 32x24 and the new-tab button 32x29 at 1440 -
 * under the minimum, on the controls a cashier presses all day, while the top
 * bar's two glyph controls stayed 44x44. The target is --control-h-md now, not a
 * literal, so the minimum exists in one place: this fails if the class is
 * reverted AND if the token itself is lowered below the platform's 44px.
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(`../${rel}`, import.meta.url)), 'utf8');

const controls = read('components/strip-controls.tsx');
const strip = read('components/tab-bar.tsx');
const css = read('app/globals.css');

describe('strip control targets', () => {
  it('target.zoom-and-refresh-use-the-control-height-token', () => {
    expect(controls).not.toContain('md:min-h-0');
    expect(controls).not.toContain('md:min-w-8');
    const token = /min-h-\[var\(--control-h-md\)\] min-w-\[var\(--control-h-md\)\]/g;
    expect((controls.match(token) ?? []).length).toBe(2);
  });

  it('target.new-tab-uses-the-token-and-stays-sticky', () => {
    const at = strip.indexOf('data-tab-new=""');
    const button = strip.slice(at, strip.indexOf('>', at));
    // SUPERSEDED 17 Dec 2026 by «عايز تابات زي المتصفح». This asserted the 44px control token
    // on the + because it was a boxed button. A browser's new-tab control is a flat
    // square the height of the strip, with no border and no fill until hover, so it is
    // sized by the strip's own control height and the box is gone. The 44px floor still
    // governs the strip's glyph controls (asserted above) and the close below md, where
    // the strip is not rendered at all.
    expect(button).toContain('h-[var(--strip-control-h)]');
    // The className, not the whole slice: the comment above the control explains why
    // there is no border, and a substring check over the tag would read that sentence.
    const className = /className="([^"]*)"/.exec(button)?.[1] ?? '';
    expect(className).not.toContain('border');
    expect(className).not.toContain('bg-surface-2');
    expect(className).toContain('hover:bg-[var(--panel)]');
    expect(button).toContain('sticky end-0');
  });

  it('target.the-token-is-at-least-the-platform-minimum', () => {
    const value = /--control-h-md:\s*([\d.]+)rem/.exec(css)?.[1];
    expect(value).toBeDefined();
    expect(Number(value) * 16).toBeGreaterThanOrEqual(44);
  });
});
