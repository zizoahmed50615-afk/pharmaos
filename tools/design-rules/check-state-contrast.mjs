#!/usr/bin/env node
/**
 * A state colour must separate from the neutral ink it is used beside by LUMINANCE, not only by hue.
 *
 * The defect, measured by the catalogue lane on 2026-12-18: the out-of-stock count's danger ink
 * (rgb(220,38,38)) against the quiet ink a non-zero count uses (rgb(100,116,139)) is 1.01:1 in light
 * and 1.53:1 in dark. Two colours with almost the same luminance. To a reader with deuteranopia, and in
 * greyscale, they separate by nothing at all - on a page that had explicitly decided "out of stock is
 * the one number a pharmacist must see without reading it" and then implemented that decision in hue
 * alone.
 *
 * WHY THIS IS NOT THE CONTRAST GATE: that one measures a foreground against its background. This one
 * measures two FOREGROUNDS against each other, which neither the contrast walk nor the control-boundary
 * check can see. A state that only works in colour is a state half the readers do not have.
 *
 * WHY 3:1 AND NOT 4.5:1: these are not body text pairs. 3:1 is the WCAG floor for a non-text visual
 * difference, and it is the number that makes the pair survive greyscale.
 *
 * THE ANSWER TO A FAILURE IS A SHAPE, NOT A DIFFERENT RED. Fill, outline and hue - which is what the
 * catalogue page did with a filled pill. Changing the red to a darker red moves the problem to the next
 * screen that pairs it with a different neutral.
 *
 * A pharmacy counter is read fast, at a glance, by someone who has been looking at the same screen for
 * nine hours. Hue-only state is the first thing that stops working.
 *
 * USAGE
 *   node tools/design-rules/check-state-contrast.mjs                  the rule: exit 1 on any failing pair
 *   node tools/design-rules/check-state-contrast.mjs --inventory      every pair with its ratio
 *   node tools/design-rules/check-state-contrast.mjs --ratchet FILE   fail only above the recorded pairs
 *   node tools/design-rules/check-state-contrast.mjs --write-ratchet FILE
 *   node tools/design-rules/check-state-contrast.mjs --self-test      prove the maths in both directions
 */
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join, resolve } from 'node:path';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, '../..');
const CSS = join(ROOT, 'apps/web/src/app/globals.css');
const FLOOR = 3;

const argv = process.argv.slice(2);
const flag = (n) => argv.includes(n);
const value = (n) => {
  const i = argv.indexOf(n);
  return i === -1 ? null : argv[i + 1];
};

const lin = (v) => {
  const x = v / 255;
  return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4;
};
const parseHex = (hex) => {
  const m = /^#([0-9a-f]{6})$/i.exec(hex.trim());
  if (!m) return null;
  const n = parseInt(m[1], 16);
  return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 };
};
const lum = (c) => 0.2126 * lin(c.r) + 0.7152 * lin(c.g) + 0.0722 * lin(c.b);
const ratio = (a, b) => {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return Math.round(((hi + 0.05) / (lo + 0.05)) * 100) / 100;
};

