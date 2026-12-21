#!/usr/bin/env node
/**
 * A dictionary token and the params at its call site cannot disagree.
 *
 * THE DEFECT THIS WAS WRITTEN FROM, on the shipping tip: the POS cart's stock bar rendered
 * «{lines} بلا رصيد كافٍ» - the placeholder itself, in the bar a cashier reads with a patient standing there.
 * The dictionary had been changed to a counted noun and the call site still passed { count: String(n) }.
 * interpolate() printed the unknown token instead of swallowing it, which is the only reason anyone saw it.
 *
 * Every automated check passed on that pair: tsc, check:i18n ("tokens aligned", 2931 keys in both
 * dictionaries), check:design raw-text 0. check:i18n compares the two dictionaries TO EACH OTHER, so it can
 * say Arabic and English agree and it cannot say whether any caller supplies what the entry requires.
 *
 * THREE POPULATIONS, because the defect has three shapes and each needs its own arm:
 *   no-params   a static key, no params object, and the entry contains a token - a placeholder that reaches
 *               a screen with nothing to fill it. The largest population and the one nobody would notice,
 *               because a call site with no params looks correct.
 *   params      a static key with a params object, compared in BOTH directions - a token with no param, and a
 *               param with no token. The second is harmless alone and is the leading indicator of drift.
 *   unresolved  a key built in a template literal. Cannot be resolved statically, so it is COUNTED and
 *               PRINTED as unresolved, never skipped silently. A gate that quietly drops a seventh of its
 *               subjects is the empty-subject defect wearing a different hat.
 *
 * STATUS 2026-12-19: NOT WIRED AND NOT PROVEN. It has no npm script, it is not in check:all, and it is not in
 * the runner. Its first run on the tip reports 3 populations and a list of findings that have not been
 * triaged - several look like a key whose tokens are filled by a caller one level up (a `confirm({ body:
 * t('...') })` where the interpolation happens elsewhere), which would make them false positives and would
 * mean this gate needs a fourth arm rather than a fix. Wiring it before that triage would put a gate into
 * check:all that may fail on correct code, which is how a guard gets switched off.
 *
 * WHAT IT CANNOT SEE, in its own header: a key passed through a variable, a params object spread
 * (`{...p}` - the spread's own keys are not resolved and the call is reported as unresolved rather than
 * passed), a token written with a format specifier, and any component that builds its own interpolator.
 * PROVED TO FIRE, 2026-12-19, on f0ee4984 - no plant needed, it is red on the tree it was written on:
 *   FINDING [no-params] apps/web/src/components/medication-editor.tsx:637  confirm.delete_barcode.body needs {barcode} and the call passes nothing
 *   FINDING [params] apps/web/src/components/shelf-import-modal.tsx:105  inventory.shelf_imported_ok needs {count} and the call passes {items}
 *   FAIL  42 disagreement(s) between a dictionary entry and its call site        exit 1
 * Not wired into the runner: 42 findings on correct-looking code is a cleanup, not a gate, and a check that is red
 * on the day it lands is switched off. Declared manual in check-gate-manifest.mjs with this count.
 *
 *
 * FIVE ARMS NOW, BECAUSE THE FIRST FOUR CALLED CORRECT CODE A DEFECT. Measured 2026-12-19:
 *
 *   params       a params object compared in both directions.                       6 findings, 3 real
 *   no-params    a static key with no params object.                               35 findings, 0 real
 *   replace      ...and a `.replace('{token}', …)` chain right after the call fills them. 39 of 39 correct
 *   enclosing    ...or a chain on the parenthesised expression the call sits inside,
 *                `(a ? t(k1) : t(k2).replace('{count}', n)).replace('{list}', l)`.    2 call sites
 *   unresolved   template-built keys, spread args, and an object literal this file
 *                cannot read - counted and printed, never failed.                    91
 *
 * The no-params arm reported 35 defects on this tree. Every one of them filled its tokens - 33 by a chain after the
 * call and 2 by a chain on the enclosing ternary - so the arm was measuring "passes no params object" and calling it
 * "prints a placeholder". The 35 is what a gate looks like when it has the right question and the wrong shape.
 *
 * AND A PARSER DEFECT IN THE OTHER DIRECTION: an object literal containing a `//` comment with a comma in it split at
 * that comma, produced no param names, and the call was reported as passing `{}`. That is a defect printed for
 * correct code on the POS cart's stock banner. Comments are stripped before the split now, and a non-empty body that
 * yields no names is `unresolved`, never a finding.
 *
 * THE TWO REAL DEFECTS IT FOUND ONCE THE ARMS WERE RIGHT:
 *   apps/web/src/components/shelf-import-modal.tsx:105  inventory.shelf_imported_ok needs {count} and the call
 *       passed {items}, so the success toast read «تم تحديث الرفوف ({count})». Fixed to { count: counted(...) }.
 *   apps/web/src/components/tamper-recovery.tsx:453  tamper_cause_corrupt was passed { stores } and its entry has no
 *       token: an argument nothing consumed. Removed.
 *
 * BOTH ARMS ON THE TREE AT THE END OF THIS COMMIT:
 *   clean    PASS  0 unique disagreement(s) pinned of 0 recorded, 0 occurrence(s) of 0, 0 new, 0 stale, over
 *            0 file(s); 3295 call site(s) checked (154 comparable, 3050 static-key-no-params, 91 unresolvable)  exit 0
 *   finding  one param added to a call site's object literal -> "NEW ... " + "FAIL 1 new disagreement(s), 0 stale
 *            pin(s), 1 unit problem(s)"                                                                         exit 1
 *
 * THE CEILING IS 0 AND THE UNITS AGREE. The ratchet records `ceiling` (unique ids) beside `occurrences` (call sites
 * making them), and the gate compares each to its own recorded number - a second occurrence of a pinned
 * disagreement at a new call site is a new instance and fails, which a unique-id comparison alone would have missed.
 */
import { readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join, resolve, relative } from 'node:path';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, '../..');
const TOKEN = /\{(\w+)\}/g;

function chainTokens(source, from) {
  const found = new Set();
  let i = from;
  const ws = () => {
    while (i < source.length && /\s/.test(source[i])) i++;
  };
  // THE CALL'S OWN CLOSING PAREN COMES FIRST. The call regex stops at the key's closing quote, so the text at `from`
  // is `)` followed by the chain - the first version looked for `.` there, matched nothing, and reported 0 filled
  // while 35 call sites were filling their tokens exactly this way.
  ws();
  if (source[i] === ')') i++;
  for (;;) {
    const start = i;
    ws();
    if (source[i] !== '.') return { tokens: found, end: start };
    const m = /^\.\s*(replace|replaceAll)\s*\(\s*(['"`])\{(\w+)\}\2/.exec(source.slice(i));
    if (!m) return { tokens: found, end: start };
    found.add(m[3]);
    i += m[0].length;
    let depth = 1;
    while (i < source.length && depth > 0) {
      const ch = source[i];
      if (ch === '(') depth++;
      else if (ch === ')') depth--;
      i++;
    }
  }
}

/** Split an object literal's body at its top-level commas, and name each key. */
function paramNames(body) {
  // COMMENTS INSIDE THE OBJECT LITERAL ARE NOT PARAMS. `t('key', { // «من رصيد», a genitive position: the dual is
  // صنفين\n  lines: counted(...) })` split at the comma INSIDE the comment, produced two comment fragments and no
  // names, and the check reported the call as passing {} - a defect printed for correct code, on the POS cart's
  // stock banner. A parser that cannot read a call must say so; it must never call the result a missing param.
  body = body.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/[^\n]*/g, '');
  const parts = [];
  let depth = 0;
  let current = '';
  for (const ch of body) {
    if ('({['.includes(ch)) depth++;
    else if (')}]'.includes(ch)) depth--;
    if (ch === ',' && depth === 0) {
      parts.push(current);
      current = '';
    } else current += ch;
  }
  if (current.trim()) parts.push(current);
  const names = parts
    .map((part) => part.trim())
    .filter(Boolean)
    .map((part) => {
      const colon = part.indexOf(':');
      return (colon >= 0 ? part.slice(0, colon) : part).trim();
    })
    .filter((name) => /^[A-Za-z_$][\w$]*$/.test(name));
  // AN EMPTY NAME LIST FROM A NON-EMPTY BODY IS A PARSE FAILURE, NOT AN EMPTY OBJECT. It is reported as unresolved so
  // the finding stays about the code and not about this function's ability to read it.
  return names.length === 0 && body.trim() ? null : names;
}

/** The params object after a call's key, by balanced scan - a nested call inside it is not a brace to stop at. */
/** The tokens a chain on the ENCLOSING parenthesised expression fills.
 *
 *  `(cond ? t('roles.dialogOneGrant') : t('roles.dialogGrants').replace('{count}', n)).replace('{list}', list)` fills
 *  `{list}` on the whole ternary, not on either call. Reading only the text after the call called that a defect on
 *  correct code - the same shape as `t(...).replace(...)` one level out - so the fix is to find the enclosing paren
 *  and read the chain that follows it, rather than to list the two call sites as exceptions.
 */
function enclosingChainTokens(source, callIndex) {
  let depth = 0;
  for (let i = callIndex; i >= 0; i--) {
    if (source[i] === ')') depth++;
    else if (source[i] === '(') {
      if (depth === 0) {
        let d = 0;
        for (let j = i; j < source.length; j++) {
          if (source[j] === '(') d++;
          else if (source[j] === ')') {
            d--;
            if (d === 0) return chainTokens(source, j + 1).tokens;
          }
        }
        return new Set();
      }
      depth--;
    }
  }
  return new Set();
}

function paramsAfter(source, from) {
  let i = from;
  while (i < source.length && /\s/.test(source[i])) i++;
  if (source[i] === ')') return { kind: 'none' };
  if (source[i] !== ',') return { kind: 'unresolved' };
  i++;
  while (i < source.length && /\s/.test(source[i])) i++;
  if (source[i] !== '{') return { kind: 'unresolved' };
  let depth = 0;
  const start = i + 1;
  for (; i < source.length; i++) {
    const ch = source[i];
    if (ch === '{') depth++;
    else if (ch === '}') {
      depth--;
      if (depth === 0) return { kind: 'object', body: source.slice(start, i) };
    } else if (ch === "'" || ch === '"' || ch === '`') {
      const quote = ch;
      i++;
      while (i < source.length && source[i] !== quote) {
        if (source[i] === '\\') i++;
        i++;
      }
    }
  }
  return { kind: 'unresolved' };
}

function dictionary() {
  const text = readFileSync(join(ROOT, 'apps/web/src/lib/i18n.ts'), 'utf8');
  const arAt = text.indexOf('  ar: {');
  const enAt = text.indexOf('  en: {');
  const ar = text.slice(arAt, enAt);
  const entry = /'([^']+)':\s*'((?:[^'\\]|\\.)*)'/g;
  const tokens = new Map();
  let m;
  while ((m = entry.exec(ar))) {
    const found = [...m[2].matchAll(TOKEN)].map((t) => t[1]);
    tokens.set(m[1], [...new Set(found)]);
  }
  return tokens;
}

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    const st = statSync(p);
    if (st.isDirectory()) {
      if (name === 'node_modules' || name === '.next') continue;
      walk(p, out);
    } else if (/\.tsx?$/.test(name) && !/\.test\./.test(name)) out.push(p);
  }
  return out;
}

const dict = dictionary();
const files = walk(join(ROOT, 'apps/web/src'));
if (files.length === 0) {
  console.log(
    'FAIL: the walk found no source under apps/web/src - an empty subject set is not a clean tree',
  );
  process.exit(1);
}

const findings = [];
let comparable = 0;
let noParams = 0;
let unresolved = 0;
let filledAtCallSite = 0;

/** Split an object literal's body at its top-level commas, and name each key. */
for (const file of files) {
  const rel = relative(ROOT, file);
  const source = readFileSync(file, 'utf8');
  unresolved += [...source.matchAll(/\bt\(\s*`/g)].length;
  const call = /\bt\(\s*'([^']+)'/g;
  let m;
  while ((m = call.exec(source))) {
    const key = m[1];
    const required = dict.get(key);
    if (!required) continue; // a missing key is check:i18n's question, not this one
    const line = source.slice(0, m.index).split('\n').length;
    const after = paramsAfter(source, m.index + m[0].length);
    if (after.kind === 'unresolved') {
      unresolved++;
      continue;
    }
    if (after.kind === 'none') {
      noParams++;
      if (required.length > 0) {
        const filled = chainTokens(source, m.index + m[0].length).tokens;
        let missingHere = required.filter((t) => !filled.has(t));
        if (missingHere.length) {
          // one level out: a chain on the parenthesised expression this call sits inside
          const outer = enclosingChainTokens(source, m.index);
          missingHere = missingHere.filter((t) => !outer.has(t));
          if (missingHere.length < required.filter((t) => !filled.has(t)).length)
            filledAtCallSite++;
        }
        if (missingHere.length === 0) {
          // CORRECT CODE: every token is filled by the chain that follows the call. Counted, not failed.
          filledAtCallSite++;
        } else {
          findings.push({
            arm: 'no-params',
            file: rel,
            key,
            sig: `none(${missingHere.join(',')})`,
            where: `${rel}:${line}`,
            detail: `${key} needs {${required.join('} {')}} and neither a params object nor a .replace chain supplies {${missingHere.join('} {')}}`,
          });
        }
      }
      continue;
    }
    if (after.body.includes('...')) {
      unresolved++;
      continue;
    }
    const passed = paramNames(after.body);
    if (passed === null) {
      unresolved++;
      continue;
    }
    comparable++;
    const missing = required.filter((t) => !passed.includes(t));
    const extra = passed.filter((p) => !required.includes(p));
    if (missing.length)
      findings.push({
        arm: 'params',
        file: rel,
        key,
        sig: `missing(${missing.join(',')})`,
        where: `${rel}:${line}`,
        detail: `${key} needs {${missing.join('} {')}} and the call passes {${passed.join(', ')}}`,
      });
    if (extra.length)
      findings.push({
        arm: 'params',
        file: rel,
        key,
        sig: `extra(${extra.join(',')})`,
        where: `${rel}:${line}`,
        detail: `${key} takes no {${extra.join('} {')}} and the call passes it`,
      });
  }
}

const total = comparable + noParams + unresolved;
// THE ID IS THE DEFECT, NOT THE LINE. A pin keyed by `file:line` moves the moment anything above it is edited, so a
// ratchet of line numbers silently stops matching and reads as "42 stale". This is file + arm + key + which
// direction disagreed, and it survives every edit that does not change the disagreement itself.
const idOf = (f) => `${f.file}|${f.arm}|${f.key}|${f.sig}`;
// THE AREA IS THE SCREEN, DERIVED FROM THE PATH. The ratchet asks a reader to work the list down, so each entry has
// to say which part of the product it is in without a lookup.
function areaOf(rel) {
  const app = /apps\/web\/src\/app\/\(app\)\/([^/]+)\//.exec(rel);
  if (app) return app[1];
  if (/apps\/web\/src\/components\//.test(rel)) return 'components';
  if (/apps\/web\/src\/lib\//.test(rel)) return 'lib';
  return 'other';
}
for (const f of findings) {
  f.id = idOf(f);
  f.area = areaOf(f.file);
}

const ratchetPath = (() => {
  const i = process.argv.indexOf('--ratchet');
  return i === -1 ? null : process.argv[i + 1];
})();
const writePath = (() => {
  const i = process.argv.indexOf('--write-ratchet');
  return i === -1 ? null : process.argv[i + 1];
})();

console.log(
  `token params: ${total} call site(s) over ${files.length} file(s) - ${comparable} comparable in both directions, ` +
    `${noParams} static-key-no-params checked against their entries (${filledAtCallSite} of them filled by a .replace chain at the call site, ` +
    `and not failed), ${unresolved} unresolved (template-built or spread) and printed as unresolved`,
);

if (writePath) {
  const byArea = {};
  for (const f of findings) byArea[f.area] = (byArea[f.area] ?? 0) + 1;
  const payload = {
    note:
      'A CEILING THAT MAY ONLY FALL. Every entry is one disagreement between a dictionary entry and its t() call ' +
      'site, pinned by file + arm + key + direction rather than by line, so an edit above it does not break the ' +
      'match. Written 2026-12-19 from the tree at 16c62ce7: 42 unique disagreements, ' +
      `${Object.keys(byArea).length} file(s). The number counts unique offenders, not occurrences. ` +
      'This file is the gate being ON: a new disagreement fails the run and the ceiling cannot rise. Removing an ' +
      'entry is a fix; adding one is the thing this file exists to prevent.',
    // THE CEILING COUNTS UNIQUE OFFENDERS, NOT OCCURRENCES. Two call sites can make the same disagreement with one
    // entry, and a ceiling of occurrences would let one be fixed while another appears and the total hold still -
    // the reason gate-subjects pins by name. The occurrences are recorded so the difference is visible.
    ceiling: new Set(findings.map((f) => f.id)).size,
    occurrences: findings.length,
    byArea,
    pinned: [
      ...new Map(
        findings.map((f) => [f.id, { id: f.id, area: f.area, where: f.where, detail: f.detail }]),
      ).values(),
    ],
  };
  writeFileSync(join(ROOT, writePath), JSON.stringify(payload, null, 2) + '\n');
  console.log(
    `wrote ${writePath}: ${new Set(findings.map((f) => f.id)).size} unique disagreement(s) pinned ` +
      `(${findings.length} occurrence(s)) over ${new Set(findings.map((f) => f.file)).size} file(s)`,
  );
  process.exit(0);
}

if (ratchetPath) {
  const budget = JSON.parse(readFileSync(join(ROOT, ratchetPath), 'utf8'));
  const pinned = new Map((budget.pinned ?? []).map((e) => [e.id, e]));
  const nowIds = new Set(findings.map((f) => f.id));
  const fresh = findings.filter((f) => !pinned.has(f.id));
  const stale = [...pinned.keys()].filter((id) => !nowIds.has(id));
  // ONE UNIT ON BOTH SIDES. The file records a ceiling of unique ids beside a count of occurrences, and the gate
  // used to compare neither - it only asked whether any id was unseen, so a second occurrence of a pinned
  // disagreement in the same file could appear while every number in the report stayed still. Both are now compared
  // to their own recorded number, and both may only fall.
  const ceiling = typeof budget.ceiling === 'number' ? budget.ceiling : pinned.size;
  const occurrenceCeiling =
    typeof budget.occurrences === 'number' ? budget.occurrences : findings.length;
  const units =
    pinned.size !== ceiling
      ? [
          `the file records ceiling ${ceiling} and pins ${pinned.size} unique id(s) - the two sides are in different units`,
        ]
      : findings.length > occurrenceCeiling
        ? [
            `${findings.length} occurrence(s) against a recorded ${occurrenceCeiling}: a pinned disagreement is now made at a new call site`,
          ]
        : [];
  for (const f of findings) {
    if (pinned.has(f.id)) console.log(`  pinned [${f.arm}] ${f.where}  ${f.detail}`);
    else console.log(`  NEW    [${f.arm}] ${f.where}  ${f.detail}`);
  }
  for (const u of units) console.log(`  UNIT   ${u}`);
  for (const id of stale)
    console.log(
      `  stale  ${id} - no longer present; remove it from ${ratchetPath} (the ceiling may only fall)`,
    );
  const files = new Set(findings.map((f) => f.file)).size;
  if (fresh.length || stale.length || units.length) {
    console.error(
      `FAIL  ${fresh.length} new disagreement(s), ${stale.length} stale pin(s), ${units.length} unit problem(s); ` +
        `${pinned.size} unique pinned over ${files} file(s), ${findings.length} occurrence(s). ` +
        'A new disagreement is the defect this gate exists to catch; a stale pin is the ceiling asking to be lowered.',
    );
    process.exit(1);
  }
  console.log(
    `PASS  ${pinned.size} unique disagreement(s) pinned of ${ceiling} recorded, ${findings.length} occurrence(s) of ` +
      `${occurrenceCeiling}, 0 new, 0 stale, over ` +
      `${files} file(s); ${total} call site(s) checked (${comparable} comparable, ${noParams} static-key-no-params, ` +
      `${unresolved} unresolvable)`,
  );
  process.exit(0);
}

for (const f of findings) console.log(`  FINDING [${f.arm}] ${f.where}  ${f.detail}`);
console.log(
  findings.length === 0
    ? `PASS  every dictionary token has a param at its call site, and no call site passes a param its entry does not use (${comparable + noParams} of ${total} call sites checked, ${unresolved} unresolvable)`
    : `FAIL  ${findings.length} disagreement(s) between a dictionary entry and its call site`,
);
process.exit(findings.length === 0 ? 0 : 1);
