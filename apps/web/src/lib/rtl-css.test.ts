/**
 * A physical direction property in a right-to-left stylesheet is wrong somewhere in
 * the product, always. The one place it is right is a declared LTR island: a date
 * input is a Latin run, so it sets `direction: ltr` and then, inside that island,
 * `text-align: left` means what it says.
 *
 * The design-system gate counts physical direction UTILITIES (`ml-4`, `text-right`)
 * in .ts and .tsx files. It does not read CSS, so the stylesheet - the file that
 * decides direction for the whole page - is the surface the rule cannot see, and it
 * is the one where a stray `text-align: left` would override every screen at once.
 *
 * The rule is therefore not "no physical properties". It is: a physical property is
 * allowed only in a block that declares the LTR island it belongs to. That is a
 * property of the code rather than a count of today's file, so it cannot be
 * satisfied by moving the declaration around.
 *
 * Mutation: adding `text-align: right;` to the `html` block fails naming the
 * selector and the declaration; deleting both date-input islands fails the
 * "the scanner found them" assertion instead of passing quietly.
 */
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));
const CSS = readFileSync(resolve(here, '../app/globals.css'), 'utf8')
  // Comments carry prose about `text-align: left` in the pattern documentation; a
  // rule that reads prose accuses the explanation of the defect.
  .replace(/\/\*[\s\S]*?\*\//g, ' ');

interface Block {
  selector: string;
  body: string;
}

/** Every `selector { ... }` block, with nested blocks cut out of the parent body. */
function blocksOf(css: string): Block[] {
  const open: Array<{ open: number; selector: string; children: Block[] }> = [];
  const done: Block[] = [];
  let boundary = 0;
  for (let i = 0; i < css.length; i += 1) {
    if (css[i] === '{') {
      open.push({ open: i, selector: css.slice(boundary, i).trim(), children: [] });
      boundary = i + 1;
    } else if (css[i] === '}') {
      const block = open.pop();
      if (!block) continue;
      boundary = i + 1;
      let body = css.slice(block.open + 1, i);
      // A child's declarations belong to the child, not to this block: without this
      // cut every physical property is counted once per ancestor.
      for (const child of block.children) {
        body = body.replace(child.body, ' ');
      }
      const record = { selector: block.selector, body };
      done.push(record);
      const parent = open[open.length - 1];
      if (parent) parent.children.push({ ...record, body: css.slice(block.open + 1, i) });
    }
  }
  return done;
}

const blocks = blocksOf(CSS);

const PHYSICAL = [
  /\b(?:margin|padding)-(?:left|right)\s*:/,
  /\b(?:border)-(?:left|right)(?:-[a-z]+)?\s*:/,
  /\bborder-(?:top|bottom)-(?:left|right)-radius\s*:/,
  /(?:^|[;\s])(?:left|right)\s*:/,
  /\btext-align\s*:\s*(?:left|right)\b/,
  /\bfloat\s*:\s*(?:left|right)\b/,
];

describe('RTL: physical direction lives only inside a declared LTR island', () => {
  it('rtl.the-stylesheet-was-parsed: the block reader sees the file', () => {
    expect(blocks.length).toBeGreaterThan(20);
    expect(blocks.some((block) => block.selector.includes(':root'))).toBe(true);
    expect(blocks.some((block) => block.selector.includes("[data-theme='dark']"))).toBe(true);
  });

  it('rtl.physical-properties-only-in-an-ltr-island', () => {
    const physical: Array<{ selector: string; declaration: string; island: boolean }> = [];
    for (const block of blocks) {
      const declarations = [...block.body.matchAll(/([a-z-]+)\s*:\s*([^;{}]+);/g)].map((match) => ({
        whole: match[0],
        property: match[1] ?? '',
        value: (match[2] ?? '').trim(),
      }));
      // `direction: ltr !important` is how the islands in this file are written, so
      // the test reads the declaration, not an exact string.
      const island = declarations.some(
        (declaration) => declaration.property === 'direction' && /^ltr\b/.test(declaration.value),
      );
      for (const declaration of declarations) {
        if (PHYSICAL.some((pattern) => pattern.test(declaration.whole))) {
          physical.push({
            selector: block.selector,
            declaration: `${declaration.property}: ${declaration.value}`,
            island,
          });
        }
      }
    }
    // The two date-input islands are in this file; if the scanner cannot see those,
    // it cannot see a violation either, and a green result would mean nothing.
    expect(physical.length).toBeGreaterThanOrEqual(2);
    expect(physical.some((entry) => entry.island)).toBe(true);

    const violations = physical
      .filter((entry) => !entry.island)
      .map((entry) => `${entry.selector.replace(/\s+/g, ' ')} -> ${entry.declaration}`);
    expect(violations).toEqual([]);
  });
});
