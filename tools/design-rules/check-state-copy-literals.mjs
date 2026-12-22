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

// A PIN IS A LITERAL THE HARNESS WILL COMPARE TO WHAT THE SCREEN RENDERS. That is a fact about the
// descriptor's kind, not about the shape of the line, and this gate used to have no way to ask it: it
// counted every 8+ character literal that equalled a dictionary value, so a permission group id called
// "notifications" and an aria-label selector built out of a whole sentence counted as pinned copy.
//
// The first attempt at this asked the line instead - a literal is a pin when its own line compares it -
// and it was measured and rejected before it shipped: whole sentences fell from 201 to 93 against 192
// recorded, because a `pattern:` value is asserted by the harness on a line of its own with no
// comparison on it, and 99 real pins would have gone quiet. A quieter gate is the defect this gate
// exists to catch, so the rule now reads the position, in this order:
//
//   1. SELECTOR  the literal is handed to something that looks an element up, or it is written in a
//                selector syntax itself (querySelector, getByLabel, [aria-label=, css=, type=, text=).
//                A selector is not copy: it finds a control, it is not compared to what is drawn.
//   2. ID        a bare token - no whitespace, ASCII only - is a key or an identifier, never a
//                sentence. Product copy that happens to be one ASCII word is not pinned here; the
//                dictionary's Arabic sentences are the population this gate exists for.
//   3. PIN       everything else that equals or sits inside a dictionary sentence.
//
// A literal that lands in none of them is counted as neither, and the three counts still add up to
// the file's literals, so nothing is dropped silently.
const SELECTOR_CALL = /(querySelector|querySelectorAll|getByLabel|getByRole|getByText|locator|elementFromPoint)\s*\([^)]*$/;
const SELECTOR_SYNTAX = /\[aria-|aria-label=|css=|type=input|type=select|select=|text=\S|data-tab=|data-testid=/;
const IDENTIFIER = /^[\x20-\x7E]+$/;

function literalsIn(file) {
  const text = readFileSync(file, 'utf8');
  const out = [];
  for (const m of text.matchAll(/(['"`])((?:[^'"`\\\n]|\\.)*)\1/g)) {
    const value = m[2].replace(/\\'/g, "'").replace(/\\"/g, '"').trim();
    if (value.length < 8) continue;
    const lineStart = text.lastIndexOf('\n', m.index) + 1;
    const lineEnd = text.indexOf('\n', m.index);
    const before = text.slice(lineStart, m.index);
    const line = text.slice(lineStart, lineEnd === -1 ? text.length : lineEnd);
    let kind = 'pin';
    if (SELECTOR_CALL.test(before) || SELECTOR_SYNTAX.test(value) || SELECTOR_SYNTAX.test(line)) kind = 'selector';
    else if (IDENTIFIER.test(value) && !/\s/.test(value)) kind = 'id';
    out.push({ value, kind, line: line.trim().slice(0, 120) });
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
    for (const entry of literalsIn(file)) {
      const literal = entry.value;
      literals += 1;
      if (entry.kind !== 'pin') {
        // A selector or an identifier: it is not compared to what the screen renders, so it cannot go
        // red on a copy change. Counted as neither and, with --kinds, printed with the class it landed in.
        if (flag('--kinds')) console.log(`  ${entry.kind}\t${file.slice(ROOT.length + 1)}\t${literal.slice(0, 70)}`);
        neither += 1;
        continue;
      }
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
  // THE FLOOR BELONGS TO THE TREE, NOT TO A FIXTURE. It was applied to every directory, so --plant -
  // which writes one file into a temporary directory to prove the gate catches a pin - hit the floor and
  // exited 78 instead of running. The self-test had not run since the floor landed: a guard that stops the
  // instrument's own proof is worse than the silence it was added for.
  const FLOOR = 15;
  if (directory === STATES && (files.length === 0 || files.length < FLOOR)) {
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

  // RE-RECORDING IS A REVIEWED ACT, NOT A FLAG THAT MAKES RED GO AWAY. --record writes the measured map
  // and prints every pin it adds, so a re-record after a change of population (the kind rule below) leaves
  // a list in the transcript instead of a number that moved. A run without it never writes.
  if (flag('--record')) {
    const map = (m) => Object.fromEntries([...m.entries()].sort(([a], [b]) => a.localeCompare(b)));
    writeFileSync(
      ratchetPath,
      `${JSON.stringify({ measured_at: new Date().toISOString().slice(0, 10), whole: map(measuredWhole), fragments: map(measuredFrag) }, null, 2)}\n`,
    );
    console.log(
      `RECORDED  ${total(measuredWhole)} whole sentence(s), ${total(measuredFrag)} fragment(s) - ` +
        `${whole.added.length} added, ${whole.removed.length} gone, ${frag.added.length} fragment(s) added, ${frag.removed.length} gone`,
    );
    if (whole.added.length || frag.added.length) show(whole.added.concat(frag.added), 'new', 40);
    return 0;
  }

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