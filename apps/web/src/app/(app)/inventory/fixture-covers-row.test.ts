/**
 * EVERY FIELD THE ROW DRAWS EXISTS ON SOME FIXTURE ROW - derived from the component, not from a list.
 *
 * The case that earned this test: `harness/fixtures.ts` was split into `harness/fixtures/inventory.ts`
 * and the rows came out without `batch_code`. The batch column then drew «بدون كود تشغيلة» on every
 * row, which is a correct rendering of an absent field - so the screen looked like a deliberate state
 * and the test that covered it passed, because that test asserted the empty case was HANDLED, not
 * that the data had a code. A hand-kept field list would have failed the same way, later.
 *
 * So the field set is read out of the component's own row render: the `rows.map((r: InventoryRow)`
 * block, every `r.<field>` access in it. Whatever that component draws is what the fixture must carry,
 * and a field added to the row is covered the moment it is written - there is nothing to remember.
 *
 * Two assertions per field, because they fail differently:
 *   - at least one row carries it (the split case), and
 *   - at least one row carries it as null, for the fields the row branches on (the case that makes an
 *     absence look deliberate).
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

import { inventoryFixtures } from '../../../../harness/fixtures/inventory';

const PAGE = fileURLToPath(new URL('./page.tsx', import.meta.url));

/** The fields the row component actually reads, taken from its own source. */
function rowFields(): string[] {
  const source = readFileSync(PAGE, 'utf8');
  const start = source.indexOf('rows.map((r: InventoryRow)');
  expect(
    start,
    'the stock table no longer maps InventoryRow - this test needs its new shape',
  ).toBeGreaterThan(-1);
  // The row ends at its closing </tr>; everything between is the component's own reads.
  const end = source.indexOf('</tr>', start);
  const block = source.slice(start, end);
  const fields = new Set<string>();
  for (const m of block.matchAll(/\br\.([a-z_][a-z0-9_]*)/g)) {
    const field = m[1];
    // A MATCH WITH NO CAPTURE IS A FAILURE, NOT A SKIP. `m[1]!` or `m[1] ?? ''` would put a field name
    // that is not a field name into the set, and every assertion below would then pass over a read this
    // guard never actually saw - the same false pass the guard exists to prevent, one level down.
    if (field === undefined) {
      throw new Error(
        'the row read matched without a field name - the pattern and the capture group disagree',
      );
    }
    fields.add(field);
  }
  // A DESTRUCTURE READS A FIELD THE DOT-SCAN CANNOT SEE. `const { batch_code } = r` is the refactor
  // most likely to happen next, and a guard that goes quiet on it fails in the direction of a false
  // pass. The left side of each entry is the field (`batch_code: code` still reads `batch_code`).
  for (const m of block.matchAll(/(?:const|let|var)\s*\{([^}]*)\}\s*=\s*r\b/g)) {
    const destructured = m[1];
    // Same rule at the other extractor: an undefined body would split into nothing and the destructured
    // fields would silently vanish from the set, which is the false pass this arm was added to close.
    if (destructured === undefined) {
      throw new Error(
        'a destructure from r matched without a body - the pattern and the capture group disagree',
      );
    }
    for (const part of destructured.split(',')) {
      const name = part
        .split(':')[0]
        ?.trim()
        .replace(/^\.\.\./, '');
      if (name && /^[a-z_][a-z0-9_]*$/.test(name)) fields.add(name);
    }
  }
  return [...fields].sort();
}

const rows = (
  (inventoryFixtures as Record<string, unknown>)['/api/v1/inventory'] as { data: unknown[] }
).data as Array<Record<string, unknown>>;

describe('the inventory fixture carries every field the row draws', () => {
  it('the row does not read a field this guard cannot see', () => {
    // `r[key]` has no field name to read, so the field set would silently miss it and every
    // assertion below would pass over a row the guard never looked at. A guard that cannot see
    // something says so rather than going quiet.
    const source = readFileSync(PAGE, 'utf8');
    const start = source.indexOf('rows.map((r: InventoryRow)');
    const block = source.slice(start, source.indexOf('</tr>', start));
    expect(
      /\br\s*\[/.test(block),
      'the row reads a computed field (r[...]), so this guard cannot see it - name the field directly ' +
        'or extend the extractor',
    ).toBe(false);
  });

  const fields = rowFields();

  it('found the row component and its reads', () => {
    // A test that silently extracts nothing passes for the wrong reason.
    expect(fields.length).toBeGreaterThan(3);
  });

  it.each(fields)('at least one row carries `%s`', (field) => {
    const carrying = rows.filter((r) => Object.hasOwn(r, field));
    expect(
      carrying.length,
      `no fixture row carries \`${field}\`, so the row renders its absent state on every capture - ` +
        'which looks deliberate. This is the shape the fixture split produced for batch_code.',
    ).toBeGreaterThan(0);
  });

  it('at least one row carries a nullable field as null', () => {
    // The half that catches a field that is present but always populated: a row with no batch, no
    // shelf and no price is a state the screen must draw, and a fixture where every field is filled
    // never photographs it.
    const nullable = ['batch_code', 'shelf_location', 'selling_price'];
    const withNull = nullable.filter((f) => rows.some((r) => Object.hasOwn(r, f) && r[f] === null));
    expect(
      withNull,
      `no fixture row carries null for any of ${nullable.join(', ')}`,
    ).not.toHaveLength(0);
  });
});
