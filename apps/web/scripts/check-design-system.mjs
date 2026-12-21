// The design-system gate: one command that answers "is the tree compliant?".
//
// Every check here exists because we paid for the defect it prevents:
//   architecture  - a primitive that reaches into the app, or a screen that
//                   reaches into another screen, is how the same bug gets copied
//                   instead of fixed;
//   raw text      - a literal string in JSX is a string that only exists in one
//                   language;
//   arbitrary     - p-[13px] and text-[13px] are how a spacing and type system
//                   stops being a system.
//
// RTL used to be counted here, with a ceiling of zero over Tailwind utilities in web and ui. It is now
// a rule that fails outright across CSS, style objects and utilities (tools/design-rules/
// check-logical-direction.mjs, wired into the runner as check:direction), for the same reason the
// colour ceiling went: a ceiling is a number to reconcile, and two rules measuring one shape give two
// answers. The zero it held is that guard's ratchet now.
//
// A raw colour used to be counted here, with a ceiling of 94. It is now a rule that fails outright
// (tools/design-rules/check-hardcoded-colour.mjs, wired into the runner as check:colour), because a
// ceiling above zero lets one more literal in without a word, and because one defect measured in
// two places is one defect with two numbers to reconcile. The old ceiling is history: the colour
// backlog now lives in that guard's ratchet and can only fall.
//
// Hard rules exit non-zero. Counting rules print a number and fail only above
// their ceiling, so the backlog can go down but never up.
import { mkdirSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { fileURLToPath, URL } from 'node:url';
import { dirname, join, relative, resolve as resolvePath, sep } from 'node:path';

// The patterns are shared with the lint rule in tools/eslint-rules, so the gate and
// the editor cannot disagree about what a raw value is. Two copies of one regular
// expression is how the same defect gets two different verdicts.
// The stripper keeps the lines it removes, so a line number this gate prints is the line a person
// will find the finding on. It used to collapse a block comment to a single space, which shifts every
// line after it: nothing printed line numbers, which is exactly why it would have been wrong the day
// something did.
import {
  classifyBracketed,
  stripCommentsKeepingLines as stripComments,
} from '../../../tools/design-rules/patterns.mjs';
// The raw-value scan and the budget comparison are shared with the generator that writes the budget
// file, so the gate and the file cannot disagree about the same tree. They did: the file declared 23
// across 13 files while this gate measured 28 across 16.
import { compareBudget, measureRawValues } from '../../../tools/design-rules/raw-values.mjs';

// The repo root is this script's own location, not a path on one machine. It was
// hardcoded to /tmp/ui, which meant the gate could only ever be run by the
// checkout that lives there: a reviewer with the same commit in another directory
// ran it and it silently measured the other tree.
const ROOT = fileURLToPath(new URL('../../..', import.meta.url));
const WEB = join(ROOT, 'apps/web/src');
const UI = join(ROOT, 'packages/ui/src');

const walk = (dir, out = []) => {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      if (entry === 'node_modules' || entry === '.next') continue;
      walk(full, out);
    } else if (/\.(ts|tsx)$/.test(entry) && !/\.test\.(ts|tsx)$/.test(entry)) {
      out.push(full);
    }
  }
  return out;
};

const failures = [];
const counts = {};
const fail = (rule, file, detail) => failures.push({ rule, file: relative(ROOT, file), detail });
const count = (rule, file, matches) => {
  if (!matches.length) return;
  counts[rule] = counts[rule] ?? { total: 0, files: new Set() };
  counts[rule].total += matches.length;
  counts[rule].files.add(relative(ROOT, file));
};

