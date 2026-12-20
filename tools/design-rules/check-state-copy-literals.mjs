#!/usr/bin/env node
/**
 * A STATE ASSERTS STRUCTURE; THE SCORER ASSERTS COPY. A LITERAL THE PRODUCT ALSO OWNS PINS THE WRONG THING.
 *
 * THE DEFECT THIS WAS WRITTEN FROM, 2026-12-20: the roles lane's `R1manager` went RED because it asserted
 * the old words of a redundant-grant label - so the state failed precisely when the sentence became true,
 * and the only way to get it green was to revert the improvement. That is the fourth face of the
 * fixture-literal family tonight (the shortages `== 1`, the roles `rows.length === 3`, the about
 * `14/08/2027`), and it is the nastiest, because it teaches a lane to undo a fix.
 *
 * WHAT A STATE SHOULD DO INSTEAD: assert that a row carries a label, that two rows carry different labels,
 * that a count includes what it should - and read the wording from the dictionary at run time rather than
 * embedding it. Then a copy improvement cannot break a state, and a state cannot go green on wrong copy
 * either, because it never claimed anything about the copy.
 *
 * SO THIS CHECKS ONE MECHANICAL THING: a string literal in a harness state file that is ALSO a value in the
 * product's dictionary. A literal the product owns is always the wrong thing to pin - if the sentence
 * changes, the state breaks; if the sentence is wrong, the state agrees with it.
 *
 * WHAT IT DOES NOT CHECK: whether a literal that is NOT in the dictionary is a copy decision or a test id
 * (it cannot tell), whether an assertion reads the dictionary correctly, or anything about the rendered
 * pixels. It is a "this looks like product copy" check, not a translation check.
 *
 * USAGE
 *   node tools/design-rules/check-state-copy-literals.mjs
 *   node tools/design-rules/check-state-copy-literals.mjs --inventory
 *   node tools/design-rules/check-state-copy-literals.mjs --plant
 */

import { execFileSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, '../..');
const STATES = join(ROOT, 'apps/web/harness/states');
const DICT = join(ROOT, 'apps/web/src/lib/i18n.ts');

const argv = process.argv.slice(2);
const flag = (name) => argv.includes(name);

function dictionaryValues(path = DICT) {
  const text = readFileSync(path, 'utf8');
  const values = new Map();
  // 'key': 'value'  and  'key': "value"  - the dictionary's own shape, one entry per line.
  for (const m of text.matchAll(/'([^']*\.[^']*)':\s*'((?:[^'\\]|\\.)*)'/g)) {
    const value = m[2].replace(/\\'/g, "'");
    if (value.trim().length >= 8 && !value.includes('{')) values.set(value.trim(), m[1]);
  }
  for (const m of text.matchAll(/'([^']*\.[^']*)':\s*"((?:[^"\\]|\\.)*)"/g)) {
    const value = m[2];
    if (value.trim().length >= 8 && !value.includes('{')) values.set(value.trim(), m[1]);
  }
  return values;
}

