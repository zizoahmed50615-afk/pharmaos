/**
 * Table-shape gate: a header row must have one cell per body cell.
 *
 * The catalogue's header carried a stray spacer <th> that no body row had a cell
 * for - five columns of data, six headings. Nothing caught it. The table still
 * laid out, so no width was obviously wrong; what happened instead was that
 * "إجراءات" was pushed into a 24px slot where it overflowed and rendered
 * kashida-stretched, and the edit button's own column was too narrow to hold the
 * button, which spilled left into the English column. Two visible defects, one
 * cause, and neither legible as that cause from a picture.
 *
 * Counting <th and <td inside each <table> is crude and it is enough: a
 * conditional column is written once in the head and once in the body, so a
 * consistent table counts equal. Tables using colSpan/rowSpan are skipped,
 * because there the counts are legitimately different.
 */
import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const APP = dirname(dirname(fileURLToPath(import.meta.url)));
const SRC = join(APP, 'src');

const walk = (dir) =>
  readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return walk(path);
    return /\.tsx?$/.test(entry.name) && !/\.test\.tsx?$/.test(entry.name) ? [path] : [];
  });

let checked = 0;
let skipped = 0;
const failures = [];
const FILES = walk(SRC);
if (FILES.length === 0) {
  console.log(
    `FAIL: the walk found no source under ${SRC} - a glob that stopped matching is not a clean tree`,
  );
  process.exit(1);
}
for (const file of FILES) {
  // COMMENTS ARE NOT MARKUP. This split ran on the raw source, and a JSX comment that says
  // "inside a <table> that is itself `hidden sm:table`" opened a phantom table: the real table was
  // cut in half at the comment, its body lost three cells, and the gate reported a 7-heading table
  // with a 4-cell body that does not exist. A gate that reports a table that is not there is worse
  // than no gate, because it teaches people to ignore it. Both comment forms are stripped first.
  const source = readFileSync(file, 'utf8')
    .replace(/\{\/\*[\s\S]*?\*\/\}/g, '')
    .replace(/\/\*[\s\S]*?\*\//g, '');
  const tables = source.split(/<table\b/).slice(1);
  tables.forEach((chunk, index) => {
    const body = chunk.split('</table>')[0] ?? '';
    if (/colspan|rowspan/i.test(body)) return;
    // A CHUNK WITHOUT A CLOSING tbody IS NOT A TABLE, IT IS A FRAGMENT. The split above is textual, so
    // a `<table` inside a string or a comment hands this loop half a table and the counts it compares
    // are not a row's. It passed by coincidence until the hidden-cell count changed one side; now it
    // says "2 <th> in the head, 1 <td> in the body" about a table it never read. Skip it and count it
    // as skipped, so the number of tables actually judged stays visible.
    if (!/<\/tbody>/i.test(body)) {
      skipped += 1;
      return;
    }
    // A CELL THAT IS HIDDEN AT A BREAKPOINT IS NOT A CELL THE ROW RENDERS, and counting it made this
    // gate fail on a table that is correct at every width: the POS cart has seven headers, three of them
    // `max-sm:hidden`, and the three body cells for those columns are hidden too. The wide row renders
    // seven and the narrow row renders four, and a raw count sees seven against four. The obvious "fix"
    // would be to delete headers from a table that needs them - so the count excludes hidden cells on
    // BOTH sides, which keeps the comparison honest at each width and still catches a stray spacer.
    const visible = (tag) =>
      (body.match(new RegExp(`<${tag}\\b[^>]*>`, 'g')) ?? []).filter(
        (el) =>
          !/(?:^|[\s"'`])(?:max-sm|max-md|sm|md|lg|xl):hidden(?:[\s"'`]|$)|(?:^|[\s"'`])hidden(?:[\s"'`]|$)/.test(
            el,
          ),
      ).length;
    const heads = visible('th');
    const cells = visible('td');
    if (heads === 0 || cells === 0) return; // a layout table, not a data table
    checked += 1;
    if (heads !== cells) {
      failures.push({ file: relative(APP, file), table: index + 1, heads, cells });
    }
  });
}

// EVERY GATE COUNTS WHAT IT LOOKED AT, AND A COUNT OF ZERO REFUSES A VERDICT.
// This gate printed "0 table(s) checked" and then "table-shape gate OK": a header/body comparison
// over zero tables, reported as a pass. It is the same defect as a check that never ran, with a
// green row on top. The count is the evidence, so the count decides.
if (checked === 0) {
  console.error(
    `✖ REFUSING: looked for data tables in ${relative(APP, SRC)}, found none - ` +
      'a comparison over zero tables says nothing about any table.',
  );
  process.exit(2);
}

/**
 * A DataTable's shape is structural: one `columns` array holds the heading and the cell for each
 * column, so a heading with no cell under it cannot be written. That is why the catalogue could
 * move onto the primitive - and why this gate would have stopped seeing it: the page no longer
 * writes a `<table>`, so the walk above found nothing there and said nothing about it. A gate that
 * loses a page on the way to a better page reports a smaller population and calls it a pass.
 *
 * So the population is stated in full: every DataTable counts, and one that was given no `columns`
 * prop is a failure - it renders a header over nothing.
 */
let dataTables = 0;
const dataTableFailures = [];
for (const file of walk(SRC)) {
  const source = readFileSync(file, 'utf8');
  const uses = (source.match(/<DataTable\b/g) ?? []).length;
  if (uses === 0) continue;
  dataTables += uses;
  // THE WINDOW WAS THE INSTRUMENT'S, NOT THE SCREEN'S. At 400 characters this missed a DataTable
  // whose props run long: finance/periods/page.tsx passes rows, rowKey, caption, rowAttributes and then
  // columns, and the columns prop fell outside the window - so the gate reported "1 <DataTable> but 0
  // with a columns prop" about a table that HAS columns, and the red was the reader. Measured 30 Dec
  // 2026 in run 52777825410. The window is now 4000 characters, which covers the longest props block in
  // the tree with room to spare; a table whose columns prop is further away than that is not a table
  // this check can read, and the count of uses it cannot account for is what the failure line names.
  const withColumns = (source.match(/<DataTable\b[\s\S]{0,4000}?columns=\{/g) ?? []).length;
  if (withColumns !== uses) {
    dataTableFailures.push({ file: relative(APP, file), uses, withColumns });
  }
}
if (checked === 0 && dataTables === 0) {
  console.log('table shape: 0 tables and 0 DataTables compared - the walk found no table at all');
  console.log('\nFAIL: a shape gate that measured nothing cannot report OK');
  process.exit(2);
}
console.log(
  `table shape: ${checked} raw table(s) and ${dataTables} DataTable(s) checked, ` +
    `${failures.length + dataTableFailures.length} with a header/body cell mismatch, ` +
    // THE SKIPPED COUNT WAS COLLECTED AND NEVER PRINTED. The comment above the counter says the number
    // of tables actually judged has to stay visible; it was incremented and dropped, so a run that
    // skipped half the tables read exactly like a run that compared all of them.
    `${skipped} skipped (colSpan/rowSpan: a header cell spanning two columns is not one cell per body cell)`,
);
for (const f of dataTableFailures) {
  console.log(`  \u2717 ${f.file}  ${f.uses} <DataTable> but ${f.withColumns} with a columns prop`);
}
for (const f of failures) {
  console.log(
    `  ✗ ${f.file}  table ${f.table}: ${f.heads} <th> in the head, ${f.cells} <td> in the body`,
  );
}
if (failures.length || dataTableFailures.length) {
  console.log('\nFAIL: a table header row must have one cell per body cell');
  process.exit(1);
}
console.log('table-shape gate OK');
