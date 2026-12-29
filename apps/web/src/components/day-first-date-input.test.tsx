// @vitest-environment jsdom
/**
 * The date field reads DD/MM/YYYY whatever the browser's locale is.
 *
 * This is the fix for review item 4. The old field was a native `type="date"`, whose segments are
 * drawn in a locale the browser picks: the same build shows 18/12/2026 in one browser and
 * 12/18/2026 in another, and in a market that writes day first the second is a plausibly wrong
 * date. The display is ours now, so the tests are about the display and the value that comes out
 * of it - the ISO string the API already takes.
 */
import { act } from 'react';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
import { renderToStaticMarkup } from 'react-dom/server';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { DayFirstDateInput, parseDayFirst, parseIsoInput, toDayFirstDisplay } from '@pharmaos/ui';

let container: HTMLDivElement;
let root: Root;
let emitted: string[];

const field = () => container.querySelector('input') as HTMLInputElement;

const render = (value: string) => {
  act(() =>
    root.render(
      <DayFirstDateInput
        aria-label="من تاريخ"
        value={value}
        onValueChange={(iso) => emitted.push(iso)}
      />,
    ),
  );
};

/** Type into a controlled React input the way a person's keystrokes land. */
const type = (text: string) => {
  const el = field();
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
  act(() => {
    setter.call(el, text);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  });
};

beforeEach(() => {
  emitted = [];
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

describe('day-first date field', () => {
  it('date.display-is-day-first', () => {
    render('2026-12-18');
    expect(field().value).toBe('18/12/2026');
  });

  it('date.display-is-not-a-native-date-widget', () => {
    render('2026-12-18');
    // The whole point: the browser cannot choose the order, because it is text.
    expect(field().type).toBe('text');
    expect(field().getAttribute('inputmode')).toBe('numeric');
    expect(field().getAttribute('data-day-first')).toBe('true');
  });

  it('date.typing-digits-forms-the-slashes-and-emits-iso', () => {
    render('');
    type('18122026');
    expect(field().value).toBe('18/12/2026');
    expect(emitted).toEqual(['2026-12-18']);
  });

  it('date.typing-a-separated-date-emits-iso', () => {
    render('');
    type('18/12/2026');
    expect(field().value).toBe('18/12/2026');
    expect(emitted).toEqual(['2026-12-18']);
  });

  it('date.a-day-that-does-not-exist-is-refused-not-passed-on', () => {
    render('');
    type('31022026');
    expect(emitted).toEqual([]);
    expect(field().getAttribute('aria-invalid')).toBe('true');
  });

  it('date.leaving-with-an-impossible-date-restores-the-last-real-one', () => {
    render('2026-12-18');
    type('31022026');
    // React listens for focusout, which is what a real blur bubbles as.
    act(() => field().dispatchEvent(new FocusEvent('focusout', { bubbles: true })));
    expect(field().value).toBe('18/12/2026');
  });

  it('date.clearing-the-field-emits-empty', () => {
    render('2026-12-18');
    type('');
    expect(field().value).toBe('');
    expect(emitted).toEqual(['']);
  });

  it('date.a-pasted-iso-date-is-read-as-iso-not-day-first', () => {
    // 2026-12-18 read day-first would be day 20, month 26 - a date the person can see is right,
    // refused. Paste is the path a pharmacist actually takes.
    render('');
    type('2026-12-18');
    expect(field().value).toBe('18/12/2026');
    expect(emitted).toEqual(['2026-12-18']);
  });

  it('date.a-pasted-day-first-date-is-read-as-day-first', () => {
    render('');
    type('18/12/2026');
    expect(emitted).toEqual(['2026-12-18']);
  });

  it('date.a-pasted-date-that-does-not-exist-is-still-refused', () => {
    render('');
    type('2026-02-31');
    expect(emitted).toEqual([]);
  });

  it('date.the-field-is-a-left-to-right-island-inside-an-rtl-page', () => {
    // A date is digits and separators, which is the shape the bidi algorithm reorders. The claim
    // is asserted here rather than observed in a frame, because the paragraph around the field
    // will change and the field must not.
    const markup = renderToStaticMarkup(
      <DayFirstDateInput aria-label="من تاريخ" value="2026-12-18" onValueChange={() => {}} />,
    );
    expect(markup).toContain('dir="ltr"');
    expect(markup).toContain('unicode-bidi:isolate');
    expect(markup).toContain('data-bidi-date="true"');
    expect(markup).toContain('18/12/2026');
    // And the text itself carries no bidi control characters that could reorder it later.
    expect(toDayFirstDisplay('2026-12-18')).toMatch(/^[0-9/]+$/);
    expect(markup).not.toMatch(/[\u200e\u200f\u061c]/);
  });

  it('date.a-preset-range-moves-the-text', () => {
    render('2026-11-19');
    act(() =>
      root.render(
        <DayFirstDateInput aria-label="من تاريخ" value="2026-11-20" onValueChange={() => {}} />,
      ),
    );
    expect(field().value).toBe('20/11/2026');
  });
});

describe('parse and display', () => {
  it('date.parse-accepts-the-real-calendar', () => {
    expect(parseDayFirst('29/02/2024')).toBe('2024-02-29');
    expect(parseDayFirst('01/01/2026')).toBe('2026-01-01');
    expect(parseDayFirst('31122026')).toBe('2026-12-31');
  });

  it('date.parse-refuses-what-looks-fine-and-is-not', () => {
    expect(parseDayFirst('29/02/2023')).toBeNull();
    expect(parseDayFirst('31/02/2026')).toBeNull();
    expect(parseDayFirst('00/12/2026')).toBeNull();
    expect(parseDayFirst('13/13/2026')).toBeNull();
    expect(parseDayFirst('18/12/26')).toBeNull();
    expect(parseIsoInput('2026-12-18')).toBe('2026-12-18');
    expect(parseIsoInput('2026/12/18')).toBe('2026-12-18');
    expect(parseIsoInput('18/12/2026')).toBeNull();
    expect(parseIsoInput('2026-02-31')).toBeNull();
    expect(parseDayFirst('')).toBeNull();
  });

  it('date.display-never-shows-a-value-it-was-not-given', () => {
    expect(toDayFirstDisplay('')).toBe('');
    expect(toDayFirstDisplay('not a date')).toBe('');
    expect(toDayFirstDisplay('2026-1-5')).toBe('');
  });
});