// --plant adds one file, outside the tree, carrying a raw hex and a raw px to the same lists the rules walk.
// The raw-value rule then has a file with two values and no budget entry, which is a failure by construction -
// and if the gate does not report it, the gate is counting something other than raw values.
const PLANT = process.argv.includes('--plant');
const PLANT_DIR = join(ROOT, 'tools/design-rules/.plant');
// The counter walks RAW_VALUE_ROOTS under the root it is given, so the plant mirrors that layout rather than
// sitting at the top of a directory the walker never opens.
const PLANT_FILE = join(PLANT_DIR, 'apps/web/src/planted.tsx');
if (PLANT) {
  mkdirSync(dirname(PLANT_FILE), { recursive: true });
  // BOTH ROOTS THE WALKER OPENS. With only apps/web/src present the walk threw ENOENT on packages/ui/src, which
  // is the counter telling the truth about its own inputs rather than reporting zero.
  mkdirSync(join(PLANT_DIR, 'packages/ui/src'), { recursive: true });
  writeFileSync(
    PLANT_FILE,
    // THE FORM THE RULE COUNTS IS THE BRACKETED ARBITRARY VALUE - p-[13px], text-[#ff0000] - not a style object.
    // A style object measured 0 and the gate said PLANT NOT CAUGHT, which was the counter telling the truth about
    // what it reads rather than a gate defect.
    'export const planted = () => <div className="p-[13px] text-[#ff0000]" />;\n',
  );
}

const uiFiles = walk(UI);
const webFiles = walk(WEB);
if (PLANT) {
  uiFiles.push(PLANT_FILE);
  webFiles.push(PLANT_FILE);
}

// 1. architecture ---------------------------------------------------------
for (const file of uiFiles) {
  const text = stripComments(readFileSync(file, 'utf8'));
  if (
    /from '@\//.test(text) ||
    /from '\.\.\/\.\.\/apps\//.test(text) ||
    /from 'apps\//.test(text)
  ) {
    fail('architecture.ui-imports-app', file, 'packages/ui must not import from the app');
  }
}

// 1b. architecture: the package boundary is a PATH, not a spelling --------
// The three patterns above match the spellings that exist today, and a spelling is
// not the rule. From packages/ui/src/components/x.tsx the import
//   from '../../../apps/web/src/lib/i18n'
// escapes the package exactly as surely as '@/lib/i18n' does, and it matched none of
// them: '../../apps/' is not a substring of '../../../apps/'. Resolving each relative
// specifier answers the question the rule is actually asking - does this path leave
// packages/ui? - and the depth stops mattering.
const UI_ROOT = resolvePath(UI);
let uiRelativeImports = 0;
for (const file of uiFiles) {
  const text = stripComments(readFileSync(file, 'utf8'));
  for (const match of text.matchAll(
    /\bfrom\s+['"]([^'"]+)['"]|\bimport\s*\(\s*['"]([^'"]+)['"]\s*\)/g,
  )) {
    const specifier = match[1] ?? match[2];
    if (!specifier.startsWith('.')) continue;
    uiRelativeImports += 1;
    const target = resolvePath(dirname(file), specifier);
    if (target !== UI_ROOT && !target.startsWith(UI_ROOT + sep)) {
      fail(
        'architecture.ui-imports-app',
        file,
        `relative import resolves outside packages/ui: ${specifier}`,
      );
    }
  }
}
for (const file of webFiles) {
  const text = stripComments(readFileSync(file, 'utf8'));
  if (/\/lib\//.test(file)) {
    const m = text.match(/from '@\/components\/[^']+'/g) ?? [];
    if (m.length) fail('architecture.lib-imports-component', file, m.join(', '));
  }
  const screen = file.match(/app\/\(app\)\/([^/]+)\//);
  if (screen) {
    const others = [...text.matchAll(/from '@\/app\/\(app\)\/([^/']+)\//g)].filter(
      (m) => m[1] !== screen[1],
    );
    if (others.length)
      fail('architecture.screen-imports-screen', file, others.map((m) => m[1]).join(', '));
  }
}

// The token file, used below as the label for a finding that belongs to no single file (an
// exemption that matches nothing). It is not scanned here any more: the colour guard reads it.
const GLOBALS = `${WEB}/app/globals.css`;

// 2. raw colour has moved ------------------------------------------------
// It is no longer counted here. tools/design-rules/check-hardcoded-colour.mjs owns it, fails on any
// literal instead of allowing 94, and covers the whole tree rather than two directories. One shape,
// one rule, one number.

