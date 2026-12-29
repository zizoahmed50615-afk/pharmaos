/**
 * Every counted-noun table carries four Arabic forms, and they are four DIFFERENT
 * forms.
 *
 * arabic-count.test.ts proves the bands on LINES, one count at a time. That test
 * cannot see the table added tomorrow: a new noun whose `few` is a copy of its
 * `many`, or whose dual is missing, passes every per-band assertion written against
 * LINES and ships "3 إيصالاً" next to "11 إيصالاً" - the exact machine-translated
 * shape the helper exists to prevent.
 *
 * So this reads the module's own exports instead of naming a table, and holds every
 * table it finds to the whole rule. The count of tables is asserted, because a
 * reader that found none would pass this file while proving nothing.
 *
 * Mutation: setting RECEIPTS.few to 'إيصالاً' (the many form) fails the distinctness
 * assertion naming RECEIPTS.few and RECEIPTS.many; deleting RECEIPTS.twoOblique
 * fails the dual assertion naming RECEIPTS.
 */
import { describe, expect, it } from 'vitest';

import * as arabicCount from './arabic-count';
import { counted, type CountedNoun } from './arabic-count';

const REQUIRED = ['zero', 'one', 'two', 'few', 'many', 'oneEn', 'pluralEn'] as const;

/** Every exported value that is a noun table, by the fields it must have. */
function isNounTable(value: unknown): value is CountedNoun {
  if (typeof value !== 'object' || value === null) return false;
  const record = value as Record<string, unknown>;
  return REQUIRED.every((field) => typeof record[field] === 'string');
}

const tables: Array<[string, CountedNoun]> = Object.entries(arabicCount).filter(
  (entry): entry is [string, CountedNoun] => isNounTable(entry[1]),
);

describe('counted nouns: every table, every band', () => {
  it('nouns.tables-were-found: the reader sees the tables it is guarding', () => {
    // LINES and RECEIPTS are the two the product counts today. A floor rather than
    // an exact number: a third noun is welcome, a reader that finds none is not.
    expect(tables.map(([name]) => name).sort()).toEqual(
      expect.arrayContaining(['LINES', 'RECEIPTS']),
    );
  });

  it('nouns.four-forms-are-four-forms: no table repeats a form', () => {
    const problems: string[] = [];
    for (const [name, noun] of tables) {
      for (const field of REQUIRED) {
        if (!noun[field].trim()) problems.push(`${name}.${field} is empty`);
      }
      const bands: Array<'zero' | 'one' | 'two' | 'few' | 'many'> = [
        'zero',
        'one',
        'two',
        'few',
        'many',
      ];
      for (let i = 0; i < bands.length; i += 1) {
        for (let j = i + 1; j < bands.length; j += 1) {
          const left = bands[i];
          const right = bands[j];
          if (left === undefined || right === undefined) continue;
          if (noun[left] === noun[right]) {
            problems.push(`${name}.${left} and ${name}.${right} are the same word`);
          }
        }
      }
      if (noun.twoOblique !== undefined && noun.twoOblique === noun.two) {
        problems.push(`${name}.twoOblique repeats ${name}.two - drop the field instead`);
      }
    }
    expect(problems).toEqual([]);
  });

  it('nouns.every-band-is-reachable: counted() puts each count in its band', () => {
    const problems: string[] = [];
    for (const [name, noun] of tables) {
      const dual = noun.twoOblique ?? noun.two;
      // A numeral-bearing band joins its noun with a NON-BREAKING SPACE (see
      // arabic-count.test.ts for why), so the expectation is built with one rather than
      // with the space a reader would type.
      const NBSP = '\u00A0';
      const expected: Array<[number, string, string]> = [
        // Zero governs the singular in Arabic; the 11+ band starts at eleven.
        [0, `0${NBSP}${noun.zero}`, 'zero'],
        [1, noun.one, 'one'],
        [2, noun.two, 'two'],
        [2, dual, 'two (oblique)'],
        [3, `3${NBSP}${noun.few}`, 'few'],
        [10, `10${NBSP}${noun.few}`, 'few'],
        [11, `11${NBSP}${noun.many}`, 'many'],
        [100, `100${NBSP}${noun.many}`, 'many'],
      ];
      for (const [n, want, band] of expected) {
        const grammaticalCase = band === 'two (oblique)' ? 'oblique' : 'nominative';
        const got = counted(n, noun, 'ar', grammaticalCase);
        if (got !== want) problems.push(`${name}: counted(${n}, ${band}) = ${got}, want ${want}`);
      }
      if (counted(0, noun, 'ar') === `0${NBSP}${noun.many}`) {
        problems.push(`${name}: zero renders the 11+ form`);
      }
      if (counted(0, noun, 'en') !== `0 ${noun.pluralEn}`) {
        problems.push(`${name}: English zero`);
      }
      // The dual carries the number itself; a digit there is the defect.
      if (/[0-9]/.test(counted(2, noun, 'ar'))) {
        problems.push(`${name}: the dual renders a digit`);
      }
      // English has two bands and must not borrow the Arabic noun.
      if (counted(1, noun, 'en') !== noun.oneEn) problems.push(`${name}: English one`);
      if (counted(4, noun, 'en') !== `4 ${noun.pluralEn}`) problems.push(`${name}: English plural`);
    }
    expect(problems).toEqual([]);
  });
});
