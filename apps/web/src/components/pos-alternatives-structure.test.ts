/**
 * Structure: the substitutes sheet has exactly one scroller, and the note is not in it.
 *
 * The footer states the rule for substituting. It was a child of the sheet's own
 * scroll container, which worked only while the content happened to fit: a third
 * candidate or a longer warning would have scrolled the note away with the list,
 * which is the defect the sheet was changed to remove. Structure, not content, so
 * it is guarded here.
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const page = readFileSync(
  fileURLToPath(new URL('../app/(app)/pos/page.tsx', import.meta.url)),
  'utf8',
);

const sheet = (() => {
  const start = page.indexOf('data-pos-alternatives=""');
  const end = page.indexOf('{altQuery.data && altQuery.data.items.length > 0 &&', start);
  return page.slice(start, end);
})();

describe('substitutes sheet structure', () => {
  it('sheet.clips-instead-of-scrolling: one scroller, and it is the list', () => {
    expect(sheet).toContain('overflow-hidden');
    expect(sheet).not.toContain('max-sm:overflow-y-auto');
    // The list is the scroller, and it can shrink so the cap actually bites.
    expect(sheet).toContain('min-h-0 flex-1 overflow-y-auto');
  });

  it('sheet.note-is-a-sibling-of-the-list: the rule never scrolls away', () => {
    // THE LITERAL MOVED, THE STRUCTURE DID NOT. This read `altQuery.data.note` until 83218d3 (30 Dec
    // 2026, 16:00) bound the alternatives where they are read - `const alternatives = altQuery.data ??
    // null` - so the panel now prints `alternatives.note`. The test named a literal the product owns,
    // and when the product renamed it the assertion failed about a note that was still exactly where
    // it should be. It names the expression the sheet prints now.
    const note = page.indexOf('alternatives.note', page.indexOf('data-pos-alternatives=""'));
    expect(note).toBeGreaterThan(-1);
    // The list's closing tag comes before the note, so the note is outside it.
    const listOpen = page.indexOf(
      'min-h-0 flex-1 overflow-y-auto',
      page.indexOf('data-pos-alternatives=""'),
    );
    const listClose = page.indexOf('</div>', page.indexOf('))}', listOpen));
    expect(listOpen).toBeGreaterThan(-1);
    expect(note).toBeGreaterThan(listClose);
    // And the note itself does not scroll or shrink.
    expect(page.slice(note - 400, note)).toContain('shrink-0');
  });
});
