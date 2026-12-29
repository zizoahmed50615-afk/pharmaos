/**
 * i18n gate (wave هـ, extended for backlog B22):
 *   1. key parity  — every key in `ar` exists in `en` and vice versa.
 *   2. token parity — the SAME set of {tokens} per key in both dictionaries
 *      (a missing token silently renders "{token}" raw to the user).
 *   3. used-key existence — every STATIC t('key') call site in src resolves.
 *   4. template-built keys (B22) — every template literal in src that lives in
 *      a dictionary namespace is treated as a key builder wherever it appears,
 *      not only when it sits directly inside a t() call. So a helper such as
 *      `const stateKey = (s) => \`devices.state.${s}\`` is checked too, and the
 *      dictionary must contain keys the template can actually produce.
 *   5. opaque t(<expr>) (B22) — a t() call whose argument is neither a string
 *      literal nor a template literal cannot be verified from the code. Those
 *      call sites must be declared in src/lib/i18n-dynamic-keys.ts with the
 *      namespace they draw from; the registry is checked against the
 *      dictionaries in both directions (no stale entries either).
 *   6. alert rules <-> text (B22) — every rule registered in the API's
 *      `_ALERT_RULES` must have `alerts.msg.<rule>` and `alerts.rule_<rule>` in
 *      both dictionaries, and every dictionary key in those namespaces must
 *      belong to a registered rule. This is the pair that shipped broken: the
 *      `backup_failed` rule raised alerts while neither dictionary had text,
 *      so the bell rendered the raw key.
 *   7. DEAD KEYS (2026-12-19) — the same question asked backwards. Every key in
 *      the dictionaries must be REACHED by something: a static t('key'), a
 *      template that can build it, a declared dynamic namespace, a registered
 *      alert rule, or a key-shaped literal somewhere in src. A key that nothing
 *      reaches is copy no screen renders: `pos.insufficient_stock_banner` sat in
 *      both dictionaries after the banner it belonged to was deleted in
 *      04e0713e, and every other rule here passed, because they all check the
 *      keys that EXIST.
 *
 *      A dead key is either fixed or declared in scripts/i18n-dead-keys.json
 *      with the reason it is allowed to be unreferenced. That file may only
 *      fall: a listed key that disappears from the dictionary, or that becomes
 *      referenced again, fails as stale. So the baseline is a debt with a
 *      floor, not a permission.
 *
 *      The template rule had to be fixed first. `t(`pos.${m}`)` at
 *      app/(app)/pos/page.tsx:5623 credited EVERY pos.* key to a regex, so a
 *      dead pos key was invisible to rule 4 and would have been invisible to
 *      rule 7 as well. A template whose value set is an inline literal array in
 *      the same expression is now enumerated exactly; one whose prefix is a
 *      whole namespace and cannot be enumerated is reported as a namespace
 *      claim, with the key count it covers, instead of silently covering it.
 *
 *   8. API ERROR CODES (2026-12-23) — every code assigned in
 *      apps/api/src/pharmaos_api/errors.py has `errors.<code>` in BOTH
 *      dictionaries. Rules 1-2 compare the dictionaries with each other, so a
 *      code in neither was invisible: eight landed on 22 Dec with a server
 *      fallback and a registry entry, and the screen answered with the general
 *      fallback where the sentence belonged.
 *
 * Exits 1 listing every problem found. Run via `pnpm check:i18n` / turbo.
 * `node scripts/check-i18n.mjs --plant` proves the dead-key rule in both
 * directions without touching the dictionaries, and plants an API code in
 * memory to prove rule 8 names it.
 */
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const srcDir = path.join(here, '../src');
let source = await readFile(path.join(srcDir, 'lib/i18n.ts'), 'utf8');
const registryPath = path.join(srcDir, 'lib/i18n-dynamic-keys.ts');

