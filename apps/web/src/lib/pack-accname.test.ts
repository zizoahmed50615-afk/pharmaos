import { describe, expect, it, vi } from 'vitest';

import { accName } from '../../harness/accname.mjs';

/**
 * THE PACK'S `name` FIELD MUST BE ABLE TO FAIL.
 *
 * It was `aria-label || textContent || placeholder`, which always answers: the purchases lane reported a
 * `name` finding that could not have failed because the field was never empty. These cases are the rungs
 * of the accessible-name order plus the one that matters most - a text field whose only words are a
 * placeholder records NO name, so an assertion on it can be red.
 */
const fake = (
  attrs: Record<string, string>,
  text = '',
  extra: { tagName?: string; labels?: { textContent: string }[]; wrapping?: unknown } = {},
) => ({
  tagName: extra.tagName ?? 'BUTTON',
  textContent: text,
  labels: extra.labels,
  closest: () => extra.wrapping ?? null,
  getAttribute: (name: string) => attrs[name] ?? null,
});

describe('accName', () => {
  it('prefers aria-label over everything', () => {
    const el = fake({ 'aria-label': 'حفظ الفاتورة' }, 'حفظ');
    expect(accName(el)).toEqual({ name: 'حفظ الفاتورة', nameSource: 'aria-label' });
  });

  it('resolves aria-labelledby to the text of the ids it names', () => {
    const nodes: Record<string, { textContent: string }> = {
      'field-qty': { textContent: 'الكمية' },
      'field-unit': { textContent: 'الوحدة' },
    };
    vi.stubGlobal('document', { getElementById: (id: string) => nodes[id] ?? null });
    const el = fake({ 'aria-labelledby': 'field-qty field-unit' }, '');
    expect(accName(el)).toEqual({ name: 'الكمية الوحدة', nameSource: 'aria-labelledby' });
    vi.unstubAllGlobals();
  });

  it('reads the associated label', () => {
    const el = fake({}, '', { tagName: 'INPUT', labels: [{ textContent: 'اسم العميل' }] });
    expect(accName(el)).toEqual({ name: 'اسم العميل', nameSource: 'label' });
  });

  it('takes a button name from its content, which is what the spec does', () => {
    const el = fake({}, '  إتمام   البيع ');
    expect(accName(el)).toEqual({ name: 'إتمام البيع', nameSource: 'content' });
  });

  it('records NO name for a text field whose only words are a placeholder', () => {
    const el = fake({ placeholder: 'ابحث عن صنف' }, '', { tagName: 'INPUT' });
    expect(accName(el)).toEqual({ name: '', nameSource: 'none' });
  });

  it('records NO name for an input with text content and no label', () => {
    const el = fake({}, 'نص داخل الحقل', { tagName: 'TEXTAREA' });
    expect(accName(el)).toEqual({ name: '', nameSource: 'none' });
  });
});
