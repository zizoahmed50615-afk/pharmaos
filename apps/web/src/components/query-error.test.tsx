// @vitest-environment jsdom
/**
 * The refusal must not offer a button whose only outcome is the same refusal.
 *
 * WHY THIS FILE EXISTS. A cashier opening /settings gets E-AUTH-002 from
 * GET /branches/{id}/settings - a permission answer, not a failure. The screen used to answer
 * it with «إعادة المحاولة» under the error text, so the only thing the button could produce was
 * the identical refusal, and the real next step (ask someone who can grant the permission) was
 * never named. These assertions pin the split:
 *
 *   1. a permission answer renders the explanation and NO retry control;
 *   2. every other error keeps its retry, because a dead service or a timeout may well answer
 *      differently on a second attempt, and removing that button would strand the user instead.
 */
import { act } from 'react';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { QueryError, isPermissionDenial } from '@/components/query-error';
import { setI18nLocale, t } from '@/lib/i18n';

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  setI18nLocale('ar');
});

function render(node: React.ReactNode) {
  act(() => root.render(node));
}

function denial(code: string) {
  return Object.assign(new Error('Permission denied.'), { code });
}

describe('isPermissionDenial', () => {
  it('reads the API codes that mean "your account does not hold this"', () => {
    expect(isPermissionDenial(denial('E-AUTH-002'))).toBe(true);
    expect(isPermissionDenial(denial('E-DDI-003'))).toBe(true);
  });

  it('does not swallow failures a second attempt can change', () => {
    expect(isPermissionDenial(denial('E-SYS-001'))).toBe(false);
    expect(isPermissionDenial(denial('E-STK-001'))).toBe(false);
    expect(isPermissionDenial(null)).toBe(false);
    expect(isPermissionDenial(undefined)).toBe(false);
    expect(isPermissionDenial('E-AUTH-002')).toBe(false);
  });
});

describe('QueryError', () => {
  it('names the next step and offers no retry on a permission refusal', () => {
    render(<QueryError error={denial('E-AUTH-002')} onRetry={() => {}} />);
    const text = container.textContent ?? '';
    expect(text).toContain(t('common.no_permission_title'));
    expect(text).toContain(t('common.no_permission_body'));
    // The body may SAY the word "retry" - what it must not do is offer the control.
    expect(container.querySelector('button')).toBeNull();
    expect(container.querySelector('[role="button"]')).toBeNull();
    // A REFUSAL IS ANNOUNCED. Both sentences travel in one alert, so a screen reader gets the answer
    // rather than a silence beside it.
    const alert = container.querySelector('[role="alert"]');
    expect(alert).not.toBeNull();
    expect(alert?.textContent).toContain(t('common.no_permission_body'));
  });

  it('keeps the retry for an error a second attempt can change', () => {
    const onRetry = vi.fn();
    render(<QueryError error={denial('E-SYS-001')} onRetry={onRetry} />);
    const button = container.querySelector('button');
    expect(button).not.toBeNull();
    expect(button?.textContent).toContain(t('common.retry'));
    // THE FAILURE IS ANNOUNCED, NOT ONLY PAINTED: the sentence is the live region, and it is not empty.
    const alert = container.querySelector('[role="alert"]');
    expect(alert).not.toBeNull();
    expect((alert?.textContent ?? '').length).toBeGreaterThan(0);
    expect(alert?.querySelector('button')).toBeNull();
    act(() => button?.click());
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it('says the same thing in English, with no button either', () => {
    setI18nLocale('en');
    render(<QueryError error={denial('E-AUTH-002')} onRetry={() => {}} />);
    const text = container.textContent ?? '';
    expect(text).toContain('permission');
    expect(text).toContain('will not change the answer');
    expect(container.querySelector('button')).toBeNull();
  });
});