// --plant injects a dead key into both dictionaries in memory, and a pair of
// exemptions that cannot be right (one names a key that does not exist, one names
// a key that IS referenced). The dictionaries on disk are never touched: a plant
// that has to be reverted by hand is a plant somebody forgets to revert.
const PLANT = process.argv.includes('--plant');
if (PLANT) {
  source = source
    .replace(/\n {2}ar: \{/, "\n  ar: {\n    'planted.dead_key_probe': 'مفتاح مزروع',")
    .replace(/\n {2}en: \{/, "\n  en: {\n    'planted.dead_key_probe': 'planted key',");
  // THE ACCOUNTING'S OWN TWO PROBES (2026-12-26). A gate that classifies every key must prove on
  // every run that the boundary between "resolved" and "unprovable" sits where it says: one key
  // placed inside a whole-namespace template's namespace must land unprovable (never counted as
  // resolved), and one key the source actually names must land resolved (never dumped into the
  // unprovable pile). Without both, a classification can be wrong in either direction and still
  // print a sentence that adds up.
  source = source
    .replace(
      /\n {2}ar: \{/,
      "\n  ar: {\n    'pos.planted_blind_probe': 'مفتاح أعمى مزروع',\n    'planted.resolved_probe': 'مفتاح مُشار إليه',",
    )
    .replace(
      /\n {2}en: \{/,
      "\n  en: {\n    'pos.planted_blind_probe': 'planted blind key',\n    'planted.resolved_probe': 'planted referenced key',",
    );
}

/** Where each key sits in the file, so a finding can print the line a person edits. */
const KEY_LINES = { ar: new Map(), en: new Map() };

function keysOf(dictName) {
  const start = source.indexOf(`${dictName}: {`);
  if (start < 0) throw new Error(`dictionary ${dictName} not found`);
  const lines = source.slice(start).split('\n');
  const firstLine = source.slice(0, start).split('\n').length;
  const keys = new Map(); // key -> joined value text (handles multi-line wraps)
  let currentKey = null;
  let currentVal = [];
  for (let i = 1; i < lines.length; i += 1) {
    const line = lines[i];
    // A dictionary ends at a 2-space close (`  },`) or when the NEXT top-level
    // dictionary opens (`  en: {`). Without this, the `ar` scan ran on into the
    // `en` block and collected its keys too - so ar and en always looked identical
    // and the parity check could not fail. That is how two keys went missing from
    // `ar` with a green gate.
    if (/^ {2}\},?\s*$/.test(line) || /^ {2}\w+: \{/.test(line)) {
      if (currentKey) keys.set(currentKey, currentVal.join(' '));
      break;
    }
    // EXACTLY 4 spaces — continuation lines of wrapped values are indented
    // deeper and start with a quote; \s{4} would swallow them as new keys.
    const entry = line.match(/^ {4}'([^']+)':(.*)$/);
    if (entry) {
      if (currentKey) keys.set(currentKey, currentVal.join(' '));
      currentKey = entry[1];
      currentVal = [entry[2]];
      KEY_LINES[dictName].set(entry[1], firstLine + i);
    } else if (currentKey && !/^\s*\/\//.test(line)) {
      // A comment line is not part of the value. Before this, a comment sitting
      // between two entries was glued onto the previous value, which made the
      // dash rule below accuse keys whose text was clean.
      currentVal.push(line);
    }
  }
  // Final flush — the last entry may be followed by a close line whose
  // indentation differs (the dictionaries close at two spaces).
  if (currentKey) keys.set(currentKey, currentVal.join(' '));
  return keys;
}

// A DUPLICATE KEY IS SILENT BY CONSTRUCTION: the object literal keeps the last one and drops the first, so a merge
// can change what a screen says without changing a line of the diff a reviewer reads. It happened on 2026-12-19:
// HEAD carried pos.shortcuts_oversell with the earlier wording, a lane's commit added the corrected one earlier in
// the same dictionary, and the merge kept both - the last one won, and the legend beside a button Space can press
// went back to saying "by click alone". Both keys are valid and the dictionary parses, so nothing else noticed.
//
// The same four-line shape as the migration-version gate: it is a property of the FILE, not of the content.
function duplicateKeys(dictName) {
  const start = source.indexOf(`${dictName}: {`);
  if (start < 0) return [];
  const seen = new Map();
  const dups = [];
  const lines = source.slice(start).split('\n');
  for (let i = 1; i < lines.length; i += 1) {
    const line = lines[i];
    if (/^ {2}\},?\s*$/.test(line) || /^ {2}\w+: \{/.test(line)) break;
    const entry = line.match(/^ {4}'([^']+)':/);
    if (!entry) continue;
    const key = entry[1];
    const at = start + lines.slice(0, i).join('\n').length + 1;
    const lineNo = source.slice(0, at).split('\n').length;
    if (seen.has(key)) dups.push({ key, first: seen.get(key), again: lineNo });
    else seen.set(key, lineNo);
  }
  return dups;
}

function tokensOf(raw) {
  return new Set([...raw.matchAll(/\{(\w+)\}/g)].map((m) => m[1]));
}

const ar = keysOf('ar');
const en = keysOf('en');

const problems = [];
let ruleCount = 0;

// 0) INDENTATION. A key at twelve spaces is read by the parser above as a continuation of the key
// before it, so it disappears from the dictionary without ever being missing: pos.stock_checking sat
// in the AR block and the gate reported it missing in AR, while pos.ledger_negative_hint reported
// tokens it does not own. A key line is four spaces and a quote; anything else is invisible by
// construction, which is the one kind of defect a checker cannot notice on its own.
// `[ \t]` and not `\s`: with the `m` flag, `^(\s+)` can start on the blank line ABOVE a key and swallow
// its newline, so a correctly indented key that follows a blank line reads as five spaces. That is the
// false positive this rule shipped with on 2026-12-19: audit.col_action was flagged twice, at exactly
// four spaces, on the tip, and a red gate on the tip is what every lane then has to push past.
const misindented = [...source.matchAll(/^([ \t]+)'([a-zA-Z0-9_.]+)':/gm)]
  .filter((m) => m[1] !== '    ')
  .map((m) => `${m[2]} at ${m[1].length} spaces`);
if (misindented.length)
  problems.push(...misindented.map((k) => `key not indented four spaces: ${k}`));

// 1) key parity
for (const k of ar.keys()) if (!en.has(k)) problems.push(`key missing in EN: ${k}`);
for (const k of en.keys()) if (!ar.has(k)) problems.push(`key missing in AR: ${k}`);

// 2) token parity
for (const [k, arTpl] of ar) {
  const enTpl = en.get(k);
  if (enTpl === undefined) continue;
  const a = [...tokensOf(arTpl)].sort().join(',');
  const e = [...tokensOf(enTpl)].sort().join(',');
  if (a !== e) problems.push(`token mismatch for ${k}: ar=[${a}] en=[${e}]`);
}

// ---- source scan -----------------------------------------------------------
function walk(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const full = path.join(dir, entry);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (/\.(tsx?|mjs)$/.test(entry)) out.push(full);
  }
  return out;
}

/** The argument text of the call whose '(' sits at `open` (balanced scan). */
function callArgument(text, open) {
  let depth = 0;
  let i = open;
  let quote = null;
  for (; i < text.length; i += 1) {
    const ch = text[i];
    if (quote) {
      if (ch === '\\') i += 1;
      else if (ch === quote) quote = null;
      continue;
    }
    if (ch === "'" || ch === '"' || ch === '`') {
      quote = ch;
      continue;
    }
    if (ch === '(') depth += 1;
    else if (ch === ')') {
      depth -= 1;
      if (depth === 0) return text.slice(open + 1, i);
    }
  }
  return text.slice(open + 1);
}

/** Compile `a.${x}b` into a matcher; `prefix` is the literal before the first ${. */
function templateMatcher(template) {
  const parts = template.split(/\$\{[^}]*\}/);
  const prefix = parts[0];
  const escaped = parts.map((p) => p.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  return { prefix, re: new RegExp(`^${escaped.join('[\\s\\S]*?')}$`) };
}

function isDictionaryNamespace(prefix) {
  if (!/^[a-z][\w]*\./.test(prefix)) return false;
  return [...ar.keys()].some((k) => k.startsWith(prefix));
}

const usedLiteral = new Map(); // key -> file
const templates = []; // { file, template, prefix, re, vars, isTest }
const opaque = []; // { file, expr }

// Rule 7's evidence, kept separate from rule 3's: a key is REACHED when the product
// names it, and a test naming it does not render it. `coverage` is what the dead-key
// rule treats as a reference; `usedLiteral` stays as it was, because a test that calls
// t('a.missing.key') is still a real defect.
const coverage = new Set();
// BLIND IS NOT REFERENCED. A whole-namespace template (`pos.${m}`) or a bare-namespace registry declaration
// reaches every key under it, so nothing inside can be PROVED dead - but that is an admission of blindness,
// not evidence that the key is used. Conflating the two made a pinned dead key read as "referenced again" and
// a lane pruned it along with fourteen others. Kept apart: `coverage` keeps the gate quiet about the
// namespace, `blind` stops it claiming a reference it does not have.
const blind = new Set();
const mapBindings = []; // { file, name, values } - inline literal arrays used as a value set

for (const file of walk(srcDir)) {
  // POSIX separators, always: the registry in src/lib/i18n-dynamic-keys.ts is
  // written that way, and path.relative yields backslashes on Windows, so every
  // declaration looked stale there and every declared call site looked
  // undeclared (js-windows, run 49416808873: "unverifiable t(stateKey(
  // device.state))" for a call site that IS declared).
  const rel = path.relative(srcDir, file).split(path.sep).join('/');
  if (rel === 'lib/i18n.ts' || rel === 'lib/i18n-dynamic-keys.ts') {
    continue;
  }
  const raw = readFileSync(file, 'utf8');
  // Comments are documentation, not call sites: a `t(\`a.${x}\`)` shown in a
  // doc comment must not be checked as code.
  const text = raw.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:'"`\\])\/\/[^\n]*/g, '$1');
  const isTest = /\.test\.tsx?$/.test(rel);

  // static keys
  for (const m of text.matchAll(/\bt\(\s*'([^']+)'/g)) {
    if (!usedLiteral.has(m[1])) usedLiteral.set(m[1], rel);
    if (!isTest) coverage.add(m[1]);
  }

  if (!isTest) {
    // A key can be reached without sitting inside t(): `z.string().min(1,
    // 'validation.username_required')` hands the key to the form, and
    // `1: 'catalog.level_box'` names it in a lookup table. A quoted, key-shaped
    // literal anywhere in product source is a reference; this is deliberately
    // wider than t(), because the alternative is a false dead key on every
    // schema and every table in the app.
    for (const m of text.matchAll(/['"`]([a-z][A-Za-z0-9_]*\.[A-Za-z0-9_.]+)['"`]/g)) {
      coverage.add(m[1]);
    }
    // The value set of a template, when the code writes it out:
    // (['cash','card','credit'] as const).map((m) => t(`pos.${m}`))
    for (const m of text.matchAll(
      /\[([^[\]]*)\]\s*(?:as const)?\s*\)?\s*\.map\(\s*\(\s*(\w+)\s*\)/g,
    )) {
      const values = [...m[1].matchAll(/'([^']*)'|"([^"]*)"/g)].map((v) => v[1] ?? v[2]);
      if (values.length) mapBindings.push({ file: rel, name: m[2], values });
    }
  }

  // every template literal in the file (B22 rule 4) — not just inside t()
  for (const m of text.matchAll(/`([^`]*)`/g)) {
    const body = m[1];
    if (!body.includes('${')) continue;
    const { prefix, re } = templateMatcher(body);
    if (!isDictionaryNamespace(prefix)) continue;
    templates.push({
      file: rel,
      template: body,
      prefix,
      re,
      isTest,
      vars: [...body.matchAll(/\$\{(\w+)\}/g)].map((v) => v[1]),
    });
  }

  // opaque t(<expr>) call sites (B22 rule 5)
  for (const m of text.matchAll(/\bt\(/g)) {
    const whole = callArgument(text, m.index + 1);
    let depth = 0;
    let cut = whole.length;
    let q = null;
    for (let i = 0; i < whole.length; i += 1) {
      const ch = whole[i];
      if (q) {
        if (ch === '\\') i += 1;
        else if (ch === q) q = null;
        continue;
      }
      if (ch === "'" || ch === '"' || ch === '`') q = ch;
      else if ('([{'.includes(ch)) depth += 1;
      else if (')]}'.includes(ch)) depth -= 1;
      else if (ch === ',' && depth === 0) {
        cut = i;
        break;
      }
    }
    const arg = whole.slice(0, cut).trim();
    if (!arg) continue;
    if (/^'[^']*'$/.test(arg) || /^"[^"]*"$/.test(arg)) continue; // static key: check 3
    // Every literal and every template inside the argument is verifiable on
    // its own, so a call like t(a ? 'x' : 'y') needs no registry entry. Only an
    // argument that carries NO literal at all (a bare variable, a property, a
    // call returning a key) cannot be checked from the code.
    // Only key-shaped literals are dictionary keys; a comparison or an error
    // code inside the same expression ('adjust', 'E-SYS-001') is not one.
    const literals = [...arg.matchAll(/(['"])((?:\\.|(?!\1)[^\\])*)\1/g)]
      .map((m) => m[2])
      .filter((lit) => /^[a-z][\w]*\.[\w.]+$/.test(lit));
    const argTemplates = [...arg.matchAll(/`([^`]*)`/g)].map((m) => m[1]);
    if (literals.length || argTemplates.length) {
      for (const lit of literals) {
        if (!ar.has(lit) && !en.has(lit)) {
          problems.push(`used but undefined key: ${lit} (${rel})`);
        }
      }
      for (const body of argTemplates) {
        const { prefix, re } = templateMatcher(body);
        if (![...ar.keys()].some((k) => re.test(k))) {
          problems.push(`template t(\`${body}\`) in ${rel} matches no dictionary key`);
        }
        if (!isDictionaryNamespace(prefix) && !re.test('')) {
          problems.push(`template \`${body}\` in ${rel} is outside every dictionary namespace`);
        }
      }
      continue;
    }
    // WHITESPACE AROUND A DOT IS NOT PART OF THE EXPRESSION. The registry in
    // src/lib/i18n-dynamic-keys.ts names the argument as it reads on one line, and
    // prettier will break a long call so the dot starts the next line - which
    // collapsed to a space before the dot and then matched no declaration, so a call
    // site that was declared read as both unverifiable and stale. A formatter must
    // not be able to change what this gate sees.
    const normalized = arg.replace(/\s+/g, ' ').replace(/\s*\.\s*/g, '.');
    opaque.push({ file: rel, expr: normalized });
  }
}

// 3) used-key existence
for (const [key, file] of usedLiteral) {
  if (!ar.has(key) && !en.has(key)) problems.push(`used but undefined key: ${key} (${file})`);
}

// 4) template-built keys must be able to produce real dictionary keys, and
// every dictionary key in their namespace must be reachable through them.
//
// The enumeration below is not a refinement, it is a repair. `t(`pos.${m}`)` at
// app/(app)/pos/page.tsx:5623 has the literal prefix `pos.`, so the regex form of this
// rule credited every key in the pos namespace and could never call one unreachable.
// pos.insufficient_stock_banner sat dead in both dictionaries behind that regex. When
// the value set is an inline literal array in the same expression it is enumerated
// exactly, and when it is not, the claim is printed rather than silently made.
const wholeNamespace = [];
for (const t of templates) {
  const { file, template, prefix, re } = t;
  if (t.vars.length === 1) {
    const bound = mapBindings.find((b) => b.file === file && b.name === t.vars[0]);
    if (bound) {
      t.exact = bound.values.map((v) => template.split('${' + t.vars[0] + '}').join(v));
      for (const k of t.exact) {
        if (!ar.has(k) && !en.has(k)) {
          problems.push(
            `template \`${template}\` (${file}) produces ${k}, which is in neither dictionary`,
          );
        }
      }
      continue;
    }
  }
  if (/^[a-z][\w]*\.$/.test(prefix)) {
    wholeNamespace.push({ file, template, prefix });
    continue;
  }
  const reachable = [...ar.keys()].filter((k) => re.test(k));
  if (reachable.length === 0) {
    problems.push(`template t(\`${template}\`) in ${file} matches no dictionary key`);
    continue;
  }
  for (const k of ar.keys()) {
    if (k.startsWith(prefix) && !re.test(k)) {
      problems.push(
        `dictionary key ${k} is unreachable: template \`${template}\` (${file}) cannot build it`,
      );
    }
  }
}

// What the templates can actually reach, for the dead-key rule below.
for (const t of templates) {
  if (t.isTest) continue;
  if (t.exact) {
    for (const k of t.exact) coverage.add(k);
    continue;
  }
  if (/^[a-z][\w]*\.$/.test(t.prefix)) {
    // A whole-namespace claim covers its namespace, because the values really do come
    // from somewhere else (API error codes, the permission registry, a role name). It is
    // credited AND printed with the number of keys it covers: the point is that the blind
    // spot is named in the output, not that it is treated as a defect.
    for (const k of ar.keys()) {
      if (k.startsWith(t.prefix)) {
        coverage.add(k);
        blind.add(k);
      }
    }
    continue;
  }
  for (const k of ar.keys()) if (t.re.test(k)) coverage.add(k);
}

// 5) opaque t(<expr>) must be declared in the registry
const registry = [];
if (statSync(registryPath, { throwIfNoEntry: false })) {
  const reg = readFileSync(registryPath, 'utf8');
  for (const m of reg.matchAll(
    /\{\s*file:\s*'([^']+)',\s*expr:\s*'([^']+)',\s*namespace:\s*'([^']+)'/g,
  )) {
    registry.push({ file: m[1], expr: m[2], namespace: m[3] });
  }
} else {
  problems.push('missing src/lib/i18n-dynamic-keys.ts registry');
}

const registered = new Set(registry.map((r) => `${r.file}::${r.expr}`));
// A TEST'S t(variable) IS A CHECK OF THE DICTIONARY, NOT A LOOKUP THE PRODUCT SHIPS. The audit grid test walks
// a literal list of seven column keys and asserts the rendered html contains t(key) for each - the array IS the
// population, and the test passing is the proof that those keys exist. Failing it as "unverifiable" made a test
// file able to turn the gate red for doing exactly what a test is for. Test files are skipped for THIS rule and
// counted, so the skip is visible rather than silent; every other rule still reads them.
const inTest = (file) => /\.test\.(ts|tsx)$|\.spec\.(ts|tsx)$|\/tests?\//.test(file);
let testSkipped = 0;
for (const { file, expr } of opaque) {
  if (inTest(file)) {
    testSkipped += 1;
    continue;
  }
  if (!registered.has(`${file}::${expr}`)) {
    problems.push(
      `unverifiable t(${expr}) in ${file} — declare it in lib/i18n-dynamic-keys.ts ` +
        'or pass a template literal so the key is checked',
    );
  }
}
if (testSkipped > 0) {
  console.log(
    `i18n: ${testSkipped} t() call(s) in test files skipped for the dynamic-key rule (a test may call a key it writes itself)`,
  );
}
for (const entry of registry) {
  const ns = entry.namespace;
  if (
    ![...ar.keys()].some((k) => k.startsWith(ns)) ||
    ![...en.keys()].some((k) => k.startsWith(ns))
  ) {
    problems.push(`registry namespace ${ns} (${entry.file}) has no dictionary keys`);
  }
  if (!opaque.some((o) => o.file === entry.file && o.expr === entry.expr)) {
    problems.push(`stale registry entry: ${entry.file} no longer calls t(${entry.expr})`);
  }
  // For the dead-key rule: a declared dynamic namespace reaches every key under it,
  // because the call site picks one at runtime and nothing in this tree can say which.
  for (const k of ar.keys()) {
    if (k.startsWith(ns)) {
      coverage.add(k);
      if (!ns.includes('.')) blind.add(k);
    }
  }
}

// 6) alert rule registry <-> dictionary, both directions
let alertRules = [];
const alertsService = path.join(
  here,
  '../../../apps/api/src/pharmaos_api/services/alerts_service.py',
);
if (!statSync(alertsService, { throwIfNoEntry: false })) {
  problems.push('missing apps/api/.../alerts_service.py — cannot check alert rule text');
} else {
  const svc = readFileSync(alertsService, 'utf8');
  const block = svc.slice(svc.indexOf('_ALERT_RULES: dict'));
  const body = block.slice(0, block.indexOf('\n}\n'));
  const rules = [...body.matchAll(/^ {4}"([a-z_]+)":/gm)].map((m) => m[1]);
  if (rules.length === 0) problems.push('no alert rules parsed from _ALERT_RULES');
  for (const rule of rules) {
    for (const key of [`alerts.msg.${rule}`, `alerts.rule_${rule}`]) {
      if (!ar.has(key) || !en.has(key)) {
        problems.push(`alert rule ${rule} has no dictionary text: ${key}`);
      }
    }
  }
  for (const key of ar.keys()) {
    const m = key.match(/^alerts\.(?:msg\.|msg_|rule_)([a-z_]+)$/);
    if (m && !rules.includes(m[1])) {
      problems.push(`dictionary text ${key} belongs to no registered alert rule`);
    }
  }
  ruleCount = rules.length;
  alertRules = rules;
}

// 7) DEAD KEYS — the dictionary read backwards. Every key must be reached by something:
// a static t('key'), a template that can build it, a declared dynamic namespace, a
// registered alert rule, or a key-shaped literal in product source. A key nothing
// reaches is copy no screen renders, and every other rule in this file passes it: they
// all check the keys that exist. The baseline in i18n-dead-keys.json may only fall.
const EXEMPT_PATH = path.join(here, 'i18n-dead-keys.json');
let exempt = {};
if (existsSync(EXEMPT_PATH)) {
  exempt = JSON.parse(readFileSync(EXEMPT_PATH, 'utf8')).exempt ?? {};
} else {
  problems.push(
    'missing apps/web/scripts/i18n-dead-keys.json — the dead-key baseline must exist, even when it is empty',
  );
}
for (const rule of alertRules) {
  for (const k of ar.keys()) {
    if (new RegExp(`^alerts\\.(?:msg\\.|msg_|rule_)${rule}$`).test(k)) coverage.add(k);
  }
}
if (PLANT) {
  // Two exemptions that cannot be right: one names a key that does not exist, one names a
  // key that IS reached. Both must be reported, or the file has no floor and cannot fall.
  exempt['planted.gone_probe'] = 'planted: this key exists in no dictionary';
  exempt[[...coverage][0] ?? 'planted.stale_probe'] = 'planted: this key is reached';
}
const dead = [...ar.keys()].filter((k) => !coverage.has(k) && !(k in exempt));
for (const k of dead) {
  problems.push(
    `dictionary key nothing references: ${k} (ar:${KEY_LINES.ar.get(k)}, en:${KEY_LINES.en.get(k)}) — ` +
      'reference it, or declare it in scripts/i18n-dead-keys.json with the reason it may be unreferenced',
  );
}
for (const k of Object.keys(exempt)) {
  if (!ar.has(k)) {
    problems.push(`dead-key exemption for a key that no longer exists: ${k} — delete the entry`);
  } else if (coverage.has(k) && !blind.has(k)) {
    problems.push(`stale dead-key exemption: ${k} is referenced again — delete the entry`);
  }
}

for (const dictName of ['ar', 'en']) {
  for (const d of duplicateKeys(dictName)) {
    problems.push(
      `duplicate key in ${dictName} at lines ${d.first} and ${d.again}: '${d.key}' - the later one wins and the earlier text is gone without a diff`,
    );
  }
}

// No dashes in Arabic. The decision is comma, full stop or colon, because a dash
// in a right-to-left line sits between the two halves of a sentence and reads as
// a break the writer did not mean. An en dash counts: it is the same mark with a
// different length, and it arrived here once already.
for (const [key, value] of ar) {
  if (typeof value === 'string' && /[\u2013\u2014]/.test(value)) {
    problems.push(`Arabic string uses a dash (write a comma, full stop or colon): ${key}`);
  }
}

// A numeral takes the singular counted noun in this app: "2 صنف", never
// "2 أصناف". Two strings for the same count in two different forms shipped on one
// screen and read as machine-translated, so the plural forms that have actually
// appeared next to a number are refused here. The list is deliberately short: it
// names the nouns this product counts, not every Arabic plural.
const COUNTED_NOUNS = [
  'صنف',
  'صنفاً',
  'أصناف',
  'عنصر',
  'عناصر',
  'وحدة',
  'وحدات',
  'عبوة',
  'عبوات',
  'قطعة',
  'قطع',
];
for (const [key, value] of ar) {
  if (typeof value !== 'string') continue;
  for (const noun of COUNTED_NOUNS) {
    // A numeral or a {count} placeholder must never be followed by a counted noun
    // in the dictionary: the four Arabic bands live in lib/arabic-count.ts, and a
    // hardcoded noun is how "2 صنف" and "2 أصناف" ended up on one screen.
    const bad = new RegExp(`(\\{count\\}|[0-9٠-٩])\\s*(?:[\\u0600-\\u06ff]+\\s+)?${noun}`);
    if (bad.test(value)) {
      problems.push(
        `Arabic string counts a noun itself (use the counted() helper): ${key} -> ${noun}`,
      );
    }
  }
}

// The mobile app has its own Arabic dictionary and no shared build with this one,
// so it is read here as a second source rather than trusted to have its own gate.
// Its own test (apps/mobile/tests/i18n.test.mjs) checks duplicates and that every
// key the app asks for exists; this covers the same no-dash rule, so the two
// surfaces cannot drift on it.
const mobileDictionary = 'apps/mobile/src/i18n.ts';
const mobilePath = path.resolve(here, '..', '..', '..', mobileDictionary);
if (existsSync(mobilePath)) {
  const mobileLines = readFileSync(mobilePath, 'utf8').split('\n');
  for (let index = 0; index < mobileLines.length; index += 1) {
    const wrapped = mobileLines[index].match(/^\s{2}'([^']+)':\s*$/);
    const entry = mobileLines[index].match(/^\s{2}'([^']+)':\s*'(.*)',?\s*$/);
    const key = wrapped ? wrapped[1] : entry ? entry[1] : null;
    const value = wrapped ? (mobileLines[index + 1] ?? '') : entry ? entry[2] : '';
    if (key && /[\u2013\u2014]/.test(value)) {
      problems.push(`${mobileDictionary} uses a dash (write a comma, full stop or colon): ${key}`);
    }
  }
}

