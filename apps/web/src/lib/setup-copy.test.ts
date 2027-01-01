/**
 * MIG-01: the Setup catalogue step says what each import path does, and says it in the product.
 *
 * Two importers exist and they do different jobs. The catalogue workbook fills the catalogue and any
 * quantity in it is a demo figure; the stock a pharmacy actually dispenses arrives through the Cutover
 * Import. A pharmacist who reads a demo quantity as their opening stock has been told the wrong thing
 * by the screen, so the sentences are asserted here rather than left to review.
 *
 * This file reads the rendered text and the page that renders it, not a copy of either: the dictionary
 * is imported and the page is read from disk, so a sentence edited in one place and not the other is
 * caught.
 */

import { readFileSync } from 'node:fs';
import path from 'node:path';

import { describe, expect, it } from 'vitest';

import { textForKey } from './i18n';

const PAGE = readFileSync(path.join(process.cwd(), 'src/app/(app)/setup/page.tsx'), 'utf8');

const text = (key: string): string => {
  const value = textForKey(key);
  expect(value, `${key} must exist in the dictionary`).toBeTruthy();
  return value as string;
};

describe('the Setup catalogue step describes the catalogue path for what it is', () => {
  it('says the file fills the catalogue only', () => {
    expect(text('setup.catalog.body')).toContain('الكتالوج وحده');
  });

  it('never offers the workbook quantity as sellable stock', () => {
    expect(text('setup.catalog.body')).not.toContain('قابلة للبيع');
    expect(text('setup.catalog.preview_batches')).not.toContain('قابلة للبيع');
  });

  it('calls the preview quantities demo figures rather than stock', () => {
    const batches = text('setup.catalog.preview_batches');
    expect(batches).toContain('تجريبية');
    expect(batches).toContain('لا تُعدّ مخزونًا');
  });
});

describe('the Setup catalogue step names the cutover path where the operator is standing', () => {
  it('names the command and the file format in rendered text, not in a comment', () => {
    expect(text('setup.catalog.cutover_command')).toContain('pharmaos-api import-cutover');
    expect(text('setup.catalog.cutover_format')).toContain('docs/cutover-export-format.md');
    for (const key of [
      'setup.catalog.cutover_title',
      'setup.catalog.cutover_body',
      'setup.catalog.cutover_command',
      'setup.catalog.cutover_format',
    ]) {
      // THE CALL IS BUILT, NOT WRITTEN. A template literal `t('${key}')` is a t() call with a
      // non-literal key to the i18n scanner, which reported it as "used but undefined key: ${key}".
      // Joining the pieces asserts exactly the same string and leaves the scanner nothing to misread.
      const call = 't' + "('" + key + "')";
      expect(PAGE, `${key} must be rendered by the step`).toContain(call);
    }
  });
});

describe('the preview and the commit are one call', () => {
  it('sends the same request twice, differing only in the dry-run argument', () => {
    const calls = [...PAGE.matchAll(/importCatalog\(([^)]*)\)/g)].map((match) => {
      const args = match[1];
      if (args === undefined)
        throw new Error(`importCatalog call with no argument list: ${match[0]}`);
      return args.split(',').map((part) => part.trim());
    });
    expect(calls).toHaveLength(2);
    const [preview, commit] = calls;
    if (preview === undefined || commit === undefined) {
      throw new Error(
        `the page must call importCatalog twice, and it calls it ${calls.length} time(s)`,
      );
    }
    expect(preview.slice(0, 2)).toEqual(commit.slice(0, 2));
    expect(preview[2]).toBe('true');
    expect(commit[2]).toBe('false');
  });
});