// 3. raw user-visible text ------------------------------------------------
// A JSX text node with two or more letters that is not inside {} is a string
// that exists in one language only. Latin words are as suspect as Arabic.
const RAW_TEXT = />\s*([A-Za-z\u0600-\u06FF][A-Za-z\u0600-\u06FF0-9 .,:!?«»-]{2,})\s*</g;
// Two exclusions, each measured on 2026-12-16 rather than assumed.
//
// 1. .tsx only. A raw text node is a JSX child, and a .ts file cannot contain JSX at all, so
// scanning one turns every comparison into copy: stock-issues.ts reported "availableMilli :
// availableMilli" out of `neededMilli > availableMilli : availableMilli <= 0`, a nested ternary.
//
// 2. No inline <svg> subtrees. The brand lockup draws its wordmark as SVG <text> ("Pharma" plus
// an "OS" tspan), with letter-spacing, direction:ltr and the app's own font stack. That lettering
// is the product's name, identical in every locale, and it must not be translated - so it is
// artwork, not copy. Nothing else in the app puts text inside an svg.
const SVG_ARTWORK = /<svg[\s\S]*?<\/svg>/g;
// The artwork exemption is scoped to the one file that earns it, not to every svg. A blanket
// "skip svg" would be safe only while nothing else draws text inside one, and that is a fact
// about today rather than a property of the rule: a decorative svg with a label added next month
// would be skipped silently. Scoped by path, the same svg text in any other component is read as
// raw copy and fails at ceiling 0, so the exemption cannot outlive the fact that justifies it.
const isArtwork = (f) => f.endsWith('src/components/brand.tsx');
/**
 * The design gallery is a capture surface, not a screen. Its layout answers 404 in a production build
 * (app/(app)/design/layout.tsx), so what a pharmacy installs has no route to it, and the strings inside
 * it are fixtures staged for a photograph of a primitive: the same kind of content as the brand's SVG
 * lettering, and exempt for the same kind of reason. Scoped by path rather than by a blanket rule
 * about "sample content", so the same sentence on a screen is still copy and still fails.
 */
const isGallery = (f) => /[\\/]app[\\/]\(app\)[\\/]design[\\/]/.test(f);
for (const file of webFiles.filter((f) => f.endsWith('.tsx') && !isGallery(f))) {
  const source = stripComments(readFileSync(file, 'utf8'));
  const text = isArtwork(file) ? source.replace(SVG_ARTWORK, ' ') : source;
  const hits = [...text.matchAll(RAW_TEXT)]
    // A ">" that belongs to "=>" is not a tag end, and reading it as one turns every arrow
    // function returning a generic into a raw text node: `() => Promise<ExportResult>` reported
    // the word "Promise" as untranslated copy. Excluded by looking at the character before the
    // ">", which is exact for this shape rather than a guess about where types live.
    .filter((m) => text[m.index - 1] !== '=')
    .map((m) => m[1].trim())
    // structural and symbolic nodes are not copy
    .filter((s) => !/^[\s·—–-]+$/.test(s));
  count('raw-text', file, hits);
}

// 3b. unisolated left-to-right runs ---------------------------------------
// A code, a date or a hex written as JSX text inside an Arabic page renders
// backwards, because "#" and "-" are neutral characters and take the paragraph
// direction: "#f1f5f9" prints as "f1f5f9#". The fix is the Ltr primitive, which
// declares dir="ltr" and isolates the run. This rule catches the literals it can
// see - a JSX text node that is entirely a code, a hex colour or an ISO date -
// and it CANNOT see a value computed at runtime, which is why the primitive
// matters more than the rule.
const LTR_LITERAL = />\s*(#[0-9a-fA-F]{3,8}|[0-9]{4}-[0-9]{2}-[0-9]{2}|[A-Z]{2,}-?[0-9]{3,})\s*</g;
for (const file of webFiles) {
  const text = stripComments(readFileSync(file, 'utf8'));
  // An element inside <Ltr> is isolated; a crude but honest approximation is to
  // skip files that import the primitive for the node that sits in it.
  const hits = [...text.matchAll(LTR_LITERAL)].map((m) => m[1]);
  if (hits.length) count('unisolated-ltr', file, hits);
}

// 3c. copy inside an ATTRIBUTE --------------------------------------------
// RAW_TEXT reads a JSX text node: `>إغلاق<`. An accessible name or a placeholder is
// copy too, and it is written the other way round - `aria-label="Close"` - so the
// pattern above cannot see it, and an English sentence in an Arabic-only product
// ships as a screen reader announcing English. A literal in one of these attributes
// is the same defect as a raw text node, on a surface the rule did not look at.
const ATTR_TEXT =
  /\b(aria-label|aria-description|aria-placeholder|aria-valuetext|title|placeholder|alt)\s*=\s*"([^"]*)"/g;
