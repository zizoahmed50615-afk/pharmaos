/**
 * Every reason an e-receipt row can carry has a sentence in both languages, and the authority's
 * own words are never rendered as if this product had written them.
 *
 * THE POPULATION IS READ FROM THE API, NOT COPIED HERE. `ereceipt_reasons.SENTENCES` is the closed
 * set of codes the API can store; a code added there with no Arabic sentence would show a
 * pharmacist a blank cell on the one screen he reads when a government document was refused. The
 * same reading covers `QUOTED`, so the web cannot disagree with the API about which reasons are
 * quotations - the failure mode of a copied list is an authority's refusal rendered in our voice.
 *
 * Mutation: adding a code to SENTENCES with no dictionary entry fails the first test with the code
 * named; adding it to QUOTED with no quotation in its parameters fails the last one.
 */

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

import { ERECEIPT_REASON_CODES, ereceiptReasonView } from './ereceipt-state';
import { setI18nLocale, textForKeyIn } from './i18n';

const here = dirname(fileURLToPath(import.meta.url));
const API_REASONS = join(
  here,
  '../../../api/src/pharmaos_api/services/compliance/ereceipt_reasons.py',
);

const source = readFileSync(API_REASONS, 'utf8');

function reasonCodes(): string[] {
  const start = source.indexOf('SENTENCES: dict[str, str] = {');
  expect(start, 'the SENTENCES table was not found in the API module').toBeGreaterThan(-1);
  const block = source.slice(start, source.indexOf('\n}\n', start));
  return [...block.matchAll(/^\s{4}"([a-z_]+)":/gm)].map((m) => m[1]!);
}

function quotedCodes(): string[] {
  const match = /QUOTED: frozenset\[str\] = frozenset\(\{([^}]*)\}\)/.exec(source);
  expect(match, 'the QUOTED set was not found in the API module').not.toBeNull();
  return [...match![1]!.matchAll(/"([a-z_]+)"/g)].map((m) => m[1]!);
}

function paramsFor(code: string): Record<string, unknown> {
  // The parameters each code actually carries, as the API writes them.
  if (code === 'authority_refused') return { authority_message: 'issuer RIN does not match' };
  if (code === 'authority_marked_invalid') return { status: 'Invalid', reasons: ['item code'] };
  if (code === 'unconfirmed_exhausted' || code === 'retryable_exhausted') return { attempts: 3, detail: 'ETIMEDOUT' };
  if (code === 'config_fault') return { delay_seconds: 60, detail: 'bad key' };
  return { detail: 'KeyError: seller' };
}

describe('e-receipt reasons: a code, a sentence in each language, and the authority quoted', () => {
  const codes = reasonCodes();
  const quoted = quotedCodes();

  it('reasons.the-api-population-is-readable', () => {
    // A reader that silently finds nothing would pass every test below.
    expect(codes.length).toBeGreaterThanOrEqual(14);
    expect(new Set(codes).size).toBe(codes.length);
    expect(quoted.length).toBeGreaterThanOrEqual(2);
    for (const code of quoted) expect(codes).toContain(code);
  });

  it('reasons.this-build-can-render-every-code-the-api-writes', () => {
    // The renderer holds a literal key per code; a code the API can write with no line there is a
    // blank cell on the screen, and this is the test that names it.
    const unrenderable = codes.filter((code) => !ERECEIPT_REASON_CODES.includes(code));
    expect(unrenderable).toEqual([]);
  });

  it('reasons.every-code-has-both-sentences', () => {
    const missing = codes.filter(
      (code) =>
        textForKeyIn(`ereceipt.reason.${code}`, 'ar') === null ||
        textForKeyIn(`ereceipt.reason.${code}`, 'en') === null,
    );
    expect(missing).toEqual([]);
  });

  it('reasons.arabic-is-not-english-copied', () => {
    const copied = codes.filter(
      (code) =>
        textForKeyIn(`ereceipt.reason.${code}`, 'ar') ===
        textForKeyIn(`ereceipt.reason.${code}`, 'en'),
    );
    expect(copied).toEqual([]);
  });

  it('reasons.ours-render-as-a-sentence-with-the-detail-apart', () => {
    setI18nLocale('ar');
    for (const code of codes.filter((c) => !quoted.includes(c))) {
      const view = ereceiptReasonView({
        status: 'failed',
        last_error: 'the English rendering',
        last_error_code: code,
        last_error_params: paramsFor(code),
        invalid_reasons: null,
      });
      expect({ code, kind: view?.kind }).toEqual({ code, kind: 'ours' });
      if (view?.kind !== 'ours') continue;
      // The sentence is the dictionary's, not the key and not the stored English.
      expect(view.text).not.toContain('ereceipt.reason.');
      expect(view.text).not.toBe('the English rendering');
      expect(view.text.length).toBeGreaterThan(10);
      expect(view.detail).toBe(String(paramsFor(code).detail ?? 'KeyError: seller'));
    }
  });

  it('reasons.the-authority-is-quoted-and-never-translated', () => {
    setI18nLocale('ar');
    for (const code of quoted) {
      const params = paramsFor(code);
      const view = ereceiptReasonView({
        status: 'rejected',
        last_error: 'the English rendering',
        last_error_code: code,
        last_error_params: params,
        invalid_reasons: null,
      });
      expect({ code, kind: view?.kind }).toEqual({ code, kind: 'quotation' });
      if (view?.kind !== 'quotation') continue;
      // The lead-in is Arabic, the quotation is the authority's own characters.
      expect(view.lead).toBe(textForKeyIn(`ereceipt.reason.${code}`, 'ar'));
      const expected =
        code === 'authority_refused' ? 'issuer RIN does not match' : 'Invalid: item code';
      expect(view.quoted).toBe(expected);
    }
  });

  it('reasons.a-row-written-before-the-code-is-labelled-legacy', () => {
    setI18nLocale('ar');
    const view = ereceiptReasonView({
      status: 'failed',
      last_error: 'the receipt payload could not be built from the sale: KeyError',
      last_error_code: null,
      last_error_params: null,
      invalid_reasons: null,
    });
    expect(view).toEqual({
      kind: 'legacy',
      text: 'the receipt payload could not be built from the sale: KeyError',
    });
  });

  it('reasons.an-invalid-verdict-without-a-code-still-quotes-the-authority', () => {
    setI18nLocale('ar');
    const view = ereceiptReasonView({
      status: 'invalid',
      last_error: 'the authority marked this receipt Invalid: item code',
      last_error_code: null,
      last_error_params: null,
      invalid_reasons: { reasons: ['item code'] },
    });
    expect(view?.kind).toBe('quotation');
    if (view?.kind !== 'quotation') return;
    expect(view.quoted).toBe('item code');
    expect(view.lead).toBe(textForKeyIn('ereceipt.reason.authority_marked_invalid', 'ar'));
  });
});
