/**
 * The unit table, and the case it exists for.
 *
 * A cart line carries its unit as a free string from the API («علبة», «شريط», «قرص»),
 * and every POS sentence printed a raw numeral beside it: «المطلوب 2 علبة» at two,
 * three and eleven alike. `counted` could not reach it because a free string has no
 * table, so the table is here and this file holds it to the same four bands as the
 * rest - plus the two cases that are NOT a band: a name nobody added, and a quantity
 * that is not a whole number.
 *
 * Mutation checks, run by hand when this file was written:
 *   - deleting the «شريط» entry leaves «2 شريط» and fails the dual assertion naming شريط;
 *   - reporting on every call instead of once fails the once-per-session count;
 *   - letting a fractional quantity into the bands renders «علبتان» for 2.9 and fails.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';

// THE JOIN, WRITTEN OUT - see arabic-count.test.ts. A numeral-bearing band puts a
// NON-BREAKING SPACE between the numeral and the noun, because at 320 the phrase wrapped
// between the two and left a number with no unit. The bands that carry no digit (one, two)
// are whole words and must stay that way.
const NBSP = '\u00A0';
const nb = (numeral: string, noun: string): string => `${numeral}${NBSP}${noun}`;

import {
  countedUnit,
  resetUnknownUnitsReported,
  UNIT_NOUNS,
  unknownUnitsReportedThisSession,
} from './arabic-count';

beforeEach(() => {
  resetUnknownUnitsReported();
  vi.restoreAllMocks();
});

describe('unit nouns', () => {
  it('covers the three names the POS sends today', () => {
    expect(Object.keys(UNIT_NOUNS).sort()).toEqual(['شريط', 'علبة', 'قرص'].sort());
  });

  it.each([
    [
      'علبة',
      nb('0', 'علبة'),
      'علبة واحدة',
      'علبتان',
      'علبتين',
      nb('3', 'علب'),
      nb('4', 'علب'),
      nb('11', 'علبةً'),
    ],
    [
      'شريط',
      nb('0', 'شريط'),
      'شريط واحد',
      'شريطان',
      'شريطين',
      nb('3', 'شرائط'),
      nb('4', 'شرائط'),
      nb('11', 'شريطاً'),
    ],
    [
      'قرص',
      nb('0', 'قرص'),
      'قرص واحد',
      'قرصان',
      'قرصين',
      nb('3', 'أقراص'),
      nb('4', 'أقراص'),
      nb('11', 'قرصاً'),
    ],
  ])('%s takes the four bands', (unit, zero, one, two, twoOblique, three, four, eleven) => {
    expect(countedUnit(0, unit, 'ar')).toBe(zero);
    expect(countedUnit(1, unit, 'ar')).toBe(one);
    expect(countedUnit(2, unit, 'ar')).toBe(two);
    expect(countedUnit(2, unit, 'ar', 'oblique')).toBe(twoOblique);
    expect(countedUnit(3, unit, 'ar')).toBe(three);
    expect(countedUnit(4, unit, 'ar')).toBe(four);
    expect(countedUnit(11, unit, 'ar')).toBe(eleven);
    // Two carries the number itself: a digit next to the dual is the defect.
    expect(countedUnit(2, unit, 'ar')).not.toMatch(/[0-9]/);
  });

  it('trims the name the API sends', () => {
    expect(countedUnit(2, ' علبة ', 'ar')).toBe('علبتان');
  });

  it('has two bands in English', () => {
    expect(countedUnit(1, 'علبة', 'en')).toBe('1 pack');
    expect(countedUnit(2, 'علبة', 'en')).toBe('2 packs');
    expect(countedUnit(11, 'قرص', 'en')).toBe('11 tablets');
  });
});

describe('a unit with no table', () => {
  it('renders the numeral and the name unchanged, at every count', () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    for (const n of [0, 1, 2, 3, 4, 11]) {
      expect(countedUnit(n, 'أنبوبة', 'ar')).toBe(`${n} أنبوبة`);
    }
  });

  it('reports the unknown unit once per session, not once per row', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    countedUnit(2, 'أنبوبة');
    countedUnit(3, 'أنبوبة');
    countedUnit(4, 'أنبوبة');
    expect(warn).toHaveBeenCalledTimes(1);
    expect(unknownUnitsReportedThisSession()).toEqual(['أنبوبة']);
  });

  it('reports each unknown name separately', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    countedUnit(2, 'أنبوبة');
    countedUnit(2, 'زجاجة');
    countedUnit(2, 'أنبوبة');
    expect(warn).toHaveBeenCalledTimes(2);
    expect(unknownUnitsReportedThisSession()).toEqual(['أنبوبة', 'زجاجة']);
  });

  it('names the unit and the fix in the report', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    countedUnit(2, 'أنبوبة');
    const line = String(warn.mock.calls[0]?.[0] ?? '');
    expect(line).toContain('أنبوبة');
    expect(line).toContain('UNIT_NOUNS');
  });

  it('does not report a known unit', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    countedUnit(2, 'علبة');
    expect(warn).not.toHaveBeenCalled();
  });
});

describe('a quantity that is not a whole number', () => {
  it('leaves the name unchanged rather than claim a band', () => {
    // 2.9 packs is a shelf figure, not a count: «علبتان» would say two.
    expect(countedUnit(2.9, 'علبة', 'ar')).toBe('2.9 علبة');
    expect(countedUnit(0.5, 'شريط', 'ar')).toBe('0.5 شريط');
  });

  it('is not an unknown unit and is not reported', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    countedUnit(2.9, 'علبة');
    expect(warn).not.toHaveBeenCalled();
  });
});
