/**
 * SearchField: one control, two modes.
 *
 * The defect this closes: the dashboard's search carried a magnifier and a key
 * hint, the catalogue's was a bare rectangle with a placeholder. Same job, two
 * treatments. The modes are asserted here so a screen cannot quietly grow a third.
 */
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import { SearchField } from '@pharmaos/ui';

describe('search field', () => {
  it('search.palette-mode-prints-the-key-and-opens-nothing-itself', () => {
    const markup = renderToStaticMarkup(
      <SearchField mode="palette" label="Search" placeholder="Item or customer" keyHint="Ctrl K" />,
    );
    expect(markup).toContain('data-search-field="palette"');
    expect(markup).toContain('Ctrl K');
    expect(markup).toContain('aria-label="Search"');
    // A palette opener is not a form: there is nothing to submit.
    expect(markup).not.toContain('<form');
  });

  it('search.submit-mode-is-a-form-and-shows-no-key-hint', () => {
    const markup = renderToStaticMarkup(
      <SearchField
        mode="submit"
        value=""
        onChange={() => {}}
        onSubmit={() => {}}
        label="Search"
        placeholder="Search"
      />,
    );
    expect(markup).toContain('<form');
    expect(markup).toContain('data-search-field="submit"');
    expect(markup).not.toContain('Ctrl K');
  });

  it('search.icon-leads-the-dom: the magnifier is the first child, so it is inline-start in Arabic', () => {
    const markup = renderToStaticMarkup(
      <SearchField
        mode="submit"
        value=""
        onChange={() => {}}
        label="Search"
        placeholder="Search"
      />,
    );
    // The svg comes before the input, which is what puts it on the right in RTL.
    expect(markup.indexOf('<svg')).toBeGreaterThan(-1);
    expect(markup.indexOf('<svg')).toBeLessThan(markup.indexOf('<input'));
  });
});