function literalsIn(file) {
  const text = readFileSync(file, 'utf8');
  const out = [];
  for (const m of text.matchAll(/(['"`])((?:[^'"`\\\n]|\\.)*)\1/g)) {
    const value = m[2].replace(/\\'/g, "'").replace(/\\"/g, '"');
    if (value.trim().length >= 8) out.push(value.trim());
  }
  return out;
}

function check(directory = STATES, dictPath = DICT) {
  const values = dictionaryValues(dictPath);
  const files = readdirSync(directory)
    .filter((f) => f.endsWith('.mjs'))
    .map((f) => join(directory, f));
  const findings = [];
  const fragments = [];
  let literals = 0;
  let neither = 0;
  for (const file of files) {
    for (const literal of literalsIn(file)) {
      literals += 1;
      if (values.has(literal)) {
        findings.push({ file: file.slice(ROOT.length + 1), literal, key: values.get(literal) });
        continue;
      }
      // A FRAGMENT OF A DICTIONARY SENTENCE GOES RED ON THE NEXT COPY CHANGE EXACTLY LIKE THE WHOLE ONE DOES.
      // The admin lane's setup assertions pinned «لم يكتمل الاستيراد», «أعد المحاولة», «حفظ الاسم» - real
      // product words, none of them a whole entry - and this gate passed over all three with none added. A
      // gate whose population is narrower than its name is the defect it exists to catch, sitting inside it.
      const owner = [...values.keys()].find((value) => value.includes(literal));
      if (owner) fragments.push({ file: file.slice(ROOT.length + 1), literal, owner: values.get(owner) });
      else neither += 1;
    }
  }
  // A WALK THAT FINDS NOTHING MUST NOT REPORT A CLEAN TREE. An empty directory means the scan did not reach
  // the code - a moved path, a wrong root, a checkout without the app - and a zero here would be the most
  // reassuring number in the register. The floor is the count on the commit this gate landed on, minus room
  // for a real deletion; below it the gate refuses rather than passes.
  const FLOOR = 15;
  if (files.length === 0 || files.length < FLOOR) {
    console.error(
      `state copy literals: ${files.length} module(s) under ${directory}, floor is ${FLOOR} - refusing to report a clean tree, because a walk that finds nothing is a scan that did not reach the code`,
    );
    process.exit(78);
  }
  return { files: files.length, literals, findings, fragments, neither };
}

function plant() {
  // A REAL FIXTURE: a states file that pins a sentence the dictionary owns. The dictionary is the real one,
  // because a planted dictionary would prove the comparison and not the instrument.
  const dir = mkdtempSync(join(tmpdir(), 'state-copy-literals-'));
  try {
    const real = check();
    const sample = real.findings[0]?.literal ?? dictionaryValues().keys().next().value;
    writeFileSync(
      join(dir, 'planted.mjs'),
      `export const s = { assert: (t) => t === '${String(sample).replace(/'/g, "\\'")}' };\n`,
    );
    const planted = check(dir);
    const caught = planted.findings.length === 1;
    console.log(
      `${caught ? 'SELF-TEST PASS' : 'SELF-TEST FAIL'}  a state pinning a dictionary sentence is ` +
        `${caught ? 'caught' : 'NOT caught'} (${planted.findings[0]?.key ?? 'no key'})`,
    );
    return caught ? 0 : 1;
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

function main() {
  if (flag('--plant')) return plant();

  let result;
  try {
    result = check();
  } catch (error) {
    console.error(`COULD NOT RUN  ${String(error.message).split('\n')[0]}`);
    return 2;
  }
  if (!result.files) {
    console.error(`REFUSING  no state file under ${STATES} - an empty subject set is not a clean tree.`);
    return 2;
  }

  if (flag('--inventory')) {
    for (const f of result.findings) console.log(`${f.file}  ${f.key}  ${f.literal}`);
  }
  for (const f of result.findings.slice(0, 12)) {
    console.error(`✖ ${f.file} pins "${f.literal.slice(0, 60)}" - the dictionary's ${f.key}`);
  }
  if (result.findings.length > 12) console.error(`  ... and ${result.findings.length - 12} more`);

  // A RATCHET, BECAUSE 245 SENTENCES ARE ALREADY PINNED ACROSS 18 FILES and a gate that starts red by
  // 245 is a gate nobody can use. The number recorded is today's population; it may only fall, and a run
  // that measures fewer fails as STALE so the record is lowered in the same commit. A new pin is a red.
  const ratchetPath = join(HERE, 'state-copy-literals.ratchet.json');
  let allowed = 0;
  let allowedFragments = 0;
  try {
    const record = JSON.parse(readFileSync(ratchetPath, 'utf8'));
    allowed = record.count ?? 0;
    allowedFragments = record.fragments ?? 0;
  } catch {
    console.error(`COULD NOT RUN  ${ratchetPath} is missing, so there is no recorded population`);
    return 2;
  }
  // A GATE THAT REPORTS ITS OWN COVERAGE IS A GATE WHOSE SILENCE CAN BE TRUSTED. The ratchet covers whole
  // dictionary sentences; a FRAGMENT of one goes red on the next copy change exactly like the whole sentence,
  // and this line used to say nothing about them - so a lane that pinned «أعد المحاولة» got PASS and believed
  // it. The fragments are counted and printed beside the whole ones, and the neither count is the remainder:
  // those are the literals that are neither product words nor fragments of them, which is where a real
  // assertion lives.
  console.log(
    `state copy: ${result.files} state file(s), ${result.literals} literal(s) of 8+ characters: ` +
      `${result.findings.length} whole sentences the product owns (${allowed} recorded), ` +
      `${result.fragments.length} fragment(s) of one, ${result.neither} neither`,
  );
  for (const f of result.fragments.slice(0, 8)) {
    console.error(`· ${f.file} pins the fragment "${f.literal.slice(0, 50)}" of ${f.owner}`);
  }
  if (result.fragments.length > 8) console.error(`  ... and ${result.fragments.length - 8} more fragment(s)`);
  if (result.findings.length > allowed) {
    console.error(
      `FAIL  ${result.findings.length - allowed} new pin(s) of a sentence the product owns. A state that pins`,
    );
    console.error('      a dictionary sentence goes red when the sentence improves. Assert the structure and');
    console.error('      read the wording from the dictionary at run time.');
    return 1;
  }
  if (result.findings.length < allowed) {
    console.error(`STALE  ${result.findings.length} measured, ${allowed} recorded - lower the record in this commit`);
    return 3;
  }
  // FRAGMENTS ARE RECORDED THE SAME WAY, for the same reason: 99 of them already exist and a gate that
  // starts 99 red is a gate somebody deletes. A NEW fragment pin is a red, and a run that measures fewer is
  // STALE so the record is lowered in the same commit.
  if (result.fragments.length > allowedFragments) {
    console.error(
      `FAIL  ${result.fragments.length - allowedFragments} new pin(s) of a FRAGMENT of a dictionary sentence. ` +
        'A fragment goes red on the next copy change exactly like the whole sentence: assert the structure and read the wording from the dictionary at run time.',
    );
    return 1;
  }
  if (result.fragments.length < allowedFragments) {
    console.error(
      `STALE  ${result.fragments.length} fragment(s) measured, ${allowedFragments} recorded - lower the record in this commit`,
    );
    return 3;
  }
  console.log(
    `PASS  no new state pins a sentence the product owns (${allowed} recorded, none added; ${allowedFragments} fragment(s) recorded, none added)`,
  );
  return 0;
}

process.exit(main());
