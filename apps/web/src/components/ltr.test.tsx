import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import { Ltr } from '@pharmaos/ui';

// The bidi defect is not visual in the markup, so the contract is asserted as
// the two attributes that fix it: the run declares its own direction and gets
// its own bidi context.

describe('ltr run', () => {
  it('ltr.declares-its-direction', () => {
    const markup = renderToStaticMarkup(<Ltr>#f1f5f9</Ltr>);
    expect(markup).toContain('dir="ltr"');
  });

  it('ltr.isolates-itself-from-the-paragraph', () => {
    const markup = renderToStaticMarkup(<Ltr>#f1f5f9</Ltr>);
    expect(markup).toContain('unicode-bidi:isolate');
  });

  it('ltr.keeps-the-value-intact', () => {
    const markup = renderToStaticMarkup(<Ltr>01001234567</Ltr>);
    expect(markup).toContain('01001234567');
  });
});
