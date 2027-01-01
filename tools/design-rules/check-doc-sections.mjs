#!/usr/bin/env node
/**
 * TWO SECTIONS IN ONE DOCUMENT, AND EACH SAYS WHAT THE OTHER DOES NOT DO.
 *
 * A user guide that names an import once, in one section, is how a pharmacist reads a catalogue
 * workbook as their opening stock: the two paths sit in the same product and the difference between
 * them is a sentence, so the sentence has to be somewhere a reader looks it up by.
 *
 * WHAT IT ASSERTS, for the document and the two section markers it is given:
 *   1. each marker appears exactly once, as a heading, and the two are in the order given;
 *   2. each section has a body - a heading with nothing under it is a promise, not a section;
 *   3. the FIRST section (the catalogue path) contains «كتالوج» and never «رصيد» - the word for a
 *      balance is the word that made a demo quantity read as stock, so the catalogue section does not
 *      get to use it at all;
 *   4. the SECOND section (the cutover path) contains «افتتاحية», the word for opening stock.
 *
 * Usage:
 *   node tools/design-rules/check-doc-sections.mjs docs/user-guide-ar.md \
 *     'استيراد الكتالوج' 'استيراد الافتتاحية'
 */
import { readFileSync } from 'node:fs';

// DEFAULTS, SO THE ROW CAN RUN WITH NO ARGUMENTS. The gate is a row of check:all (see gate.mjs) because a
// check that only runs from a case arm in ci.yml runs on some machines and not others; the ci.yml arm still
// passes its own document and markers, which override these.
const [doc = 'docs/user-guide-ar.md', first = 'استيراد الكتالوج', second = 'استيراد الافتتاحية'] =
  process.argv.slice(2);
if (!doc || !first || !second) {
  console.log('usage: check-doc-sections.mjs <doc> <first-heading> <second-heading>');
  process.exit(2);
}

const text = readFileSync(doc, 'utf8');
const lines = text.split('\n');

/** Every heading line, with the index it sits on. */
const headings = lines
  .map((line, index) => ({ line, index }))
  .filter((entry) => /^#{2,3}\s/.test(entry.line));

const find = (marker) => headings.filter((entry) => entry.line.includes(marker));

const firstHits = find(first);
const secondHits = find(second);
const problems = [];

if (firstHits.length !== 1) {
  problems.push(
    `"${first}" appears as a heading ${firstHits.length} time(s), and must appear once`,
  );
}
if (secondHits.length !== 1) {
  problems.push(
    `"${second}" appears as a heading ${secondHits.length} time(s), and must appear once`,
  );
}

if (problems.length === 0) {
  const [a, b] = [firstHits[0], secondHits[0]];
  if (a.index >= b.index) {
    problems.push(`"${first}" must come before "${second}"`);
  }
  const nextHeadingAfter = (start) =>
    headings.find((entry) => entry.index > start.index)?.index ?? lines.length;
  const bodyOf = (start) =>
    lines
      .slice(start.index + 1, nextHeadingAfter(start))
      .join('\n')
      .trim();

  const catalogue = bodyOf(a);
  const cutover = bodyOf(b);
  if (catalogue.length < 80) {
    problems.push(
      `the "${first}" section is ${catalogue.length} characters: a heading with no body is not a section`,
    );
  }
  if (cutover.length < 80) {
    problems.push(
      `the "${second}" section is ${cutover.length} characters: a heading with no body is not a section`,
    );
  }
  if (!catalogue.includes('كتالوج')) {
    problems.push(`the "${first}" section never says «كتالوج»`);
  }
  if (catalogue.includes('رصيد')) {
    problems.push(
      `the "${first}" section uses «رصيد» - the catalogue path fills the catalogue, and a quantity in ` +
        'that file is a demo figure, not a balance or a stock figure',
    );
  }
  if (!cutover.includes('افتتاحية')) {
    problems.push(`the "${second}" section never says «افتتاحية»`);
  }
}

if (problems.length > 0) {
  for (const problem of problems) console.log(`FAIL  ${doc}: ${problem}`);
  process.exit(1);
}
console.log(
  `doc-sections: ${doc} carries "${first}" and "${second}", each with a body, in that order, and the ` +
    'catalogue section never uses the word for a balance',
);