// 8) EVERY API ERROR CODE HAS A SENTENCE IN BOTH DICTIONARIES.
//
// THE EIGHT, 2026-12-23. Four landings on 22 Dec added E-AUTH-007, E-CUS-001..004, E-POS-002,
// E-POS-003 and E-TRF-001 to errors.py. Each got a server-side fallback and a registry-mirror
// entry, and none got a dictionary key. Rules 1-2 above cannot see that: they compare the two
// dictionaries with each other, so a code that is in neither is not a mismatch, it is silence -
// and the screen then answers with the general fallback line where the sentence belongs.
//
// The question is the one apps/web/src/lib/i18n-error-codes.test.ts asks, asked where it can be
// answered without an install: that test needs node_modules, this gate runs on the tree. So it was
// not an exemption that let the eight through - it was two gates asking different questions, and the
// one that asks this question only runs where the web suite is installed. A red gate that only runs
// in one environment reports by luck.
const apiErrorsPath = path.resolve(here, '../../../apps/api/src/pharmaos_api/errors.py');
let apiCodes = [];
if (!existsSync(apiErrorsPath)) {
  // A rule that cannot read its subject has not passed. Saying so is the difference between
  // "no code is missing a sentence" and "no code was checked".
  problems.push(
    `cannot read the API error registry at ${apiErrorsPath}, so no error code was checked ` +
      'against the dictionaries',
  );
} else {
  const apiSource = readFileSync(apiErrorsPath, 'utf8');
  const from = apiSource.indexOf('class ErrorCode');
  const to = apiSource.indexOf('_FALLBACK_MESSAGES');
  const block = from >= 0 && to > from ? apiSource.slice(from, to) : '';
  // Codes are the four-space assignments inside the class. Reading the whole file would also
  // match a code named in a comment above an entry, which is prose, not a registration.
  apiCodes = [...block.matchAll(/^ {4}[A-Z][A-Z0-9_]+ = "(E-[A-Z]+-\d+)"/gm)].map((m) => m[1]);
  if (apiCodes.length === 0) {
    problems.push(
      'read no error codes from the API registry, so the code/dictionary rule proved nothing',
    );
  }
  // The plant is appended in memory, inside the class, so --plant proves this rule fires without
  // touching errors.py. On disk nothing changes, so there is nothing to revert.
  const codesToCheck = PLANT ? [...apiCodes, 'E-NEW-001'] : apiCodes;
  for (const code of codesToCheck) {
    if (!ar.has(`errors.${code}`))
      problems.push(`API error code with no Arabic sentence: ${code}`);
    if (!en.has(`errors.${code}`))
      problems.push(`API error code with no English sentence: ${code}`);
  }
}
const apiCodesMissing = apiCodes.filter(
  (code) => !ar.has(`errors.${code}`) || !en.has(`errors.${code}`),
).length;

