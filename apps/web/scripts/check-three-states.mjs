#!/usr/bin/env node
// A DATA SURFACE HAS THREE STATES, NOT TWO: loading, FAILED, and empty.
//
// Two defects on 2026-12-19 are the same defect. The home screen rendered a failed read as its normal
// healthy state, and the reports branch lookup renders a 500 as «لا يوجد فرع، أنشئ واحداً» - it tells a
// pharmacy it has no branches and offers to create one, over a database that did not answer. That is how a
// duplicate branch gets created. A failed read is a fact about the REQUEST; "there is nothing" is a claim
// about the DATA, and a surface that says the second when the first happened is lying about the network.
//
// WHAT THIS ASSERTS, and it is deliberately static: a file that fetches and shows an empty state must also
// have a failed state, and the two must not be the same expression. A surface with no failed state fails
// here. Where the copy is a t() key, the keys are compared; where it is a literal, the literals are.
//
// WHAT IT CANNOT SEE, named so nobody reads more into a green than it earned: a failed state that exists in
// the component but is never reached (an `isError` branch behind a condition that is always false), a
// surface that fetches in a hook and renders in a child this file does not connect, and a surface that
// catches the error itself and shows the empty copy with different words. It is a static sweep: it can say
// the branch is written, not that it renders.
//
// Usage: node scripts/check-three-states.mjs [--ratchet <file>]
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, '..', 'src');
const argv = process.argv.slice(2);
const at = (flag, fallback) => {
  const i = argv.indexOf(flag);
  return i === -1 ? fallback : argv[i + 1];
};
const RATCHET = at('--ratchet', join(HERE, '..', 'harness', 'three-states.ratchet.json'));

const walk = (dir) =>
  readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? walk(path) : [path];
  });

const FETCHES = /useQuery\(|useInfiniteQuery\(|apiFetch</;
const ERROR_BRANCH = /\bisError\b|\berrorText\b|\bonError\b|\berror\s*&&|\bcatch\s*\(|\.isError\b/;
// THE EMPTY STATE IS A RENDERED SENTENCE, not any `.length ?` in the file. The first version of this
// sweep counted every ternary on a length and flagged the API client and an icon rail - an instrument
// reading a property the product does not use, which is the class this programme has spent the night
// finding. What a reader sees is a copy string, so that is what is looked for.
// AND NOT `\bnone\b`, which matched `fill="none"` and `outline-none` and flagged three components that
// have no data surface at all. The second version of this sweep produced three false findings from one
// regex, which is the same defect it exists to catch, one level up.
const EMPTY_BRANCH = /\bisEmpty\b|\bemptyText\b|\bempty[A-Z]\w*|\bnothing_missing\b|لا يوجد/;
const PAIRS = /emptyText=\{([^}]+)\}[\s\S]{0,400}?errorText=\{([^}]+)\}/g;

// THE SENTENCE, NOT THE KEY. Two different keys can carry the same words - «لا يوجد فرع» as the empty copy
// and as the error copy is the reports defect exactly - so the comparison is made on the Arabic string the
// dictionary resolves the key to, not on the key name.
const DICTIONARY = readFileSync(join(HERE, '..', 'src', 'lib', 'i18n.ts'), 'utf8');
const arabic = new Map();
for (const m of DICTIONARY.matchAll(/'([a-zA-Z0-9_.]+)':\s*'([^']*)'/g)) {
  if (!arabic.has(m[1])) arabic.set(m[1], m[2]);
}
const resolveCopy = (expression) => {
  const key = /t\(\s*'([^']+)'/.exec(expression)?.[1];
  if (key) return (arabic.get(key) ?? key).replace(/\s+/g, ' ').trim();
  const literal = /^['"]([^'"]+)['"]$/.exec(expression.trim())?.[1];
  return (literal ?? expression).replace(/\s+/g, ' ').trim();
};

const problems = [];
const noFailed = [];
const unhandledQueries = [];
const noEmpty = [];
let fetching = 0;

