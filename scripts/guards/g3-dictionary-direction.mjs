#!/usr/bin/env node
/**
 * G3 - dictionary direction.
 *
 * A translated product fails quietly in two directions: an Arabic entry that
 * still holds the English string (the translator never got to it, or a merge
 * took the wrong side), and an English entry that holds Arabic (the copy was
 * pasted into the wrong locale). Both render, both look like text, both are
 * wrong.
 *
 * Three findings, on entries that carry real copy (a value that is only a
 * placeholder or a dash is not copy and is not checked):
 *   identical   the ar value and the en value are the same string
 *   no-arabic   the ar value has letters and none of them are Arabic
 *   arabic-in-en the en value contains Arabic
 *
 * The pass line prints how many keys were checked, so a dictionary that shrank
 * to three entries is visible instead of green.
 */
import { finish, findDictionaries, collectFiles, parseArgs, usage } from './lib/cli.mjs';
import { judge, loadJudgement } from './lib/gate.mjs';
import { ARABIC_LETTER, hasLetters, proseOf } from './lib/scan.mjs';

const ID = 'G3';
const TITLE = 'dictionary direction';

const { paths, options } = parseArgs(process.argv.slice(2));
if (options.help) {
  process.stdout.write(
    `${usage(
      ID,
      TITLE,
      '\nChecks ar/en pairs: identical values, Arabic entries with no Arabic, English entries with Arabic.',
    )}\n`,
  );
  process.exit(0);
}

const { allowlist, ratchet, problems } = loadJudgement(options);
if (problems.length) {
  for (const problem of problems) process.stderr.write(`${problem}\n`);
  process.exit(1);
}

const files = collectFiles(paths.length ? paths : [options.root]);
const dictionaries = findDictionaries(files, options.dicts);

const findings = [];
const population = {
  dictionaries: dictionaries.length,
  'ar keys': 0,
  'en keys': 0,
  pairs: 0,
};
let formatOnly = 0;

if (dictionaries.length === 0) {
  findings.push({
    file: paths[0] ?? options.root,
    line: 1,
    subject: 'dictionary',
    value: '',
    message: 'no i18n dictionary found among the inputs - pass --dict PATH',
    detail: 'nothing was checked, so this is not a pass',
  });
}

for (const dictionary of dictionaries) {
  const ar = dictionary.blocks.find((block) => block.locale === 'ar');
  const en = dictionary.blocks.find((block) => block.locale === 'en');
  if (!ar) continue;
  if (en)
    population['en keys'] += en.entries.filter((entry) => hasLetters(proseOf(entry.value))).length;

  const english = new Map((en?.entries ?? []).map((entry) => [entry.key, entry]));

  for (const entry of ar.entries) {
    const prose = proseOf(entry.value);
    if (!hasLetters(prose)) {
      formatOnly += 1;
      continue;
    }
    population['ar keys'] += 1;
    const counterpart = english.get(entry.key);
    if (counterpart) population.pairs += 1;

    if (!ARABIC_LETTER.test(prose)) {
      findings.push({
        file: dictionary.rel,
        line: entry.line,
        subject: entry.key,
        value: entry.value,
        message: 'Arabic entry contains no Arabic',
        detail: `key="${entry.key}" value="${entry.value}"`,
      });
    }

    if (counterpart && entry.value.trim() === counterpart.value.trim()) {
      findings.push({
        file: dictionary.rel,
        line: entry.line,
        subject: entry.key,
        value: entry.value,
        message: 'Arabic entry is identical to the English entry',
        detail: `key="${entry.key}" value="${entry.value}"`,
      });
    }
  }

  for (const entry of en?.entries ?? []) {
    if (!ARABIC_LETTER.test(entry.value)) continue;
    findings.push({
      file: dictionary.rel,
      line: entry.line,
      subject: entry.key,
      value: entry.value,
      message: 'English entry contains Arabic',
      detail: `key="${entry.key}" value="${entry.value}"`,
    });
  }
}

const verdict = judge({ id: ID, findings, allowlist, ratchet, options });
finish({
  id: ID,
  title: TITLE,
  ...verdict,
  population,
  options,
  extraLines: [
    `format-only values skipped as non-copy: ${formatOnly}`,
    ...(dictionaries.length ? [] : ['no dictionary parsed - the direction rule checked nothing']),
    ...(allowlist.missing ? [`allowlist not found at ${allowlist.path} (nothing skipped)`] : []),
    ...(ratchet.missing ? [`ratchet not found at ${ratchet.path} (nothing pinned)`] : []),
  ],
});