/** Tokens per theme, from the two blocks that define them. */
function tokens() {
  const text = readFileSync(CSS, 'utf8');
  const out = { light: {}, dark: {} };
  let theme = 'light';
  // THE PRINT BLOCK RE-DECLARES LIGHT VALUES INSIDE THE DARK THEME'S SCOPE, so a parser that only
  // tracks the last theme header reads the print overrides as the dark palette. It did exactly that on
  // the first run: every "dark" pair came back with light values and the numbers looked plausible,
  // which is the failure mode this whole evening has been about. Skip any @media block.
  let depth = 0;
  let skipAt = null;
  for (const line of text.split('\n')) {
    if (/^\s*@media[^{]*\{/.test(line)) skipAt = depth + 1;
    if (/^\s*:root\s*\{/.test(line) || /^\s*\[data-theme='light'\]\s*\{/.test(line))
      theme = 'light';
    else if (/^\s*\[data-theme='dark'\]\s*\{/.test(line)) theme = 'dark';
    const m = /^\s*(--[a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{6})\s*;/.exec(line);
    if (m && skipAt === null) out[theme][m[1]] = m[2];
    depth += (line.match(/\{/g) || []).length;
    depth -= (line.match(/\}/g) || []).length;
    if (skipAt !== null && depth < skipAt) skipAt = null;
  }
  return out;
}

const STATE = [
  '--danger',
  '--warning',
  '--success',
  '--danger-ink',
  '--warning-ink',
  '--success-ink',
  '--info-ink',
];
const NEUTRAL = ['--text', '--text-muted', '--text-faint'];

function measure() {
  const t = tokens();
  const rows = [];
  for (const theme of ['light', 'dark']) {
    for (const s of STATE) {
      for (const n of NEUTRAL) {
        const a = t[theme][s];
        const b = t[theme][n];
        if (!a || !b) continue;
        rows.push({ theme, state: s, neutral: n, a, b, ratio: ratio(parseHex(a), parseHex(b)) });
      }
    }
  }
  return rows;
}

if (flag('--self-test')) {
  // Both directions on the maths and the floor: a known-identical pair must read 1.00, a known
  // black-on-white pair must read 21.00, and the floor must separate them.
  const black = parseHex('#000000');
  const white = parseHex('#ffffff');
  const same = ratio(parseHex('#dc2626'), parseHex('#dc2626'));
  const extreme = ratio(black, white);
  const ok = same === 1 && Math.abs(extreme - 21) < 0.05 && same < FLOOR && extreme >= FLOOR;
  console.log(
    `self-test: identical ${same} (below the floor), black-on-white ${extreme} (above it) - ${ok ? 'both directions pass' : 'FAILED'}`,
  );
  process.exit(ok ? 0 : 1);
}

if (!existsSync(CSS)) {
  console.error(`state-contrast: cannot find ${CSS}`);
  process.exit(2);
}

const rows = measure();
if (rows.length === 0) {
  console.error(
    'state-contrast: no state/neutral token pairs resolved - the token blocks moved, and a check that finds nothing is not a pass',
  );
  process.exit(2);
}
const failing = rows.filter((r) => r.ratio < FLOOR);

const show = (list, title) => {
  console.log(`\n${title} (${list.length})`);
  for (const r of list)
    console.log(
      `  ${r.theme.padEnd(5)} ${r.state.padEnd(15)} vs ${r.neutral.padEnd(13)} ${String(r.ratio).padStart(6)}:1   ${r.a} / ${r.b}`,
    );
};

if (flag('--inventory')) {
  show(rows, 'state colour against the neutral ink it sits beside');
  process.exit(failing.length === 0 ? 0 : 1);
}

const ratchetPath = value('--ratchet');
const writePath = value('--write-ratchet');
const keyOf = (r) => `${r.theme}:${r.state}:${r.neutral}`;

if (writePath) {
  const out = {};
  for (const r of failing.sort((a, b) => keyOf(a).localeCompare(keyOf(b)))) out[keyOf(r)] = r.ratio;
  writeFileSync(resolve(ROOT, writePath), `${JSON.stringify(out, null, 2)}\n`);
  console.log(`state-contrast: wrote ${failing.length} failing pair(s) to ${writePath}`);
  process.exit(0);
}

if (ratchetPath) {
  const file = resolve(ROOT, ratchetPath);
  const recorded = existsSync(file) ? JSON.parse(readFileSync(file, 'utf8')) : {};
  const fresh = failing.filter((r) => !(keyOf(r) in recorded));
  const fixed = Object.keys(recorded).filter((k) => !failing.some((r) => keyOf(r) === k));
  if (fixed.length)
    console.log(
      `state-contrast: ${fixed.length} recorded pair(s) now pass - lower the ratchet with --write-ratchet`,
    );
  if (fresh.length === 0) {
    console.log(
      `state-contrast: ${rows.length} pairs measured, ${failing.length} below ${FLOOR}:1, all recorded`,
    );
    process.exit(0);
  }
  show(fresh, `state colour below ${FLOOR}:1 against the neutral beside it`);
  console.log(
    '\nThe answer is a shape or a fill, not a different red: a state must survive greyscale.',
  );
  process.exit(1);
}

show(failing, `state colour below ${FLOOR}:1 against the neutral beside it`);
console.log(`\n${rows.length} pairs measured, ${failing.length} below the floor`);
process.exit(failing.length === 0 ? 0 : 1);
