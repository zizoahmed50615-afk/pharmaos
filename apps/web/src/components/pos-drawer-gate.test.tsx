// @vitest-environment jsdom
/**
 * The drawer gate, in a real DOM (decided 17 Dec).
 *
 * What a source assertion cannot show and this can: the blocked state is on the
 * screen in plain Arabic, the one control it offers opens the drawer, and the
 * cart a cashier has already scanned is still there afterwards. That last one is
 * the difference between a gate a pharmacy accepts and one it works around.
 */
import { act } from 'react';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale, t } from '@/lib/i18n';
import { usePosCarts } from '@/lib/pos-cart-store';

import { PosDrawerGate } from './pos-drawer-gate';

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
  document.body.innerHTML = '';
  usePosCarts.getState().reset();
});

function render(props: Partial<Parameters<typeof PosDrawerGate>[0]> = {}) {
  act(() =>
    root.render(<PosDrawerGate blocked busy={false} error={null} onOpen={() => {}} {...props} />),
  );
}

const action = () => container.querySelector<HTMLButtonElement>('[data-drawer-open-action]');

describe('pos drawer gate', () => {
  it('drawer.says-why-in-arabic: the block names the reason on the screen', () => {
    render();
    expect(container.textContent).toContain('الدرج غير مفتوح');
    // The sentence comes from the dictionary, not from a hand-typed copy of it: this assertion used to spell
    // «تُسجَّل» with a shadda where the dictionary has «تُسجّل», so it failed on a diacritic while the screen was
    // saying exactly what it should.
    expect(container.textContent).toContain(t('pos.drawer_closed_body').replace(/[.\u060C]?$/, ''));
  });

  it('drawer.offers-the-way-out: one control, and it opens the drawer', () => {
    render();
    const button = action();
    expect(button).not.toBeNull();
    expect(button?.textContent).toContain('افتح الوردية');
  });

  it('drawer.opens-a-float-prompt: the action asks for the opening float', () => {
    render();
    act(() => action()?.click());
    const input = document.querySelector<HTMLInputElement>('[data-drawer-opening-float]');
    expect(input).not.toBeNull();
    expect(document.body.textContent).toContain('النقدية الافتتاحية');
  });

  it('drawer.submits-the-float-the-cashier-typed: one press, one request', () => {
    const onOpen = vi.fn();
    render({ onOpen });
    act(() => action()?.click());
    const input = document.querySelector<HTMLInputElement>('[data-drawer-opening-float]');
    act(() => {
      if (input) {
        // React tracks the value setter; set it the way a person typing would.
        const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
        setter?.call(input, '250.00');
        input.dispatchEvent(new Event('input', { bubbles: true }));
      }
    });
    const confirm = [...document.querySelectorAll('button')].find(
      (b) => b.textContent?.includes('فتح الوردية') && b !== action(),
    );
    act(() => confirm?.click());
    expect(onOpen).toHaveBeenCalledTimes(1);
    expect(onOpen).toHaveBeenCalledWith('250.00');
  });

  it('drawer.keeps-the-cart: opening a session never touches the sale in progress', () => {
    usePosCarts.getState().setLines('tab-1', [
      {
        medicationId: 'med-1',
        name: 'باراسيتامول 500',
        shelfLocation: null,
        levels: [],
        packagingId: 'pack-1',
        unitName: 'شريط',
        unitPrice: '30.00',
        qty: '2',
        requiresPrescription: false,
        controlled: false,
        prescriptionItemId: null,
        prescriptionRemainingHint: null,
        expiryWarning: null,
      },
    ]);
    render();
    act(() => action()?.click());
    const confirm = [...document.querySelectorAll('button')].find(
      (b) => b.textContent?.includes('فتح الوردية') && b !== action(),
    );
    act(() => confirm?.click());
    expect(usePosCarts.getState().carts['tab-1']).toHaveLength(1);
    expect(usePosCarts.getState().carts['tab-1']?.[0]?.name).toBe('باراسيتامول 500');
  });

  it('drawer.says-nothing-while-a-session-is-open: no block, no dead end', () => {
    render({ blocked: false });
    expect(action()).toBeNull();
    expect(container.textContent).not.toContain('الدرج غير مفتوح');
  });

  it('drawer.announces-the-failed-open: the sentence is a live region, not only painted', () => {
    // The card is role="status" because a closed drawer is a condition, not an error. The sentence that
    // comes back when the open attempt is refused is a different thing: it is a failure, it lands after an
    // action, and it used to be a plain <p> inside the dialog, so a screen-reader user got silence from the
    // one line that says why the drawer did not open.
    render({ open: true, error: 'تعذر فتح الوردية' });
    const alert = container.querySelector('[role="alert"]');
    expect(alert).not.toBeNull();
    expect(alert?.textContent).toContain('تعذر فتح الوردية');
  });

  it('drawer.is-a-status-not-an-alert: it does not read as an error dialog', () => {
    render();
    expect(container.querySelector('[role="status"]')).not.toBeNull();
    expect(container.querySelector('[role="alert"]')).toBeNull();
  });
});
