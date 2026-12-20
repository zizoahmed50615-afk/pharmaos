/**
 * The sentences, at the counts that change the noun.
 *
 * arabic-count.test.ts proves the helper and arabic-count-units.test.ts proves the
 * unit table. Neither can see a call site that hands the template a raw number, or a
 * template that still writes the noun itself: the census found four POS rows doing
 * exactly that with a helper sitting in the next import, and one row where the helper
 * was applied to the number while the noun still came from the unit name, so it said
 * «علبتان علبة».
 *
 * So this file renders the catalogue templates through the same helper the screens
 * use and asserts the sentence, at 1, 2, 3, 4 and 11. A call site that regresses
 * fails here by name.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { renderAlertTemplate } from './alert-message';
import {
  counted,
  countedUnit,
  CHARACTERS,
  PRODUCTS,
  resetUnknownUnitsReported,
} from './arabic-count';
import { dictionaries, t } from './i18n';

beforeEach(() => {
  resetUnknownUnitsReported();
  vi.restoreAllMocks();
});


describe('POS: insufficient stock line', () => {
  // The sentence carries four figures: the quantity asked and the same quantity in the
  // smallest unit, then the shelf's answer in both. Every one of them is a counted
  // noun, and the non-breaking space the branch's typography uses between a figure and
  // its bracketed pair is kept.
  const line = (
    qty: number,
    unit: string,
    smallestUnit: string,
    available: number,
    smallest: number,
  ): string =>
    t('pos.insufficient_stock_line', {
      asked: countedUnit(qty, unit, 'ar'),
      askedSmallest: countedUnit(qty * 10, smallestUnit, 'ar'),
      available: countedUnit(available, unit, 'ar'),
      smallest: countedUnit(smallest, smallestUnit, 'ar'),
    });

  it('says the dual at two, in both units', () => {
    expect(line(2, 'علبة', 'قرص', 0, 0)).toBe(
      'المطلوب علبتان\u00A0(20\u00A0قرصاً)، المتاح 0\u00A0علبة\u00A0(0\u00A0قرص)',
    );
  });

  it('says the plural genitive from three to ten', () => {
    expect(line(3, 'علبة', 'قرص', 0, 0)).toBe(
      'المطلوب 3\u00A0علب\u00A0(30\u00A0قرصاً)، المتاح 0\u00A0علبة\u00A0(0\u00A0قرص)',
    );
    expect(line(4, 'شريط', 'قرص', 0, 0)).toBe(
      'المطلوب 4\u00A0شرائط\u00A0(40\u00A0قرصاً)، المتاح 0\u00A0شريط\u00A0(0\u00A0قرص)',
    );
  });

  it('says the singular accusative from eleven up', () => {
    expect(line(11, 'قرص', 'قرص', 0, 0)).toBe(
      'المطلوب 11\u00A0قرصاً\u00A0(110\u00A0قرصاً)، المتاح 0\u00A0قرص\u00A0(0\u00A0قرص)',
    );
  });

  it('says the singular for one', () => {
    expect(line(1, 'علبة', 'قرص', 0, 0)).toBe(
      'المطلوب علبة واحدة\u00A0(10\u00A0أقراص)، المتاح 0\u00A0علبة\u00A0(0\u00A0قرص)',
    );
  });
});

describe('POS: oversell facts', () => {
  it('counts both figures in the line unit', () => {
    expect(
      t('pos.oversell_facts', {
        asked: countedUnit(2, 'علبة', 'ar'),
        available: countedUnit(1, 'علبة', 'ar'),
      }),
    ).toBe('المطلوب علبتان، المتاح علبة واحدة');
  });
});

describe('POS: alternatives line facts', () => {
  const facts = (qty: number, unit: string): string =>
    t('pos.alternatives_line_facts', {
      qty: countedUnit(qty, unit, 'ar'),
      total: '12.50\u00A0ج.م',
    });

  it('says the noun once', () => {
    // The defect this replaces: counted() returned the phrase AND the template printed
    // the unit name beside it - «المطلوب: علبتان علبة».
    expect(facts(2, 'علبة')).toBe('المطلوب: علبتان · إجمالي السطر: 12.50\u00A0ج.م');
    expect(facts(2, 'علبة')).not.toContain('علبتان علبة');
  });

  it('follows the unit the line carries', () => {
    expect(facts(3, 'شريط')).toBe('المطلوب: 3\u00A0شرائط · إجمالي السطر: 12.50\u00A0ج.م');
    expect(facts(11, 'قرص')).toBe('المطلوب: 11\u00A0قرصاً · إجمالي السطر: 12.50\u00A0ج.م');
  });

  it('counts every figure in the small variant too', () => {
    expect(
      t('pos.alternatives_line_facts_small', {
        qty: countedUnit(2, 'علبة', 'ar'),
        qtySmallest: countedUnit(20, 'قرص', 'ar'),
        available: countedUnit(0, 'علبة', 'ar'),
        availableSmallest: countedUnit(0, 'قرص', 'ar'),
        total: '12.50\u00A0ج.م',
      }),
    ).toBe(
      'المطلوب: علبتان\u00A0(20\u00A0قرصاً) · المتاح: 0\u00A0علبة\u00A0(0\u00A0قرص) · إجمالي السطر: 12.50\u00A0ج.م',
    );
  });
});

describe('tills: printer characters', () => {
  it('counts the characters in the sentence', () => {
    expect(t('tills.printer_test_boxes', { count: counted(2, CHARACTERS, 'ar') })).toBe(
      'الورقة ناقصة: حرفان لا تعرفها الطابعة، وتُطبع مربعات مكانها.',
    );
    expect(t('tills.printer_test_boxes', { count: counted(11, CHARACTERS, 'ar') })).toBe(
      'الورقة ناقصة: 11\u00A0حرفاً لا تعرفها الطابعة، وتُطبع مربعات مكانها.',
    );
  });
});

describe('catalogue trust: coverage axis', () => {
  it('counts the products the axis is complete on', () => {
    // Oblique, because the phrase follows «في» - the same flag the page passes.
    // THE COPY MOVED AND THIS ASSERTION DID NOT. 1aa14362 gave all five axis cells one vocabulary
    // («متوفر في N • ناقص في M», with a literal 0 where nothing is missing) because the fifth cell read
    // «مكتمل في 47» and the same column answered the same question two ways. The assertion below is about the
    // site's copy, so it follows the copy; the grammar it used to guard is guarded by arabic-count.test.ts.
    expect(t('trust.coverage.axis_all', { present: counted(2, PRODUCTS, 'ar', 'oblique') })).toBe(
      'متوفر في صنفين • ناقص في 0',
    );
    expect(t('trust.coverage.axis_all', { present: counted(3, PRODUCTS, 'ar', 'oblique') })).toBe(
      'متوفر في 3\u00A0أصناف • ناقص في 0',
    );
    expect(t('trust.coverage.axis_all', { present: counted(11, PRODUCTS, 'ar', 'oblique') })).toBe(
      'متوفر في 11\u00A0صنفاً • ناقص في 0',
    );
  });
});

describe('alerts: the count that is a noun, and the count that is a label', () => {
  const render = (key: string, rule: string, params: Record<string, string | number>): string =>
    renderAlertTemplate(dictionaries.ar[key] ?? key, params, rule);

  it('missing_location counts the products', () => {
    expect(render('alerts.msg.missing_location', 'missing_location', { count: 2 })).toBe(
      'يوجد صنفان بمخزون بلا مكان مسجل',
    );
    expect(render('alerts.msg.missing_location', 'missing_location', { count: 3 })).toBe(
      'يوجد 3\u00A0أصناف بمخزون بلا مكان مسجل',
    );
    expect(render('alerts.msg.missing_location', 'missing_location', { count: 11 })).toBe(
      'يوجد 11\u00A0صنفاً بمخزون بلا مكان مسجل',
    );
  });

  it('tt_report_failed takes the oblique dual after أكثر من', () => {
    expect(
      render('alerts.msg.tt_report_failed', 'tt_report_failed', { retries: 2, count: 5 }),
    ).toBe('أحداث تتبّع فاشلة بعد أكثر من محاولتين: 5');
    expect(
      render('alerts.msg.tt_report_failed', 'tt_report_failed', { retries: 3, count: 5 }),
    ).toBe('أحداث تتبّع فاشلة بعد أكثر من 3\u00A0محاولات: 5');
  });

  it('leaves a count that is a label alone', () => {
    // The rule map must not reach another rule's `count`: here it follows a colon and
    // nothing counts it, so a noun there would be a new defect.
    expect(render('alerts.msg.ereceipt_backlog', 'ereceipt_backlog', { hours: 3, count: 2 })).toBe(
      'فواتير إلكترونية معلّقة أكثر من 3\u00A0ساعات: 2',
    );
  });
});

describe('no unit placeholder survives', () => {
  it.each([
    'pos.insufficient_stock_line',
    'pos.insufficient_stock_line_converted',
    'pos.oversell_facts',
    'pos.alternatives_line_facts',
    'pos.alternatives_line_facts_small',
    'pos.insufficient_stock_line_small',
  ])('%s carries the noun in the phrase, not as a token', (key) => {
    for (const locale of ['ar', 'en'] as const) {
      const template = dictionaries[locale][key] ?? '';
      expect(template).not.toContain('{unit}');
      expect(template).not.toContain('{smallestUnit}');
    }
  });
});
