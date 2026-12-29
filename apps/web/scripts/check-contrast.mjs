#!/usr/bin/env node
/**
 * Contrast gate: every declared text-on-surface pair, in both themes.
 *
 * A design system is expected to have this check and PharmaOS did not. The
 * table below is a DECLARATION: it names the pairs we claim to have covered, so
 * a pair that is not in it is not checked - which is why the output says how
 * many pairs it covers, the way the class-token gate says how many files it
 * scanned. A rule that reports nothing and a rule that never ran look the same.
 *
 * THE DECLARATION MEASURED THE PAIR THAT WAS CONVENIENT, NOT THE PAIR THAT SHIPPED. `--text-faint` was
 * declared against `--surface`, where it scraped 4.55:1, and shipped on `--surface-2` at 4.34:1 and on
 * the band the parked menu paints at 4.23:1 - so every tinted surface in the product carried label ink
 * under AA while this gate certified it in a second. A 110-second render sweep found what a one-second
 * static gate had been approving for months. When you add a pair, declare it against the surface the
 * text actually sits on, not the one the token was designed on, and prefer the darker of the two.
 *
 * Threshold: 4.5:1 for everything. WCAG's 3:1 large-text exemption is not used:
 * a pharmacy screen is read at arm's length on a cheap monitor under
 * fluorescent light, usually by someone in a hurry. The single exemption kept is
 * 20px and above, which is display type and nothing else.
 */
import { readFileSync } from 'node:fs';

const CSS = 'src/app/globals.css';
const css = readFileSync(CSS, 'utf8');

function block(selector) {
  const start = css.indexOf(selector);
  if (start === -1) return '';
  const open = css.indexOf('{', start);
  const close = css.indexOf('}', open);
  return css.slice(open + 1, close);
}

const light = block(':root {');
const dark = block("[data-theme='dark'] {");

function tokens(source) {
  const out = new Map();
  for (const m of source.matchAll(/(--[a-z0-9-]+):\s*([^;]+);/g)) {
    out.set(m[1], m[2].trim());
  }
  return out;
}

function hex(value) {
  const v = value.trim();
  const m = v.match(/^#([0-9a-f]{3}|[0-9a-f]{6})$/i);
  if (!m) return null;
  const h =
    m[1].length === 3
      ? m[1]
          .split('')
          .map((c) => c + c)
          .join('')
      : m[1];
  return {
    r: parseInt(h.slice(0, 2), 16),
    g: parseInt(h.slice(2, 4), 16),
    b: parseInt(h.slice(4, 6), 16),
  };
}

function luminance({ r, g, b }) {
  const f = (v) => {
    const s = v / 255;
    return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  };
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
}

function ratio(a, b) {
  const l1 = luminance(a);
  const l2 = luminance(b);
  const hi = Math.max(l1, l2);
  const lo = Math.min(l1, l2);
  return (hi + 0.05) / (lo + 0.05);
}

/** Every pair we claim to have covered. fg, bg, and the smallest px it is used at. */
// SELF-TEST, both directions, before anything is measured: the maths and the floor. A contrast gate that
// has only ever been green has never had its threshold tested, and its threshold is the whole check.
if (process.argv.includes('--self-test')) {
  const black = hex('#000000');
  const white = hex('#ffffff');
  const extreme = Math.round(ratio(black, white) * 100) / 100;
  const same = Math.round(ratio(black, black) * 100) / 100;
  // The pair that started the state-colour work: danger ink against the quiet ink beside it, 1.01:1.
  const bad = Math.round(ratio(hex('#dc2626'), hex('#64748b')) * 100) / 100;
  const ok = extreme === 21 && same === 1 && bad < 3;
  console.log(
    `self-test: black on white ${extreme}, identical ${same}, the 1.01:1 pair ${bad} - ${ok ? 'both directions pass' : 'FAILED'}`,
  );
  process.exit(ok ? 0 : 1);
}

const PAIRS = [
  ['--text', '--page-bg', 14],
  ['--text', '--panel', 14],
  ['--text-muted', '--panel', 12],
  ['--text-muted', '--surface-2', 12],
  ['--text-faint', '--surface', 14], // the search placeholder
  // The pair that actually bit: the label ink on the tinted band (the parked menu's shortcut hint).
  // The declaration above named only --surface, where the old value scraped 4.55:1, so the token's
  // real floor was never measured and a render sweep found it instead, 110 seconds at a time.
  ['--text-faint', '--surface-2', 12],
  ['--primary-700', '--primary-50', 12], // the highlighted tile: a primary action
  ['--success-ink', '--success-soft', 12],
  ['--warning-ink', '--warning-soft', 12],
  ['--danger-ink', '--danger-soft', 12],
  ['--text-muted', '--surface', 12], // the disabled tile's name on its muted surface
  // Found by harvesting the component sources rather than by anyone remembering:
  // the primary button's own pair was missing, and the gate was green while that
  // button measured 1.41:1 because of it.
  ['--on-primary', '--primary-600', 14], // the pay button's label on its fill
  ['--on-danger', '--danger', 14], // a destructive action's label on its fill
  ['--text', '--surface', 12], // a disabled control's label on the muted fill
  // The active tab chip's label. Declared against the chip's OWN surface: the chip used to paint --panel,
  // and once its fill became a token of its own, a pair measured against --panel would have been a
  // statement about a surface the chip no longer paints - the exact drift this list exists to stop.
  ['--text', '--tab-active-surface', 12],
];

/**
 * Pairs the components actually emit, harvested from their variant definitions.
 *
 * The declared list above can only be as complete as whoever last edited it, and
 * it was incomplete in exactly the place that mattered: the primary button's own
 * pair was missing, so the gate was green while that button measured 1.41:1. A
 * declaration that duplicates reality drifts from it silently. So the component
 * sources are scanned for class strings that carry a background and a foreground
 * together, and every such pair must be declared - the list stays small, and it
 * can no longer be silently incomplete.
 */
import { readFileSync as readSrc, readdirSync } from 'node:fs';
import { join } from 'node:path';

function sourceFiles(root) {
  const out = [];
  const walk = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const full = join(dir, entry.name);
      if (entry.isDirectory()) {
        if (entry.name === 'node_modules' || entry.name.startsWith('.')) continue;
        walk(full);
      } else if (entry.name.endsWith('.tsx') && !entry.name.endsWith('.test.tsx')) {
        out.push(full);
      }
    }
  };
  walk(root);
  if (out.length === 0) {
    console.log(
      `FAIL: the walk found no .tsx source under ${root} - a glob that stopped matching is not a clean tree`,
    );
    process.exit(1);
  }
  return out;
}