// Four literals are not copy and are named here one by one, each with the reason it
// cannot be translated. A blanket exemption by attribute name would be safe only
// while the product name is the only such string, and that is a fact about today.
const ATTR_EXEMPT = new Map([
  ['PharmaOS', 'the product name, identical in both languages (see the svg artwork rule)'],
  ['pharmacist', 'an example username in a login form hint'],
]);
/**
 * A value with no lowercase letter and no space is a code, not a sentence: a document-number template
 * (INV-YYYYMMDD-NNNN), a role code, a machine name. The rule exists to catch copy that ships in one
 * language, and a code reads the same in every language because it is not language. The example
 * document number used to be exempted one string at a time; the shape is the reason, so the shape is
 * the rule, and the next placeholder of that kind does not need a new line in a list.
 */
const isCodeShape = (value) => /^[A-Z0-9][A-Z0-9_-]*$/.test(value) && !/\s/.test(value);
const attrSeen = new Set();
for (const file of webFiles.filter((f) => f.endsWith('.tsx'))) {
  const text = stripComments(readFileSync(file, 'utf8'));
  const hits = [];
  for (const match of text.matchAll(ATTR_TEXT)) {
    const value = match[2].trim();
    if (!/[A-Za-z\u0600-\u06FF]{2,}/.test(value)) continue;
    if (isCodeShape(value)) continue;
    if (ATTR_EXEMPT.has(value)) {
      attrSeen.add(value);
      continue;
    }
    hits.push(`${match[1]}="${value}"`);
  }
  count('attribute-copy', file, hits);
}
// An exemption that no longer matches anything is an exemption nobody reviewed
// again: the string it was written for is gone, and the next occurrence of it is
// waved through by a rule that no longer knows why.
for (const value of ATTR_EXEMPT.keys()) {
  if (!attrSeen.has(value)) {
    fail(
      'attribute-copy',
      GLOBALS,
      `exemption '${value}' matches nothing in src - delete it or restore the string`,
    );
  }
}

// 3d. an accessible name on every button --------------------------------
// A button whose content is an <Icon> is a button a screen reader announces as
// "button". The gate could not see this before because it looks at strings, and the
// defect is the ABSENCE of one: an icon-only control with no aria-label reads as
// clean to every rule above, and to everyone who does not use a screen reader.
// The rule is the shape of the element, not a count of today's markup: a button is
// named if it carries aria-label / aria-labelledby / title, or if its children
// contain text or an expression (a t() call, a counted() phrase, a variable).
const BUTTON = /<button\b([\s\S]*?)>([\s\S]*?)<\/button>/g;
let buttonsSeen = 0;
for (const file of webFiles.filter((f) => f.endsWith('.tsx'))) {
  const text = stripComments(readFileSync(file, 'utf8'));
  const hits = [];
  for (const match of text.matchAll(BUTTON)) {
    const attributes = match[1] ?? '';
    const children = match[2] ?? '';
    buttonsSeen += 1;
    if (/aria-label|aria-labelledby|\btitle\s*=/.test(attributes)) continue;
    const visible = children
      .replace(/<[^>]*>/g, ' ')
      .replace(/\{[^}]*\}/g, ' ')
      .trim();
    // An expression is where a t('…') or a counted phrase lives; it is a name.
    if (visible.length || /\{[^}]+\}/.test(children)) continue;
    hits.push(`<button${attributes.replace(/\s+/g, ' ').slice(0, 60)}> has no accessible name`);
  }
  count('accessible-name', file, hits);
}
if (buttonsSeen < 40) {
  fail(
    'accessible-name',
    GLOBALS,
    `only ${buttonsSeen} buttons were read - the element scan found almost nothing`,
  );
}

