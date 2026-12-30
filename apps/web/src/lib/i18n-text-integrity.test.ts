/**
 * The text a person reads, checked for the two things a picture does not catch.
 *
 * THE INSTANCE, 30 December 2026, on a rendered frame: the safety sentence on the privacy screen
 * shipped as «... كـ«حساسية مسجَّلة» — هوية ممنوحة» بلأ اسم ولا هاتف ...» - a misspelling, a stray
 * closing guillemet, and a word that said the opposite of the sentence ("a granted identity"). Three
 * defects in the one sentence on that page that carries clinical weight, and none of them was caught
 * by a render test, a typecheck or a visual review.
 *
 * So the two rules that a machine can hold:
 *   1. GUILLEMETS BALANCE. Every « in a dictionary value has a » after it and every » has a « before
 *      it, within the same string. An unbalanced mark is not a style question: it swallows the rest
 *      of the sentence for a reader.
 *   2. A KNOWN TYPO LIST. Not a spell checker - a short list of mistakes this product has actually
 *      shipped, which is the only list that can be kept honest. Add to it when one is found.
 */
import { describe, expect, it } from 'vitest';

import { dictionaries } from './i18n';

/** Mistakes that have reached a screen in this product. Short on purpose: it is evidence, not a spell check. */
const KNOWN_TYPOS = [
  { wrong: 'بلأ', right: 'بلا', note: 'privacy safety sentence, 30 Dec 2026' },
  { wrong: 'انشاء الله', right: 'إن شاء الله', note: 'hamza on the alif' },
  { wrong: 'أنشاء', right: 'إنشاء', note: 'hamza on the alif' },
];

function guillemetsBalanced(value: string): boolean {
  let depth = 0;
  for (const char of value) {
    if (char === '«') depth += 1;
    if (char === '»') depth -= 1;
    if (depth < 0 || depth > 1) return false;
  }
  return depth === 0;
}

describe('dictionary text integrity', () => {
  it('i18n.guillemets-balance: no sentence swallows its own end', () => {
    const broken: string[] = [];
    for (const [locale, dictionary] of Object.entries(dictionaries)) {
      for (const [key, value] of Object.entries(dictionary)) {
        if (!guillemetsBalanced(value)) broken.push(`${locale}:${key}`);
      }
    }
    expect(broken, `unbalanced « » in: ${broken.join(', ')}`).toEqual([]);
  });

  it('i18n.known-typos: the mistakes this product has shipped stay out', () => {
    const found: string[] = [];
    for (const [locale, dictionary] of Object.entries(dictionaries)) {
      for (const [key, value] of Object.entries(dictionary)) {
        for (const typo of KNOWN_TYPOS) {
          if (value.includes(typo.wrong)) found.push(`${locale}:${key} has «${typo.wrong}»`);
        }
      }
    }
    expect(found, found.join('; ')).toEqual([]);
  });
});
