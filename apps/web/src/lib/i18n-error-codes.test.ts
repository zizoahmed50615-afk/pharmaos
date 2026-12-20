/**
 * Every error code the API can emit has a sentence in both languages.
 *
 * The i18n gate (scripts/check-i18n.mjs) checks the keys that EXIST: both
 * dictionaries define the same set, tokens line up, static and template keys
 * resolve. It cannot see a code that exists in the API and nowhere in the
 * dictionary, because from the web's side nothing is missing — the key was
 * simply never written. That gap is invisible until a pharmacist hits it, and
 * then the screen shows the general fallback sentence instead of what went
 * wrong ("Not enough stock in this batch", "The drawer does not cover this
 * payout").
 *
 * So this test reads the API's ErrorCode enum from its own source and asserts,
 * for every code:
 *   - both dictionaries have a sentence for it;
 *   - the Arabic sentence is not a copy of the English one (a pasted English
 *     string in the Arabic dictionary reads as a translation and is worse than
 *     a missing one, because nobody looks again);
 *   - errorTextForCode resolves it under both locales.
 *
 * Mutation: adding `NEW_CODE = "E-NEW-001"` to errors.py fails the first
 * assertion with the code named, which is the point — a new error must arrive
 * with the sentence a person reads.
 */

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

import { errorTextForCode, getLocale, setI18nLocale, t } from './i18n';

const here = dirname(fileURLToPath(import.meta.url));
const API_ERRORS = join(here, '../../../api/src/pharmaos_api/errors.py');

function apiErrorCodes(): string[] {
  const source = readFileSync(API_ERRORS, 'utf8');
  return [...source.matchAll(/=\s*"(E-[A-Z]+-\d+)"/g)].map((match) => match[1]!);
}

describe('error messages: every API code speaks both languages', () => {
  const codes = apiErrorCodes();

  it('errors.enum-is-readable: the API enum was actually parsed', () => {
    // A reader that silently finds nothing would pass every test below.
    expect(codes.length).toBeGreaterThan(80);
    expect(new Set(codes).size).toBe(codes.length);
  });

  it('errors.every-code-has-both-sentences: no code falls back to the generic line', () => {
    setI18nLocale('ar');
    const missingAr = codes.filter((code) => errorTextForCode(code) === null);
    setI18nLocale('en');
    const missingEn = codes.filter((code) => errorTextForCode(code) === null);
    expect({ missingAr, missingEn }).toEqual({ missingAr: [], missingEn: [] });
  });

  it('errors.arabic-is-not-english-copied: an Arabic screen never shows the English line', () => {
    setI18nLocale('en');
    const english = new Map(codes.map((code) => [code, errorTextForCode(code)]));
    setI18nLocale('ar');
    const copied = codes.filter(
      (code) => errorTextForCode(code) === english.get(code) && /\s/.test(english.get(code) ?? ''),
    );
    expect(copied).toEqual([]);
  });

  it('errors.code-resolves-under-the-locale-it-was-asked-in', () => {
    // The resolver falls back to the default locale's text, so a code present
    // only in English would answer under 'ar' too. Comparing the two answers
    // for a sample proves the Arabic dictionary is the one being read.
    const sample = ['E-STK-001', 'E-AUTH-002', 'E-CSH-003'];
    for (const code of sample) {
      setI18nLocale('en');
      const en = errorTextForCode(code);
      setI18nLocale('ar');
      const ar = errorTextForCode(code);
      expect(en, `${code} has no English text`).toBeTruthy();
      expect(ar, `${code} has no Arabic text`).toBeTruthy();
      expect(ar).not.toBe(en);
      expect(getLocale()).toBe('ar');
    }
    expect(t('errors.E-SYS-001')).toBeTruthy();
  });
});
