#!/usr/bin/env node
/**
 * G2 - escaped or mojibake text.
 *
 * The class this catches: a value that was meant to be text, arrived as
 * something else, and looks plausible enough that nothing downstream complains.
 * The branch name that sat through a 34-route screenshot run was a run of
 * u-hex groups (u, four hex digits, repeated) where «صيدلية الرف» belonged: a
 * shell ate the backslashes, every exit code stayed zero, and the wrong value
 * shipped into a seeded database. This is the cheapest gate of the five and the
 * one that would have caught it.
 *
 * Four shapes, each a distinct failure:
 *   hex-run          a run of u-hex groups: the backslashes were eaten somewhere
 *   escaped-in-plain a backslash-u escape in SQL/CSV: stored literally, never decoded
 *   double-escaped   two backslashes before u: renders a literal backslash-u
 *   mojibake         a Latin-1 lead byte (Â, Ã, Ø, Ù) followed by a continuation
 *                    byte, or an e-circumflex + euro sign: UTF-8 read as Latin-1
 *
 * Prose docs (*.md) are not scanned: they legitimately quote broken text as an
 * example, and a doc value never reaches a screen or a row.
 */
import { collectFiles, finish, parseArgs, usage } from './lib/cli.mjs';
import { judge, loadJudgement } from './lib/gate.mjs';
import { blankSqlComments, sqlLiteralRanges } from './lib/scan.mjs';

const ID = 'G2';
const TITLE = 'escaped or mojibake text';

function decodeHexRun(match) {
  return match.replace(/u([0-9a-fA-F]{4})/g, (_, hex) => String.fromCharCode(parseInt(hex, 16)));
}

function decodeMojibake(match) {
  const decoded = Buffer.from(match, 'latin1').toString('utf8');
  if (!decoded || decoded.includes('\uFFFD') || decoded === match) return null;
  return decoded;
}

const MOJIBAKE = new RegExp(
  [
    '\\u00c3[\\u0080-\\u00bf]', // Ã + continuation byte
    '\\u00c2[\\u0080-\\u00bf]', // Â + continuation byte (includes Â + NBSP)
    '\\u00e2[\\u20ac\\u0080-\\u009f]', // e-circumflex + euro sign
    '\\u00d8[\\u0080-\\u00bf]', // Ø + continuation: Arabic UTF-8 lead byte D8
    '\\u00d9[\\u0080-\\u00bf]', // Ù + continuation: Arabic UTF-8 lead byte D9
    '\\u00ef\\u00bb\\u00bf', // a UTF-8 BOM stored as text
  ].join('|'),
  'g',
);

const PATTERNS = [
  {
    id: 'hex-run',
    re: /(?<![\\\w])(?:u[0-9a-fA-F]{4}){2,}/g,
    message:
      'literal uXXXX run: the backslashes were eaten, so this is ASCII and not the text meant',
    hint: decodeHexRun,
  },
  {
    id: 'escaped-in-plain',
    re: /\\u[0-9a-fA-F]{4}/g,
    exts: new Set(['.sql', '.csv', '.yml', '.yaml']),
    // In SQL only a plain '...' stores the backslash; an E'...' string decodes
    // it, so a character class written as E'[\\u0610-\\u061a]' is correct and
    // must not be flagged. Comments are prose, not values.
    skipInSql: true,
    message:
      'backslash-u escape in a format that stores it literally: this reaches the database as \\uXXXX',
  },
  {
    id: 'double-escaped',
    re: /\\\\u[0-9a-fA-F]{4}/g,
    // Not run over JS/TS: there a double backslash is usually a regex or a
    // deliberate literal, and the noise would teach people to ignore the gate.
    exts: new Set(['.py', '.sql', '.csv', '.json', '.yml', '.yaml']),
    message: 'double-escaped unicode: this renders as a literal backslash-u sequence',
  },
  {
    id: 'mojibake',
    re: MOJIBAKE,
    message: 'mojibake: UTF-8 bytes were read as Latin-1',
    hint: decodeMojibake,
  },
];

function snippet(text, index, length) {
  const start = Math.max(0, index - 24);
  const end = Math.min(text.length, index + length + 24);
  const raw = text.slice(start, end).replace(/\n/g, '\\n').replace(/\r/g, '').replace(/\t/g, '\\t');
  return `${start > 0 ? '…' : ''}${raw}${end < text.length ? '…' : ''}`;
}

const { paths, options } = parseArgs(process.argv.slice(2));
if (options.help) {
  process.stdout.write(
    `${usage(ID, TITLE, '  --json/--quiet also accepted\n\nEach finding names file:line, the pattern, and the offending value.')}\n`,
  );
  process.exit(0);
}

const { allowlist, ratchet, problems } = loadJudgement(options);
if (problems.length) {
  for (const problem of problems) process.stderr.write(`${problem}\n`);
  process.exit(1);
}

const files = collectFiles(paths.length ? paths : [options.root]);
const findings = [];
let lines = 0;

for (const file of files) {
  lines += file.text.split('\n').length;
  const ext = file.rel.slice(file.rel.lastIndexOf('.')).toLowerCase();
  // For SQL, analyse a copy whose comments are blanked (offsets preserved) and
  // remember which literals decode escapes.
  const isSql = ext === '.sql';
  const analysis = isSql ? blankSqlComments(file.text) : file.text;
  const literals = isSql ? sqlLiteralRanges(file.text) : [];
  const decodesEscapes = (index) => {
    const range = literals.find((literal) => index >= literal.start && index < literal.end);
    return Boolean(range?.escapes);
  };
  for (const pattern of PATTERNS) {
    if (pattern.exts && !pattern.exts.has(ext)) continue;
    pattern.re.lastIndex = 0;
    for (const match of analysis.matchAll(pattern.re)) {
      if (pattern.skipInSql && isSql && decodesEscapes(match.index)) continue;
      const at = file.lines.at(match.index);
      const hint = pattern.hint?.(match[0]) ?? null;
      const decoded = hint ? ` → «${hint}»` : '';
      findings.push({
        file: file.rel,
        line: at.line,
        col: at.col,
        subject: pattern.id,
        value: match[0],
        message: pattern.message,
        detail: `"${snippet(analysis, match.index, match[0].length)}"${decoded}`,
      });
    }
  }
}

const verdict = judge({ id: ID, findings, allowlist, ratchet, options });
finish({
  id: ID,
  title: TITLE,
  ...verdict,
  population: { files: files.length, lines },
  options,
  extraLines: [
    ...(allowlist.missing ? [`allowlist not found at ${allowlist.path} (nothing skipped)`] : []),
    ...(ratchet.missing ? [`ratchet not found at ${ratchet.path} (nothing pinned)`] : []),
  ],
});
