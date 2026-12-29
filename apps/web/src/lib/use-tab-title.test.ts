import { describe, expect, it } from 'vitest';

import { documentTitle } from './use-tab-title';

/**
 * THE BROWSER TAB, which disagreed with the app's own tab on every record page until 27 Dec 2026.
 *
 * The strip carried the record's name and document.title carried the product's, so a person with
 * five windows open saw five identical browser tabs. These arms pin the shape: the name when there
 * is one, the product alone when there is not, and never an id.
 */
describe('documentTitle', () => {
  it('names the record and keeps the product identifiable', () => {
    expect(documentTitle('صاحب الصيدلية')).toBe('صاحب الصيدلية — PharmaOS');
  });

  it('says the product alone while the read is in flight', () => {
    expect(documentTitle(null)).toBe('PharmaOS');
    expect(documentTitle(undefined)).toBe('PharmaOS');
  });

  it('never puts an empty name in front of the product', () => {
    // An empty string is what a page passes when a record exists but has no name yet; " — PharmaOS"
    // in a window title is worse than the product name alone.
    expect(documentTitle('')).toBe('PharmaOS');
  });
});