// 4. bracketed values, split into the two things they actually are ---------
//
// This used to be one rule and one ceiling of 246, and that number was wrong in a
// way that made it unfixable: 188 of the 246 were token references
// (rounded-[var(--radius-md)]), which are the intended way to reach a CSS
// variable from a utility class, so the backlog could not fall by writing tokens.
// The remaining 58 are literals - text-[11px] twenty-six times, h-[85vh], w-[300px] -
// which are the actual defect. Splitting them means the ceiling now measures the
// thing it is named after, and a new token reference is not charged as debt.
// The ratchet in tools/design-rules/raw-value-budget.json counts a literal spacing or type value per
// file. A raw colour is not part of it any more: that is the colour guard's number. The scan itself
// is raw-values.mjs, because the generator writes the file from the same call.
const rawValuesPerFile = measureRawValues(ROOT);
for (const file of [...webFiles, ...uiFiles]) {
  const text = stripComments(readFileSync(file, 'utf8'));
  const { tokens } = classifyBracketed(text);
  count('token-reference', file, tokens);
}

// ------------------------------------------------------------------------
// 6. the smallest type step ------------------------------------------------
// --text-2xs was added because 11px was already in the tree 26 times, and 14 of those are
// roles the scale genuinely lacked. A token introduced to fix a specific set becomes a dumping
// ground unless something counts it, so this is the counter: the ceiling is the number of sites
// it was introduced for, and it may only fall. If a new place wants it, that is a decision to
// make in the open - raise the ceiling with a reason, or use a step that already exists.
const TWO_XS = /\btext-2xs\b/g;
for (const file of [...webFiles, ...uiFiles]) {
  const text = stripComments(readFileSync(file, 'utf8'));
  count(
    'text-2xs',
    file,
    [...text.matchAll(TWO_XS)].map((m) => m[0]),
  );
}

// ------------------------------------------------------------------------
// Ceilings are today's counts, not a target. The rule is that they only go
// down: a change that adds one fails the gate, and the numbers below are the
// backlog to burn. Zero is the destination for every one of them.
const CEILINGS = {
  // 'raw-colour' is not here: it moved to tools/design-rules/check-hardcoded-colour.mjs, where the
  // number is zero and a literal fails instead of counting. The 94 ceiling it used to hold is the
  // backlog that guard's ratchet now carries.
  // 13 in 6 files until 2026-12-16, when the rule stopped reading "=>" as a tag end: 11 of those
  // 13 were arrow functions returning a generic, so the ceiling was calibrated against noise.
  // The real backlog is 2 and the ceiling is that number, because a ceiling above the true count
  // lets a new raw text node in without failing.
  'raw-text': 0,
  // 'raw-value' is not here: the budget file is the exact number (it fails when the file and the tree
  // disagree in either direction), so a second, looser ceiling on the same shape was a number that
  // could only disagree with the real one.
  // 15 since 2026-12-18. The difference between this number and the raw-value budget is worth stating,
  // because the next person will read 15 as a violation otherwise: a budget is a debt and only falls,
  // while a ceiling on a type step counts legitimate uses and may grow when a new legitimate use
  // arrives, provided each growth is reviewed and recorded here.
  // The fifteenth is pos/page.tsx:1859, added in the design lane's pos round five: the unit and the
  // shelf riding in the name cell at 390 (`text-2xs text-ink-muted sm:hidden`). That is status meta,
  // one of the four roles this step exists for, so it is the ceiling working rather than failing.
  // The receipt's fine print was the sixteenth and seventeenth use for one commit, and then it left
  // this count entirely: it is one class in globals.css (.receipt-fine) carrying var(--text-2xs), so
  // the returns paragraphs name the role instead of the step. That is the shape this counter wants to
  // encourage - one name, one token, however many call sites - so the ceiling comes back to 15 and a
  // site that wants the step has to say why here.
  // 17 since 2026-12-18, from the POS lane's shelf-import screen: a group heading over the
  // preview (`text-2xs font-semibold uppercase tracking-wide`) and a warning chip on a refused row
  // (`shrink-0 text-2xs text-[var(--warning-ink)]`). Both are the smallest-step role this token
  // exists for - a label over a block, and a mark beside a line - not body text that wanted to be
  // small, so the ceiling follows the count and the two sites are named here.
  // 17 held, 2026-12-19: the POS lane's merge brought the count to 21, and four of those were prose
  // rather than one of the four roles - the roles code hint and its list of six codes (roles/page.tsx),
  // a table cell of column values (catalog-import-modal.tsx), and a sentence naming the printer's old
  // address (tills/page.tsx). Those four moved to text-xs, which is a step the scale already had, so the
  // count is back to 17 without the ceiling moving.
  // 27 since 2026-12-19, and the number came from classifying all 32 rather than from choosing one.
  // Five were prose or controls and moved to text-xs: the DDI override note (a sentence in a bordered
  // box), the POS serials control label, the POS unit select's own value, the control label beside it,
  // and the DDI caveat that is truncated at phone width - a caution line, which the token's own rule
  // says is a size problem. The remaining 27 are the roles this step exists for: badges, counters and
  // marks (12), group headings over a block (4), codes and identifiers (4), and status meta, key hints
  // and arithmetic annotations (7). None of the 27 is a sentence, a caution line or a label a person
  // has to read, which is the line the classification was drawn on.
  'text-2xs': 27,
  // 'physical-direction' is not here: it moved to tools/design-rules/check-logical-direction.mjs, where
  // a physical side fails instead of counting. The zero it held is that guard's ratchet.
  'unisolated-ltr': 0,
  'attribute-copy': 0,
  'accessible-name': 0,
};

