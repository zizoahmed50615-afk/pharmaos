import { describe, expect, it } from 'vitest';

import {
  clipOnWordBoundary,
  fitToWidth,
  strengthAnchoredOneLine,
  westernDigitsInName,
  wholeTextForWrap,
  wouldLoseStrength,
} from './text';

describe('clipOnWordBoundary', () => {
  it('text.a-label-that-fits-is-returned-unchanged', () => {
    expect(clipOnWordBoundary('بانادول 500 مجم', 40)).toBe('بانادول 500 مجم');
    // Exactly the budget is still a fit: no ellipsis on a name that is not cut.
    expect(clipOnWordBoundary('بانادول', 7)).toBe('بانادول');
  });

  it('text.a-cut-lands-on-a-word-boundary-and-never-mid-word', () => {
    const out = clipOnWordBoundary('كاندى ازرق 150 مللى رجال', 14);
    expect(out.endsWith('…')).toBe(true);
    expect(out).not.toContain('ملل…');
    // Every kept word is a whole word of the original.
    for (const word of out.replace('…', '').split(' ')) {
      expect('كاندى ازرق 150 مللى رجال').toContain(word);
    }
  });

  it('text.a-digit-run-is-kept-whole-or-dropped-whole', () => {
    // The budget lands inside "150": the run is dropped, not halved into "15".
    const out = clipOnWordBoundary('كاندى ازرق 150 مللى', 14);
    expect(out).not.toContain('15…');
    expect(out).not.toContain('1…');
    expect(out.replace('…', '')).not.toMatch(/1$/);
  });

  it('text.a-strength-with-a-separator-is-not-cut-inside-the-number', () => {
    const out = clipOnWordBoundary('شامبو جولد 3*1 500 مل', 15);
    expect(out).not.toContain('3*…');
    expect(out).not.toContain('50…');
  });

  it('text.a-single-token-longer-than-the-budget-is-cut-and-marked', () => {
    expect(clipOnWordBoundary('باراسيتامول', 6)).toBe('باراسي…');
  });

  it('text.a-label-that-is-only-digits-is-cut-and-marked', () => {
    expect(clipOnWordBoundary('1234567890', 4)).toBe('1234…');
  });

  it('text.a-zero-budget-does-not-throw', () => {
    expect(clipOnWordBoundary('بانادول', 0)).toBe('…');
  });
});

describe('fitToWidth', () => {
  // Ten pixels a character, so the arithmetic in these tests is checkable by eye.
  const measure = (s: string) => [...s].length * 10;

  it('text.text-that-fits-is-untouched', () => {
    expect(fitToWidth('بانادول', 200, measure)).toBe('بانادول');
  });

  it('text.the-budget-comes-from-the-measurement-not-a-character-count', () => {
    // 85px fits 8 characters, and the cut is then taken back to a word boundary.
    expect(fitToWidth('كاندى ازرق 150 مللى', 85, measure)).toBe('كاندى…');
    // The same text with a wider measure keeps more of it: the budget moved, not
    // the rule.
    expect(fitToWidth('كاندى ازرق 150 مللى', 125, measure)).toBe('كاندى ازرق…');
  });

  it('text.a-zero-or-negative-width-does-not-throw', () => {
    expect(fitToWidth('بانادول', 0, measure)).toBe('…');
    expect(fitToWidth('بانادول', -5, measure)).toBe('…');
  });

  it('text.the-ellipsis-fits-inside-the-width-too', () => {
    // Ten pixels a character including the ellipsis: nothing the function
    // returns may be wider than the box it was given, or the row wraps.
    for (const width of [45, 85, 100, 135]) {
      const out = fitToWidth('كاندى ازرق 150 مللى رجال', width, measure);
      expect(measure(out)).toBeLessThanOrEqual(width);
    }
  });

  it('text.no-width-produces-a-result-wider-than-the-box', () => {
    // The contract that was broken: a return path that handed back the whole string.
    // ClippedText clips with this, so anything wider than the box wraps inside a row
    // that is one line high, and the row overlaps the next one.
    const names = [
      'أموكسيسيلين 500 مجم',
      'أوجمنتين 1 جم',
      'ترامادول 50 مجم',
      'فيتامين د 5000 وحدة',
      'ميتفورمين 850 مجم',
      'إنسولين لانتوس',
      'شامبو جولد 3*1 500 مل',
      'كاندى ازرق 150 مللى رجال',
    ];
    for (const name of names) {
      for (let width = 40; width <= 260; width += 10) {
        const out = fitToWidth(name, width, measure);
        expect(measure(out)).toBeLessThanOrEqual(width);
      }
    }
  });

  it('text.the-strength-is-kept-whenever-a-usable-name-can-be-kept', () => {
    // wouldLoseStrength is what lets the caller choose wrapping over clipping, so it
    // has to agree with fitToWidth: whenever it says the strength survives, the digits
    // are in the output.
    const names = ['أموكسيسيلين 500 مجم', 'ترامادول 50 مجم', 'ميتفورمين 850 مجم'];
    for (const name of names) {
      const digits = name.match(/[0-9\u0660-\u0669]+/)?.[0] ?? '';
      for (let width = 40; width <= 260; width += 10) {
        const out = fitToWidth(name, width, measure);
        if (!wouldLoseStrength(name, width, measure)) {
          expect(out).toContain(digits);
        }
      }
    }
  });

  it('text.the-wrapped-text-keeps-its-strength-in-one-piece', () => {
    // The caller renders this instead of the clip, so the strength may not break across
    // lines there either: "أوجمنتين 1" and "جم" on the next line reads as two things.
    expect(wholeTextForWrap('أوجمنتين 1 جم')).toBe('أوجمنتين 1\u00A0جم');
    expect(wholeTextForWrap('كونجستال')).toBe('كونجستال');
  });

  it('text.the-clip-still-respects-digit-runs', () => {
    const out = fitToWidth('شامبو جولد 3*1 500 مل', 130, measure);
    expect(out).not.toContain('50…');
    expect(out).not.toContain('3*…');
  });
});

