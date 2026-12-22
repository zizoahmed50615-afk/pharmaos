#!/usr/bin/env node
// An enum value must not reach the DOM raw.
//
// WHY THIS EXISTS. Three screens independently rendered a database value into the Arabic UI - an
// invoice badge reading `completed`, a payments table headed `cash`/`card`, a tender line reading
// `cash: 90.00`. Each was fixed on its own page by whoever noticed. The mapping now lives in
// apps/web/src/lib/enums.ts; this check is what makes the next page use it, because a rule nobody
// can fail is a comment.
//
// A RATCHET, NOT A WALL. Thirty-one sites on other screens already render an enum raw. A check that
// starts red teaches everyone to ignore it, so those sites are named in a baseline file, any NEW site
// fails, and the baseline may only shrink - the same shape as the lint ratchet.
//
// WHAT IT FLAGS: a JSX expression that renders a field whose name is an enum column straight from a
// row or a detail object, i.e. `{row.payment_method}`. A call through enumLabel() is a different
// shape, so the mapped form passes without being named here - one right way, and it looks different
// from the wrong way.
//
// USAGE
//   node tools/design-rules/check-enum-in-dom.mjs apps/web/src
//   node tools/design-rules/check-enum-in-dom.mjs apps/web/src --write-baseline
import { existsSync, readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

const args = process.argv.slice(2);
const flag = (name) => args.includes(`--${name}`);
const valueOf = (name, fallback) => {
  const i = args.indexOf(`--${name}`);
  return i === -1 ? fallback : args[i + 1];
};
const ROOT = args.find((a) => !a.startsWith('--') && !/^\d+$/.test(a)) ?? 'apps/web/src';
const BASELINE = valueOf('baseline', 'tools/design-rules/enum-in-dom-baseline.txt');

const FIELDS = ['status', 'method', 'payment_method', 'refund_method', 'entry_type', 'account_status', 'effect'];
const PATTERN = new RegExp(`(?<![=\\w$])\\{\\s*[A-Za-z_$][\\w$]*\\.(${FIELDS.join('|')})\\s*\\}`, 'g');

const files = [];
const walk = (dir) => {
  for (const entry of readdirSync(dir)) {
    const path = join(dir, entry);
    if (statSync(path).isDirectory()) walk(path);
    else if (/\.tsx$/.test(path) && !/\.test\.tsx$/.test(path)) files.push(path);
  }
};
walk(ROOT);

const findings = [];
for (const file of files) {
  const source = readFileSync(file, 'utf8');
  for (const match of source.matchAll(PATTERN)) {
    const line = source.slice(0, match.index).split('\n').length;
    findings.push({ file, line, expr: match[0].replace(/\s+/g, '') });
  }
}

const key = (f) => `${f.file}:${f.expr}`;
const known = existsSync(BASELINE)
  ? new Set(readFileSync(BASELINE, 'utf8').split('\n').map((l) => l.trim()).filter(Boolean))
  : new Set();
const fresh = findings.filter((f) => !known.has(key(f)));

if (flag('write-baseline')) {
  const lines = [...new Set(findings.map(key))].sort();
  writeFileSync(BASELINE, `${lines.join('\n')}\n`);
  console.log(`check-enum-in-dom: wrote ${lines.length} baseline site(s) to ${BASELINE}`);
  process.exit(0);
}

if (fresh.length > 0) {
  console.error('check-enum-in-dom: an enum value reaches the DOM without a word:');
  for (const f of fresh) console.error(`  ${f.file}:${f.line}  ${f.expr}`);
  console.error(`\n${fresh.length} new site(s); ${findings.length - fresh.length} already baselined.`);
  console.error("Map it through enumLabel() from '@/lib/enums'.");
  process.exit(1);
}

console.log(
  `check-enum-in-dom: ${files.length} screen file(s), ${findings.length} baselined site(s), no new raw enum`,
);