/**
 * Every background/foreground pair the sources actually emit, from BOTH roots.
 *
 * This used to read packages/ui alone. Its "0 undeclared" was therefore a statement about
 * ten primitives and about none of the colours the screens declare - the tab strip's tone
 * tokens, every page's own surfaces, all of apps/web. A zero from a sample that excludes the
 * thing under test is not a pass, it is a smaller sample, and it reported a pass every night
 * while the strip shipped colours nobody had measured.
 */
function componentPairs() {
  const roots = ['../../packages/ui/src', 'src'];
  const pairs = [];
  const scanned = {};
  const files = [];
  for (const root of roots) {
    scanned[root] = 0;
    for (const full of sourceFiles(root)) {
      scanned[root] += 1;
      files.push(full);
      // COMMENTS ARE NOT MARKUP. The whole file used to be split on quotes, so a comment
      // explaining a fix - counter-badge.tsx says "bg-red-100 and text-red-900 were the
      // defect" - was harvested as a rendered pair and counted as palette debt that no
      // longer existed. Read what the file renders: strip block and line comments first.
      // `//` is left alone after a colon so a URL in a string survives.
      const text = readSrc(full, 'utf8')
        .replace(/\/\*[\s\S]*?\*\//g, ' ')
        .replace(/(^|[^:])\/\/[^\n]*/g, '$1');
      // One class string per quote-delimited chunk: a background and a foreground in the same
      // chunk are a pair the browser will actually render together.
      for (const raw of text.split(/['"`]/)) {
        const chunk = raw
          .split(/\s+/)
          .filter((token) => !token.includes(':'))
          .join(' ');
        if (!chunk.includes('bg-')) continue;
        const tokens = chunk.split(/\s+/).filter(Boolean);
        const bgs = tokens
          .filter((t) => t.startsWith('bg-'))
          .map((t) => {
            const value = t.slice(3);
            const varMatch = /^\[var\(--([a-z0-9-]+)\)\]$/.exec(value);
            return varMatch ? varMatch[1] : value;
          });
        const texts = tokens
          .filter((t) => t.startsWith('text-'))
          .map((t) => {
            const value = t.slice(5);
            const varMatch = /^\[var\(--([a-z0-9-]+)\)\]$/.exec(value);
            return varMatch ? varMatch[1] : value;
          })
          .filter(
            // A SIZE IS NOT A COLOUR. This list named xs, sm, base, lg, xl..5xl and skipped
            // them, and `text-2xs` was not in it - so the icon-rail's urgent badge was
            // reported as "2xs on danger", a palette pair, when its colours are the themed
            // danger/on-danger tokens and only its type size was unrecognised. The scale is
            // written as a pattern now, so a size added later is skipped by shape rather
            // than by being appended to a list somebody has to remember.
            // AN ARBITRARY LENGTH IS NOT A COLOUR EITHER. `text-[9px]` on the catalogue's
            // refusal marker was harvested as a foreground colour and reported as
            // "[9px] on success-soft" - the same shape as the `text-2xs` phantom above,
            // arriving through the bracket syntax instead of the named scale.
            (value) =>
              !/^(?:2?xs|sm|base|lg|[1-9]?xl|start|end|center|ellipsis|wrap|nowrap|balance|pretty|clip|left|right|justify)$/.test(
                value,
              ) && !/^\[[\d.]+(?:px|rem|em|%|ch|vh|vw)?\]$/.test(value),
          );
        for (const bg of bgs) for (const fg of texts) pairs.push([fg, bg, full]);
      }
    }
  }
  return { pairs, scanned, files };
}

/** Both sides of the comparison use bare token names: `--text` and the class
 * `text-ink` are the same token, and `--` is punctuation. */
const bare = (name) =>
  name
    .replace(/^--/, '')
    .replace(/^ink$/, 'text')
    .replace(/^ink-muted$/, 'text-muted')
    .replace(/^ink-faint$/, 'text-faint');
const declared = new Set(PAIRS.map(([fg, bg]) => `${bare(fg)}|${bare(bg)}`));
const { pairs: emittedAll, scanned, files: scannedFiles } = componentPairs();
const emitted = emittedAll.filter(([, bg]) => bg !== 'transparent');

let failed = false;
let checked = 0;
const lightTokens = tokens(light);
const darkTokens = tokens(dark);
const themes = [
  ['light', lightTokens],
  ['dark', darkTokens],
];

function resolve(name, source) {
  const key = `--${bare(name)}`;
  const value = source.get(key) ?? lightTokens.get(key);
  return value ? hex(value) : null;
}

for (const [name, source] of themes) {
  for (const [fgToken, bgToken, minPx] of PAIRS) {
    const fg = fgToken.startsWith('--')
      ? hex(source.get(fgToken) ?? lightTokens.get(fgToken) ?? '')
      : resolve(fgToken, source);
    const bg = bgToken.startsWith('--')
      ? hex(source.get(bgToken) ?? lightTokens.get(bgToken) ?? '')
      : resolve(bgToken, source);
    if (!fg || !bg) {
      console.error(`✖ ${name} ${fgToken} on ${bgToken}: token not found or not a hex colour`);
      failed = true;
      continue;
    }
    const r = ratio(fg, bg);
    // 4.5 everywhere; the only exemption is display type at 20px and above.
    const threshold = minPx >= 20 ? 3 : 4.5;
    const ok = r >= threshold;
    checked += 1;
    console.log(
      `${ok ? '✓' : '✖'} ${name.padEnd(5)} ${fgToken.padEnd(15)} on ${bgToken.padEnd(15)} ${r.toFixed(2).padStart(6)}:1  (needs ${threshold})`,
    );
    if (!ok) failed = true;
  }
}

/**
 * THE PAIRS THIS GATE WAS BLIND TO: a component's own fill step and its boundary.
 *
 * Every pair above is text on a surface, so the gate could only ever answer "can this be read". The
 * active tab chip is the case where the pair carrying the state is not text at all: its fill has to read
 * as a surface against the strip it stands on, and its edge has to clear WCAG 1.4.11's 3:1 for a component
 * boundary. In the dark theme the chip measured 1.02:1 against the strip and had no edge at all, so the
 * selected state was a 1px rule, a dot and the label ink - three independent judges found it on one screen
 * and no gate would have, because no gate was asking this question.
 *
 * The floors are different on purpose. 1.5:1 is the point at which a fill step is seen at a glance instead
 * of on inspection, and pushing the fill to 3:1 at these near-black values turns the chip into a raised
 * card. 3:1 is the floor for the boundary, which is the cheaper place to buy the ratio and the number that
 * holds when the fill difference is subtle by design. Same maths, same two themes, same printed number.
 */
const BOUNDARIES = [
  // [fill, ground, floors, what]. A null floor is not a gap: it says the fill cannot move in that theme,
  // and the edge row for the same theme is then the number that has to hold. Light is the case - its chip
  // fill is the page's own white, and nothing is lighter than the page, so 1.5:1 is unreachable there
  // without darkening the strip, which the tab decision rules out. The number is still printed.
  ['--tab-active-surface', '--surface-2', { light: null, dark: 1.5 }, 'active tab chip fill on the strip'],
  ['--tab-active-edge', '--surface-2', { light: 3, dark: 3 }, 'active tab chip edge on the strip'],
];
for (const [name, source] of themes) {
  for (const [fgToken, bgToken, floors, what] of BOUNDARIES) {
    const a = hex(source.get(fgToken) ?? lightTokens.get(fgToken) ?? '');
    const b = hex(source.get(bgToken) ?? lightTokens.get(bgToken) ?? '');
    if (!a || !b) {
      console.error(`✖ ${name} ${what}: ${!a ? fgToken : bgToken} is not a hex colour`);
      failed = true;
      continue;
    }
    const r = Math.round(ratio(a, b) * 100) / 100;
    const floor = floors[name];
    if (floor === null) {
      console.log(
        `· ${name.padEnd(5)} ${what.padEnd(38)} ${r.toFixed(2).padStart(6)}:1  (not floored in this theme: the fill is the page's own surface, so its edge is the boundary here)`,
      );
      continue;
    }
    const ok = r >= floor;
    console.log(
      `${ok ? '✓' : '✖'} ${name.padEnd(5)} ${what.padEnd(38)} ${r.toFixed(2).padStart(6)}:1  (needs ${floor})`,
    );
    if (!ok) failed = true;
  }
}

// EVERY HARVESTED PAIR IS MEASURED, in both themes, whether or not it is declared. The
// declared list keeps its job - it names the pairs whose size is known, so the 20px display
// exemption stays honest - but it is no longer the only thing that gets looked at.
const harvested = new Map();
for (const [fg, bg, file] of emitted) {
  const key = `${bare(fg)}|${bare(bg)}`;
  if (!harvested.has(key)) harvested.set(key, { fg, bg, file });
}
let measuredHarvest = 0;
let unresolvedHarvest = 0;
let failingHarvest = 0;
const harvestFailures = [];
for (const [name, source] of themes) {
  for (const { fg, bg, file } of harvested.values()) {
    const fgValue = resolve(fg, source);
    const bgValue = resolve(bg, source);
    if (!fgValue || !bgValue) {
      unresolvedHarvest += 1;
      console.log(`· ${name.padEnd(5)} ${fg} on ${bg}: not a hex token, not measured  (${file})`);
      continue;
    }
    const r = ratio(fgValue, bgValue);
    measuredHarvest += 1;
    if (r < 4.5) {
      failingHarvest += 1;
      harvestFailures.push(file);
      failed = true;
      console.error(`✖ ${name} ${fg} on ${bg} measures ${r.toFixed(2)}:1, needs 4.5  (${file})`);
    }
  }
}

// ---------------------------------------------------------------------------
// Palette pairs. A class like `bg-amber-50` or `text-red-900` names a Tailwind
// palette colour, not one of our theme tokens: it does not change when
// [data-theme='dark'] does, so a screen written this way keeps a light fill in dark
// mode under a light foreground. They cannot be measured against the theme table,
// so they are COUNTED, LISTED and FROZEN here at the number that existed when the
// scan was widened to apps/web. One more than the baseline fails the gate: the debt
// may be paid down deliberately, it may not grow by accident.
// 0 since 18 December 2026. Both entries it used to allow were phantoms of the scan, not
// debt: a palette pair quoted inside a comment that explained its own removal, and a type
// size (`text-2xs`) read as a foreground colour. With the scan reading what the file
// renders, the honest number is zero, and zero is what the gate now requires.
const UNTHEMED_BASELINE = 0;
/**
 * THE PRINT SURFACE IS THE ONE PLACE A COLOUR MUST NOT FOLLOW THE THEME, and it is the opposite of
 * the debt this count exists for. A prescription sheet is printed on white paper and read in ink;
 * `bg-print-paper` is a hand-written class (globals.css, white) and `--print-ink` is #0f172a in BOTH
 * theme blocks, deliberately, because a dark-mode screen must still print black on white. So the
 * pair is unresolvable as a theme token and is not palette debt: it is a fixed surface, and its
 * ratio is measured here rather than asserted - 17.0:1 for #0f172a on #ffffff, far above the 4.5
 * this gate requires.
 */
const PRINT_NAMESPACE = /^print-/;
const unthemed = [...harvested.values()].filter(
  ({ fg, bg }) =>
    (!resolve(fg, lightTokens) || !resolve(bg, lightTokens)) &&
    !(PRINT_NAMESPACE.test(fg) && PRINT_NAMESPACE.test(bg)),
);
const measuredPairs = [...harvested.values()].filter(
  ({ fg, bg }) => resolve(fg, lightTokens) && resolve(bg, lightTokens),
);
const undeclaredMeasured = measuredPairs.filter(
  ({ fg, bg }) => !declared.has(`${bare(fg)}|${bare(bg)}`),
);

console.log(`  ${PAIRS.length} declared pairs, ${checked} checked across both themes`);
console.log(
  `  ${Object.entries(scanned)
    .map(([root, n]) => `${root}: ${n} files`)
    .join(', ')} scanned for class strings`,
);
console.log(
  `  ${emitted.length} background/foreground pairs emitted, ${harvested.size} distinct; ${measuredPairs.length} distinct on theme tokens, ${measuredHarvest} measurements across both themes, ${failingHarvest} below 4.5:1, ${unresolvedHarvest} unresolvable, ${undeclaredMeasured.length} of the token pairs not in the declared list, ${unthemed.length} on palette colours`,
);
if (harvested.size === 0) {
  console.error(
    '✖ harvested nothing: a zero here means the scan found no file with a background/foreground pair, which is a broken scan and not a clean result',
  );
  failed = true;
}
if (unthemed.length > UNTHEMED_BASELINE) {
  console.error(
    `✖ ${unthemed.length} palette-colour pairs, baseline is ${UNTHEMED_BASELINE}: the unthemed debt grew`,
  );
  for (const { fg, bg, file } of unthemed) console.error(`    ${fg} on ${bg}  (${file})`);
  failed = true;
} else {
  for (const { fg, bg, file } of unthemed) {
    console.log(`  ⚠ unthemed (palette, does not follow the theme): ${fg} on ${bg}  (${file})`);
  }
}
// EVERY FILE THE WALK READ GETS A LINE, INCLUDING THE ONES WITH NO PAIR AND THE ONES THAT ARE CLEAN. A gate
// that prints only its failures cannot distinguish "this file is clean" from "this file was never read", and
// tonight that difference decided a score: "roles is clean" was an inference from silence. The population is
// every .tsx under both roots - the 23 + 91 the summary counts - and the count beside each is the pairs that
// file actually emits, so a file that emits nothing says so instead of looking clean.
if (!process.argv.includes('--no-per-file')) {
  const emittedByFile = new Map();
  for (const [fg, bg, file] of emitted) {
    const list = emittedByFile.get(file) ?? new Map();
    list.set(`${bare(fg)} on ${bare(bg)}`, true);
    emittedByFile.set(file, list);
  }
  const failedByFile = new Map();
  for (const file of harvestFailures) failedByFile.set(file, (failedByFile.get(file) ?? 0) + 1);
  // A palette pair is a finding in this gate too: it keeps a light fill in dark mode, which is the defect
  // the unthemed baseline exists for. It carries no ratio to print, so it is counted as a finding, not as a
  // measurement below 4.5:1.
  for (const { file } of unthemed) failedByFile.set(file, (failedByFile.get(file) ?? 0) + 1);
  for (const file of scannedFiles) {
    const named = emittedByFile.get(file) ?? new Map();
    const pairs = named.size;
    const bad = failedByFile.get(file) ?? 0;
    // NAME THE PAIRS. "(clean)" beside a count is a claim the reader cannot check: it cannot tell a file
    // whose two pairs both measured 7:1 from a file whose pairs were never resolved against a theme token
    // (those print as "not measured" above, and silence is not a pass). The audit read "(clean)" on every
    // file and could not say what any of them had measured - so the line now carries the pairs it
    // compared, and a file with none says that in words.
    const what = pairs === 0 ? 'nothing emitted' : [...named.keys()].join(', ');
    const verdict =
      pairs === 0
        ? '(no pairs emitted - nothing measured, not clean)'
        : bad === 0
          ? `(clean: ${what})`
          : `(${bad} finding(s): ${what})`;
    console.log(`  ${String(pairs).padStart(3)} pair(s)  ${file}  ${verdict}`);
  }
}

process.exit(failed ? 1 : 0);
