#!/usr/bin/env node
/**
 * A SELECT'S EMPTY OPTION TAKES ITS LABEL FROM A KEY, NOT FROM A LITERAL.
 *
 * THE DEFECT THIS COMES FROM, 2026-12-19: a branch select offered «كل المستخدمين» - the users list's "all"
 * option pasted into a branch select. The key resolved, so check:i18n was green; the string was correct Arabic,
 * so no copy check fired; and the control was populated from the wrong source. A person choosing a branch was
 * told "all users".
 *
 * check:i18n proves a key resolves. Nothing proves it belongs where it is used, because both dictionaries agree
 * about a string that is in the wrong place. This is the first of two steps toward that, and it is the one that
 * can be made precise: every `<option value="">` must take its label from a key, so that the label has a name
 * and that name can be checked against the control it sits in.
 *
 * The second step - the key must be derived from the select's own id - waits until this one is green, because it
 * would fail on the sites that have no key at all.
 *
 * WHAT IT DOES NOT SEE, in its own header: a select whose options come from a mapped array, a label passed as a
 * variable, and an option whose value is not the empty string (a "none" option can carry a sentinel). Those are
 * counted and printed rather than skipped.
 * PROVED TO FIRE, 2026-12-19, on f0ee4984. Planted the exact defect into apps/web/src/app/(app)/inventory/page.tsx:
 *   const __plant_option = <select><option value="">كل المستخدمين</option></select>;
 *
 *   option labels: 16 empty option(s) over 87 file(s) - 15 take a key, 0 take a value from a map, 1 take a literal
 *     NEW     apps/web/src/app/(app)/inventory/page.tsx:2761  const __plant_option = <select><option value="">...
 *   FAIL  1 new literal option label(s); 0 allowed        exit 1
 *
 * The population moved from 15 to 16 and the new one was named with its line, which is the behaviour that matters:
 * a count alone would have said 16 and let a reader assume it was the same 15.
 *
 *
 * THE OTHER ARM: the clean tree prints "option labels: 15 empty option(s) over 87 file(s) - 15 take a key, 0 take a
 * value from a map, 0 take a literal" and "PASS  no new literal option label (0 allowed, 0 new)", exit 0.
 */
import { readFileSync, readdirSync, statSync, existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join, resolve, relative } from 'node:path';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, '../..');
const ALLOW = join(HERE, 'option-labels.allow.json');

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    const st = statSync(p);
    if (st.isDirectory()) {
      if (name === 'node_modules' || name === '.next') continue;
      walk(p, out);
    } else if (name.endsWith('.tsx') && !name.includes('.test.')) out.push(p);
  }
  return out;
}

const files = walk(join(ROOT, 'apps/web/src'));
if (files.length === 0) {
  console.log(
    'FAIL: the walk found no .tsx under apps/web/src - an empty subject set is not a clean tree',
  );
  process.exit(1);
}

const findings = [];
let keyed = 0;
let mapped = 0;
for (const file of files) {
  const rel = relative(ROOT, file);
  const source = readFileSync(file, 'utf8');
  const lines = source.split('\n');
  lines.forEach((line, i) => {
    if (!/<option\s+value=""/.test(line)) return;
    // AN OPTION'S LABEL CAN BE ON THE NEXT LINE. medication-editor.tsx writes the tag and its {t(...)} on two
    // lines, and reading only the tag's own line reported it as a literal - the false positive that would have
    // sent someone to "fix" a site that was already correct.
    const rest =
      line.slice(line.indexOf('<option value=""') + '<option value=""'.length) +
      (lines[i + 1] ?? '');
    if (/\{\s*t\(/.test(rest)) {
      keyed++;
      return;
    }
    if (/\{\s*[A-Za-z_$][\w$]*\s*\}/.test(rest) && !/^\s*>/.test(rest)) {
      mapped++;
      return;
    }
    findings.push({ where: `${rel}:${i + 1}`, text: line.trim().slice(0, 110) });
  });
}

const allowed = existsSync(ALLOW) ? (JSON.parse(readFileSync(ALLOW, 'utf8')).allow ?? []) : [];
const allowedSet = new Set(allowed);
const fresh = findings.filter((f) => !allowedSet.has(f.where));
const stale = allowed.filter((a) => !findings.some((f) => f.where === a));

console.log(
  `option labels: ${keyed + mapped + findings.length} empty option(s) over ${files.length} file(s) - ${keyed} take a key, ${mapped} take a value from a map, ${findings.length} take a literal`,
);
for (const f of findings)
  console.log(`  ${allowedSet.has(f.where) ? 'allowed' : 'NEW    '} ${f.where}  ${f.text}`);
if (stale.length)
  console.log(`  fixed since the allow-list was written, remove: ${stale.join(', ')}`);
console.log(
  fresh.length === 0
    ? `PASS  no new literal option label (${allowed.length} allowed, ${fresh.length} new)`
    : `FAIL  ${fresh.length} new literal option label(s); ${allowed.length} allowed`,
);
process.exit(fresh.length === 0 ? 0 : 1);
