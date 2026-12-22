/**
 * Shared scanning helpers for the PharmaOS text guards (G1..G5).
 *
 * Design note: source files are scanned line by line, not through a
 * string-literal parser. A hand-written literal parser that mis-handles one
 * regex literal silently skips the strings after it, and a guard that skips
 * text silently is the exact defect this gate set exists to catch. Object
 * literal parsing is used only for the i18n dictionaries, where entry
 * boundaries carry the meaning ("this Arabic entry").
 *
 * No dependencies: plain Node 22 ESM, same as apps/web/scripts/check-i18n.mjs.
 */
import { readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';

/** Directories that never hold product copy, seeded values or source text. */
export const SKIP_DIRS = new Set([
  'node_modules',
  '.git',
  '.next',
  '.turbo',
  'dist',
  'build',
  'out',
  'coverage',
  'venv',
  '.venv',
  '__pycache__',
  '.pytest_cache',
  '.mypy_cache',
  '.ruff_cache',
  'evidence',
  'playwright-report',
  'test-results',
  '.idea',
  '.vscode',
]);

/** Text formats that can carry copy, seeded values or source code. */
export const TEXT_EXTS = new Set([
  '.ts',
  '.tsx',
  '.js',
  '.jsx',
  '.mjs',
  '.cjs',
  '.py',
  '.sql',
  '.csv',
  '.json',
  '.yml',
  '.yaml',
]);

/** Generated files with no product copy; scanning them only costs time. */
export const SKIP_FILES = new Set(['pnpm-lock.yaml', 'package-lock.json', 'yarn.lock']);

/** Walk `root` and return every scannable text file, repo-relative and sorted. */
export function walk(root, { exts = TEXT_EXTS } = {}) {
  const out = [];
  const visit = (dir) => {
    let entries;
    try {
      entries = readdirSync(dir, { withFileTypes: true });
    } catch {
      return;
    }
    for (const entry of entries) {
      const abs = path.join(dir, entry.name);
      if (entry.isDirectory()) {
        if (SKIP_DIRS.has(entry.name)) continue;
        visit(abs);
      } else if (entry.isFile()) {
        if (SKIP_FILES.has(entry.name)) continue;
        if (!exts.has(path.extname(entry.name).toLowerCase())) continue;
        out.push({ abs, rel: path.relative(root, abs).split(path.sep).join('/') });
      }
    }
  };
  visit(root);
  out.sort((a, b) => (a.rel < b.rel ? -1 : a.rel > b.rel ? 1 : 0));
  return out;
}

/** Read a file as UTF-8 with any BOM removed. */
export function readText(abs) {
  return readFileSync(abs, 'utf8').replace(/^\uFEFF/, '');
}

/** Index of line starts, so an offset becomes file:line:col cheaply. */
export class LineIndex {
  constructor(text) {
    this.starts = [0];
    for (let i = 0; i < text.length; i += 1) {
      if (text.charCodeAt(i) === 10) this.starts.push(i + 1);
    }
  }

  at(offset) {
    let lo = 0;
    let hi = this.starts.length - 1;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (this.starts[mid] <= offset) lo = mid;
      else hi = mid - 1;
    }
    return { line: lo + 1, col: offset - this.starts[lo] + 1 };
  }
}

/** Load every scannable file once; each entry gets `text` and `lines`. */
export function loadTree(root, options) {
  return walk(root, options).map((file) => {
    const text = readText(file.abs);
    return { ...file, text, lines: new LineIndex(text) };
  });
}

/* ------------------------------------------------------------------ *
 * Object-literal parsing (i18n dictionaries only)
 * ------------------------------------------------------------------ */

function skipWsAndComments(text, i) {
  for (;;) {
    const ch = text[i];
    if (ch === undefined) return i;
    if (ch === ' ' || ch === '\t' || ch === '\n' || ch === '\r') {
      i += 1;
      continue;
    }
    if (ch === '/' && text[i + 1] === '/') {
      const nl = text.indexOf('\n', i);
      i = nl < 0 ? text.length : nl + 1;
      continue;
    }
    if (ch === '/' && text[i + 1] === '*') {
      const end = text.indexOf('*/', i + 2);
      i = end < 0 ? text.length : end + 2;
      continue;
    }
    return i;
  }
}

const SIMPLE_ESCAPES = { n: '\n', t: '\t', r: '\r', b: '\b', f: '\f', v: '\v', 0: '\0' };

