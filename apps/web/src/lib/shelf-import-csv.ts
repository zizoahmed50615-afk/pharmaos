/**
 * The refused rows of a shelf import, as a CSV a person can open, fix and re-import.
 *
 * It lives in its own module so it can be tested as bytes rather than looked at: the parts that
 * break silently are the BOM (without it Excel opens Arabic as mojibake), the quoting (a shelf or
 * a medicine name containing a comma or a quote shifts every column after it), and the line
 * endings. A download that "looks right" on the author's machine is not evidence.
 */
export interface ShelfImportRejectRow {
  row: number;
  key: string | null;
  shelf: string | null;
  code: string;
  reason: string;
}

const HEADER = 'row,key,shelf,code,reason';

/** RFC 4180 quoting: wrap in quotes, and double any quote inside. Applied to every field, so a
 *  value that happens to contain a comma or a quote cannot move the columns around it. */
const cell = (value: string | number | null): string =>
  `"${String(value ?? '').replace(/"/g, '""')}"`;

export function rejectCsv(rows: ShelfImportRejectRow[]): string {
  const body = rows.map((r) => [r.row, r.key, r.shelf, r.code, r.reason].map(cell).join(','));
  // The BOM is the first three bytes of the file, not a decoration: it is what tells Excel the
  // file is UTF-8 before it guesses and turns «صنف» into noise.
  // THE LAST RECORD IS TERMINATED TOO. RFC 4180 allows a file to stop at the closing quote of
  // its final field, and Excel opens that fine - but the refused list is the file a pharmacy
  // hands to whatever spreadsheet it has, and older Windows importers drop a final unterminated
  // record without saying so. One CRLF removes that class of support call.
  return `\uFEFF${[HEADER, ...body].join('\r\n')}\r\n`;
}
