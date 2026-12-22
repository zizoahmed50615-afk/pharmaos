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

import { mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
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
      if (owner)
        fragments.push({ file: file.slice(ROOT.length + 1), literal, owner: values.get(owner) });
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
    console.error(
      `REFUSING  no state file under ${STATES} - an empty subject set is not a clean tree.`,
    );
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
  // A MAP, NOT A COUNT. The record used to be two numbers, `count` and `fragments`, and the gate
  // subtracted one from the other and printed the difference as "N new pin(s)". On 22 Dec that
  // produced a number nobody could reconcile: 130 fragments measured against 99 recorded was
  // reported as 31 new pins, while the pins themselves - compared by file, owner and literal
  // between the recording commit and the tree - were 32 added and 6 gone. A total cannot tell a new
  // pin from an old one, and it moves for reasons that are not pins: one pin that appears three
  // times, removed, and two new pins added, is a total that falls by one while two pins arrived.
  //
  // So the record is the pins, each with how many times it appears, and the sum of the map is the
  // total by construction: the printed numbers cannot disagree with the list again. A pin whose
  // count rose is a red; a pin whose count fell is STALE, and the record is lowered in the same
  // commit.
  const keyOf = (f) => `${f.file}|${f.owner ?? f.key}|${f.literal}`;
  const tally = (list) => {
    const m = new Map();
    for (const f of list) {
      const k = keyOf(f);
      m.set(k, (m.get(k) ?? 0) + 1);
    }
    return m;
  };
  const total = (m) => [...m.values()].reduce((a, b) => a + b, 0);
  let recordedWhole;
  let recordedFrag;
  try {
    const record = JSON.parse(readFileSync(ratchetPath, 'utf8'));
    if (!record.whole || typeof record.whole !== 'object' || !record.fragments || typeof record.fragments !== 'object') {
      console.error(
        `COULD NOT RUN  ${ratchetPath} carries counts, not pins. A total cannot name a new pin; record the map.`,
      );
      return 2;
    }
    recordedWhole = new Map(Object.entries(record.whole));
    recordedFrag = new Map(Object.entries(record.fragments));
  } catch {
    console.error(`COULD NOT RUN  ${ratchetPath} is missing, so there is no recorded population`);
    return 2;
  }

  const measuredWhole = tally(result.findings);
  const measuredFrag = tally(result.fragments);
  const compare = (measured, recorded) => {
    const added = [];
    const removed = [];
    for (const [k, n] of measured) {
      const r = recorded.get(k) ?? 0;
      if (n > r) added.push({ key: k, measured: n, recorded: r });
    }
    for (const [k, r] of recorded) {
      const n = measured.get(k) ?? 0;
      if (n < r) removed.push({ key: k, measured: n, recorded: r });
    }
    return { added, removed };
  };
  const whole = compare(measuredWhole, recordedWhole);
  const frag = compare(measuredFrag, recordedFrag);

  // A GATE THAT REPORTS ITS OWN COVERAGE IS A GATE WHOSE SILENCE CAN BE TRUSTED, and the fragment
  // population is reported beside the whole one for the reason it always was: a lane that pinned
  // «أعد المحاولة» got PASS and believed it.
  console.log(
    `state copy: ${result.files} state file(s), ${result.literals} literal(s) of 8+ characters: ` +
      `${total(measuredWhole)} whole sentence(s) the product owns (${total(recordedWhole)} recorded), ` +
      `${total(measuredFrag)} fragment(s) of one (${total(recordedFrag)} recorded), ${result.neither} neither`,
  );
  const show = (list, what, limit) => {
    for (const e of list.slice(0, limit)) {
      const [file, owner, literal] = e.key.split('|');
      console.error(
        `  ${what} ${file} ${owner ? `pins "${literal.slice(0, 50)}" of ${owner}` : ''}`.trim() +
          (e.recorded ? ` (${e.measured} now, ${e.recorded} recorded)` : ''),
      );
    }
    if (list.length > limit) console.error(`  ... and ${list.length - limit} more`);
  };
  if (whole.added.length) {
    console.error(
      `FAIL  ${whole.added.length} new pin(s) of a sentence the product owns. A state that pins a`,
    );
    console.error(
      '      dictionary sentence goes red when the sentence improves. Assert the structure and read',
    );
    console.error('      the wording from the dictionary at run time.');
    show(whole.added, 'new', 12);
    return 1;
  }
  if (frag.added.length) {
    console.error(
      `FAIL  ${frag.added.length} new pin(s) of a FRAGMENT of a dictionary sentence. A fragment goes`,
    );
    console.error(
      '      red on the next copy change exactly like the whole sentence: assert the structure and',
    );
    console.error('      read the wording from the dictionary at run time.');
    show(frag.added, 'new', 12);
    return 1;
  }
  if (whole.removed.length || frag.removed.length) {
    if (whole.removed.length) show(whole.removed, 'gone', 12);
    if (frag.removed.length) show(frag.removed, 'gone', 12);
    console.error(
      `STALE  ${whole.removed.length + frag.removed.length} recorded pin(s) are gone - lower the record in this commit`,
    );
    return 3;
  }
  console.log(
    `PASS  no new state pins a sentence the product owns (${total(recordedWhole)} whole, ${total(recordedFrag)} fragment(s) recorded, none added)`,
  );
  return 0;
}

process.exit(main());