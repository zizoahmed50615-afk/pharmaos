/**
 * The dark-mode migration is gradual, so its size must only ever go down (plan
 * item 12, round 7).
 *
 * The plan replaces fixed colours "صفحة في كل دفعة" - one page per batch - and
 * says every page must be reviewed in both modes before it counts. A migration
 * of 700-odd occurrences across 42 files cannot be done in one honest step, so
 * this test records the size of what is left and fails if it grows. It is a
 * ratchet, not a pass: it says the number went UP, which is the only thing a
 * later change should never do.
 *
 * Update BASELINE down as pages are converted. Never up.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

/** Occurrences of fixed palette utilities still in the app, measured 2026-12-16
 *  after the reports, POS, exchange-panel, inventory, app layout and DDI modal conversions. Update down as pages are converted; never up. */
// 14 -> 2: login's three red notices and its licence band, the toaster's two tones, the TOTP card's
// amber warning and the expiry banner's two states. Twelve utilities; the two that remain are the
// login spinner's border-white/70, which is a white ring on the brand's own blue.
// 30 -> 14: the notice surfaces in about, catalog/trust, finance, stocktake, system-health, tills and
// users - sixteen palette utilities, all amber or red, all of them surfaces that stayed pale in dark
// mode. This is the last of the palette debt outside login and the components.
// 35 -> 30: settings' slate-900/emerald-300 code block, its two red notice cards and its warning card
// became the inverse surface pair, the danger pair and the warning pair.
// 40 -> 35: purchases' five amber and emerald status lines became the warning and success ink tokens.
// 46 -> 40: compliance's amber and red notice borders, fills and ink became the warning and danger
// token pairs. Six utilities.
// 49 -> 46: shortages' slate-900/white filter pill became the primary fill with its on-primary
// label, its amber warning card became the warning pair, and its dropdown's bg-white became bg-panel.
// 54 -> 49: devices' amber and emerald status colours and its four black-alpha borders and fills
// became warning, success and border tokens. Seven utilities; the two that remain in that file
// are the QR code's own black, which is not a theme colour.
// 69 -> 54: setup's four bg-amber-50 / two text-amber-900 / one bg-green-50 and the import modal's
// four bg-amber-50 / four text-amber-800 became the warning and success token pairs. Fifteen
// utilities, all of them warning surfaces that stayed pale in dark mode.
// 73 -> 69: the counter badge's bg-red-100 / text-red-900, bg-blue-100 / text-blue-900 and
// bg-amber-100 / text-amber-900 became the danger, primary and warning token pairs. Those
// palette values did not follow [data-theme='dark'], so a pale red pill carried near-black
// digits in dark mode. Four utilities, and the backlog is four lower.
// 75 -> 73: the undo bar's amber-50 / amber-200 literals became the warning token pair,
// which is what this ratchet exists to record. Down only.
const BASELINE = 2;

/**
 * Every fixed palette utility, not two patterns of it.
 *
 * The first version of this ratchet counted `bg-white` and `text-slate-400..900`
 * only, which reported 712 for a tree that held 850 fixed palette utilities: the
 * number looked like a measurement of the backlog and was a measurement of a
 * corner of it. Hex literals are left out on purpose - a hex can be a chart
 * colour, an SVG attribute or a brand value, and each one needs a decision
 * rather than a substitution; the conversion script prints them instead.
 */
const PALETTES =
  'slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose';
const PROPS =
  'bg|text|border|ring|outline|divide|from|via|to|fill|stroke|placeholder|decoration|accent|caret|shadow';
const BANNED = [
  new RegExp(
    `\\b(?:${PROPS})-(?:${PALETTES})-(?:50|100|200|300|400|500|600|700|800|900|950)\\b`,
    'g',
  ),
];

function files(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    if (entry === 'node_modules' || entry === '.next') continue;
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) files(full, out);
    // Test files are not app surface, and this file's own patterns would be
    // counted as fixed colours: the first version of this metric measured
    // 749 for a tree that held 745, because the four extra were the regexes
    // below. A measurement that includes the thing measuring it is not one.
    else if (/\.(tsx|ts)$/.test(entry) && !/\.test\./.test(entry)) out.push(full);
  }
  return out;
}

function countFixedColours(root: string): number {
  let total = 0;
  for (const file of files(root)) {
    const source = readFileSync(file, 'utf8');
    for (const pattern of BANNED) total += (source.match(pattern) ?? []).length;
  }
  return total;
}

/**
 * The shared component library, counted separately and held at zero.
 *
 * This is the defect the render harness found on its first run: every page in
 * the app sits on Card, Button, Input, Select, Label, Modal, Badge and Tabs, and
 * all of them painted `bg-white` and `text-slate-*` internally. A page could be
 * converted perfectly and still be a white card on a dark ground. Zero is the
 * only honest baseline for a library every screen depends on.
 */
const PACKAGE_BASELINE = 0;

describe('dark-mode migration', () => {
  it('theme.shared-component-library-has-no-fixed-colours: every page sits on these', () => {
    const remaining = countFixedColours(resolve(process.cwd(), '../../packages/ui/src'));
    expect(remaining, `fixed palette utilities in packages/ui/src: ${remaining}`).toBe(
      PACKAGE_BASELINE,
    );
  });
  it('theme.fixed-colours-only-go-down: the backlog cannot grow', () => {
    const remaining = countFixedColours(resolve(process.cwd(), 'src'));
    // Named in the failure so the next agent knows what moved and by how much.
    // Equality, not a ceiling. A ceiling lets the baseline be raised silently -
    // which is the one thing a ratchet must not allow - and lets a conversion
    // that removes colours go unrecorded, so the next reader cannot tell
    // whether the number is current. With equality, every move is written down.
    expect(
      remaining,
      `fixed palette utilities in src: ${remaining}, recorded ${BASELINE}. ` +
        'A conversion must lower BASELINE; a new fixed colour raised it.',
    ).toBe(BASELINE);
  });
});