/** Read one quoted literal starting at `i`; returns the decoded value. */
export function readStringLiteral(text, i) {
  const quote = text[i];
  let j = i + 1;
  let value = '';
  while (j < text.length) {
    const ch = text[j];
    if (ch === '\\') {
      const next = text[j + 1];
      if (next === 'u') {
        const hex4 = text.slice(j + 2, j + 6);
        if (/^[0-9a-fA-F]{4}$/.test(hex4)) {
          value += String.fromCharCode(parseInt(hex4, 16));
          j += 6;
          continue;
        }
        if (text[j + 2] === '{') {
          const close = text.indexOf('}', j + 3);
          const hex = text.slice(j + 3, close);
          if (close > 0 && /^[0-9a-fA-F]+$/.test(hex)) {
            value += String.fromCodePoint(parseInt(hex, 16));
            j = close + 1;
            continue;
          }
        }
      }
      if (next === 'x') {
        const hex2 = text.slice(j + 2, j + 4);
        if (/^[0-9a-fA-F]{2}$/.test(hex2)) {
          value += String.fromCharCode(parseInt(hex2, 16));
          j += 4;
          continue;
        }
      }
      if (next !== undefined && Object.hasOwn(SIMPLE_ESCAPES, next)) {
        value += SIMPLE_ESCAPES[next];
        j += 2;
        continue;
      }
      value += next === undefined ? '' : next;
      j += 2;
      continue;
    }
    if (ch === quote) return { value, end: j + 1 };
    value += ch;
    j += 1;
  }
  return { value, end: j };
}

/** Skip a balanced (), {} or [] group, honouring nested strings. */
function skipBalanced(text, i) {
  const open = text[i];
  const close = open === '{' ? '}' : open === '[' ? ']' : open === '(' ? ')' : open;
  let depth = 0;
  let j = i;
  while (j < text.length) {
    const ch = text[j];
    if (ch === "'" || ch === '"' || ch === '`') {
      j = readStringLiteral(text, j).end;
      continue;
    }
    if (ch === open) depth += 1;
    else if (ch === close) {
      depth -= 1;
      if (depth === 0) return j + 1;
    }
    j += 1;
  }
  return j;
}

/**
 * Parse the entries of one object literal whose `{` sits at `openIndex`.
 * Returns [{ key, value, line }] where `line` is the line the value starts on.
 */
export function parseObjectBlock(text, openIndex) {
  const index = new LineIndex(text);
  const entries = [];
  let i = skipWsAndComments(text, openIndex + 1);
  while (i < text.length && text[i] !== '}') {
    let key;
    let keyLine;
    if (text[i] === "'" || text[i] === '"') {
      const literal = readStringLiteral(text, i);
      key = literal.value;
      keyLine = index.at(i).line;
      i = skipWsAndComments(text, literal.end);
    } else if (/[A-Za-z_$]/.test(text[i])) {
      const match = /^[A-Za-z_$][\w$]*/.exec(text.slice(i));
      key = match[0];
      keyLine = index.at(i).line;
      i = skipWsAndComments(text, i + match[0].length);
    } else {
      i += 1;
      continue;
    }
    if (text[i] !== ':') {
      // Not an entry (a method shorthand, a spread, a stray token): move on.
      i = skipWsAndComments(text, i);
      if (text[i] === ',' || text[i] === undefined) i += 1;
      continue;
    }
    i = skipWsAndComments(text, i + 1);
    const valueLine = index.at(i).line;
    let value = null;
    if (text[i] === "'" || text[i] === '"' || text[i] === '`') {
      const literal = readStringLiteral(text, i);
      value = literal.value;
      i = skipWsAndComments(text, literal.end);
    } else if (text[i] === '{' || text[i] === '[') {
      i = skipWsAndComments(text, skipBalanced(text, i));
    } else {
      let j = i;
      while (j < text.length && text[j] !== ',' && text[j] !== '}') j += 1;
      value = text.slice(i, j).trim();
      i = skipWsAndComments(text, j);
    }
    if (value !== null) entries.push({ key, value, line: valueLine, keyLine });
    if (text[i] === ',') i = skipWsAndComments(text, i + 1);
  }
  return entries;
}

/**
 * Find the dictionaries in one i18n module.
 * Two declaration shapes exist in this repo:
 *   apps/web/src/lib/i18n.ts   ->  `  ar: { ... }` inside an object literal
 *   apps/mobile/src/i18n.ts    ->  `export const ar = { ... }`
 * Returns [{ locale, line, entries }].
 */