// 9) THE PASS SENTENCE ACCOUNTS FOR ITS OWN POPULATION (2026-12-26).
//
// The sentence this gate printed until now read "4215 keys in both dictionaries ... 3133 static +
// 109 template-built keys resolve ... 1139 key(s) unprovable", and no reader could tell which keys
// the green covered: 3133 + 109 + 1139 is 4381 against a population of 4215, because two of those
// figures count CALL SITES (templates, opaque sources) and one counts keys, and 166 keys were
// counted in two classes at once. A green whose own sentence does not add up is the same defect as
// a gate that cannot fail. So every key in the population is classified EXACTLY ONCE, in this
// order - named by a static t(), by a registered alert rule, by a template that can build it, pinned
// dead with a reason, unprovable behind a whole-namespace template or declaration, unresolved - and
// the classes must sum to the population or the gate fails and says by how many.
const population = new Set([...ar.keys(), ...en.keys()]);
const both = [...ar.keys()].filter((k) => en.has(k));
const onlyOne = [...population].filter((k) => !(ar.has(k) && en.has(k)));
const alertKeySet = new Set();
for (const rule of alertRules) {
  const re = new RegExp(`^alerts\\.(?:msg\\.|msg_|rule_)${rule}$`);
  for (const k of ar.keys()) if (re.test(k)) alertKeySet.add(k);
}
// A whole-namespace template is NOT a proof it can build this key - that is `blind` below. A
// template with a literal prefix and a real pattern, or one whose value set is enumerated, is.
const templateKeySet = new Set();
for (const t of templates) {
  if (t.isTest) continue;
  if (t.exact) {
    for (const k of t.exact) templateKeySet.add(k);
    continue;
  }
  if (/^[a-z][\w]*\.$/.test(t.prefix)) continue;
  for (const k of ar.keys()) if (t.re.test(k)) templateKeySet.add(k);
}
if (PLANT) {
  // The spared probe: a key the product names. A real source reference is a static literal, so the
  // plant is that literal, added in memory exactly as the walk would have added it.
  usedLiteral.set('planted.resolved_probe', 'planted');
  coverage.add('planted.resolved_probe');
}
// A key-shaped literal in product source (`key: 'common.x'` in a config, a rule table) is a real
// reference - rule 7 credits it - and it is neither a t() call nor a template. It is its own class
// because the reader's question is "which keys does this green cover, and how does it know": a
// literal is proof of a reference, and it is not proof of a RENDER.
const classes = {
  static: [],
  literal: [],
  rule: [],
  template: [],
  pinned: [],
  unprovable: [],
  failed: [],
};
for (const k of both) {
  if (usedLiteral.has(k)) classes.static.push(k);
  else if (
    coverage.has(k) &&
    !templateKeySet.has(k) &&
    !alertKeySet.has(k) &&
    !blind.has(k)
  )
    classes.literal.push(k);
  else if (alertKeySet.has(k)) classes.rule.push(k);
  else if (templateKeySet.has(k)) classes.template.push(k);
  else if (k in exempt) classes.pinned.push(k);
  else if (blind.has(k)) classes.unprovable.push(k);
  else classes.failed.push(k);
}
// AN UNRESOLVED KEY IN A GREEN RUN IS THE CONTRADICTION THIS BLOCK EXISTS TO PREVENT. Rule 7 fails
// on a dead key, so this should be unreachable; if it ever is not, the sentence must not be the
// thing that reports it quietly.
if (classes.failed.length) {
  problems.push(
    `${classes.failed.length} key(s) in the population are in no class but unresolved: ` +
      `${classes.failed.slice(0, 5).join(', ')}${classes.failed.length > 5 ? ' …' : ''}`,
  );
}
const accounted =
  classes.static.length +
  classes.literal.length +
  classes.rule.length +
  classes.template.length +
  classes.pinned.length +
  classes.unprovable.length +
  classes.failed.length +
  onlyOne.length;
