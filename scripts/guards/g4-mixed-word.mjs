#!/usr/bin/env node
/**
 * G4 - mixed script inside one word (homoglyphs).
 *
 * Two shapes, both of which render as text and compare as something else:
 *
 *   arabic+latin  one token holding both scripts: a brand glued to an Arabic
 *                 word, or a value assembled from two sources with no space.
 *                 It reads fine and every string comparison downstream misses.
 *
 *   lookalike     a Latin word that contains a Cyrillic or Greek letter drawn
 *                 identically (Cyrillic а U+0430 against a U+0061). This is the
 *                 class that makes a value look right and compare wrong: an
 *                 identifier, a permission code, a header name.
 *
 * WHY ARABIC PREFIXES ARE NOT FINDINGS. Arabic attaches its conjunction and
 * prepositions to the next word with no space, so «وQT», «بـpsql», «لـCaddy»
 * and «وFEFO» are ordinary Arabic prose about a Latin term - and on this tree
 * they were 4 of the first 6 findings the gate produced. A token counts as
 * mixed only when, after removing a leading prefix (و ف ب ل ك, the definite
 * article ال, and a following tatweel ـ), at least two Arabic letters remain
 * beside the Latin ones. That is derived from Arabic morphology, not guessed
 * from the string, and it keeps the gate from crying wolf on the way people
 * actually write.
 *
 * A token that starts right after a backslash is an escape sequence (`\n` in
 * front of an Arabic word is not the letter n), so it is not a word.
 *
 * Scope: dictionaries, source code and SQL. Catalog data files (*.csv,
 * *.json) are excluded on purpose - a supplier's drug name may legitimately
 * glue a Latin unit onto an Arabic brand token.
 */
import { collectFiles, finish, findDictionaries, parseArgs, usage } from './lib/cli.mjs';
import { judge, loadJudgement } from './lib/gate.mjs';

const ID = 'G4';
const TITLE = 'mixed script inside one word';

// Cyrillic: а е о р с х у А Е О Р С Х У (the classic Latin lookalikes).
const CYRILLIC_LOOKALIKES =
  '\u0430\u0435\u043e\u0440\u0441\u0445\u0443\u0410\u0415\u041e\u0420\u0421\u0425\u0423';
// Greek: α β ε ο ρ τ υ ι κ ν Α Β Ε Ζ Η Ι Κ Μ Ν Ο Ρ Τ Υ Χ.
const GREEK_LOOKALIKES =
  '\u03b1\u03b2\u03b5\u03bf\u03c1\u03c4\u03c5\u03b9\u03ba\u03bd\u0391\u0392\u0395\u0396\u0397\u0399\u039a\u039c\u039d\u039f\u03a1\u03a4\u03a5\u03a7';
const LOOKALIKES = new Set([...CYRILLIC_LOOKALIKES, ...GREEK_LOOKALIKES]);

const ARABIC = /[\u0621-\u064A\u066E-\u06D3\u06FA-\u06FC]/g;
const ARABIC_ONE = /[\u0621-\u064A\u066E-\u06D3\u06FA-\u06FC]/;
const LATIN = /[A-Za-z]/;
const TOKEN = /[^\p{L}\p{M}]+/gu;
/** و ف ب ل ك, the definite article ال, and a following tatweel. */
const ARABIC_PREFIX = /^(?:ال|[\u0648\u0641\u0628\u0644\u0643])\u0640?/;

const SCANNED_EXTS = new Set(['.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs', '.py', '.sql']);

const { paths, options } = parseArgs(process.argv.slice(2));
if (options.help) {
  process.stdout.write(
    `${usage(
      ID,
      TITLE,
      '\nScans dictionaries, source code and SQL. Skips *.csv and *.json data files by design.',
    )}\n`,
  );
  process.exit(0);
}

const { allowlist, ratchet, problems } = loadJudgement(options);
if (problems.length) {
  for (const problem of problems) process.stderr.write(`${problem}\n`);
  process.exit(1);
}

const allFiles = collectFiles(paths.length ? paths : [options.root]);
const dictionaries = findDictionaries(allFiles, options.dicts);
const files = allFiles.filter((file) =>
  SCANNED_EXTS.has(file.rel.slice(file.rel.lastIndexOf('.')).toLowerCase()),
);
for (const dictionary of dictionaries) {
  if (!files.some((file) => file.abs === dictionary.abs)) files.push(dictionary);
}

const findings = [];
let tokens = 0;

for (const file of files) {
  const text = file.text;
  let offset = 0;
  for (const token of text.split(TOKEN)) {
    const start = text.indexOf(token, offset);
    offset = start < 0 ? offset : start + token.length;
    if (token.length < 2) continue;
    if (start > 0 && text[start - 1] === '\\') continue; // an escape, not a word
    tokens += 1;
    const hasArabic = ARABIC_ONE.test(token);
    const hasLatin = LATIN.test(token);
    if (hasArabic && hasLatin) {
      const core = token.replace(ARABIC_PREFIX, '');
      const arabicLeft = (core.match(ARABIC) ?? []).length;
      if (arabicLeft >= 2) {
        const at = file.lines.at(start < 0 ? 0 : start);
        findings.push({
          file: file.rel,
          line: at.line,
          subject: token,
          value: token,
          message: 'one word holds both Arabic and Latin letters',
          detail: `"${token}"`,
        });
      }
      continue;
    }
    if (hasLatin) {
      const bad = [...token].filter((char) => LOOKALIKES.has(char));
      if (bad.length) {
        const at = file.lines.at(start < 0 ? 0 : start);
        findings.push({
          file: file.rel,
          line: at.line,
          subject: token,
          value: token,
          message: `Latin word contains a lookalike letter: ${bad
            .map((char) => `U+${char.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')}`)
            .join(', ')}`,
          detail: `"${token}"`,
        });
      }
    }
  }
}

const verdict = judge({ id: ID, findings, allowlist, ratchet, options });
finish({
  id: ID,
  title: TITLE,
  ...verdict,
  population: { files: files.length, tokens },
  options,
  extraLines: [
    ...(allowlist.missing ? [`allowlist not found at ${allowlist.path} (nothing skipped)`] : []),
    ...(ratchet.missing ? [`ratchet not found at ${ratchet.path} (nothing pinned)`] : []),
  ],
});