describe('strengthAnchoredOneLine', () => {
  // A crude measurer: one unit per character, so a budget in "characters".
  const measure = (s: string) => [...s].length;

  it('text.keeps-the-name-and-the-strength-with-its-unit', () => {
    // Measured on the 390 frame: the earlier policy rendered "أموكسيل 250 مجم 20 كبسولة" as
    // "… 20 كبسولة" (the row said the pack size and not the drug), and the next attempt
    // rendered "أموكسيل 250…" (the unit lost, so "250" could be mg or ml). The cut now drops
    // trailing words: the name, the strength and its unit survive, and the pack form is what
    // goes.
    const out = strengthAnchoredOneLine('أموكسيل 250 مجم 20 كبسولة', 18, measure);
    expect(out.startsWith('أموكسيل')).toBe(true);
    expect(out).toContain('250 مجم');
    expect(out.endsWith('…')).toBe(true);
    expect([...out].length).toBeLessThanOrEqual(18);
  });

  it('text.when-the-box-cannot-hold-the-strength-the-name-is-what-stays', () => {
    // "20 كبسولة" with no drug name is the failure the policy exists to prevent.
    const out = strengthAnchoredOneLine('أموكسيل 250 مجم 20 كبسولة', 9, measure);
    expect(out.startsWith('أموكسيل')).toBe(true);
    expect(out).not.toContain('مجم');
  });

  it('text.a-name-with-no-strength-keeps-its-beginning', () => {
    const out = strengthAnchoredOneLine('إنسولين لانتوس', 8, measure);
    expect(out.startsWith('إنسولين')).toBe(true);
  });
});

describe('westernDigitsInName', () => {
  it('text.a-strength-is-printed-the-way-the-package-prints-it', () => {
    // The zero's ink is 2x2 device pixels at 16px in this name's font, so the strength is set in the
    // digits the pharmacist reads off the box instead.
    expect(westernDigitsInName('ديمو ميتفورمين ٢٠٠')).toBe('ديمو ميتفورمين 200');
    expect(westernDigitsInName('ديمو أموكسيسيلين ٥٠٠/١٢٥')).toBe('ديمو أموكسيسيلين 500/125');
    expect(westernDigitsInName('فيتامين د ٥٠٠٠')).toBe('فيتامين د 5000');
  });

  it('text.nothing-but-a-digit-is-ever-changed', () => {
    // No split and no parser: the name that comes out has the same characters in the same order,
    // which is what keeps a trade name ending in a number from being rearranged or dropped.
    const names = ['بنادول تجريبي ٥٠٠', 'إنسولين لانتوس', 'أوجمنتين ١ جم', 'كافيه ٢٤ ساعة'];
    for (const name of names) {
      const out = westernDigitsInName(name);
      expect([...out]).toHaveLength([...name].length);
      expect(out.replace(/[0-9]/g, '')).toBe(name.replace(/[٠-٩]/g, ''));
    }
    expect(westernDigitsInName('إنسولين لانتوس')).toBe('إنسولين لانتوس');
  });

  it('text.extended-arabic-indic-digits-are-read-too', () => {
    expect(westernDigitsInName('ديمو ۲۰۰')).toBe('ديمو 200');
  });
});
