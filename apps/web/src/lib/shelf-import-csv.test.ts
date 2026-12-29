import { describe, expect, it } from 'vitest';

import { rejectCsv, type ShelfImportRejectRow } from './shelf-import-csv';

const rows: ShelfImportRejectRow[] = [
  { row: 3, key: 'صنف وهمي رقم 1', shelf: 'Z1', code: 'E-VAL-001', reason: 'unknown_medication' },
  { row: 4, key: 'Name, with a comma', shelf: 'A1', code: 'E-VAL-001', reason: 'invalid_shelf' },
  { row: 5, key: 'A "quoted" name', shelf: null, code: 'E-VAL-001', reason: 'empty_shelf' },
];

/** The bytes the browser would write, not the string a human reads. */
const bytes = (text: string): Uint8Array => new TextEncoder().encode(text);

/** A tiny RFC 4180 reader: quotes doubled inside a field, fields wrapped, CRLF rows. It exists so
 *  the test reads the file back the way a parser does instead of trusting the string it built. */
const parse = (text: string): string[][] => {
  const body = text.replace(/^\uFEFF/, '');
  const out: string[][] = [];
  let row: string[] = [];
  let field = '';
  let quoted = false;
  for (let i = 0; i < body.length; i += 1) {
    const c = body[i];
    if (quoted) {
      if (c === '"' && body[i + 1] === '"') {
        field += '"';
        i += 1;
      } else if (c === '"') {
        quoted = false;
      } else {
        field += c;
      }
    } else if (c === '"') {
      quoted = true;
    } else if (c === ',') {
      row.push(field);
      field = '';
    } else if (c === '\r' && body[i + 1] === '\n') {
      row.push(field);
      out.push(row);
      row = [];
      field = '';
      i += 1;
    } else {
      field += c;
    }
  }
  // A file may end with a line terminator; the record after it is empty and is not a row.
  if (field !== '' || row.length > 0) {
    row.push(field);
    out.push(row);
  }
  return out;
};

/** A cell, with the index checked: the file's shape is the subject, so reading past its end has
 *  to fail as a test failure rather than as a type error in the test's own plumbing. */
const at = (rows: string[][], row: number, col: number): string | undefined => rows[row]?.[col];

describe('shelf import: the refused rows as a file', () => {
  it('starts with the UTF-8 BOM, so Excel reads the Arabic instead of guessing', () => {
    const b = bytes(rejectCsv(rows));
    expect([b[0], b[1], b[2]]).toEqual([0xef, 0xbb, 0xbf]);
  });

  it('writes one header and one line per refused row', () => {
    const parsed = parse(rejectCsv(rows));
    expect(parsed[0]).toEqual(['row', 'key', 'shelf', 'code', 'reason']);
    expect(parsed).toHaveLength(rows.length + 1);
    expect(parsed[1]).toEqual(['3', 'صنف وهمي رقم 1', 'Z1', 'E-VAL-001', 'unknown_medication']);
  });

  it('keeps the Arabic intact when the file is parsed back', () => {
    const parsed = parse(rejectCsv(rows));
    expect(at(parsed, 1, 1)).toBe('صنف وهمي رقم 1');
  });

  it('quotes a comma and a quote so no column shifts', () => {
    const parsed = parse(rejectCsv(rows));
    // The comma stayed inside its field: five columns on every line, not six.
    expect(parsed.every((r) => r.length === 5)).toBe(true);
    expect(at(parsed, 2, 1)).toBe('Name, with a comma');
    expect(at(parsed, 3, 1)).toBe('A "quoted" name');
  });

  it('writes an empty field, not the word null, when a row had no shelf', () => {
    const parsed = parse(rejectCsv(rows));
    expect(at(parsed, 3, 2)).toBe('');
  });

  it('terminates the last record, so no importer drops it silently', () => {
    const text = rejectCsv(rows);
    expect(text.endsWith('\r\n')).toBe(true);
    const b = bytes(text);
    expect([b[b.length - 2], b[b.length - 1]]).toEqual([0x0d, 0x0a]);
    // ...and the terminator does not add a row when the file is read back
    expect(parse(text)).toHaveLength(rows.length + 1);
  });

  it('is a header alone when nothing was refused', () => {
    const parsed = parse(rejectCsv([]));
    expect(parsed).toHaveLength(1);
    expect(at(parsed, 0, 0)).toBe('row');
  });
});