let failed = false;
for (const f of failures) {
  console.error(`✖ ${f.rule}  ${f.file}  ${f.detail}`);
  failed = true;
}
// Every rule prints on every run, including the ones at zero: a rule that goes
// silent when it is clean is indistinguishable from a rule that never ran.
for (const rule of Object.keys(CEILINGS).sort()) {
  const data = counts[rule] ?? { total: 0, files: new Set() };
  const ceiling = CEILINGS[rule];
  // OBSERVED, NOT CAPPED, FOR THE SMALLEST STEP. A count cannot tell chrome from content: 13
  // legitimate uses read as 13 problems, and a gate that reports problems where there are none is a
  // gate people learn to ignore. The rule moved to scripts/check-small-type-content.mjs, which checks
  // it per element - no primary figure, no product name - and fails on those. This number stays
  // visible so a jump is noticeable, and it no longer fails the build.
  const observed = rule === 'text-2xs';
  const ok = observed || data.total <= ceiling;
  console.log(
    `${ok ? '✓' : '✖'} ${rule.padEnd(20)} ${String(data.total).padStart(5)} in ${data.files.size} files (${observed ? 'observed, rule is per element' : `ceiling ${ceiling}`})`,
  );
  // A count says a rule is red and not WHERE. Whoever reads the failing line has to
  // go looking for the file, which is how a red gate gets a shrug instead of a fix.
  if (!ok) {
    const named = [...data.files].slice(0, 6).join('\n      ');
    const more = data.files.size > 6 ? `\n      ... and ${data.files.size - 6} more` : '';
    console.error(`      ${named}${more}`);
    failed = true;
  }
}
// Counted, printed, never capped: a token reference is the intended way to reach
// a CSS variable, so growing this number is not a regression. It is printed so a
// reader can see how much of the bracketed syntax is tokens rather than debt.
for (const rule of ['token-reference']) {
  const data = counts[rule] ?? { total: 0, files: new Set() };
  console.log(
    `${'·'} ${rule.padEnd(20)} ${String(data.total).padStart(5)} in ${data.files.size} files (informational, no ceiling)`,
  );
}
// ------------------------------------------------------------------------
// 7. the ratchet IS the test ------------------------------------------------
//
// raw-value-budget.json holds one number per file, and the lint rule reports only
// the count ABOVE it. That shape has one failure mode and this tree was in it: when
// a file is cleaned up the budget keeps its old, higher number, so the values can be
// added back one at a time and lint stays green. Measured on 2026-12-17 the budget
// permitted 149 values across 39 files while the tree held 128 across 35 - and four
// of those files had no raw value left at all. A budget above the truth is not a
// ratchet, it is an allowance.
//
// So the budget must EQUAL what this gate measures, in both directions: a file over
// its number fails, and a number over the file's count fails too, with the count to
// lower it to. Regenerating is deliberate and mechanical - the numbers only move
// down, because a change that adds a raw value has to remove one to pass.
const BUDGET_FILE = join(ROOT, 'tools/design-rules/raw-value-budget.json');
let budget = {};
try {
  budget = JSON.parse(readFileSync(BUDGET_FILE, 'utf8'));
} catch (error) {
  fail('raw-value-budget', BUDGET_FILE, `cannot read the ratchet: ${error.message}`);
}
const {
  problems: budgetProblems,
  measuredTotal,
  budgetTotal,
  measuredFiles,
  budgetFiles,
} = compareBudget(rawValuesPerFile, budget);
console.log(
  `${budgetProblems.length ? '✖' : '✓'} raw-value-budget     ${String(measuredTotal).padStart(5)} measured in ${measuredFiles} files (budget ${budgetTotal} in ${budgetFiles})`,
);
if (budgetProblems.length) {
  for (const problem of budgetProblems.slice(0, 10)) console.error(`      ${problem}`);
  if (budgetProblems.length > 10) console.error(`      ... and ${budgetProblems.length - 10} more`);
  failed = true;
}
if (!measuredFiles) {
  console.error('✖ the raw-value scan measured no file - the ratchet would compare nothing');
  failed = true;
}