// SURFACES RENDER, so the population is .tsx that is not a test. A hook in a .ts file fetches, but the
// failed and empty copies are written where they are shown; the API client is not a surface at all.
const SCANNED = walk(ROOT).filter((p) => p.endsWith('.tsx') && !p.includes('.test.'));
if (SCANNED.length === 0) {
  console.log(`FAIL: the walk found no .tsx page under ${ROOT} - a glob that stopped matching is not a clean tree`);
  process.exit(1);
}
for (const file of SCANNED) {
  const text = readFileSync(file, 'utf8');
  if (!FETCHES.test(text)) continue;
  fetching += 1;
  const rel = relative(join(ROOT, '..'), file);
  const hasError = ERROR_BRANCH.test(text);
  const hasEmpty = EMPTY_BRANCH.test(text);

  // 1. An empty state with no failed state is the defect: the surface can only say "nothing here".
  if (hasEmpty && !hasError) noFailed.push(rel);
  // 2. Neither branch: reported separately, because a badge or a count legitimately shows nothing.
  if (!hasEmpty && !hasError) noEmpty.push(rel);

  // 3. PER QUERY: every query the file binds must have its own failure branch. A file-level `isError`
  // somewhere does not cover the query whose failure falls through to the empty copy - that is the reports
  // branch lookup exactly: `return <p>{t('inventory.no_branch')}</p>` when the list is empty, with the
  // branch query's failure indistinguishable from an empty list.
  for (const q of text.matchAll(/const\s+(\w+)\s*=\s*use(?:Query|Queries|InfiniteQuery)\s*\(/g)) {
    const name = q[1];
    const handled = new RegExp(`\\b${name}\\.(isError|error)\\b`).test(text);
    if (!handled) unhandledQueries.push(`${rel}: ${name}`);
  }

  // 4. The two states must not share their primary sentence.
  for (const m of text.matchAll(PAIRS)) {
    const empty = resolveCopy(m[1]);
    const error = resolveCopy(m[2]);
    if (empty && empty === error) {
      problems.push(`${rel}: the failed state says «${error}», which is the empty copy`);
    }
  }
}

console.log(`three-states: ${fetching} file(s) fetch data`);
if (problems.length) {
  console.error(`\n${problems.length} surface(s) show the empty copy for a failed read:`);
  for (const p of problems) console.error(`  ${p}`);
}
if (noFailed.length) {
  console.error(
    `\n${noFailed.length} surface(s) have an empty state and NO failed state - the empty copy is all they can say:`,
  );
  for (const p of noFailed) console.error(`  ${p}`);
}
if (noEmpty.length) {
  console.log(`\n${noEmpty.length} file(s) fetch and show neither an empty nor a failed state (named, not counted as a pass):`);
  for (const p of noEmpty) console.log(`  ${p}`);
}

if (unhandledQueries.length) {
  console.error(
    `\n${unhandledQueries.length} query(ies) with no failure branch of their own - a failure here renders as whatever the empty case does:`,
  );
  for (const q of unhandledQueries) console.error(`  ${q}`);
}

const total = problems.length + noFailed.length + unhandledQueries.length;
let ratchet;
try {
  ratchet = JSON.parse(readFileSync(RATCHET, 'utf8'));
} catch (error) {
  console.error(`\nthree-states: no ratchet at ${RATCHET} (${error.message}). A count with nothing to compare it against is a number, not a gate.`);
  process.exit(2);
}
if (!ratchet.measured_at_commit) {
  console.error('\nthree-states: the ratchet names no measured_at_commit.');
  process.exit(2);
}
if (total > ratchet.max) {
  console.error(`\nthree-states: ${total} surface(s) with no distinct failed state, the ratchet allows ${ratchet.max} (measured at ${ratchet.measured_at_commit.slice(0, 8)}).`);
  process.exit(1);
}
if (total < ratchet.max) {
  console.error(`\nthree-states: ${total} surface(s), the ratchet still allows ${ratchet.max} - lower it to ${total} in this commit.`);
  process.exit(1);
}
console.log(`\nthree-states: ${total} surface(s), equal to the ratchet measured at ${ratchet.measured_at_commit.slice(0, 8)} - it may only go down.`);
