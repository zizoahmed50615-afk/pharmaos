import { describe, expect, it } from 'vitest';

import * as arabicCount from './arabic-count';
import { counted, LINES, type CountedNoun } from './arabic-count';

// THE JOIN, WRITTEN OUT. A numeral-bearing band puts a NON-BREAKING SPACE between the
// numeral and the noun. It is here as a function rather than as a literal for two reasons:
// a failure names the half that broke instead of showing two identical-looking strings, and
// a reader can see the join where an ordinary space looks like every other space in the file.
//
// The defect it prevents is on a screenshot, not in an opinion: at 320 the variance caveat
// wrapped between «(20» and «وحدة», so the reader got a number with no unit above a unit
// with no number.
const NBSP = '\u00A0';
const nb = (numeral: string, noun: string): string => `${numeral}${NBSP}${noun}`;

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

// The counts that matter are not 1, 2 and 11 alone: three to ten is the band where
// numeral-plus-singular looks worst, and two is the count a blocked sale usually
// has, so it gets the dual and no digit at all.
describe('counted nouns', () => {
  it('uses the singular for one', () => {
    expect(counted(1, LINES, 'ar')).toBe('صنف واحد');
  });

  it('uses the dual for two, with no digit', () => {
    expect(counted(2, LINES, 'ar')).toBe('صنفان');
    expect(counted(2, LINES, 'ar')).not.toContain('2');
  });

  it('uses the plural genitive for three to ten', () => {
    expect(counted(3, LINES, 'ar')).toBe(nb('3', 'أصناف'));
    expect(counted(4, LINES, 'ar')).toBe(nb('4', 'أصناف'));
    expect(counted(10, LINES, 'ar')).toBe(nb('10', 'أصناف'));
  });

  it('uses the singular accusative from eleven up', () => {
    expect(counted(11, LINES, 'ar')).toBe(nb('11', 'صنفاً'));
    expect(counted(25, LINES, 'ar')).toBe(nb('25', 'صنفاً'));
  });

  it('takes the oblique dual after a preposition or in a construct', () => {
    // The only band that changes with position is the dual: «من رصيد صنفين», not
    // «من رصيد صنفان». Every other count is the same in every position, which is
    // why this is a flag and not a case system.
    expect(counted(2, LINES, 'ar', 'oblique')).toBe('صنفين');
    expect(counted(1, LINES, 'ar', 'oblique')).toBe('صنف واحد');
    expect(counted(3, LINES, 'ar', 'oblique')).toBe(nb('3', 'أصناف'));
    expect(counted(11, LINES, 'ar', 'oblique')).toBe(nb('11', 'صنفاً'));
    // Default stays nominative, so no caller changes by accident.
    expect(counted(2, LINES, 'ar')).toBe('صنفان');
  });

  it('has two bands in English', () => {
    expect(counted(1, LINES, 'en')).toBe('1 line');
    expect(counted(2, LINES, 'en')).toBe('2 lines');
    expect(counted(11, LINES, 'en')).toBe('11 lines');
  });
});

describe('the join between a numeral and its noun', () => {
  // Every band that prints a digit: zero, three to ten, eleven and up.
  const numeralBands = [0, 3, 4, 7, 10, 11, 25, 26, 100];

  it('is a non-breaking space in every band that prints a digit', () => {
    for (const n of numeralBands) {
      expect(counted(n, LINES, 'ar'), `counted(${n})`).toContain(NBSP);
    }
  });

  it('is never an ordinary space after the digit', () => {
    // This is the assertion a deleted NBSP fails. A plain space passes every other test in
    // this file, because «3 أصناف» and «3 أصناف» differ by one invisible character - which is
    // exactly how the break reached a shipped screenshot.
    for (const n of numeralBands) {
      expect(counted(n, LINES, 'ar'), `counted(${n})`).not.toMatch(/[0-9] /);
    }
  });

  it('is one space, not two, and not a break opportunity on either side', () => {
    const out = counted(3, LINES, 'ar');
    expect(out).toBe(nb('3', 'أصناف'));
    expect(out.split(NBSP)).toHaveLength(2);
  });

  it('is absent where there is no digit to join', () => {
    // The singular and the dual are whole words. If a later change puts a digit back beside
    // them, that is the defect this band already fixed once.
    expect(counted(1, LINES, 'ar')).not.toContain(NBSP);
    expect(counted(2, LINES, 'ar')).not.toContain(NBSP);
    expect(counted(1, LINES, 'ar')).not.toMatch(/[0-9]/);
    expect(counted(2, LINES, 'ar')).not.toMatch(/[0-9]/);
  });

  it('holds for every noun table the module exports', () => {
    // Read from the module rather than naming the tables, so a noun added tomorrow - the
    // pager's, a caveat's, a report's - is covered by the rule the day it exists rather than
    // the day someone remembers to write a second test.
    expect(tables.length).toBeGreaterThan(0);
    for (const [name, noun] of tables) {
      for (const n of numeralBands) {
        expect(counted(n, noun, 'ar'), `${name} counted(${n})`).toContain(NBSP);
        expect(counted(n, noun, 'ar'), `${name} counted(${n})`).not.toMatch(/[0-9] /);
      }
      expect(counted(1, noun, 'ar'), `${name} one`).not.toMatch(/[0-9]/);
      expect(counted(2, noun, 'ar'), `${name} two`).not.toMatch(/[0-9]/);
    }
  });

  it('does not apply to English, where the space may break', () => {
    expect(counted(3, LINES, 'en')).toBe('3 lines');
    expect(counted(3, LINES, 'en')).not.toContain(NBSP);
  });
});
