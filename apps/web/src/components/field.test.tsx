import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import { Field } from '@pharmaos/ui';

// The contract, asserted on the markup the server renders: a label bound to its
// control, a hint and an error reachable from that control by id, and a numeric
// field that stays left-to-right inside a right-to-left page.

type FieldProps = Omit<Parameters<typeof Field>[0], 'children'>;

const html = (props: FieldProps) =>
  renderToStaticMarkup(<Field {...props}>{(control) => <input {...control} />}</Field>);

describe('field: label, control, hint and error are one relationship', () => {
  it('field.label-is-bound-to-its-control', () => {
    const markup = html({ label: 'اسم العميل' });
    const forId = /<label[^>]*for="([^"]+)"/.exec(markup)?.[1];
    expect(forId).toBeTruthy();
    expect(markup).toContain(`id="${forId}"`);
  });

  it('field.hint-is-described-by', () => {
    const markup = html({ label: 'اسم العميل', hint: 'الاسم كما في البطاقة' });
    const described = /aria-describedby="([^"]+)"/.exec(markup)?.[1];
    expect(described).toBeTruthy();
    expect(markup).toContain(`id="${described}"`);
    expect(markup).toContain('الاسم كما في البطاقة');
  });

  it('field.error-is-invalid-and-announced', () => {
    const markup = html({ label: 'رقم الهاتف', error: 'الرقم غير صالح' });
    expect(markup).toContain('aria-invalid="true"');
    expect(markup).toContain('role="alert"');
    const described = /aria-describedby="([^"]+)"/.exec(markup)?.[1];
    expect(markup).toContain(`id="${described}"`);
  });

  it('field.required-is-required-for-both', () => {
    const markup = html({ label: 'الكمية', required: true });
    expect(markup).toContain('aria-required="true"');
    expect(markup).toContain('required=""');
  });

  // This assertion replaces one that required `[direction:ltr]` on a numeric field.
  // That attribute was the defect: it forced an Arabic placeholder to lay out left to
  // right, so the hint started at the wrong end and its "2D" run came apart. Digits and
  // Latin are strong left-to-right runs in bidi without any attribute, so the direction
  // is gone and the test now holds the absence, plus the one thing `numeric` still means.
  it('field.numeric-asks-for-a-numeric-keyboard-and-leaves-direction-alone', () => {
    const markup = html({ label: 'الباركود', numeric: true });
    expect(markup).toMatch(/input[Mm]ode="decimal"/);
    expect(markup).not.toContain('[direction:ltr]');
    expect(markup).not.toContain('direction:ltr');
    expect(markup).toContain('text-start');
  });
});
