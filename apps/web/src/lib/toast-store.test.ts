// @vitest-environment jsdom
/**
 * An actionable toast (17 Dec): the refusal the till can clear itself carries one
 * button, and that button does exactly one thing. The store is where the "one"
 * is enforced, so it is tested here rather than through a screen.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { toast, useToasts } from './toast-store';

beforeEach(() => {
  useToasts.getState().toasts.forEach((t) => useToasts.getState().dismiss(t.id));
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

describe('toast with an action', () => {
  it('toast.action-carries-the-button-label: the way out is on the toast', () => {
    toast.action('أكثر من وردية مفتوحة', { label: 'افتح وردية', onClick: () => {} });
    const [row] = useToasts.getState().toasts;
    expect(row?.action?.label).toBe('افتح وردية');
    expect(row?.message).toContain('أكثر من وردية');
  });

  it('toast.action-outlives-a-plain-toast: a control has to be reachable', () => {
    toast.info('محفوظ');
    toast.action('لا توجد وردية مفتوحة', { label: 'افتح وردية', onClick: () => {} });
    vi.advanceTimersByTime(3_100);
    const left = useToasts.getState().toasts;
    // The plain toast is gone; the actionable one is still there to be pressed.
    expect(left).toHaveLength(1);
    expect(left[0]?.action?.label).toBe('افتح وردية');
    vi.advanceTimersByTime(9_000);
    expect(useToasts.getState().toasts).toHaveLength(0);
  });

  it('toast.plain-toasts-are-unchanged: nothing else grows a button', () => {
    toast.error('فشل الحفظ');
    expect(useToasts.getState().toasts[0]?.action).toBeUndefined();
  });
});
