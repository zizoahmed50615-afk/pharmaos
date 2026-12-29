/**
 * The shape check, run as a test as well as a gate.
 *
 * tools/design-rules/check-arabic-units.mjs refuses two shapes: a template that
 * interpolates a unit name, and a template that writes a unit noun beside a numeral
 * placeholder. It is wired into the gate runner, and it is imported here so the
 * suite refuses the same shape: a gate that is only in one list is a gate that stops
 * running the day the list is edited.
 *
 * The planted cases are the point. A check that cannot fail is not a check, and the
 * cheapest proof is the one that runs every time: three sentences that must be
 * flagged, and one that must not.
 */
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

import { describe, expect, it } from 'vitest';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, '../../../..');
const SCRIPT = resolve(ROOT, 'tools/design-rules/check-arabic-units.mjs');

type Finding = { key: string; locale: string; why: string; text: string };
type Checker = {
  dictionaryEntries: (source: string, name: string) => Map<string, string>;
  findArabicUnitDefects: (ar: Map<string, string>, en: Map<string, string>) => Finding[];
};

const checker = (await import(pathToFileURL(SCRIPT).href)) as Checker;

describe('arabic unit guard', () => {
  it('finds nothing in the dictionaries as they stand', () => {
    const source = readFileSync(resolve(ROOT, 'apps/web/src/lib/i18n.ts'), 'utf8');
    expect(
      checker.findArabicUnitDefects(
        checker.dictionaryEntries(source, 'ar'),
        checker.dictionaryEntries(source, 'en'),
      ),
    ).toEqual([]);
  });

  it.each([
    ['a unit token', new Map([['pos.example', 'المطلوب {asked} {unit}']])],
    ['a noun after a numeral', new Map([['pos.example', 'المطلوب {count} علبة']])],
    ['a noun before a numeral', new Map([['pos.example', 'العلبة {count} في الرف']])],
  ])('flags %s', (_name, ar) => {
    const findings = checker.findArabicUnitDefects(ar, new Map());
    expect(findings).toHaveLength(1);
    expect(findings[0]?.key).toBe('pos.example');
  });

  it('passes a sentence that carries the noun in the phrase', () => {
    expect(
      checker.findArabicUnitDefects(
        new Map([['pos.example', 'المطلوب {asked}، المتاح الصالح {available}']]),
        new Map([['pos.example', 'Asked {asked}, {available} in valid stock']]),
      ),
    ).toEqual([]);
  });
});