// A rule that finds nothing over an empty file list passes for the wrong reason:
// print what was scanned, and refuse to pass if the glob stopped matching.
console.log(
  `  scanned ${webFiles.length} app files and ${uiFiles.length} package files, ` +
    `${uiRelativeImports} relative imports resolved inside packages/ui, ` +
    `${ATTR_EXEMPT.size} attribute exemptions matched, ${buttonsSeen} buttons read for a name`,
);
if (!webFiles.length || !uiFiles.length) {
  console.error('✖ the file glob matched nothing - the gate would pass by scanning zero files');
  failed = true;
}
if (!uiRelativeImports) {
  console.error(
    '✖ resolved zero relative imports in packages/ui - the import reader found nothing',
  );
  failed = true;
}
if (PLANT) {
  // MEASURE FIRST, THEN CLEAN UP. The first version removed the planted directory and then asked the counter to
  // walk it, so the gate reported ENOENT - which is the counter refusing an input it does not have, not a finding.
  // THE RAW-VALUE COUNTER IS MEASURED OVER A ROOT, not over the file lists above - it walks the tree itself. So
  // the plant asks it directly, over the directory holding the planted file, and then asks the budget comparison
  // whether a file with values and no entry is a problem. Pushing the path into uiFiles proved nothing, which is
  // exactly what the first attempt reported.
  const plantedCounts = measureRawValues(PLANT_DIR);
  const plantedCount = plantedCounts['apps/web/src/planted.tsx'] ?? 0;
  const plantedVerdict = compareBudget(plantedCounts, {});
  rmSync(PLANT_DIR, { recursive: true, force: true });
  const reported = plantedVerdict.problems.some((line) => line.includes('planted.tsx'));
  if (!plantedCount || !reported) {
    console.error(
      'design: PLANT NOT CAUGHT - a file carrying a raw hex and a raw px was walked and the raw-value rule reported nothing about it, so this gate is not counting the values it names.',
    );
    process.exit(2);
  }
  console.log(
    `design: plant caught - the planted file measured ${plantedCount} raw value(s) and the budget comparison reported it as over an empty budget`,
  );
  process.exit(0);
}
process.exit(failed ? 1 : 0);
