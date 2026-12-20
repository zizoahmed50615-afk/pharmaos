// @vitest-environment jsdom
/**
 * The undo bar, in a real DOM (plan item 15).
 *
 * What a source assertion cannot show and this can: the button is actually
 * disabled once the undo is spent, a press calls the handler exactly once, and
 * the deleted line's name is on screen before the cashier presses anything.
 */
import { act } from 'react';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale } from '@/lib/i18n';

import { PosUndoBar } from './pos-undo-bar';

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  setI18nLocale('ar');
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

function render(props: { name: string; canUndo: boolean; onUndo: () => void }) {
  act(() => root.render(<PosUndoBar {...props} />));
}

function button(): HTMLButtonElement {
  const el = container.querySelector<HTMLButtonElement>('[data-undo-action]');
  if (!el) throw new Error('the undo control is not on the page');
  return el;
}

describe('pos undo bar', () => {
  it('undo.bar-names-the-line: the cashier sees which line comes back', () => {
    render({ name: 'باراسيتامول 500', canUndo: true, onUndo: () => {} });
    expect(container.textContent).toContain('باراسيتامول 500');
  });

  it('undo.bar-press-calls-once: one press, one restore', () => {
    const onUndo = vi.fn();
    render({ name: 'باراسيتامول 500', canUndo: true, onUndo });
    act(() => button().click());
    expect(onUndo).toHaveBeenCalledTimes(1);
  });

  it('undo.bar-button-is-live-only-while-undo-remains: a spent undo cannot be pressed', () => {
    render({ name: 'باراسيتامول 500', canUndo: false, onUndo: () => {} });
    expect(button().disabled).toBe(true);
  });

  it('undo.bar-says-the-undo-was-used: the bar explains itself instead of vanishing', () => {
    render({ name: 'باراسيتامول 500', canUndo: false, onUndo: () => {} });
    expect(container.textContent).toContain('تم التراجع');
  });

  it('undo.bar-is-a-status-not-an-alert: it does not interrupt the sale like an error', () => {
    render({ name: 'باراسيتامول 500', canUndo: true, onUndo: () => {} });
    expect(container.querySelector('[role="status"]')).not.toBeNull();
    expect(container.querySelector('[role="alert"]')).toBeNull();
  });
});
