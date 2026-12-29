#!/usr/bin/env node
/**
 * G1 - wrong script for the field.
 *
 * The hard part is knowing which field is supposed to be in which script. This
 * gate derives that from the structure, never from the string:
 *
 *   - an i18n key's `ar` entry is Arabic-facing by definition, its `en` entry
 *     is English-facing;
 *   - a seed column named `*_ar` is Arabic-facing, `*_en` is English-facing
 *     (both the `INSERT INTO t (cols) VALUES` shape and the
 *     `FROM (VALUES ...) AS v(cols)` shape packages/db/seeds uses).
 *
 * Two severities, because they are not the same defect:
 *   FAIL  an Arabic-facing field with no Arabic at all. This is the mojibake /
 *         escaped-value class: the value is not the text anyone meant.
 *   NOTE  Arabic copy that also carries Latin (brand, unit, code, file name).
 *         Counted and printed, not fatal - crying wolf here is how a gate gets
 *         ignored. --strict promotes it to a failure.
 */
import { collectFiles, finish, findDictionaries, findSeeds, parseArgs, usage } from './lib/cli.mjs';
import { judge, loadJudgement } from './lib/gate.mjs';
import { ARABIC_LETTER, hasLetters, parseCsv, proseOf, sqlValueTuples } from './lib/scan.mjs';

const ID = 'G1';
const TITLE = 'wrong script for the field';

const { paths, options } = parseArgs(process.argv.slice(2));
if (options.help) {
  process.stdout.write(
    `${usage(
      ID,
      TITLE,
      '  --strict          Arabic copy carrying Latin becomes a failure\n\nFails: an Arabic-facing field with no Arabic, or an English-facing field with Arabic.',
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
const seeds = findSeeds(files, options.seeds);

const findings = [];
const population = {
  dictionaries: dictionaries.length,
  'ar keys': 0,
  'en keys': 0,
  'seed rows': 0,
  'seed values': 0,
};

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
  for (const block of dictionary.blocks) {
    for (const entry of block.entries) {
      const prose = proseOf(entry.value);
      if (!hasLetters(prose)) continue; // format-only: '{what}: {count}', a lone dash
      if (block.locale === 'ar') {
        population['ar keys'] += 1;
        if (!ARABIC_LETTER.test(prose)) {
          findings.push({
            file: dictionary.rel,
            line: entry.line,
            subject: entry.key,
            value: entry.value,
            severity: 'fail',
            message: 'Arabic-facing key with no Arabic in its value',
            detail: `key="${entry.key}" value="${entry.value}"`,
          });
          continue;
        }
        const latin = prose.match(/[A-Za-z][A-Za-z0-9._-]*/g) ?? [];
        if (latin.length) {
          findings.push({
            file: dictionary.rel,
            line: entry.line,
            subject: entry.key,
            value: entry.value,
            severity: 'note',
            message: `Arabic copy also carries Latin: ${[...new Set(latin)].join(', ')}`,
            detail: `key="${entry.key}"`,
          });
        }
      } else {
        population['en keys'] += 1;
        if (ARABIC_LETTER.test(entry.value)) {
          findings.push({
            file: dictionary.rel,
            line: entry.line,
            subject: entry.key,
            value: entry.value,
            severity: 'fail',
            message: 'English-facing key with Arabic in its value',
            detail: `key="${entry.key}" value="${entry.value}"`,
          });
        }
      }
    }
  }
}

for (const seed of seeds) {
  if (/\.csv$/i.test(seed.rel)) {
    const { rows, rowLines } = parseCsv(seed.text);
    if (rows.length === 0) continue;
    const header = rows[0].map((name) => name.trim());
    const arabicColumns = header
      .map((name, index) => ({ name, index }))
      .filter((column) => /_ar$/i.test(column.name));
    const englishColumns = header
      .map((name, index) => ({ name, index }))
      .filter((column) => /_en$/i.test(column.name));
    for (let r = 1; r < rows.length; r += 1) {
      population['seed rows'] += 1;
      for (const column of [...arabicColumns, ...englishColumns]) {
        const value = (rows[r][column.index] ?? '').trim();
        if (value === '') continue;
        population['seed values'] += 1;
        const wantsArabic = arabicColumns.includes(column);
        if (wantsArabic && !ARABIC_LETTER.test(value) && hasLetters(value)) {
          findings.push({
            file: seed.rel,
            line: rowLines[r] ?? r + 1,
            subject: `${header[column.index]}`,
            value,
            severity: 'fail',
            message: `CSV column ${column.name} must hold Arabic`,
            detail: `column="${column.name}" value="${value}"`,
          });
        }
        if (!wantsArabic && ARABIC_LETTER.test(value)) {
          findings.push({
            file: seed.rel,
            line: rowLines[r] ?? r + 1,
            subject: `${header[column.index]}`,
            value,
            severity: 'fail',
            message: `CSV column ${column.name} must not hold Arabic`,
            detail: `column="${column.name}" value="${value}"`,
          });
        }
      }
    }
    continue;
  }

  for (const tuple of sqlValueTuples(seed.text)) {
    for (const row of tuple.rows) {
      population['seed rows'] += 1;
      for (const cell of row.values) {
        const column = cell.column;
        if (!/_ar$|_en$/i.test(column)) continue;
        const value = cell.value;
        if (value === '' || /^null$/i.test(value) || value.startsWith(':')) continue;
        population['seed values'] += 1;
        const wantsArabic = /_ar$/i.test(column);
        const prose = proseOf(value);
        if (wantsArabic && !ARABIC_LETTER.test(prose) && hasLetters(prose)) {
          findings.push({
            file: seed.rel,
            line: cell.line,
            subject: column,
            value,
            severity: 'fail',
            message: `SQL column ${column} must hold Arabic`,
            detail: `column="${column}" value="${value}"`,
          });
        }
        if (!wantsArabic && ARABIC_LETTER.test(value)) {
          findings.push({
            file: seed.rel,
            line: cell.line,
            subject: column,
            value,
            severity: 'fail',
            message: `SQL column ${column} must not hold Arabic`,
            detail: `column="${column}" value="${value}"`,
          });
        }
      }
    }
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
    ...(dictionaries.length ? [] : ['no dictionary parsed - the ar/en rule checked nothing']),
    ...(seeds.length ? [] : ['no seed files among the inputs - 0 seed rows checked']),
    ...(allowlist.missing ? [`allowlist not found at ${allowlist.path} (nothing skipped)`] : []),
    ...(ratchet.missing ? [`ratchet not found at ${ratchet.path} (nothing pinned)`] : []),
  ],
});
