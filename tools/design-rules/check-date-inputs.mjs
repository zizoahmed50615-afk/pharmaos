#!/usr/bin/env node
/**
 * A native `<input type="date">` hands the format of a date to the browser.
 *
 * THE DEFECT THIS EXISTS FOR: on the audit screen in Cairo the two date fields printed
 * `12/19/2026` — month first — four hundred pixels above a sentence the app had written
 * as `13-12-2026`. Two formats, both wrong for Egypt, on one screen. And `03/04/2026` is
 * the fourth of March to the pharmacist and the third of April to the browser, which is
 * a dispensing error waiting for a batch expiry.
 *
 * The app cannot fix a native date input's display: it is the BROWSER's locale. So the
 * rule is the product's own field (`@pharmaos/ui` DateField, DD/MM/YYYY), and this gate
 * is what keeps a screen from reaching for the native one again.
 *
 * THE RATCHET IS THE POINT. Existing screens still carry native date inputs; a gate that
 * demanded zero on day one would be switched off. The count is recorded per file, a NEW
 * one fails the build, and the number may only fall — the commit that converts a field
 * lowers it in the same commit.
 *
 * Usage: node tools/design-rules/check-date-inputs.mjs [--write-ratchet]
 */
import { readdirSync, readFileSync, statSync, writeFileSync, existsSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, '../..');
const SRC = join(REPO, 'apps/web/src');
const RATCHET = join(HERE, 'date-inputs.ratchet.json');

function walk(dir) {
  const out = [];
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) out.push(...walk(path));
    else if (name.endsWith('.tsx') || name.endsWith('.ts')) out.push(path);
  }
  return out;
}

/** A JSX input whose type is the literal "date", on one line or across lines. */
const NATIVE_DATE = /<input\b[^>]*\btype=["']date["']/g;

/**
 * COMMENTS ARE NOT ELEMENTS. The first version matched `<input type="date">` inside the
 * two comments that EXPLAIN why not to use one, so the gate reported 2 native inputs in a
 * tree that has none — a false positive that would have taught the next lane to ignore it.
 * Strip block and line comments first, then count what is left.
 */
const stripComments = (text) => text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');

const found = {};
for (const file of walk(SRC)) {
  const text = stripComments(readFileSync(file, 'utf8'));
  const hits = text.match(NATIVE_DATE);
  if (hits && hits.length) found[file.slice(SRC.length + 1)] = hits.length;
}

const total = Object.values(found).reduce((a, b) => a + b, 0);
const write = process.argv.includes('--write-ratchet');
if (write) {
  writeFileSync(RATCHET, `${JSON.stringify({ total, files: found }, null, 2)}\n`);
  console.log(
    `date-inputs: ratchet written at ${total} native date input(s) in ${Object.keys(found).length} file(s)`,
  );
  process.exit(0);
}

const record = existsSync(RATCHET)
  ? JSON.parse(readFileSync(RATCHET, 'utf8'))
  : { total: 0, files: {} };
const problems = [];
for (const [file, count] of Object.entries(found)) {
  const allowed = record.files[file] ?? 0;
  if (count > allowed) {
    problems.push(`${file}: ${count} native date input(s), ratchet allows ${allowed}`);
  }
}
if (total > (record.total ?? 0) && problems.length === 0) {
  problems.push(`${total} native date input(s) in total, ratchet allows ${record.total}`);
}

console.log(
  `date-inputs: ${total} native <input type="date"> in ${Object.keys(found).length} file(s) ` +
    `(ratchet ${record.total ?? 0}) — every one of them writes a date the browser chose`,
);
for (const problem of problems) console.error(`  NEW: ${problem}`);
if (problems.length) {
  console.error(
    '\nFAIL: use @pharmaos/ui DateField (DD/MM/YYYY), which the app formats, instead of a ' +
      'native date input, which the browser does.',
  );
  process.exit(1);
}
process.exit(0);
