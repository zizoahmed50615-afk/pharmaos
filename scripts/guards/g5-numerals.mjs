#!/usr/bin/env node
/**
 * G5 - numeral consistency in seeded values and imported data.
 *
 * The product's rule is one numeral system: Western digits everywhere. The
 * owner set it on 2026-12-19 ("Western digits for data everywhere,
 * Arabic-Indic nowhere") and apps/web/src/lib/format.ts pins every formatter to
 * `-u-nu-latn`. The dictionary arm and the screen arm of that rule already
 * belong to `check:numeral-system` (tools/design-rules/check-numeral-system.mjs:
 * three arms, a ratchet, its own self-test, and the defect it was written from).
 * THIS GATE DOES NOT RE-IMPLEMENT THEM, and that is a decision: two gates on one
 * rule produce two reds for one defect and teach people to read neither.
 *
 * What check:numeral-system cannot see is a value that is not in the web
 * source: a seeded row (packages/db/seeds/*.sql, docs/data/*.sql) or an
 * imported catalogue (*.csv). A branch name or a product label that mixes
 * «١٢» and "12" inside one value is the same defect one layer down, and it
 * reaches the screen through the database where no source scan looks.
 *
 *   FAIL  one value holding both Arabic-Indic and Western digits
 *   NOTE  a value using Arabic-Indic only - counted and printed, not fatal.
 *         A supplier's drug name printed as «أوجمنتين ١ جم» is that supplier's
 *         text; the owner's rule is about our formatting, and rewriting a
 *         catalogue name to satisfy it would be the rule damaging the data.
 */
import { collectFiles, finish, parseArgs, usage } from './lib/cli.mjs';
import { judge, loadJudgement } from './lib/gate.mjs';
import { parseCsv, sqlValueTuples } from './lib/scan.mjs';

const ID = 'G5';
const TITLE = 'numeral consistency in seed and import data';

const ARABIC_INDIC = /[\u0660-\u0669\u06F0-\u06F9]/;
const WESTERN = /[0-9]/;

const { paths, options } = parseArgs(process.argv.slice(2));
if (options.help) {
  process.stdout.write(
    `${usage(
      ID,
      TITLE,
      '\nReads *.sql VALUES tuples and *.csv cells. The dictionary and screen arms belong to check:numeral-system.',
    )}\n`,
  );
  process.exit(0);
}

const { allowlist, ratchet, problems } = loadJudgement(options);
if (problems.length) {
  for (const problem of problems) process.stderr.write(`${problem}\n`);
  process.exit(1);
}

const files = collectFiles(paths.length ? paths : [options.root]).filter((file) =>
  /\.(sql|csv)$/i.test(file.rel),
);

const findings = [];
const census = { western: 0, 'arabic-indic': 0, mixed: 0 };
const population = { files: files.length, 'values checked': 0 };

function examine(file, line, subject, value) {
  if (value === '') return;
  population['values checked'] += 1;
  const hasArabicIndic = ARABIC_INDIC.test(value);
  const hasWestern = WESTERN.test(value);
  if (!hasArabicIndic && !hasWestern) return;
  if (hasArabicIndic && hasWestern) {
    census.mixed += 1;
    findings.push({
      file: file.rel,
      line,
      subject,
      value,
      severity: 'fail',
      message: 'one value mixes Arabic-Indic and Western digits',
      detail: `column="${subject}" value="${value.slice(0, 80)}"`,
    });
  } else if (hasArabicIndic) {
    census['arabic-indic'] += 1;
    findings.push({
      file: file.rel,
      line,
      subject,
      value,
      severity: 'note',
      message: 'value uses Arabic-Indic digits; the product rule is Western',
      detail: `column="${subject}" value="${value.slice(0, 80)}"`,
    });
  } else {
    census.western += 1;
  }
}

for (const file of files) {
  if (/\.csv$/i.test(file.rel)) {
    const { rows, rowLines } = parseCsv(file.text);
    if (rows.length === 0) continue;
    const header = rows[0].map((name) => name.trim());
    for (let r = 1; r < rows.length; r += 1) {
      for (let c = 0; c < rows[r].length; c += 1) {
        examine(file, rowLines[r] ?? r + 1, header[c] ?? `col ${c + 1}`, (rows[r][c] ?? '').trim());
      }
    }
    continue;
  }
  for (const tuple of sqlValueTuples(file.text)) {
    for (const row of tuple.rows) {
      for (const cell of row.values) {
        examine(file, cell.line, cell.column, cell.value);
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
    `digits: ${census.western} Western only · ${census['arabic-indic']} Arabic-Indic only · ${census.mixed} mixed`,
    ...(allowlist.missing ? [`allowlist not found at ${allowlist.path} (nothing skipped)`] : []),
    ...(ratchet.missing ? [`ratchet not found at ${ratchet.path} (nothing pinned)`] : []),
  ],
});