if (accounted !== population.size) {
  problems.push(
    `the pass sentence does not account for its own population: ${accounted} key(s) classified ` +
      `against ${population.size} in the dictionaries, a difference of ${accounted - population.size} ` +
      `- every key must land in exactly one class (static ${classes.static.length}, source literal ` +
      `${classes.literal.length}, alert rule ` +
      `${classes.rule.length}, template ${classes.template.length}, pinned dead ${classes.pinned.length}, ` +
      `unprovable ${classes.unprovable.length}, unresolved ${classes.failed.length}, one dictionary ` +
      `only ${onlyOne.length})`,
  );
}

if (PLANT) {
  const caughtDead = problems.some((p) => p.includes('planted.dead_key_probe'));
  const caughtGone = problems.some((p) =>
    p.includes('exemption for a key that no longer exists: planted.gone_probe'),
  );
  const caughtStale = problems.some((p) => p.includes('stale dead-key exemption'));
  const caughtCode = problems.some((p) => p.includes('E-NEW-001'));
  // A key inside a whole-namespace template's namespace is UNPROVABLE and must be counted as
  // such, not quietly credited; a key the source names is RESOLVED and must not fall into the
  // unprovable pile. Both, or the classification is a sentence rather than a measurement.
  const caughtBlind =
    classes.unprovable.includes('pos.planted_blind_probe') &&
    !classes.static.includes('pos.planted_blind_probe') &&
    !classes.template.includes('pos.planted_blind_probe');
  const sparedResolved =
    classes.static.includes('planted.resolved_probe') &&
    !classes.unprovable.includes('planted.resolved_probe') &&
    !classes.pinned.includes('planted.resolved_probe');
  console.log(
    `self-test: planted dead key ${caughtDead ? 'CAUGHT' : 'NOT CAUGHT'}, ` +
      `exemption for a key that does not exist ${caughtGone ? 'CAUGHT' : 'NOT CAUGHT'}, ` +
      `exemption for a key that is reached ${caughtStale ? 'CAUGHT' : 'NOT CAUGHT'}, ` +
      `planted API error code ${caughtCode ? 'CAUGHT' : 'NOT CAUGHT'}, ` +
      `key behind a whole-namespace template lands unprovable ${caughtBlind ? 'CAUGHT' : 'NOT CAUGHT'}, ` +
      `key the source names stays resolved ${sparedResolved ? 'SPARED' : 'NOT SPARED'}`,
  );
  console.log(
    `  API error codes: ${apiCodes.length} registered, ${apiCodesMissing} without a sentence in both dictionaries`,
  );
  if (caughtDead) {
    console.log(`  ${problems.find((p) => p.includes('planted.dead_key_probe'))}`);
  }
  if (caughtCode) {
    console.log(`  ${problems.find((p) => p.includes('E-NEW-001'))}`);
  }
  process.exit(
    caughtDead && caughtGone && caughtStale && caughtCode && caughtBlind && sparedResolved ? 0 : 1,
  );
}