export function parseDictionaries(text) {
  const index = new LineIndex(text);
  const blocks = [];
  const patterns = [
    /^[ \t]*(ar|en)[ \t]*:[ \t]*\{/gm,
    /^[ \t]*export[ \t]+const[ \t]+(ar|en)[ \t]*=[ \t]*\{/gm,
  ];
  for (const pattern of patterns) {
    for (const match of text.matchAll(pattern)) {
      const open = text.indexOf('{', match.index + match[0].length - 1);
      blocks.push({
        locale: match[1],
        line: index.at(match.index).line,
        entries: parseObjectBlock(text, open),
      });
    }
  }
  blocks.sort((a, b) => a.line - b.line);
  return blocks;
}

/* ------------------------------------------------------------------ *
 * CSV
 * ------------------------------------------------------------------ */

/** Minimal RFC 4180 row splitter (quoted fields, doubled quotes, CRLF). */
export function parseCsv(text) {
  const rows = [];
  let row = [];
  let field = '';
  let quoted = false;
  let line = 1;
  const rowLines = [];
  let rowStart = 1;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (quoted) {
      if (ch === '"') {
        if (text[i + 1] === '"') {
          field += '"';
          i += 1;
        } else quoted = false;
      } else {
        if (ch === '\n') line += 1;
        field += ch;
      }
      continue;
    }
    if (ch === '"') {
      quoted = true;
      continue;
    }
    if (ch === ',') {
      row.push(field);
      field = '';
      continue;
    }
    if (ch === '\r') continue;
    if (ch === '\n') {
      row.push(field);
      rows.push(row);
      rowLines.push(rowStart);
      row = [];
      field = '';
      line += 1;
      rowStart = line;
      continue;
    }
    field += ch;
  }
  if (field !== '' || row.length) {
    row.push(field);
    rows.push(row);
    rowLines.push(rowStart);
  }
  return { rows, rowLines };
}

/* ------------------------------------------------------------------ *
 * SQL seed values
 * ------------------------------------------------------------------ */

function splitTopLevel(text, start, end, separator = ',') {
  const parts = [];
  let depth = 0;
  let from = start;
  for (let i = start; i < end; i += 1) {
    const ch = text[i];
    if (ch === "'") {
      // Skip a quoted literal, honouring '' escapes.
      i += 1;
      while (i < end) {
        if (text[i] === "'") {
          if (text[i + 1] === "'") i += 1;
          else break;
        }
        i += 1;
      }
      continue;
    }
    if (ch === '(') depth += 1;
    else if (ch === ')') depth -= 1;
    else if (ch === separator && depth === 0) {
      parts.push({ start: from, end: i });
      from = i + 1;
    }
  }
  parts.push({ start: from, end });
  return parts;
}

function unquoteSql(value) {
  const trimmed = value.trim();
  if (trimmed.length >= 2 && trimmed[0] === "'" && trimmed[trimmed.length - 1] === "'") {
    return trimmed.slice(1, -1).replace(/''/g, "'");
  }
  return trimmed;
}

function columnList(text, openParen, closeParen) {
  return splitTopLevel(text, openParen + 1, closeParen).map((part) => {
    const raw = text.slice(part.start, part.end).trim().replace(/^"|"$/g, '');
    return raw.includes('.') ? raw.slice(raw.lastIndexOf('.') + 1) : raw;
  });
}

/**
 * Blank SQL comments without moving a single offset: line numbers stay exact.
 * Quote-aware, so a value containing `--` or `/*` is left alone.
 */
export function blankSqlComments(text) {
  let out = '';
  let i = 0;
  while (i < text.length) {
    const ch = text[i];
    if (ch === "'") {
      const start = i;
      i += 1;
      while (i < text.length) {
        if (text[i] === "'") {
          if (text[i + 1] === "'") {
            i += 2;
            continue;
          }
          i += 1;
          break;
        }
        i += 1;
      }
      out += text.slice(start, i);
      continue;
    }
    if (ch === '-' && text[i + 1] === '-') {
      const nl = text.indexOf('\n', i);
      const end = nl < 0 ? text.length : nl;
      out += ' '.repeat(end - i);
      i = end;
      continue;
    }
    if (ch === '/' && text[i + 1] === '*') {
      const close = text.indexOf('*/', i + 2);
      const end = close < 0 ? text.length : close + 2;
      out += text.slice(i, end).replace(/[^\n]/g, ' ');
      i = end;
      continue;
    }
    out += ch;
    i += 1;
  }
  return out;
}

/**
 * Ranges of single-quoted literals in a SQL file, and whether each one decodes
 * backslash escapes. PostgreSQL only decodes `\uXXXX` inside an E'' string
 * (E'[\u0610-\u061a]' is a character class of real marks); a plain '...'
 * stores the backslash literally, which is the defect. Offsets are exact, so a
 * finding keeps its true line.
 */
export function sqlLiteralRanges(text) {
  const ranges = [];
  let i = 0;
  while (i < text.length) {
    if (text[i] !== "'") {
      i += 1;
      continue;
    }
    const start = i;
    i += 1;
    while (i < text.length) {
      if (text[i] === "'") {
        if (text[i + 1] === "'") {
          i += 2;
          continue;
        }
        i += 1;
        break;
      }
      i += 1;
    }
    const prefix = text.slice(Math.max(0, start - 2), start);
    ranges.push({ start, end: i, escapes: /[Ee]$/.test(prefix) || /U&$/.test(prefix) });
  }
  return ranges;
}

/**
 * Every VALUES tuple in a SQL file, paired with the column list that gives it
 * meaning. Two shapes exist in this repo's seeds:
 *
 *   INSERT INTO roles (code, name_ar) SELECT ... FROM (VALUES (...)) AS v(code, name_ar)
 *   INSERT INTO branches (code, name_ar, name_en) VALUES (...), (...)
 *
 * The trailing `AS v(cols)` wins when present: it names the VALUES columns,
 * which is what a tuple's positions actually mean. Comments are blanked first,
 * so a documented example inside a comment cannot be mistaken for a statement.
 * Returns [{ columns, rows: [{ line, values: [{ column, value, line }] }] }].
 */
export function sqlValueTuples(text) {
  const source = blankSqlComments(text);
  const index = new LineIndex(source);
  const results = [];
  const valuesRe = /\bVALUES\b/gi;
  let match;
  while ((match = valuesRe.exec(source))) {
    const statementStart = source.lastIndexOf(';', match.index) + 1;
    let statementEnd = source.indexOf(';', match.index);
    if (statementEnd < 0) statementEnd = source.length;

    let cursor = match.index + match[0].length;
    const rows = [];
    let lastClose = cursor;
    for (;;) {
      let j = cursor;
      while (j < statementEnd && /[\s,]/.test(source[j])) j += 1;
      if (source[j] !== '(') {
        cursor = j;
        break;
      }
      const close = skipBalanced(source, j);
      const parts = splitTopLevel(source, j + 1, close - 1);
      rows.push({
        line: index.at(j).line,
        values: parts.map((part) => ({
          raw: source.slice(part.start, part.end),
          line: index.at(part.start).line,
        })),
      });
      cursor = close;
      lastClose = close;
      let k = cursor;
      while (k < statementEnd && /\s/.test(source[k])) k += 1;
      if (source[k] !== ',') {
        cursor = k;
        break;
      }
      cursor = k + 1;
    }

    if (rows.length === 0) {
      valuesRe.lastIndex = match.index + match[0].length;
      continue;
    }

    let columns = null;
    const tail = source.slice(lastClose, statementEnd);
    const alias = /^\s*\)?\s*AS\s+[A-Za-z_]\w*\s*\(([^)]*)\)/i.exec(tail);
    if (alias) columns = alias[1].split(',').map((name) => name.trim().replace(/^"|"$/g, ''));
    if (!columns) {
      const before = source.slice(statementStart, match.index);
      const insert = [...before.matchAll(/\bINSERT\s+INTO\s+[\w."]+\s*\(([^)]*)\)/gi)].pop();
      if (insert) columns = insert[1].split(',').map((name) => name.trim().replace(/^"|"$/g, ''));
    }
    if (!columns) {
      valuesRe.lastIndex = cursor;
      continue;
    }

    results.push({
      columns,
      rows: rows.map((row) => ({
        line: row.line,
        values: row.values.map((cell, position) => ({
          column: columns[position] ?? '',
          value: unquoteSql(cell.raw),
          line: cell.line,
        })),
      })),
    });
    valuesRe.lastIndex = cursor;
  }
  return results;
}

/* ------------------------------------------------------------------ *
 * Script detection
 * ------------------------------------------------------------------ */

export const ARABIC_LETTER = /[\u0621-\u064A\u066E-\u06D3\u06FA-\u06FC]/;
export const ARABIC_INDIC_DIGIT = /[\u0660-\u0669\u06F0-\u06F9]/;
export const WESTERN_DIGIT = /[0-9]/;
export const LATIN_LETTER = /[A-Za-z]/;

/** Letters only, with {tokens} and <tags> removed: "does this say anything?" */
export function proseOf(value) {
  return value.replace(/\{[^}]*\}/g, '').replace(/<[^>]*>/g, '');
}

export function hasLetters(value) {
  return /\p{L}/u.test(value);
}
