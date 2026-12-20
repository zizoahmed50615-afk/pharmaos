/**
 * The device-clock line, rendered headless.
 *
 * It exists because a till set to UTC prints a legally wrong time on every receipt and
 * nothing on the screen would say so. Two things have to be right in the markup: the
 * two zone names are shown as data (never translated, never guessed), and the sentence
 * is a dictionary string in the reader's language rather than a raw key.
 */

import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import { setI18nLocale } from '@/lib/i18n';

import { TimezoneNoticeLine } from './timezone-notice';

const line = (onDismiss: () => void = () => undefined) => (
  <TimezoneNoticeLine device="UTC" market="Africa/Cairo" onDismiss={onDismiss} />
);

describe('device timezone notice', () => {
  it('names both zones in Arabic and says which one receipts will print in', () => {
    setI18nLocale('ar');
    const markup = renderToStaticMarkup(line());

    // The zone identifiers are data: they are the same in every language.
    expect(markup).toContain('UTC');
    expect(markup).toContain('Africa/Cairo');
    expect(markup).toContain('الفواتير');
    // Not a raw key, which is what a missing dictionary entry renders.
    expect(markup).not.toContain('shell.timezone_mismatch');
    expect(markup).not.toContain('{device}');
    expect(markup).not.toContain('{market}');
  });

  it('says the same thing in English', () => {
    setI18nLocale('en');
    const markup = renderToStaticMarkup(line());
    expect(markup).toContain('UTC');
    expect(markup).toContain('Africa/Cairo');
    // The apostrophe is HTML-escaped in the markup, so match the sentence, not the quote.
    expect(markup).toContain('Receipts will print in the device');
    setI18nLocale('ar');
  });

  it('is a status line with a dismiss control, not a modal', () => {
    setI18nLocale('ar');
    const markup = renderToStaticMarkup(line());
    expect(markup).toContain('role="status"');
    expect(markup).toContain('<button');
    expect(markup).not.toContain('role="dialog"');
  });
});