if (problems.length) {
  for (const p of problems) console.error(p);
  process.exit(1);
}
process.stdout.write(
  `i18n gate OK — ${population.size} keys in the dictionaries, tokens aligned; ` +
    `every key accounted for exactly once: ${classes.static.length} resolved by a static t(), ` +
    `${classes.literal.length} by a key-shaped literal in source, ${classes.template.length} by a ` +
    `template that can build them, ${classes.rule.length} by a ` +
    `registered alert rule, ${classes.pinned.length} pinned dead with a reason, ` +
    `${classes.unprovable.length} unprovable (a whole-namespace template or declaration covers ` +
    `them, named below), ${classes.failed.length} unresolved, ${onlyOne.length} in one dictionary ` +
    `only = ${accounted} of ${population.size}\n`,
);
process.stdout.write(
  `  call sites, not keys: ${templates.length} template-built, ${opaque.length} server-supplied ` +
    `key source(s) declared, ${ruleCount} alert rules carry text both ways, ` +
    `${apiCodes.length} API error codes carry a sentence in both languages\n`,
);
// The blind spots, named and counted rather than left inside a green run: a template that
// builds a key from a whole namespace cannot say which key it produces, so no key under
// that namespace can be proven dead from this tree.
const claims = new Map();
for (const w of wholeNamespace) {
  if (w.file.includes('.test.')) continue;
  claims.set(w.prefix, (claims.get(w.prefix) ?? 0) + 1);
}
// A declared dynamic namespace that is a whole top-level namespace (`nav`, `opening`) is the
// same claim in a different file: it reaches every key under it, so no key under it can be
// proven dead here. Counted with the templates, because the reader's question is the same.
for (const entry of registry) {
  if (!entry.namespace.includes('.'))
    claims.set(entry.namespace, (claims.get(entry.namespace) ?? 0) + 1);
}
if (claims.size) {
  const parts = [...claims]
    .sort((a, b) => a[0].localeCompare(b[0]))
    .map(([ns, n]) => {
      const keys = [...ar.keys()].filter((k) => k.startsWith(ns)).length;
      return `${ns} (${keys} keys, ${n} call site${n === 1 ? '' : 's'})`;
    });
  process.stdout.write(
    `whole-namespace templates, so those keys cannot be proven dead from this tree: ${parts.join(', ')}\n`,
  );
}
if (dead.length) {
  process.stdout.write(
    `dead keys with no declared reason: ${dead.length} (listed above with their line numbers)\n`,
  );
}
